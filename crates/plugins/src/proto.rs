//! The wire between the engine and editbrain-plughost: frames on a Unix socket, each a
//! little-endian u32 length (of what follows), a tag byte and its payload.
//!
//! - `J`: a JSON request, its reply, or something the host says unasked (an `event`).
//! - `P`: a block to process: u32 frames, u32 channels, u32 setting changes and each as
//!   (u32 index into the plugin's settings, f32 value), then the audio, planar f32.
//! - `A`: the processed block, planar f32, as many frames and channels as were sent.
//!
//! Requests ("op"): `load` {format, path, id, channels, sample_rate, max_frames} → {ok,
//! info (as probed), latency}; `reset`; `state` → {hex}; `set_state` {hex}; `latency` →
//! {latency}; `quit`. Every reply has "ok", and "error" when it is false.

use std::io::{self, Read, Write};

pub const JSON: u8 = b'J';
pub const PROCESS: u8 = b'P';
pub const AUDIO: u8 = b'A';

/// The most frames one block may hold.
pub const MAX_FRAMES: usize = 4096;

pub fn write_frame(w: &mut impl Write, tag: u8, payload: &[u8]) -> io::Result<()> {
    let len = payload.len() as u32 + 1;
    let mut head = [0u8; 5];
    head[..4].copy_from_slice(&len.to_le_bytes());
    head[4] = tag;
    w.write_all(&head)?;
    w.write_all(payload)?;
    w.flush()
}

pub fn read_frame(r: &mut impl Read) -> io::Result<(u8, Vec<u8>)> {
    let mut len = [0u8; 4];
    r.read_exact(&mut len)?;
    let len = u32::from_le_bytes(len) as usize;
    if len == 0 || len > 64 << 20 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, format!("a frame of {len} bytes")));
    }
    let mut buf = vec![0u8; len];
    r.read_exact(&mut buf)?;
    let tag = buf[0];
    buf.remove(0);
    Ok((tag, buf))
}

/// A process request's payload.
pub fn process_payload(frames: usize, chans: &[&mut [f32]], changes: &[(u32, f32)]) -> Vec<u8> {
    let mut b = Vec::with_capacity(12 + changes.len() * 8 + frames * chans.len() * 4);
    b.extend_from_slice(&(frames as u32).to_le_bytes());
    b.extend_from_slice(&(chans.len() as u32).to_le_bytes());
    b.extend_from_slice(&(changes.len() as u32).to_le_bytes());
    for (i, v) in changes {
        b.extend_from_slice(&i.to_le_bytes());
        b.extend_from_slice(&v.to_le_bytes());
    }
    for c in chans {
        for s in &c[..frames] {
            b.extend_from_slice(&s.to_le_bytes());
        }
    }
    b
}

/// A process request read back: (frames, planar audio, setting changes).
pub fn parse_process(b: &[u8]) -> io::Result<(usize, Vec<Vec<f32>>, Vec<(u32, f32)>)> {
    let bad = || io::Error::new(io::ErrorKind::InvalidData, "a short process frame");
    let u = |at: usize| -> io::Result<u32> { Ok(u32::from_le_bytes(b.get(at..at + 4).ok_or_else(bad)?.try_into().unwrap())) };
    let (frames, chans, n) = (u(0)? as usize, u(4)? as usize, u(8)? as usize);
    if frames > MAX_FRAMES || chans > 16 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, format!("a block of {frames} frames, {chans} channels")));
    }
    let mut at = 12;
    let mut changes = Vec::with_capacity(n);
    for _ in 0..n {
        changes.push((u(at)?, f32::from_le_bytes(b.get(at + 4..at + 8).ok_or_else(bad)?.try_into().unwrap())));
        at += 8;
    }
    let mut audio = Vec::with_capacity(chans);
    for _ in 0..chans {
        let s = b.get(at..at + frames * 4).ok_or_else(bad)?;
        audio.push(s.chunks_exact(4).map(|x| f32::from_le_bytes(x.try_into().unwrap())).collect());
        at += frames * 4;
    }
    Ok((frames, audio, changes))
}

/// Planar audio as an `A` payload.
pub fn audio_payload(chans: &[Vec<f32>], frames: usize) -> Vec<u8> {
    let mut b = Vec::with_capacity(frames * chans.len() * 4);
    for c in chans {
        for s in &c[..frames] {
            b.extend_from_slice(&s.to_le_bytes());
        }
    }
    b
}

/// Bytes as hex, and back.
pub fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

pub fn unhex(s: &str) -> Option<Vec<u8>> {
    (s.len() % 2 == 0).then(|| (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).ok()).collect::<Option<Vec<u8>>>()).flatten()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_block_goes_there_and_back() {
        let (mut a, mut b) = (vec![1.0f32, 2.0, 3.0], vec![-1.0f32, 0.5, 0.25]);
        let chans: Vec<&mut [f32]> = vec![&mut a, &mut b];
        let p = process_payload(3, &chans, &[(4, 0.5)]);
        let mut wire = Vec::new();
        write_frame(&mut wire, PROCESS, &p).unwrap();
        let (tag, got) = read_frame(&mut &wire[..]).unwrap();
        assert_eq!(tag, PROCESS);
        let (n, audio, changes) = parse_process(&got).unwrap();
        assert_eq!((n, changes), (3, vec![(4, 0.5)]));
        assert_eq!(audio, vec![vec![1.0, 2.0, 3.0], vec![-1.0, 0.5, 0.25]]);
        assert_eq!(unhex(&hex(&[0, 255, 16])).unwrap(), [0, 255, 16]);
    }
}
