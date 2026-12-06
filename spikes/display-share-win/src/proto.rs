//! The spike's messages: 8 little-endian u32 words each, as frameshare's.

use std::io::{Read, Write};

#[derive(Clone, Copy, Debug)]
pub enum Msg {
    /// viewer -> engine: its pid (checked against the pipe's) and its window's size.
    Hello { pid: u32, size: (u32, u32) },
    /// engine -> viewer: a pool of `count` images, on the adapter `luid`.
    Pool { generation: u32, size: (u32, u32), count: u32, luid: u64 },
    /// engine -> viewer: image `index`'s NT handle, duplicated into the viewer's process.
    Image { generation: u32, index: u32, handle: u64 },
    /// engine -> viewer: the pool's shared fence's NT handle, likewise.
    Fence { generation: u32, handle: u64 },
    /// engine -> viewer: image `index` holds frame `value` once the fence reaches it; sent at
    /// `at_us` (the performance counter, in microseconds).
    Ready { generation: u32, index: u32, value: u64, at_us: u64 },
    /// viewer -> engine: image `index` shown and done with.
    Free { generation: u32, index: u32 },
    /// viewer -> engine: the window's new size.
    Size { size: (u32, u32) },
    /// viewer -> engine: frame `value` shown: its color right or not, the handoff (engine's
    /// Ready to the viewer's copy finished on its GPU, less the wait for the swapchain), and
    /// the wait for the swapchain.
    Stat { value: u64, ok: bool, handoff_us: u32, waited_us: u32, queued_us: u32 },
    /// viewer -> engine: the viewer's open handles now.
    Handles { count: u32, flip: bool },
}

fn lo(v: u64) -> u32 {
    v as u32
}
fn hi(v: u64) -> u32 {
    (v >> 32) as u32
}
fn join(l: u32, h: u32) -> u64 {
    l as u64 | (h as u64) << 32
}

impl Msg {
    fn words(&self) -> [u32; 8] {
        let mut w = [0u32; 8];
        let v: &[u32] = match *self {
            Msg::Hello { pid, size } => &[1, pid, size.0, size.1],
            Msg::Pool { generation, size, count, luid } => &[2, generation, size.0, size.1, count, lo(luid), hi(luid)],
            Msg::Image { generation, index, handle } => &[3, generation, index, lo(handle), hi(handle)],
            Msg::Fence { generation, handle } => &[4, generation, lo(handle), hi(handle)],
            Msg::Ready { generation, index, value, at_us } => &[5, generation, index, lo(value), hi(value), lo(at_us), hi(at_us)],
            Msg::Free { generation, index } => &[6, generation, index],
            Msg::Size { size } => &[7, size.0, size.1],
            Msg::Stat { value, ok, handoff_us, waited_us, queued_us } => &[8, lo(value), hi(value), ok as u32, handoff_us, waited_us, queued_us],
            Msg::Handles { count, flip } => &[9, count, flip as u32],
        };
        w[..v.len()].copy_from_slice(v);
        w
    }

    fn from(w: [u32; 8]) -> std::io::Result<Msg> {
        Ok(match w[0] {
            1 => Msg::Hello { pid: w[1], size: (w[2], w[3]) },
            2 => Msg::Pool { generation: w[1], size: (w[2], w[3]), count: w[4], luid: join(w[5], w[6]) },
            3 => Msg::Image { generation: w[1], index: w[2], handle: join(w[3], w[4]) },
            4 => Msg::Fence { generation: w[1], handle: join(w[2], w[3]) },
            5 => Msg::Ready { generation: w[1], index: w[2], value: join(w[3], w[4]), at_us: join(w[5], w[6]) },
            6 => Msg::Free { generation: w[1], index: w[2] },
            7 => Msg::Size { size: (w[1], w[2]) },
            8 => Msg::Stat { value: join(w[1], w[2]), ok: w[3] == 1, handoff_us: w[4], waited_us: w[5], queued_us: w[6] },
            9 => Msg::Handles { count: w[1], flip: w[2] == 1 },
            k => return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, format!("no message {k}"))),
        })
    }
}

pub fn send(w: &mut impl Write, m: &Msg) -> std::io::Result<()> {
    let mut b = [0u8; 32];
    for (i, v) in m.words().iter().enumerate() {
        b[i * 4..][..4].copy_from_slice(&v.to_le_bytes());
    }
    w.write_all(&b)
}

pub fn recv(r: &mut impl Read) -> std::io::Result<Msg> {
    let mut b = [0u8; 32];
    r.read_exact(&mut b)?;
    Msg::from(std::array::from_fn(|i| u32::from_le_bytes(b[i * 4..][..4].try_into().unwrap())))
}

/// The performance counter, in microseconds: the same clock in every process here.
pub fn now_us() -> u64 {
    use windows::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};
    let (mut c, mut f) = (0i64, 0i64);
    // SAFETY: both only write the integer given.
    unsafe {
        let _ = QueryPerformanceCounter(&mut c);
        let _ = QueryPerformanceFrequency(&mut f);
    }
    (c as i128 * 1_000_000 / f.max(1) as i128) as u64
}

/// This process's open handles.
pub fn handle_count() -> u32 {
    use windows::Win32::System::Threading::{GetCurrentProcess, GetProcessHandleCount};
    let mut n = 0u32;
    // SAFETY: the pseudo-handle of this process; n is written.
    unsafe {
        let _ = GetProcessHandleCount(GetCurrentProcess(), &mut n);
    }
    n
}
