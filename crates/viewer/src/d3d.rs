//! The viewer's thread on Windows (docs/shared-display.md, route B): the engine's
//! shared D3D11 textures and fence, opened from the handles it gave this process, drawn into
//! the monitor's window with D3D11 at the screen's refresh.
//!
//! A D3D11 device on the adapter the pool names (its LUID: the engine's GPU, whichever drives
//! the screen), a flip-model swapchain on the window (two buffers, one frame of latency, its
//! waitable object pacing it; the bitblt model where flip isn't had). Each frame: the
//! swapchain waited for, the engine's fence waited for on the GPU up to the Ready's value,
//! the image copied into the back buffer, presented, and given back once the GPU has
//! finished reading it. The window's size and its going are asked each pass
//! (`GetClientRect`, `IsWindow`): a window of another thread sends this one no messages.
//!
//! Between a window's new size and the engine's images at it, the old images are fitted in,
//! black around them, not stretched, as Linux's GL draws them (`Scaler`: a triangle over the
//! fitted rectangle sampling the image, its shaders compiled when first needed).

use std::collections::VecDeque;
use std::os::windows::io::{AsRawHandle, OwnedHandle};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, TryRecvError, channel};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail};
use frameshare::{Msg, Pipe, Role};
use windows::Win32::Foundation::{CloseHandle, HANDLE, HWND, LUID, RECT, WAIT_OBJECT_0};
use windows::Win32::Graphics::Direct3D::Fxc::D3DCompile;
use windows::Win32::Graphics::Direct3D::{D3D_DRIVER_TYPE_UNKNOWN, D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST, ID3DBlob};
use windows::Win32::Graphics::Direct3D11::{
    D3D11_BOX, D3D11_COMPARISON_NEVER, D3D11_CREATE_DEVICE_FLAG, D3D11_FENCE_FLAG_NONE, D3D11_FILTER_MIN_MAG_MIP_LINEAR, D3D11_SAMPLER_DESC, D3D11_SDK_VERSION, D3D11_TEXTURE_ADDRESS_CLAMP,
    D3D11_VIEWPORT, D3D11CreateDevice, ID3D11Device1, ID3D11Device5, ID3D11DeviceContext4, ID3D11Fence, ID3D11PixelShader, ID3D11RenderTargetView, ID3D11SamplerState,
    ID3D11ShaderResourceView, ID3D11Texture2D, ID3D11VertexShader,
};
use windows::Win32::Graphics::Dxgi::Common::{DXGI_ALPHA_MODE_UNSPECIFIED, DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{
    CreateDXGIFactory2, DXGI_CREATE_FACTORY_FLAGS, DXGI_MWA_NO_ALT_ENTER, DXGI_MWA_NO_WINDOW_CHANGES, DXGI_PRESENT, DXGI_SCALING_STRETCH, DXGI_SWAP_CHAIN_DESC1, DXGI_SWAP_CHAIN_FLAG,
    DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT, DXGI_SWAP_EFFECT_DISCARD, DXGI_SWAP_EFFECT_FLIP_DISCARD, DXGI_USAGE_RENDER_TARGET_OUTPUT, IDXGIAdapter, IDXGIFactory4,
    IDXGISwapChain1, IDXGISwapChain2,
};
use windows::Win32::System::Threading::{CreateEventW, WaitForSingleObject};
use windows::Win32::UI::WindowsAndMessaging::{GetClientRect, IsWindow};
use windows::core::Interface;

use crate::{Ended, Status};

/// Longest a frame waits for the swapchain, or for the GPU to finish reading its image.
const FRAME_WAIT_MS: u32 = 1000;
/// How often the window's size and its going are asked while nothing comes.
const IDLE: Duration = Duration::from_millis(50);
/// Recent frames' handoffs kept for the status.
const HANDOFFS_KEPT: usize = 4096;
/// Frames of each pool left out of the handoff's timing.
const WARM_UP: u64 = 10;

/// What the viewer's thread waits for: the engine's messages (from a thread reading the
/// pipe), the pipe's end, or being woken to stop.
pub(crate) enum Input {
    Msg(Msg),
    End(std::io::Error),
    Wake,
}

/// Wakes the viewer's thread (to see it is to stop).
pub(crate) struct Wake(Sender<Input>);

impl Wake {
    pub(crate) fn wake(&self) {
        let _ = self.0.send(Input::Wake);
    }
}

/// The thread's end of its inputs, and a sender for the pipe's reader.
pub(crate) struct Inputs {
    tx: Sender<Input>,
    rx: Receiver<Input>,
}

pub(crate) fn wake() -> (Inputs, Wake) {
    let (tx, rx) = channel();
    (Inputs { tx: tx.clone(), rx }, Wake(tx))
}

fn hwnd(window: u32) -> HWND {
    HWND(window as usize as *mut _)
}

/// The window's inside size, or None once it has gone.
fn client_size(window: u32) -> Option<(u32, u32)> {
    let h = hwnd(window);
    // SAFETY: asks of a window handle, which may name no window (then false).
    unsafe {
        if !IsWindow(Some(h)).as_bool() {
            return None;
        }
        let mut r = RECT::default();
        GetClientRect(h, &mut r).ok()?;
        Some(((r.right - r.left).max(0) as u32, (r.bottom - r.top).max(0) as u32))
    }
}

/// D3D11 on the engine's adapter and a swapchain on the window.
struct Gfx {
    luid: u64,
    device: ID3D11Device5,
    ctx: ID3D11DeviceContext4,
    swap: IDXGISwapChain1,
    /// The flip model's frame-latency waitable object (None in the bitblt model).
    waitable: Option<HANDLE>,
    flip: bool,
    /// The swapchain's buffers' size.
    size: (u32, u32),
    /// Signaled once the GPU has finished each frame's copy: the image goes back then.
    read: ID3D11Fence,
    read_event: HANDLE,
    reads: u64,
    /// For an image not the window's size; made when first needed.
    scaler: Option<Scaler>,
    /// What the screen did with this swapchain's presents (`screen`).
    watch: ScreenWatch,
}

/// DXGI's frame statistics, read after each present, said to the engine (Msg::Screen):
/// whether the screen repeated an image because the next one came after its refresh, and
/// presents replaced before they were shown. The engine counts its missed refreshes from
/// these (render.rs), not from when images come back to it.
#[derive(Default)]
struct ScreenWatch {
    /// Said whether the statistics can be read (once).
    said: Option<bool>,
    /// Reads failed since the last that worked, before any worked.
    fails: u32,
    /// The last read: the present shown last and the refresh it was shown at.
    last: Option<(u32, u32)>,
    /// Recent presents: each one's count and the frame (Ready's) it showed.
    presents: std::collections::VecDeque<(u32, u32)>,
}

/// Presents remembered to name the late one by its frame (statistics lag a few behind).
const PRESENTS_KEPT: usize = 64;
/// More refreshes than this between reads, beyond the presents shown, is no refresh missed
/// but the count starting over (a first read's refresh count of 0, then the screen's): the
/// read is taken as where counting starts.
const JUMP: u32 = 10_000;
/// Reads that fail before the first works (about a second at 144 Hz): then the
/// statistics are said not to be readable on this window, and no longer read.
const STATS_FAILS: u32 = 150;

/// Draws an image fitted into a rectangle of the back buffer: one triangle covering the
/// viewport, sampling the image with a linear filter.
struct Scaler {
    vs: ID3D11VertexShader,
    ps: ID3D11PixelShader,
    sampler: ID3D11SamplerState,
}

const SCALE_HLSL: &str = r"
struct V { float4 pos : SV_Position; float2 uv : TEXCOORD0; };
V vs(uint id : SV_VertexID) {
    V o;
    float2 uv = float2((id << 1) & 2, id & 2);
    o.uv = uv;
    o.pos = float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}
Texture2D image : register(t0);
SamplerState linear_ : register(s0);
float4 ps(V i) : SV_Target { return image.Sample(linear_, i.uv); }
";

/// `entry` of SCALE_HLSL compiled for `target`.
fn compile(entry: &std::ffi::CStr, target: &std::ffi::CStr) -> Result<ID3DBlob> {
    let (mut code, mut errors): (Option<ID3DBlob>, Option<ID3DBlob>) = (None, None);
    // SAFETY: the source and names are valid for the call (the names NUL-terminated).
    let r = unsafe {
        D3DCompile(
            SCALE_HLSL.as_ptr() as *const _,
            SCALE_HLSL.len(),
            windows::core::PCSTR(c"scale".as_ptr() as *const u8),
            None,
            None,
            windows::core::PCSTR(entry.as_ptr() as *const u8),
            windows::core::PCSTR(target.as_ptr() as *const u8),
            0,
            0,
            &mut code,
            Some(&mut errors),
        )
    };
    if let Err(e) = r {
        let msg = errors.as_ref().map(|b| String::from_utf8_lossy(bytes(b)).into_owned()).unwrap_or_default();
        bail!("compiling the viewer's scaling shader: {e} {msg}");
    }
    code.ok_or_else(|| anyhow!("no shader code"))
}

fn bytes(b: &ID3DBlob) -> &[u8] {
    // SAFETY: the blob's own buffer, alive as long as the blob.
    unsafe { std::slice::from_raw_parts(b.GetBufferPointer() as *const u8, b.GetBufferSize()) }
}

impl Scaler {
    fn new(device: &ID3D11Device5) -> Result<Scaler> {
        let (vsc, psc) = (compile(c"vs", c"vs_4_0")?, compile(c"ps", c"ps_4_0")?);
        // SAFETY: plain D3D11 creation from the code just compiled.
        unsafe {
            let (mut vs, mut ps, mut sampler) = (None, None, None);
            device.CreateVertexShader(bytes(&vsc), None, Some(&mut vs))?;
            device.CreatePixelShader(bytes(&psc), None, Some(&mut ps))?;
            let desc = D3D11_SAMPLER_DESC {
                Filter: D3D11_FILTER_MIN_MAG_MIP_LINEAR,
                AddressU: D3D11_TEXTURE_ADDRESS_CLAMP,
                AddressV: D3D11_TEXTURE_ADDRESS_CLAMP,
                AddressW: D3D11_TEXTURE_ADDRESS_CLAMP,
                ComparisonFunc: D3D11_COMPARISON_NEVER,
                MaxLOD: f32::MAX,
                ..Default::default()
            };
            device.CreateSamplerState(&desc, Some(&mut sampler))?;
            Ok(Scaler { vs: vs.ok_or_else(|| anyhow!("no vertex shader"))?, ps: ps.ok_or_else(|| anyhow!("no pixel shader"))?, sampler: sampler.ok_or_else(|| anyhow!("no sampler"))? })
        }
    }
}

impl Drop for Gfx {
    fn drop(&mut self) {
        // SAFETY: events of ours, closed once; the swapchain's object is its own.
        unsafe {
            let _ = CloseHandle(self.read_event);
        }
    }
}

impl Gfx {
    fn new(luid: u64, window: u32, size: (u32, u32)) -> Result<Gfx> {
        let size = (size.0.max(1), size.1.max(1));
        // SAFETY: plain D3D11 and DXGI creation on this thread; results checked.
        unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).context("DXGI")?;
            let adapter: IDXGIAdapter = factory.EnumAdapterByLuid(LUID { LowPart: luid as u32, HighPart: (luid >> 32) as i32 }).context("the engine's GPU, by its LUID")?;
            let (mut dev, mut ctx) = (None, None);
            D3D11CreateDevice(&adapter, D3D_DRIVER_TYPE_UNKNOWN, Default::default(), D3D11_CREATE_DEVICE_FLAG(0), None, D3D11_SDK_VERSION, Some(&mut dev), None, Some(&mut ctx)).context("a D3D11 device on the engine's GPU")?;
            let device = dev.ok_or_else(|| anyhow!("no D3D11 device"))?.cast::<ID3D11Device5>().context("D3D11.4 (shared fences)")?;
            let ctx = ctx.ok_or_else(|| anyhow!("no D3D11 context"))?.cast::<ID3D11DeviceContext4>()?;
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
            let (swap, flip) = match factory.CreateSwapChainForHwnd(&device, hwnd(window), &desc, None, None) {
                Ok(s) => (s, true),
                Err(e) => {
                    eprintln!("editbrain viewer: no flip-model swapchain on window {window:#x} ({e}); the bitblt model");
                    desc.SwapEffect = DXGI_SWAP_EFFECT_DISCARD;
                    desc.BufferCount = 1;
                    desc.Flags = 0;
                    (factory.CreateSwapChainForHwnd(&device, hwnd(window), &desc, None, None).context("a swapchain on the window")?, false)
                }
            };
            // DXGI leaves the window's messages alone (Alt+Enter is the shell's).
            let _ = factory.MakeWindowAssociation(hwnd(window), DXGI_MWA_NO_ALT_ENTER | DXGI_MWA_NO_WINDOW_CHANGES);
            let waitable = if flip {
                let s2 = swap.cast::<IDXGISwapChain2>()?;
                s2.SetMaximumFrameLatency(1)?;
                Some(s2.GetFrameLatencyWaitableObject())
            } else {
                None
            };
            let mut read: Option<ID3D11Fence> = None;
            device.CreateFence(0, D3D11_FENCE_FLAG_NONE, &mut read).context("a fence for frames read")?;
            let read_event = CreateEventW(None, false, false, None)?;
            Ok(Gfx { luid, device, ctx, swap, waitable, flip, size, read: read.ok_or_else(|| anyhow!("no fence"))?, read_event, reads: 0, scaler: None, watch: ScreenWatch::default() })
        }
    }

    /// The swapchain's buffers at the window's new size.
    fn resize(&mut self, size: (u32, u32)) -> Result<()> {
        if size == self.size || size.0 == 0 || size.1 == 0 {
            return Ok(());
        }
        let flags = if self.flip { DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT } else { DXGI_SWAP_CHAIN_FLAG(0) };
        // SAFETY: no buffer of the swapchain is held (each frame lets its own go).
        unsafe { self.swap.ResizeBuffers(0, size.0, size.1, DXGI_FORMAT_UNKNOWN, flags).context("the swapchain at the window's new size")? };
        self.size = size;
        Ok(())
    }

    /// After a present of `frame`: what the screen did since the last read, for the engine
    /// (None: nothing new to say).
    fn screen(&mut self, frame: u32) -> Option<Msg> {
        let w = &mut self.watch;
        if w.said == Some(false) {
            return None;
        }
        // SAFETY: queries of this thread's swapchain, just presented into.
        let count = unsafe { self.swap.GetLastPresentCount() }.ok();
        if let Some(c) = count {
            if w.presents.len() == PRESENTS_KEPT {
                w.presents.pop_front();
            }
            w.presents.push_back((c, frame));
        }
        let mut fs = windows::Win32::Graphics::Dxgi::DXGI_FRAME_STATISTICS::default();
        // SAFETY: as above; `fs` is ours to fill.
        if unsafe { self.swap.GetFrameStatistics(&mut fs) }.is_err() {
            // A read that fails now and then (the statistics disjoint: a mode change, the
            // window moved between screens) starts the count again.
            w.last = None;
            if w.said.is_none() {
                w.fails += 1;
                if w.fails >= STATS_FAILS {
                    w.said = Some(false);
                    return Some(Msg::Screen { through: 0, late: 0, repeats: 0, unshown: 0, readable: false });
                }
            }
            return None;
        }
        let frame_of = |w: &ScreenWatch, c: u32| w.presents.iter().find(|p| p.0 == c).map_or(0, |p| p.1);
        let (pc, rc) = (fs.PresentCount, fs.PresentRefreshCount);
        let through = frame_of(w, pc);
        let first = w.said.is_none();
        w.said = Some(true);
        let mut out = first.then_some(Msg::Screen { through, late: 0, repeats: 0, unshown: 0, readable: true });
        if let Some((pc0, rc0)) = w.last
            && pc != pc0
            && rc0 != 0
            && rc.wrapping_sub(rc0).saturating_sub(pc.wrapping_sub(pc0)) <= JUMP
        {
            let (dp, dr) = (pc.wrapping_sub(pc0), rc.wrapping_sub(rc0));
            let late = frame_of(w, pc0.wrapping_add(1));
            // More refreshes than presents shown: the screen showed an image again. More
            // presents than refreshes: some were replaced before they were shown.
            let (repeats, unshown) = (dr.saturating_sub(dp), dp.saturating_sub(dr));
            out = Some(Msg::Screen { through, late, repeats, unshown, readable: true });
        }
        w.last = Some((pc, rc));
        out
    }

    /// `img` (`size`) into the window once the engine's `fence` reaches `value`, presented at
    /// the next refresh once the GPU has copied it; returns how long it waited for the
    /// swapchain and how long presenting took (neither the handoff's).
    fn draw(&mut self, img: &ID3D11Texture2D, fence: &ID3D11Fence, value: u64, size: (u32, u32)) -> Result<(Duration, Duration)> {
        let t = std::time::Instant::now();
        if let Some(w) = self.waitable {
            // SAFETY: the swapchain's own waitable object. Past the wait the frame is drawn
            // anyway (a window hidden holds it back), as a late swap would be.
            unsafe { WaitForSingleObject(w, FRAME_WAIT_MS) };
        }
        let waited = t.elapsed();
        // SAFETY: D3D11 calls on this thread's device and context, the swapchain's buffer let
        // go before it returns.
        unsafe {
            self.ctx.Wait(fence, value).context("waiting on the engine's fence")?;
            let back: ID3D11Texture2D = self.swap.GetBuffer(0)?;
            compose(&self.device, &self.ctx, &mut self.scaler, &back, self.size, img, size)?;
            drop(back);
            self.reads += 1;
            self.ctx.Signal(&self.read, self.reads)?;
            self.read.SetEventOnCompletion(self.reads, self.read_event)?;
            self.ctx.Flush();
            if WaitForSingleObject(self.read_event, FRAME_WAIT_MS) != WAIT_OBJECT_0 {
                bail!("the GPU took over {FRAME_WAIT_MS} ms to copy a frame");
            }
            // The image copied (the handoff done): presented at the next refresh.
            let presented = std::time::Instant::now();
            let _ = self.swap.Present(1, DXGI_PRESENT(0));
            Ok((waited, presented.elapsed()))
        }
    }
}

/// `img` (`size`) into `target` (`target_size`): copied where the sizes agree; otherwise
/// fitted in, black around it, not stretched (`Scaler`, made the first time).
fn compose(device: &ID3D11Device5, ctx: &ID3D11DeviceContext4, scaler: &mut Option<Scaler>, target: &ID3D11Texture2D, target_size: (u32, u32), img: &ID3D11Texture2D, size: (u32, u32)) -> Result<()> {
    // SAFETY: D3D11 calls on the caller's device and context; nothing is left bound.
    unsafe {
        if size == target_size {
            ctx.CopySubresourceRegion(target, 0, 0, 0, 0, img, 0, Some(&D3D11_BOX { left: 0, top: 0, front: 0, right: size.0, bottom: size.1, back: 1 }));
            return Ok(());
        }
        if scaler.is_none() {
            *scaler = Some(Scaler::new(device)?);
        }
        let sc = scaler.as_ref().unwrap();
        let (mut rtv, mut srv): (Option<ID3D11RenderTargetView>, Option<ID3D11ShaderResourceView>) = (None, None);
        device.CreateRenderTargetView(target, None, Some(&mut rtv))?;
        device.CreateShaderResourceView(img, None, Some(&mut srv))?;
        ctx.ClearRenderTargetView(rtv.as_ref().ok_or_else(|| anyhow!("no render target"))?, &[0.0, 0.0, 0.0, 1.0]);
        let (win, from) = ((target_size.0 as f32, target_size.1 as f32), (size.0 as f32, size.1 as f32));
        let s = (win.0 / from.0).min(win.1 / from.1);
        let (w, h) = ((from.0 * s).round(), (from.1 * s).round());
        let vp = D3D11_VIEWPORT { TopLeftX: ((win.0 - w) / 2.0).floor(), TopLeftY: ((win.1 - h) / 2.0).floor(), Width: w, Height: h, MinDepth: 0.0, MaxDepth: 1.0 };
        ctx.OMSetRenderTargets(Some(&[rtv.clone()]), None);
        ctx.RSSetViewports(Some(&[vp]));
        ctx.IASetInputLayout(None);
        ctx.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx.VSSetShader(&sc.vs, None);
        ctx.PSSetShader(&sc.ps, None);
        ctx.PSSetShaderResources(0, Some(&[srv]));
        ctx.PSSetSamplers(0, Some(&[Some(sc.sampler.clone())]));
        ctx.Draw(3, 0);
        // Nothing of this frame's left bound: the buffers can be resized, the image let go.
        ctx.PSSetShaderResources(0, Some(&[None]));
        ctx.OMSetRenderTargets(None, None);
    }
    Ok(())
}

/// A pool's images and fence, opened.
struct Pool {
    generation: u32,
    size: (u32, u32),
    images: Vec<ID3D11Texture2D>,
    fence: ID3D11Fence,
}

/// A pool still coming: its fence and images as they come.
struct Coming {
    generation: u32,
    size: (u32, u32),
    count: u32,
    fence: Option<ID3D11Fence>,
    images: Vec<(u32, ID3D11Texture2D)>,
}

/// The handle the engine gave this process, taken (closed when dropped).
fn given(value: u64) -> OwnedHandle {
    // SAFETY: a handle the engine duplicated into this process for this message, taken once.
    unsafe { platform::duplex::take(value) }
}

pub(crate) fn run(socket: &str, role: Role, window: u32, status: &Status, stop: &AtomicBool, inputs: Inputs) -> Result<Ended> {
    // Drawing at the refresh, as the engine's render threads do: at their priority, so a
    // frame isn't held up behind the rest of the shell's work.
    platform::thread::set_nice(-15);
    status.set("connecting");
    let mut size = client_size(window).ok_or_else(|| anyhow!("no window {window:#x}"))?;
    let engine = Pipe::connect(Path::new(socket)).with_context(|| format!("connecting to the engine's viewer pipe for {socket}"))?;
    frameshare::send(&engine, &Msg::Hello { version: frameshare::VERSION, role, window, size, sync: true, pid: std::process::id() })?;
    status.sync.store(true, Ordering::Relaxed);
    *status.size.lock().unwrap() = size;
    status.set("waiting for the engine");
    {
        let (reader, tx) = (engine.try_clone()?, inputs.tx.clone());
        std::thread::Builder::new().name(format!("viewer-in-{window:#x}")).spawn(move || {
            loop {
                match frameshare::recv(&reader) {
                    Ok(m) => {
                        if tx.send(Input::Msg(m)).is_err() {
                            break;
                        }
                    }
                    Err(e) => {
                        let _ = tx.send(Input::End(e));
                        break;
                    }
                }
            }
        })?;
    }
    let mut gfx: Option<Gfx> = None;
    let mut pool: Option<Pool> = None;
    let mut coming: Option<Coming> = None;
    // Frames ready, in order: each shown for one refresh and then given back.
    let mut ready: VecDeque<(u32, u32, u32, u64)> = VecDeque::new();
    // Frames drawn of the pool shown (the handoff's timing leaves out its first).
    let mut drawn_of_pool = 0u64;
    let ended = loop {
        if stop.load(Ordering::SeqCst) {
            break Ended::Closed;
        }
        match client_size(window) {
            None => break Ended::Destroyed,
            Some(s) if s != size && s.0 > 0 && s.1 > 0 => {
                size = s;
                if let Some(g) = &mut gfx {
                    g.resize(size)?;
                }
                frameshare::send(&engine, &Msg::Size { size })?;
            }
            Some(_) => {}
        }
        // Everything the engine has said by now; waiting a little while there's nothing to draw.
        let mut first = if ready.is_empty() {
            match inputs.rx.recv_timeout(IDLE) {
                Ok(i) => Some(i),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => break Ended::EngineGone,
            }
        } else {
            None
        };
        loop {
            let input = match first.take() {
                Some(i) => i,
                None => match inputs.rx.try_recv() {
                    Ok(i) => i,
                    Err(TryRecvError::Empty | TryRecvError::Disconnected) => break,
                },
            };
            let msg = match input {
                Input::Wake => continue,
                Input::End(e) if e.kind() == std::io::ErrorKind::UnexpectedEof => return Ok(Ended::EngineGone),
                Input::End(e) => return Err(e).context("reading from the engine"),
                Input::Msg(m) => m,
            };
            match msg {
                Msg::Pool { generation, size: s, count, format, uuid, kind } => {
                    if format != frameshare::FORMAT_RGBA8 {
                        bail!("the engine shares format {format}, not one this viewer draws");
                    }
                    if kind != frameshare::KIND_D3D11 {
                        bail!("the engine shares images of kind {kind}, not D3D11 textures");
                    }
                    let luid = u64::from_le_bytes(uuid[..8].try_into().unwrap());
                    if gfx.as_ref().is_none_or(|g| g.luid != luid) {
                        // A new GPU (the first pool, or the engine's device made again on
                        // another): what was opened on the old one goes with it.
                        pool = None;
                        drop(gfx.take());
                        gfx = Some(Gfx::new(luid, window, size)?);
                    }
                    coming = Some(Coming { generation, size: s, count, fence: None, images: Vec::new() });
                }
                Msg::Fence { generation, handle } => {
                    let h = given(handle);
                    let (Some(g), Some(c)) = (&gfx, coming.as_mut().filter(|c| c.generation == generation)) else { bail!("a fence of pool {generation}, not the one coming") };
                    let mut f: Option<ID3D11Fence> = None;
                    // SAFETY: a fence handle of this process; the handle is closed after (h).
                    unsafe { g.device.OpenSharedFence(HANDLE(h.as_raw_handle()), &mut f).context("opening the engine's fence")? };
                    c.fence = f;
                }
                Msg::Image { generation, index, handle, .. } => {
                    let h = given(handle);
                    let (Some(g), Some(c)) = (&gfx, coming.as_mut().filter(|c| c.generation == generation)) else { bail!("an image of pool {generation}, not the one coming") };
                    // SAFETY: as the fence's.
                    let t: ID3D11Texture2D = unsafe { g.device.cast::<ID3D11Device1>()?.OpenSharedResource1(HANDLE(h.as_raw_handle())).context("opening the engine's image")? };
                    c.images.push((index, t));
                    if c.images.len() as u32 == c.count {
                        let mut c = coming.take().unwrap();
                        let fence = c.fence.take().ok_or_else(|| anyhow!("pool {generation} came without its fence"))?;
                        c.images.sort_by_key(|i| i.0);
                        pool = Some(Pool { generation: c.generation, size: c.size, images: c.images.into_iter().map(|i| i.1).collect(), fence });
                        drawn_of_pool = 0;
                        status.synced.store(true, Ordering::Relaxed);
                        status.pools.fetch_add(1, Ordering::Relaxed);
                        status.set("showing");
                    }
                }
                Msg::Ready { generation, index, frame, value } => ready.push_back((generation, index, frame, value)),
                m => bail!("the engine sent a viewer's message: {m:?}"),
            }
        }
        if stop.load(Ordering::SeqCst) {
            break Ended::Closed;
        }
        if let Some((generation, index, frame, value)) = ready.pop_front() {
            let mut screen = None;
            if let (Some(g), Some(p)) = (&mut gfx, pool.as_ref().filter(|p| p.generation == generation))
                && let Some(img) = p.images.get(index as usize)
            {
                let t = std::time::Instant::now();
                let (waited, presenting) = g.draw(img, &p.fence, value, p.size)?;
                screen = g.screen(frame);
                let handoff = t.elapsed().saturating_sub(waited + presenting).as_micros().min(u32::MAX as u128) as u32;
                drawn_of_pool += 1;
                // A pool's first frames make its views and the swapchain's first present: not
                // timed (as the W0 spike had it).
                if drawn_of_pool > WARM_UP {
                    let mut h = status.handoff_us.lock().unwrap();
                    if h.len() == HANDOFFS_KEPT {
                        h.pop_front();
                    }
                    h.push_back(handoff);
                }
                status.frames.fetch_add(1, Ordering::Relaxed);
                status.last_frame.store(frame as u64, Ordering::Relaxed);
                *status.size.lock().unwrap() = size;
            } else {
                // Of a pool since replaced (a new size): not drawn.
                status.skipped.fetch_add(1, Ordering::Relaxed);
            }
            frameshare::send(&engine, &Msg::Free { generation, index })?;
            if let Some(m) = screen {
                frameshare::send(&engine, &m)?;
            }
        }
    };
    // The engine reads the end, and the reader's read ends with it.
    engine.shutdown();
    Ok(ended)
}

#[cfg(test)]
mod tests {
    use super::*;
    use windows::Win32::Graphics::Direct3D11::{
        D3D11_BIND_RENDER_TARGET, D3D11_BIND_SHADER_RESOURCE, D3D11_CPU_ACCESS_READ, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE, D3D11_SUBRESOURCE_DATA, D3D11_TEXTURE2D_DESC, D3D11_USAGE_DEFAULT,
        D3D11_USAGE_STAGING,
    };

    fn texture(device: &ID3D11Device5, (w, h): (u32, u32), pixels: Option<&[u8]>) -> ID3D11Texture2D {
        let desc = D3D11_TEXTURE2D_DESC {
            Width: w,
            Height: h,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_R8G8B8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            Usage: D3D11_USAGE_DEFAULT,
            BindFlags: (D3D11_BIND_RENDER_TARGET.0 | D3D11_BIND_SHADER_RESOURCE.0) as u32,
            CPUAccessFlags: 0,
            MiscFlags: 0,
        };
        let data = pixels.map(|p| D3D11_SUBRESOURCE_DATA { pSysMem: p.as_ptr() as *const _, SysMemPitch: w * 4, SysMemSlicePitch: 0 });
        let mut t = None;
        // SAFETY: plain creation; the pixels outlive the call.
        unsafe { device.CreateTexture2D(&desc, data.as_ref().map(|d| d as *const _), Some(&mut t)).unwrap() };
        t.unwrap()
    }

    /// `t`'s pixels, rows from the top.
    fn read(device: &ID3D11Device5, ctx: &ID3D11DeviceContext4, t: &ID3D11Texture2D, (w, h): (u32, u32)) -> Vec<u8> {
        // SAFETY: plain D3D11 calls on this test's objects.
        unsafe {
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            t.GetDesc(&mut desc);
            desc.Usage = D3D11_USAGE_STAGING;
            desc.BindFlags = 0;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            let mut s = None;
            device.CreateTexture2D(&desc, None, Some(&mut s)).unwrap();
            let s = s.unwrap();
            ctx.CopyResource(&s, t);
            let mut m = D3D11_MAPPED_SUBRESOURCE::default();
            ctx.Map(&s, 0, D3D11_MAP_READ, 0, Some(&mut m)).unwrap();
            let mut out = Vec::new();
            for y in 0..h {
                out.extend_from_slice(std::slice::from_raw_parts((m.pData as *const u8).add((y * m.RowPitch) as usize), (w * 4) as usize));
            }
            ctx.Unmap(&s, 0);
            out
        }
    }

    /// An image of another size than the window is fitted in, black around it, the right way
    /// up and not stretched; one of the same size is copied as it is.
    #[test]
    fn an_image_not_the_windows_size_is_fitted_in() {
        // SAFETY: plain D3D11 creation on the default adapter.
        let (device, ctx) = unsafe {
            let (mut dev, mut ctx) = (None, None);
            D3D11CreateDevice(None, windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE, Default::default(), D3D11_CREATE_DEVICE_FLAG(0), None, D3D11_SDK_VERSION, Some(&mut dev), None, Some(&mut ctx)).unwrap();
            (dev.unwrap().cast::<ID3D11Device5>().unwrap(), ctx.unwrap().cast::<ID3D11DeviceContext4>().unwrap())
        };
        // 64x32: its top half red, its bottom half blue.
        let (iw, ih) = (64u32, 32u32);
        let px: Vec<u8> = (0..iw * ih).flat_map(|i| if i / iw < ih / 2 { [255, 0, 0, 255] } else { [0, 0, 255, 255] }).collect();
        let img = texture(&device, (iw, ih), Some(&px));
        let mut scaler = None;
        // Into 200x200: fitted to 200x100 in the middle (rows 50..150), black above and below.
        let (tw, th) = (200u32, 200u32);
        let target = texture(&device, (tw, th), None);
        compose(&device, &ctx, &mut scaler, &target, (tw, th), &img, (iw, ih)).unwrap();
        let out = read(&device, &ctx, &target, (tw, th));
        let at = |x: u32, y: u32| -> [u8; 4] { out[((y * tw + x) * 4) as usize..][..4].try_into().unwrap() };
        assert_eq!(at(100, 20), [0, 0, 0, 255], "black above");
        assert_eq!(at(100, 70), [255, 0, 0, 255], "the image's top, red, near the top");
        assert_eq!(at(100, 130), [0, 0, 255, 255], "its bottom, blue, near the bottom");
        assert_eq!(at(100, 180), [0, 0, 0, 255], "black below");
        assert_eq!(at(2, 100)[3], 255);
        assert!(scaler.is_some());
        // The same size: a copy.
        let same = texture(&device, (iw, ih), None);
        compose(&device, &ctx, &mut scaler, &same, (iw, ih), &img, (iw, ih)).unwrap();
        assert_eq!(read(&device, &ctx, &same, (iw, ih)), px);
    }
}
