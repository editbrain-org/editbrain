//! The Windows spike for docs/shared-display.md: route B end to end.
//!
//!     display-share-win engine [--frames N] [--kills K] [--resize-ms MS] [--low-power]
//!
//! The "engine" opens wgpu on Vulkan (the high-performance adapter, or the low-power one with
//! --low-power), a D3D11 device on the same adapter (by LUID), and starts a "viewer" process
//! of this program. Per viewer it makes a pool of three D3D11 textures (shared NT handles) and a
//! shared D3D11 fence, imports them into its Vulkan (D3D11_TEXTURE memory, a D3D12_FENCE
//! timeline semaphore), duplicates the handles into the viewer's process (its pid from the
//! pipe), and draws frame after frame into them with wgpu, each frame's number in its color,
//! signaling the fence with the frame's number. The viewer opens them with D3D11, waits on the
//! fence on its GPU, copies the frame into a flip-model swapchain on a child window (as Qt's
//! monitor widget is one) and checks the frame's color, then gives the image back.
//!
//! Two one-way pipes, not one: on a pipe opened for synchronous I/O Windows serializes a
//! read and a write of the same handle, so a reader thread waiting would hold up every write.

#[cfg(windows)]
mod engine;
#[cfg(windows)]
mod proto;
#[cfg(windows)]
mod viewer;

#[cfg(windows)]
fn main() -> anyhow::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("engine") => engine::run(&args[1..]),
        Some("viewer") => viewer::run(&args[1..]),
        Some("churn") => engine::churn(&args[1..]),
        _ => anyhow::bail!("usage: display-share-win engine [--frames N] [--kills K] [--resize-ms MS] [--low-power]"),
    }
}

#[cfg(not(windows))]
fn main() {}
