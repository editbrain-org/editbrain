//! The wgpu device the compositor and the viewer share.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use anyhow::{Context, Result};

pub struct Gpu {
    pub instance: wgpu::Instance,
    pub adapter: wgpu::Adapter,
    pub device: wgpu::Device,
    pub queue: wgpu::Queue,
    /// Set once the device is lost (`watch`): nothing made on it works any more, and
    /// wgpu's own calls on it may block or panic, so its users make a new one.
    lost: Arc<AtomicBool>,
    /// The device can export semaphores (VK_KHR_external_semaphore_fd, enabled when the
    /// driver has it): a shared image is then handed to a viewer as the standard says,
    /// released and signaled (shared.rs). On Windows: the device can import D3D11
    /// textures and fences (VK_KHR_external_memory_win32 and _semaphore_win32), which the
    /// shared display needs (shared_win.rs).
    pub semaphores: bool,
}

impl Gpu {
    /// Open the first discrete GPU through Vulkan (Metal on macOS, which has no Vulkan),
    /// refusing software renderers.
    pub fn new() -> Result<Gpu> {
        #[cfg(not(target_os = "macos"))]
        let (backends, none) = (wgpu::Backends::VULKAN, "no Vulkan GPU");
        #[cfg(target_os = "macos")]
        let (backends, none) = (wgpu::Backends::METAL, "no Metal GPU");
        let instance = wgpu::Instance::new(wgpu::InstanceDescriptor {
            backends,
            ..wgpu::InstanceDescriptor::new_without_display_handle()
        });
        let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::HighPerformance,
            force_fallback_adapter: false,
            compatible_surface: None,
            apply_limit_buckets: false,
        }))
        .context(none)?;
        let info = adapter.get_info();
        // A software renderer is far too slow to edit on. EDITBRAIN_SOFTWARE_GPU set lets
        // one through, for the tests on a machine with no GPU (GitHub's Linux runner,
        // Mesa's lavapipe); nothing sets it otherwise.
        anyhow::ensure!(
            info.device_type != wgpu::DeviceType::Cpu || std::env::var_os("EDITBRAIN_SOFTWARE_GPU").is_some(),
            "only a software renderer ({}) is available",
            info.name
        );
        let limits = adapter.limits();
        let desc = wgpu::DeviceDescriptor {
            label: Some("editbrain"),
            // Blending a full-float canvas (transitions in the full working space).
            required_features: adapter.features() & wgpu::Features::FLOAT32_BLENDABLE,
            required_limits: wgpu::Limits {
                max_texture_dimension_2d: limits.max_texture_dimension_2d,
                ..wgpu::Limits::default()
            },
            ..Default::default()
        };
        // Opened through wgpu-hal with VK_KHR_external_semaphore_fd added, which wgpu
        // doesn't ask for: a viewer is handed each frame with a semaphore it waits on.
        // Without the extension, as wgpu opens it.
        // Linux only: the shared display's images and semaphores are file descriptors
        // there (shared.rs), and wgpu has no Vulkan on macOS.
        #[cfg(target_os = "linux")]
        let with_semaphores = || -> Option<(wgpu::Device, wgpu::Queue)> {
            // SAFETY: the adapter's own hal object, used only to open a device on it.
            let hal = unsafe { adapter.as_hal::<wgpu::hal::api::Vulkan>() }?;
            if !hal.physical_device_capabilities().supports_extension(ash::khr::external_semaphore_fd::NAME) {
                return None;
            }
            let add: Box<wgpu::hal::vulkan::CreateDeviceCallback> = Box::new(|args| args.extensions.push(ash::khr::external_semaphore_fd::NAME));
            // SAFETY: the features and limits are those `desc` asks of the same adapter;
            // the callback only adds an extension the device supports.
            let open = unsafe { hal.open_with_callback(desc.required_features, &desc.required_limits, &desc.memory_hints, Some(add)) }.ok()?;
            drop(hal);
            // SAFETY: opened on this adapter, to `desc`.
            unsafe { adapter.create_device_from_hal(open, &desc) }.ok()
        };
        // Windows: the shared display's D3D11 textures and fence are imported by NT handle
        // (shared_win.rs), with both _win32 extensions, which wgpu doesn't ask for either.
        #[cfg(windows)]
        let with_semaphores = || -> Option<(wgpu::Device, wgpu::Queue)> {
            // SAFETY: the adapter's own hal object, used only to open a device on it.
            let hal = unsafe { adapter.as_hal::<wgpu::hal::api::Vulkan>() }?;
            let wanted = [ash::khr::external_memory_win32::NAME, ash::khr::external_semaphore_win32::NAME];
            if !wanted.iter().all(|e| hal.physical_device_capabilities().supports_extension(e)) {
                return None;
            }
            let add: Box<wgpu::hal::vulkan::CreateDeviceCallback> = Box::new(move |args| args.extensions.extend(wanted));
            // SAFETY: as Linux's above; the callback only adds extensions the device supports.
            let open = unsafe { hal.open_with_callback(desc.required_features, &desc.required_limits, &desc.memory_hints, Some(add)) }.ok()?;
            drop(hal);
            // SAFETY: opened on this adapter, to `desc`.
            unsafe { adapter.create_device_from_hal(open, &desc) }.ok()
        };
        #[cfg(not(any(target_os = "linux", windows)))]
        let with_semaphores = || -> Option<(wgpu::Device, wgpu::Queue)> { None };
        let (device, queue, semaphores) = match with_semaphores() {
            Some((d, q)) => (d, q, true),
            None => {
                let (d, q) = pollster::block_on(adapter.request_device(&desc)).context("opening the GPU")?;
                (d, q, false)
            }
        };
        Ok(Gpu { instance, adapter, device, queue, lost: Arc::new(AtomicBool::new(false)), semaphores })
    }

    /// The GPU's own memory, bytes: its largest device-local heap (Vulkan, on Linux and on
    /// Windows alike); None on another backend. (macOS: its share of the system's memory.)
    #[cfg(not(target_os = "macos"))]
    pub fn video_memory(&self) -> Option<u64> {
        use ash::vk;
        // SAFETY: a query on the device's own physical device; nothing is destroyed.
        let hal = unsafe { self.device.as_hal::<wgpu::hal::api::Vulkan>() }?;
        let props = unsafe { hal.shared_instance().raw_instance().get_physical_device_memory_properties(hal.raw_physical_device()) };
        props.memory_heaps[..props.memory_heap_count as usize].iter().filter(|h| h.flags.contains(vk::MemoryHeapFlags::DEVICE_LOCAL)).map(|h| h.size).max()
    }

    /// The GPU's share of the memory it has, bytes. Apple silicon's GPU has none of its own
    /// (unified memory, the system's): Metal's recommendedMaxWorkingSetSize, what the
    /// device can use without its work being slowed. None off Metal.
    #[cfg(target_os = "macos")]
    pub fn video_memory(&self) -> Option<u64> {
        use objc2_metal::MTLDevice;
        // SAFETY: the device's own hal object, used only to read its Metal device.
        let hal = unsafe { self.device.as_hal::<wgpu::hal::api::Metal>() }?;
        Some(hal.raw_device().recommendedMaxWorkingSetSize()).filter(|b| *b > 0)
    }

    pub fn name(&self) -> String {
        let i = self.adapter.get_info();
        // Metal gives no driver's name.
        if i.driver_info.is_empty() {
            format!("{} ({:?})", i.name, i.backend)
        } else {
            format!("{} ({:?}, {})", i.name, i.backend, i.driver_info)
        }
    }

    /// Watch for the device being lost: `lost()` says so from then on. The loss is
    /// logged with the time and the thread whose call found it (wgpu tells the callback
    /// on that thread), named for the thread that called `watch`. Until a new device
    /// is made, work under way still uses this one's buffers, now invalid: those errors
    /// are expected and only said. Any other is a bug, and panics as wgpu's own handler
    /// does.
    pub fn watch(&self) {
        let owner = std::thread::current().name().unwrap_or("?").to_string();
        let lost = self.lost.clone();
        self.device.set_device_lost_callback(move |reason, msg| {
            let found = std::thread::current();
            eprintln!("{} the {owner} thread's GPU device was lost ({reason:?}): {msg}; found by the {} thread", clock(), found.name().unwrap_or("?"));
            lost.store(true, Ordering::SeqCst);
        });
        let lost = self.lost.clone();
        self.device.on_uncaptured_error(Arc::new(move |e| {
            if lost.load(Ordering::SeqCst) {
                eprintln!("on the lost GPU device, before it is made again: {e}");
            } else {
                panic!("wgpu error: {e}");
            }
        }));
    }

    /// Whether the device has been lost (after `watch`).
    /// As if the device had been lost (tests of what follows a loss).
    #[doc(hidden)]
    pub fn mark_lost(&self) {
        self.lost.store(true, Ordering::SeqCst);
    }

    pub fn lost(&self) -> bool {
        self.lost.load(Ordering::SeqCst)
    }
}

/// The local time of day to the millisecond, for log lines that are matched against
/// other logs (the kernel's, a check's).
pub fn clock() -> String {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
    match platform::time::local(now.as_secs() as i64) {
        Some(t) => format!("{:02}:{:02}:{:02}.{:03}", t.hour, t.minute, t.second, now.subsec_millis()),
        // No time zone here yet (Windows): the time of day as UTC.
        None => {
            let s = now.as_secs() % 86400;
            format!("{:02}:{:02}:{:02}.{:03}", s / 3600, s / 60 % 60, s % 60, now.subsec_millis())
        }
    }
}

/// A GPU for a test, and its turn on it: cargo runs a crate's tests at once, and the timed
/// ones (five_hundred_strokes_are_quick, a_moving_spline_is_quick) measure the GPU's time,
/// so another test's work on it at the same moment counted against them (500 strokes at
/// 3.5 ms alone, over the 4 asked in a full suite). Held for as long as the test runs.
#[cfg(test)]
pub(crate) fn test_gpu() -> (std::sync::MutexGuard<'static, ()>, Gpu) {
    static TURN: std::sync::Mutex<()> = std::sync::Mutex::new(());
    let turn = TURN.lock().unwrap_or_else(|e| e.into_inner());
    (turn, Gpu::new().unwrap())
}

#[cfg(test)]
mod clock_tests {
    /// The log clock reads hh:mm:ss.mmm, the local time of day (the same hour and minute
    /// as the platform layer's local time, read either side of it).
    #[test]
    fn clock_is_the_local_time_of_day() {
        let at = || platform::time::local(platform::time::now_secs()).map(|t| format!("{:02}:{:02}", t.hour, t.minute));
        let (before, c, after) = (at(), super::clock(), at());
        assert_eq!(c.len(), 12, "{c}");
        assert!(c.as_bytes()[2] == b':' && c.as_bytes()[5] == b':' && c.as_bytes()[8] == b'.', "{c}");
        if let (Some(b), Some(a)) = (before, after) {
            assert!(c[..5] == b || c[..5] == a, "{c} against {b}..{a}");
        }
        eprintln!("clock: {c}");
    }
}
