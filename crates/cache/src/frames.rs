//! Decoded frames and the RAM cache that holds them, budgeted in bytes because frame
//! sizes vary from a few MB (1080p 8-bit) to about 200 MB (8K 16-bit).

use std::collections::HashMap;
use std::sync::{Arc, Mutex};

use media::frame::FrameDescriptor;

use crate::clip::ClipId;

pub struct Frame {
    pub clip: ClipId,
    pub n: i64,
    pub descriptor: FrameDescriptor,
    pub data: Vec<u8>,
    /// When decoding finished, for saying how late a frame came.
    pub decoded: std::time::Instant,
}

impl Drop for Frame {
    fn drop(&mut self) {
        give_buffer(std::mem::take(&mut self.data));
    }
}

/// Frame buffers no longer in use, by size, for the next decode. A fresh UHD buffer is
/// mapped and zeroed page by page as the decoder writes it, several milliseconds a
/// frame; a recycled one is already resident.
static SPARE: Mutex<Option<HashMap<usize, Vec<Vec<u8>>>>> = Mutex::new(None);
/// Most bytes kept spare.
const SPARE_BYTES: usize = 768 << 20;

/// A buffer of exactly `len` bytes, recycled when one is spare. Its contents are stale.
pub fn take_buffer(len: usize) -> Vec<u8> {
    if let Some(v) = SPARE.lock().unwrap().as_mut().and_then(|m| m.get_mut(&len)).and_then(|l| l.pop()) {
        return v;
    }
    vec![0u8; len]
}

fn give_buffer(v: Vec<u8>) {
    if v.is_empty() {
        return;
    }
    let mut g = SPARE.lock().unwrap();
    let m = g.get_or_insert_with(HashMap::new);
    let held: usize = m.iter().map(|(k, l)| k * l.len()).sum();
    if held + v.len() <= SPARE_BYTES {
        m.entry(v.len()).or_default().push(v);
    }
}

pub type Key = (ClipId, i64);

struct Entry {
    frame: Arc<Frame>,
    used: u64,
}

/// Least-recently-used cache of decoded frames. Eviction drops the cache's reference;
/// a frame still held elsewhere (say, on screen) stays alive until released.
pub struct FrameCache {
    budget: u64,
    bytes: u64,
    clock: u64,
    map: HashMap<Key, Entry>,
}

impl FrameCache {
    pub fn new(budget: u64) -> FrameCache {
        FrameCache { budget, bytes: 0, clock: 0, map: HashMap::new() }
    }

    pub fn get(&mut self, key: Key) -> Option<Arc<Frame>> {
        self.clock += 1;
        let e = self.map.get_mut(&key)?;
        e.used = self.clock;
        Some(e.frame.clone())
    }

    pub fn contains(&self, key: Key) -> bool {
        self.map.contains_key(&key)
    }

    /// Drop every frame (for cold-cache tests).
    /// Forget every frame, returned for the caller to drop once it has let go of any
    /// lock, as with `insert`'s evicted.
    #[must_use]
    pub fn clear(&mut self) -> Vec<Arc<Frame>> {
        self.bytes = 0;
        self.map.drain().map(|(_, e)| e.frame).collect()
    }

    /// Keep `frame`, evicting the least recently used to stay in budget. The evicted
    /// are returned for the caller to drop once it has let go of any lock: dropping the
    /// last reference gives the buffer back, or frees it, and either takes a while.
    #[must_use]
    pub fn insert(&mut self, frame: Arc<Frame>) -> Vec<Arc<Frame>> {
        self.clock += 1;
        let size = frame.data.len() as u64;
        let key = (frame.clip, frame.n);
        let mut evicted = Vec::new();
        if let Some(old) = self.map.insert(key, Entry { frame, used: self.clock }) {
            self.bytes -= old.frame.data.len() as u64;
            evicted.push(old.frame);
        }
        self.bytes += size;
        while self.bytes > self.budget && self.map.len() > 1 {
            let (&oldest, _) = self.map.iter().min_by_key(|(_, e)| e.used).unwrap();
            let e = self.map.remove(&oldest).unwrap();
            self.bytes -= e.frame.data.len() as u64;
            evicted.push(e.frame);
        }
        evicted
    }

    pub fn bytes(&self) -> u64 {
        self.bytes
    }

    pub fn len(&self) -> usize {
        self.map.len()
    }

    pub fn is_empty(&self) -> bool {
        self.map.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use media::frame::{ColorInfo, PixelFormat};

    fn frame(n: i64, bytes: usize) -> Arc<Frame> {
        let descriptor = FrameDescriptor { width: 2, height: 2, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        Arc::new(Frame { clip: 1, n, descriptor, data: vec![0; bytes], decoded: std::time::Instant::now() })
    }

    #[test]
    fn evicts_least_recently_used_to_stay_in_budget() {
        let mut c = FrameCache::new(300);
        let _ = c.insert(frame(0, 100));
        let _ = c.insert(frame(1, 100));
        let _ = c.insert(frame(2, 100));
        assert!(c.get((1, 0)).is_some()); // 0 is now newer than 1
        let _ = c.insert(frame(3, 100));
        assert!(!c.contains((1, 1)));
        assert!(c.contains((1, 0)) && c.contains((1, 2)) && c.contains((1, 3)));
        assert_eq!(c.bytes(), 300);
    }

    #[test]
    fn replacing_a_frame_keeps_the_count_right() {
        let mut c = FrameCache::new(1000);
        let _ = c.insert(frame(0, 100));
        let _ = c.insert(frame(0, 200));
        assert_eq!((c.len(), c.bytes()), (1, 200));
    }
}
