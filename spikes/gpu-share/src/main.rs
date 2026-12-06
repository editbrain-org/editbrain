//! M0 spike: share one GPU buffer between two processes on the NVIDIA driver.
//!
//! The producer allocates exportable device memory the size of a 1080p RGBA16F frame,
//! fills it on the GPU with a per-frame pattern, and passes the memory's file descriptor
//! to the consumer over a Unix socket. The consumer imports it and checks the pattern
//! with a GPU copy of a few kilobytes, so the frame itself never crosses the CPU.
//!
//! Run: `gpu-share producer /tmp/gs.sock` then `gpu-share consumer /tmp/gs.sock`.

use std::io::{IoSlice, IoSliceMut, Read, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::os::unix::net::{UnixListener, UnixStream};
use std::time::{Duration, Instant};

use ash::vk;
use nix::sys::socket::{ControlMessage, ControlMessageOwned, MsgFlags, recvmsg, sendmsg};

const FRAME_BYTES: u64 = 1920 * 1080 * 8;
const FRAMES: u32 = 240;
const PROBE: u64 = 4096;
const HANDLE: vk::ExternalMemoryHandleTypeFlags = vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD;

fn pattern(k: u32) -> u32 {
    k.wrapping_mul(0x9E37_79B9) | 1
}

struct Gpu {
    _entry: ash::Entry,
    instance: ash::Instance,
    device: ash::Device,
    queue: vk::Queue,
    family: u32,
    mem: vk::PhysicalDeviceMemoryProperties,
    pool: vk::CommandPool,
    name: String,
    uuid: [u8; 16],
}

impl Gpu {
    unsafe fn new() -> Gpu {
        unsafe {
            let entry = ash::Entry::load().expect("load libvulkan");
            let app = vk::ApplicationInfo::default().api_version(vk::API_VERSION_1_2);
            let instance = entry
                .create_instance(&vk::InstanceCreateInfo::default().application_info(&app), None)
                .expect("instance");
            let pdev = instance
                .enumerate_physical_devices()
                .unwrap()
                .into_iter()
                .find(|&p| {
                    instance.get_physical_device_properties(p).device_type
                        == vk::PhysicalDeviceType::DISCRETE_GPU
                })
                .expect("no discrete GPU");
            let mut id = vk::PhysicalDeviceIDProperties::default();
            let mut props2 = vk::PhysicalDeviceProperties2::default().push_next(&mut id);
            instance.get_physical_device_properties2(pdev, &mut props2);
            let name = props2.properties.device_name_as_c_str().unwrap().to_string_lossy().into_owned();
            let uuid = id.device_uuid;

            let family = instance
                .get_physical_device_queue_family_properties(pdev)
                .iter()
                .position(|q| q.queue_flags.contains(vk::QueueFlags::TRANSFER | vk::QueueFlags::GRAPHICS))
                .unwrap() as u32;
            let prio = [1.0];
            let qinfo = [vk::DeviceQueueCreateInfo::default().queue_family_index(family).queue_priorities(&prio)];
            let exts = [ash::khr::external_memory_fd::NAME.as_ptr()];
            let device = instance
                .create_device(
                    pdev,
                    &vk::DeviceCreateInfo::default().queue_create_infos(&qinfo).enabled_extension_names(&exts),
                    None,
                )
                .expect("device");
            let queue = device.get_device_queue(family, 0);
            let pool = device
                .create_command_pool(
                    &vk::CommandPoolCreateInfo::default()
                        .queue_family_index(family)
                        .flags(vk::CommandPoolCreateFlags::RESET_COMMAND_BUFFER),
                    None,
                )
                .unwrap();
            let mem = instance.get_physical_device_memory_properties(pdev);
            Gpu { _entry: entry, instance, device, queue, family, mem, pool, name, uuid }
        }
    }

    fn mem_type(&self, bits: u32, flags: vk::MemoryPropertyFlags) -> u32 {
        (0..self.mem.memory_type_count)
            .find(|&i| bits & (1 << i) != 0 && self.mem.memory_types[i as usize].property_flags.contains(flags))
            .expect("no memory type")
    }

    unsafe fn buffer(&self, size: u64, usage: vk::BufferUsageFlags, external: bool) -> vk::Buffer {
        let mut ext = vk::ExternalMemoryBufferCreateInfo::default().handle_types(HANDLE);
        let mut info = vk::BufferCreateInfo::default().size(size).usage(usage);
        if external {
            info = info.push_next(&mut ext);
        }
        unsafe { self.device.create_buffer(&info, None).unwrap() }
    }

    /// Record, submit and wait for one command buffer.
    unsafe fn run(&self, record: impl FnOnce(vk::CommandBuffer)) {
        unsafe {
            let d = &self.device;
            let cmd = d
                .allocate_command_buffers(
                    &vk::CommandBufferAllocateInfo::default().command_pool(self.pool).command_buffer_count(1),
                )
                .unwrap()[0];
            d.begin_command_buffer(cmd, &vk::CommandBufferBeginInfo::default()).unwrap();
            record(cmd);
            d.end_command_buffer(cmd).unwrap();
            let fence = d.create_fence(&vk::FenceCreateInfo::default(), None).unwrap();
            let cmds = [cmd];
            d.queue_submit(self.queue, &[vk::SubmitInfo::default().command_buffers(&cmds)], fence).unwrap();
            d.wait_for_fences(&[fence], true, u64::MAX).unwrap();
            d.destroy_fence(fence, None);
            d.free_command_buffers(self.pool, &cmds);
        }
    }

    /// Queue family ownership transfer to or from the other process.
    unsafe fn ownership(&self, cmd: vk::CommandBuffer, buf: vk::Buffer, acquire: bool) {
        let (src, dst) = if acquire {
            (vk::QUEUE_FAMILY_EXTERNAL, self.family)
        } else {
            (self.family, vk::QUEUE_FAMILY_EXTERNAL)
        };
        let b = vk::BufferMemoryBarrier::default()
            .buffer(buf)
            .size(vk::WHOLE_SIZE)
            .src_queue_family_index(src)
            .dst_queue_family_index(dst)
            .src_access_mask(if acquire { vk::AccessFlags::empty() } else { vk::AccessFlags::TRANSFER_WRITE })
            .dst_access_mask(if acquire { vk::AccessFlags::TRANSFER_READ | vk::AccessFlags::TRANSFER_WRITE } else { vk::AccessFlags::empty() });
        unsafe {
            self.device.cmd_pipeline_barrier(
                cmd,
                vk::PipelineStageFlags::TRANSFER,
                vk::PipelineStageFlags::TRANSFER,
                vk::DependencyFlags::empty(),
                &[],
                &[b],
                &[],
            );
        }
    }
}

fn send_u32(s: &mut UnixStream, v: u32) {
    s.write_all(&v.to_le_bytes()).unwrap();
}

fn recv_u32(s: &mut UnixStream) -> u32 {
    let mut b = [0; 4];
    s.read_exact(&mut b).unwrap();
    u32::from_le_bytes(b)
}

fn producer(path: &str) {
    let _ = std::fs::remove_file(path);
    let listener = UnixListener::bind(path).unwrap();
    let gpu = unsafe { Gpu::new() };
    println!("producer on {} ({:02x?}); waiting for consumer", gpu.name, &gpu.uuid[..4]);
    let (mut sock, _) = listener.accept().unwrap();

    let d = &gpu.device;
    let buf = unsafe { gpu.buffer(FRAME_BYTES, vk::BufferUsageFlags::TRANSFER_DST | vk::BufferUsageFlags::TRANSFER_SRC, true) };
    let fd: RawFd = unsafe {
        let req = d.get_buffer_memory_requirements(buf);
        let mut export = vk::ExportMemoryAllocateInfo::default().handle_types(HANDLE);
        let mem = d
            .allocate_memory(
                &vk::MemoryAllocateInfo::default()
                    .allocation_size(req.size)
                    .memory_type_index(gpu.mem_type(req.memory_type_bits, vk::MemoryPropertyFlags::DEVICE_LOCAL))
                    .push_next(&mut export),
                None,
            )
            .unwrap();
        d.bind_buffer_memory(buf, mem, 0).unwrap();
        let ext = ash::khr::external_memory_fd::Device::new(&gpu.instance, d);
        let fd = ext
            .get_memory_fd(&vk::MemoryGetFdInfoKHR::default().memory(mem).handle_type(HANDLE))
            .unwrap();
        // The consumer's import must use the same allocation size.
        let mut hdr = Vec::new();
        hdr.extend_from_slice(&req.size.to_le_bytes());
        hdr.extend_from_slice(&gpu.uuid);
        sendmsg::<()>(sock.as_raw_fd(), &[IoSlice::new(&hdr)], &[ControlMessage::ScmRights(&[fd])], MsgFlags::empty(), None)
            .unwrap();
        fd
    };
    unsafe { nix::libc::close(fd) };

    let mut lat = Vec::with_capacity(FRAMES as usize);
    let t0 = Instant::now();
    for k in 1..=FRAMES {
        let start = Instant::now();
        unsafe {
            gpu.run(|cmd| {
                if k > 1 {
                    gpu.ownership(cmd, buf, true);
                }
                d.cmd_fill_buffer(cmd, buf, 0, vk::WHOLE_SIZE, pattern(k));
                gpu.ownership(cmd, buf, false);
            });
        }
        send_u32(&mut sock, k);
        let ok = recv_u32(&mut sock);
        lat.push(start.elapsed());
        assert_eq!(ok, k, "consumer saw the wrong frame contents at frame {k}");
    }
    let total = t0.elapsed();
    send_u32(&mut sock, 0);
    lat.sort();
    let ms = |d: Duration| d.as_secs_f64() * 1e3;
    println!(
        "{FRAMES} frames of {:.1} MB verified by consumer in {:.2} s ({:.0} fps)",
        FRAME_BYTES as f64 / 1e6,
        total.as_secs_f64(),
        FRAMES as f64 / total.as_secs_f64()
    );
    println!(
        "write+handoff+verify per frame: median {:.3} ms, p99 {:.3} ms, max {:.3} ms",
        ms(lat[lat.len() / 2]),
        ms(lat[lat.len() * 99 / 100]),
        ms(*lat.last().unwrap())
    );
}

fn consumer(path: &str) {
    let mut sock = UnixStream::connect(path).unwrap();
    let gpu = unsafe { Gpu::new() };

    let mut hdr = [0u8; 24];
    let mut cmsg = nix::cmsg_space!(RawFd);
    let fd = {
        let mut iov = [IoSliceMut::new(&mut hdr)];
        let msg = recvmsg::<()>(sock.as_raw_fd(), &mut iov, Some(&mut cmsg), MsgFlags::empty()).unwrap();
        msg.cmsgs()
            .unwrap()
            .find_map(|c| match c {
                ControlMessageOwned::ScmRights(fds) => fds.first().copied(),
                _ => None,
            })
            .expect("no fd received")
    };
    let size = u64::from_le_bytes(hdr[..8].try_into().unwrap());
    assert_eq!(&hdr[8..24], &gpu.uuid, "consumer is on a different GPU");
    println!("consumer on {}: imported fd {fd}, {size} bytes", gpu.name);

    let d = &gpu.device;
    let shared = unsafe { gpu.buffer(FRAME_BYTES, vk::BufferUsageFlags::TRANSFER_SRC | vk::BufferUsageFlags::TRANSFER_DST, true) };
    unsafe {
        let req = d.get_buffer_memory_requirements(shared);
        let mut import = vk::ImportMemoryFdInfoKHR::default().handle_type(HANDLE).fd(fd);
        // On success Vulkan owns the fd.
        let mem = d
            .allocate_memory(
                &vk::MemoryAllocateInfo::default()
                    .allocation_size(size)
                    .memory_type_index(gpu.mem_type(req.memory_type_bits, vk::MemoryPropertyFlags::DEVICE_LOCAL))
                    .push_next(&mut import),
                None,
            )
            .unwrap();
        d.bind_buffer_memory(shared, mem, 0).unwrap();
    }

    let host_flags = vk::MemoryPropertyFlags::HOST_VISIBLE | vk::MemoryPropertyFlags::HOST_COHERENT;
    let staging = unsafe { gpu.buffer(PROBE * 2, vk::BufferUsageFlags::TRANSFER_DST, false) };
    let probe: &[u32] = unsafe {
        let req = d.get_buffer_memory_requirements(staging);
        let mem = d
            .allocate_memory(
                &vk::MemoryAllocateInfo::default()
                    .allocation_size(req.size)
                    .memory_type_index(gpu.mem_type(req.memory_type_bits, host_flags)),
                None,
            )
            .unwrap();
        d.bind_buffer_memory(staging, mem, 0).unwrap();
        let p = d.map_memory(mem, 0, vk::WHOLE_SIZE, vk::MemoryMapFlags::empty()).unwrap();
        std::slice::from_raw_parts(p as *const u32, (PROBE * 2 / 4) as usize)
    };

    loop {
        let k = recv_u32(&mut sock);
        if k == 0 {
            break;
        }
        unsafe {
            gpu.run(|cmd| {
                gpu.ownership(cmd, shared, true);
                let regions = [
                    vk::BufferCopy { src_offset: 0, dst_offset: 0, size: PROBE },
                    vk::BufferCopy { src_offset: FRAME_BYTES - PROBE, dst_offset: PROBE, size: PROBE },
                ];
                d.cmd_copy_buffer(cmd, shared, staging, &regions);
                gpu.ownership(cmd, shared, false);
            });
        }
        let ok = probe.iter().all(|&v| v == pattern(k));
        send_u32(&mut sock, if ok { k } else { u32::MAX });
    }
    println!("consumer: all frames matched");
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    match (args.get(1).map(String::as_str), args.get(2)) {
        (Some("producer"), Some(p)) => producer(p),
        (Some("consumer"), Some(p)) => consumer(p),
        _ => eprintln!("usage: gpu-share producer|consumer <socket path>"),
    }
}
