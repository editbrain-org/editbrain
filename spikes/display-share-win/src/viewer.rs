//! The viewer's side: a window with a child window (as Qt's native monitor widget is one),
//! D3D11 on the adapter the engine names, a flip-model swapchain on the child, the engine's
//! textures and fence opened from handles it duplicated into this process.

use std::sync::mpsc::TryRecvError;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail};
use windows::Win32::Foundation::{CloseHandle, HANDLE, HWND, LPARAM, LRESULT, LUID, WAIT_OBJECT_0, WPARAM};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::Common::{DXGI_ALPHA_MODE_UNSPECIFIED, DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::*;
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::WaitForSingleObject;
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{Interface, PCWSTR, w};

use crate::proto::{self, Msg};

const SIZES: [(u32, u32); 2] = [(960, 540), (800, 450)];

extern "system" fn proc_(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    // SAFETY: the default handling of any message.
    unsafe { DefWindowProcW(h, m, w, l) }
}

fn windows_() -> Result<(HWND, HWND)> {
    // SAFETY: a class registered once, windows made on this thread.
    unsafe {
        let module = GetModuleHandleW(None)?;
        let class = w!("dsw-viewer");
        let wc = WNDCLASSW { lpfnWndProc: Some(proc_), hInstance: module.into(), lpszClassName: class, hCursor: LoadCursorW(None, IDC_ARROW)?, ..Default::default() };
        RegisterClassW(&wc);
        let top = CreateWindowExW(WINDOW_EX_STYLE(0), class, w!("display-share-win viewer"), WS_OVERLAPPEDWINDOW | WS_VISIBLE, 60, 60, 1000, 620, None, None, Some(module.into()), None)?;
        let child = CreateWindowExW(WINDOW_EX_STYLE(0), class, PCWSTR::null(), WS_CHILD | WS_VISIBLE, 10, 10, SIZES[0].0 as i32, SIZES[0].1 as i32, Some(top), None, Some(module.into()), None)?;
        Ok((top, child))
    }
}

fn pump() {
    let mut m = MSG::default();
    // SAFETY: this thread's message queue.
    unsafe {
        while PeekMessageW(&mut m, None, 0, 0, PM_REMOVE).as_bool() {
            let _ = TranslateMessage(&m);
            DispatchMessageW(&m);
        }
    }
}

struct D3d {
    device: ID3D11Device5,
    ctx: ID3D11DeviceContext4,
    swap: IDXGISwapChain1,
    waitable: Option<HANDLE>,
    flip: bool,
    staging: ID3D11Texture2D,
    query: ID3D11Query,
}

fn d3d(luid: u64, child: HWND, size: (u32, u32)) -> Result<D3d> {
    // SAFETY: plain D3D11 and DXGI creation on this thread.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0))?;
        let adapter: IDXGIAdapter = factory.EnumAdapterByLuid(LUID { LowPart: luid as u32, HighPart: (luid >> 32) as i32 }).context("the engine's adapter, by its LUID")?;
        let (mut dev, mut ctx) = (None, None);
        D3D11CreateDevice(&adapter, D3D_DRIVER_TYPE_UNKNOWN, Default::default(), D3D11_CREATE_DEVICE_FLAG(0), None, D3D11_SDK_VERSION, Some(&mut dev), None, Some(&mut ctx))?;
        let device = dev.ok_or_else(|| anyhow!("no device"))?.cast::<ID3D11Device5>()?;
        let ctx = ctx.ok_or_else(|| anyhow!("no context"))?.cast::<ID3D11DeviceContext4>()?;
        let mut desc = DXGI_SWAP_CHAIN_DESC1 {
            Width: size.0,
            Height: size.1,
            Format: DXGI_FORMAT_R8G8B8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            BufferUsage: DXGI_USAGE_RENDER_TARGET_OUTPUT,
            BufferCount: 2,
            Scaling: DXGI_SCALING_STRETCH,
            SwapEffect: DXGI_SWAP_EFFECT_FLIP_DISCARD,
            AlphaMode: DXGI_ALPHA_MODE_UNSPECIFIED,
            Flags: DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT.0 as u32,
            ..Default::default()
        };
        let (swap, flip) = match factory.CreateSwapChainForHwnd(&device, child, &desc, None, None) {
            Ok(s) => (s, true),
            Err(e) => {
                eprintln!("viewer: no flip-model swapchain on the child window ({e}); the bitblt model");
                desc.SwapEffect = DXGI_SWAP_EFFECT_DISCARD;
                desc.BufferCount = 1;
                desc.Flags = 0;
                (factory.CreateSwapChainForHwnd(&device, child, &desc, None, None)?, false)
            }
        };
        let waitable = if flip {
            let s2 = swap.cast::<IDXGISwapChain2>()?;
            s2.SetMaximumFrameLatency(1)?;
            Some(s2.GetFrameLatencyWaitableObject())
        } else {
            None
        };
        let sd = D3D11_TEXTURE2D_DESC {
            Width: 1,
            Height: 1,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_R8G8B8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            Usage: D3D11_USAGE_STAGING,
            BindFlags: 0,
            CPUAccessFlags: D3D11_CPU_ACCESS_READ.0 as u32,
            MiscFlags: 0,
        };
        let mut staging = None;
        device.CreateTexture2D(&sd, None, Some(&mut staging))?;
        let mut query = None;
        device.CreateQuery(&D3D11_QUERY_DESC { Query: D3D11_QUERY_EVENT, MiscFlags: 0 }, Some(&mut query))?;
        Ok(D3d { device, ctx, swap, waitable, flip, staging: staging.unwrap(), query: query.unwrap() })
    }
}

struct Pool {
    generation: u32,
    size: (u32, u32),
    images: Vec<Option<ID3D11Texture2D>>,
    fence: Option<ID3D11Fence>,
}

pub fn run(args: &[String]) -> Result<()> {
    let (down, up) = (args.first().ok_or_else(|| anyhow!("no pipe"))?, args.get(1).ok_or_else(|| anyhow!("no pipe"))?);
    let resize_ms: u64 = args.get(2).and_then(|v| v.parse().ok()).unwrap_or(0);
    let (_top, child) = windows_()?;
    let mut size = SIZES[0];
    let mut out = std::fs::OpenOptions::new().write(true).open(up).with_context(|| format!("opening {up}"))?;
    let mut inp = std::fs::OpenOptions::new().read(true).open(down).with_context(|| format!("opening {down}"))?;
    proto::send(&mut out, &Msg::Hello { pid: std::process::id(), size })?;
    // Each message with when it came off the pipe.
    let (tx, rx) = std::sync::mpsc::channel::<(Msg, u64)>();
    std::thread::spawn(move || {
        while let Ok(m) = proto::recv(&mut inp) {
            if tx.send((m, proto::now_us())).is_err() {
                break;
            }
        }
    });
    let mut gfx: Option<D3d> = None;
    let mut pool: Option<Pool> = None;
    let mut coming: Option<Pool> = None;
    let mut last_resize = Instant::now();
    let mut which = 0;
    let trace = std::env::var_os("DSW_TRACE").is_some();
    let t_start = Instant::now();
    let ms = |t: Instant| t.duration_since(t_start).as_secs_f64() * 1e3;
    let mut since_resize: Option<Instant> = None;
    let mut shown_any = false;
    loop {
        pump();
        // Resizes only once frames are coming (one during start-up measured start-up).
        if resize_ms > 0 && shown_any && last_resize.elapsed() >= Duration::from_millis(resize_ms) && let Some(g) = &gfx {
            which = 1 - which;
            size = SIZES[which];
            let t0 = Instant::now();
            // SAFETY: our child window; the swapchain holds no buffer of ours now.
            unsafe {
                SetWindowPos(child, None, 10, 10, size.0 as i32, size.1 as i32, SWP_NOZORDER)?;
                let t1 = Instant::now();
                g.swap.ResizeBuffers(0, size.0, size.1, DXGI_FORMAT_UNKNOWN, if g.flip { DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT } else { DXGI_SWAP_CHAIN_FLAG(0) })?;
                if trace {
                    eprintln!("{:9.1} resize to {}x{}: SetWindowPos {:.1} ms, ResizeBuffers {:.1} ms", ms(t0), size.0, size.1, (t1 - t0).as_secs_f64() * 1e3, t1.elapsed().as_secs_f64() * 1e3);
                }
            }
            since_resize = Some(t0);
            proto::send(&mut out, &Msg::Size { size })?;
            last_resize = Instant::now();
        }
        let (m, arrived) = match rx.try_recv() {
            Ok(m) => m,
            Err(TryRecvError::Empty) => {
                std::thread::sleep(Duration::from_micros(200));
                continue;
            }
            Err(TryRecvError::Disconnected) => break,
        };
        match m {
            Msg::Pool { generation, size: s, count, luid } => {
                if gfx.is_none() {
                    gfx = Some(d3d(luid, child, size)?);
                }
                coming = Some(Pool { generation, size: s, images: (0..count).map(|_| None).collect(), fence: None });
            }
            Msg::Fence { generation, handle } => {
                let g = gfx.as_ref().ok_or_else(|| anyhow!("a fence before a pool"))?;
                let p = coming.as_mut().filter(|p| p.generation == generation).ok_or_else(|| anyhow!("a fence of another pool"))?;
                let h = HANDLE(handle as usize as *mut _);
                let mut f: Option<ID3D11Fence> = None;
                // SAFETY: a handle the engine duplicated into this process, ours to close.
                unsafe {
                    g.device.OpenSharedFence(h, &mut f).context("opening the engine's fence")?;
                    CloseHandle(h)?;
                }
                p.fence = f;
            }
            Msg::Image { generation, index, handle } => {
                let g = gfx.as_ref().ok_or_else(|| anyhow!("an image before a pool"))?;
                let p = coming.as_mut().filter(|p| p.generation == generation).ok_or_else(|| anyhow!("an image of another pool"))?;
                let h = HANDLE(handle as usize as *mut _);
                // SAFETY: as the fence's.
                let t: ID3D11Texture2D = unsafe {
                    let t = g.device.cast::<ID3D11Device1>()?.OpenSharedResource1(h).context("opening the engine's texture")?;
                    CloseHandle(h)?;
                    t
                };
                p.images[index as usize] = Some(t);
                if p.fence.is_some() && p.images.iter().all(Option::is_some) {
                    if trace {
                        eprintln!("{:9.1} pool {} complete", ms(Instant::now()), p.generation);
                    }
                    pool = coming.take();
                }
            }
            Msg::Ready { generation, index, value, at_us } => {
                let (Some(g), Some(p)) = (&gfx, pool.as_ref().filter(|p| p.generation == generation)) else {
                    proto::send(&mut out, &Msg::Free { generation, index })?;
                    continue;
                };
                let tex = p.images[index as usize].as_ref().unwrap();
                let t0 = proto::now_us();
                let queued = t0.saturating_sub(arrived);
                if let Some(w) = g.waitable {
                    // SAFETY: the swapchain's waitable object.
                    if unsafe { WaitForSingleObject(w, 1000) } != WAIT_OBJECT_0 {
                        bail!("the swapchain never became ready");
                    }
                }
                let waited = proto::now_us() - t0;
                let first_after = trace && since_resize.is_some();
                // SAFETY: D3D11 calls on this thread's device and context.
                let ok = unsafe {
                    g.ctx.Wait(p.fence.as_ref().unwrap(), value)?;
                    let back: ID3D11Texture2D = g.swap.GetBuffer(0)?;
                    let (w, h) = (p.size.0.min(size.0), p.size.1.min(size.1));
                    g.ctx.CopySubresourceRegion(&back, 0, 0, 0, 0, tex, 0, Some(&D3D11_BOX { left: 0, top: 0, front: 0, right: w, bottom: h, back: 1 }));
                    g.ctx.CopySubresourceRegion(&g.staging, 0, 0, 0, 0, tex, 0, Some(&D3D11_BOX { left: 0, top: 0, front: 0, right: 1, bottom: 1, back: 1 }));
                    drop(back);
                    g.ctx.End(&g.query);
                    g.ctx.Flush();
                    // S_FALSE until done, which the wrapper's Result can't tell from S_OK.
                    let get_data = Interface::vtable(&g.ctx).base__.base__.base__.base__.GetData;
                    while get_data(g.ctx.as_raw(), g.query.as_raw(), std::ptr::null_mut(), 0, 0) != windows::Win32::Foundation::S_OK {
                        std::hint::spin_loop();
                    }
                    let done = proto::now_us();
                    let _ = g.swap.Present(1, DXGI_PRESENT(0));
                    let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
                    g.ctx.Map(&g.staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped))?;
                    let px = std::slice::from_raw_parts(mapped.pData as *const u8, 4);
                    let ok = px[0] as u64 == value & 255 && px[1] as u64 == (value >> 8) & 255 && px[2] == 0x5A;
                    g.ctx.Unmap(&g.staging, 0);
                    // The handoff: on the pipe, and the GPU's wait and copy; not the time it
                    // stood in this viewer's queue behind the frame before, nor the swapchain's wait.
                    let handoff = done.saturating_sub(at_us).saturating_sub(waited).saturating_sub(queued);
                    (ok, handoff)
                };
                if first_after {
                    eprintln!("{:9.1} first frame of pool {generation} shown: {:.1} ms after the resize, the swapchain waited {:.1} ms", ms(Instant::now()), since_resize.take().unwrap().elapsed().as_secs_f64() * 1e3, waited as f64 / 1e3);
                }
                if !shown_any {
                    shown_any = true;
                    last_resize = Instant::now();
                }
                proto::send(&mut out, &Msg::Free { generation, index })?;
                proto::send(&mut out, &Msg::Stat { value, ok: ok.0, handoff_us: ok.1 as u32, waited_us: waited as u32, queued_us: queued as u32 })?;
            }
            m => bail!("unexpected {m:?}"),
        }
    }
    // The engine let go: everything of its closed, then the handles left counted.
    let flip = gfx.as_ref().is_some_and(|g| g.flip);
    drop(pool);
    drop(coming);
    drop(gfx);
    let _ = proto::send(&mut out, &Msg::Handles { count: proto::handle_count(), flip });
    Ok(())
}
