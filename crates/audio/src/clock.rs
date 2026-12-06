//! The master clock. The audio device consumes samples at a fixed rate, so the count of
//! samples handed to it is the engine's clock; everything else (video, UI) follows it.
//!
//! A `Segment` maps output samples to timeline samples with one integer formula, so
//! the mixer (which samples to play) and anyone asking the time (which sample is
//! playing) can never disagree.

use std::sync::atomic::{AtomicI64, AtomicU64, Ordering};
use std::time::Instant;

use media::time::SAMPLE_RATE;

/// Output sample index that an open-ended segment never reaches.
pub const NO_STOP: u64 = u64::MAX;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Segment {
    pub id: u64,
    /// Output sample index at which this segment took effect.
    pub start_out: u64,
    /// Timeline sample at `start_out`.
    pub origin: i64,
    /// Timeline samples per output sample, `num/den`. Negative plays backwards, 0 is paused.
    pub num: i32,
    pub den: u32,
    /// Output samples after which the segment holds its position (scrub windows).
    pub stop_after: u64,
    /// Timeline sample the segment holds at once `stop_after` is reached.
    pub rest: i64,
    /// A loop: timeline samples [loop_from, loop_from + loop_len) over and over, each
    /// end joined to the start. 0 for none; only at normal speed forward.
    pub loop_from: i64,
    pub loop_len: u64,
}

impl Segment {
    pub const PAUSED_AT_ZERO: Segment =
        Segment { id: 0, start_out: 0, origin: 0, num: 0, den: 1, stop_after: NO_STOP, rest: 0, loop_from: 0, loop_len: 0 };

    /// Timeline sample playing at output sample `out`, for `out >= start_out`.
    pub fn position_at(&self, out: u64) -> i64 {
        let k = out.saturating_sub(self.start_out);
        if k >= self.stop_after {
            return self.rest;
        }
        let t = self.origin + floor_div(k as i128 * self.num as i128, self.den as i128) as i64;
        if self.loop_len > 0 { self.loop_from + (t - self.loop_from).rem_euclid(self.loop_len as i64) } else { t }
    }

    /// Output samples from the `k`th until the loop next goes back to its start (the
    /// whole remainder when the segment does not loop).
    pub fn until_wrap(&self, k: u64) -> u64 {
        if self.loop_len == 0 {
            return u64::MAX;
        }
        self.loop_len - (self.sample_for(k) - self.loop_from) as u64
    }

    /// Timeline sample for the `k`th output sample of the segment.
    pub fn sample_for(&self, k: u64) -> i64 {
        self.position_at(self.start_out.saturating_add(k))
    }

    pub fn is_paused(&self) -> bool {
        self.num == 0
    }
}

fn floor_div(a: i128, b: i128) -> i128 {
    let q = a / b;
    if a % b != 0 && ((a < 0) != (b < 0)) { q - 1 } else { q }
}

/// Lock-free cell holding the current segment: written only by the audio callback,
/// read by anyone. A sequence counter makes readers retry if they raced a write.
struct SegmentCell {
    seq: AtomicU64,
    id: AtomicU64,
    start_out: AtomicU64,
    origin: AtomicI64,
    rate: AtomicI64, // num in the high 32 bits, den in the low 32
    stop_after: AtomicU64,
    rest: AtomicI64,
    loop_from: AtomicI64,
    loop_len: AtomicU64,
}

impl SegmentCell {
    fn new(s: Segment) -> SegmentCell {
        let c = SegmentCell {
            seq: AtomicU64::new(0),
            id: AtomicU64::new(0),
            start_out: AtomicU64::new(0),
            origin: AtomicI64::new(0),
            rate: AtomicI64::new(0),
            stop_after: AtomicU64::new(0),
            rest: AtomicI64::new(0),
            loop_from: AtomicI64::new(0),
            loop_len: AtomicU64::new(0),
        };
        c.store(s);
        c
    }

    fn store(&self, s: Segment) {
        self.seq.fetch_add(1, Ordering::Release);
        self.id.store(s.id, Ordering::Relaxed);
        self.start_out.store(s.start_out, Ordering::Relaxed);
        self.origin.store(s.origin, Ordering::Relaxed);
        self.rate.store(((s.num as i64) << 32) | s.den as i64, Ordering::Relaxed);
        self.stop_after.store(s.stop_after, Ordering::Relaxed);
        self.rest.store(s.rest, Ordering::Relaxed);
        self.loop_from.store(s.loop_from, Ordering::Relaxed);
        self.loop_len.store(s.loop_len, Ordering::Relaxed);
        self.seq.fetch_add(1, Ordering::Release);
    }

    fn load(&self) -> Segment {
        loop {
            let s1 = self.seq.load(Ordering::Acquire);
            if s1 & 1 == 1 {
                std::hint::spin_loop();
                continue;
            }
            let rate = self.rate.load(Ordering::Relaxed);
            let s = Segment {
                id: self.id.load(Ordering::Relaxed),
                start_out: self.start_out.load(Ordering::Relaxed),
                origin: self.origin.load(Ordering::Relaxed),
                num: (rate >> 32) as i32,
                den: rate as u32,
                stop_after: self.stop_after.load(Ordering::Relaxed),
                rest: self.rest.load(Ordering::Relaxed),
                loop_from: self.loop_from.load(Ordering::Relaxed),
                loop_len: self.loop_len.load(Ordering::Relaxed),
            };
            std::sync::atomic::fence(Ordering::Acquire);
            if self.seq.load(Ordering::Relaxed) == s1 {
                return s;
            }
        }
    }
}

pub struct Clock {
    segment: SegmentCell,
    /// The segment before the current one. Output samples rendered under it are still
    /// on their way through the device when the current segment starts, so positions
    /// at the DAC follow it until `segment.start_out` reaches the DAC.
    previous: SegmentCell,
    /// Output samples rendered so far (handed to the device).
    rendered: AtomicU64,
    /// Samples between the end of the last rendered block and the DAC, from the device.
    latency: AtomicU64,
    /// When the last block was rendered, in nanoseconds since `epoch`.
    rendered_at: AtomicU64,
    epoch: Instant,
}

impl Clock {
    pub fn new() -> Clock {
        Clock {
            segment: SegmentCell::new(Segment::PAUSED_AT_ZERO),
            previous: SegmentCell::new(Segment::PAUSED_AT_ZERO),
            rendered: AtomicU64::new(0),
            latency: AtomicU64::new(0),
            rendered_at: AtomicU64::new(0),
            epoch: Instant::now(),
        }
    }

    pub fn segment(&self) -> Segment {
        self.segment.load()
    }

    /// The segment that output sample `out` was rendered under: the current one, or
    /// the previous one for samples rendered before the current one took effect.
    pub fn segment_at(&self, out: u64) -> Segment {
        let s = self.segment.load();
        if out < s.start_out { self.previous.load() } else { s }
    }

    /// Timeline sample carried by output sample `out`.
    pub fn position_at_out(&self, out: u64) -> i64 {
        self.segment_at(out).position_at(out)
    }

    /// Output samples rendered so far.
    pub fn rendered(&self) -> u64 {
        self.rendered.load(Ordering::Acquire)
    }

    /// Timeline sample of the last sample rendered. Exact: pure arithmetic on the
    /// sample count.
    pub fn rendered_position(&self) -> i64 {
        let s = self.segment.load();
        s.position_at(self.rendered().saturating_sub(1).max(s.start_out))
    }

    /// Timeline sample now leaving the DAC, allowing for the device's reported latency.
    pub fn dac_position(&self) -> i64 {
        let out = self.rendered().saturating_sub(self.latency.load(Ordering::Relaxed) + 1);
        self.position_at_out(out)
    }

    /// `dac_position` advanced by the time since the last block was rendered, for
    /// callers between callbacks (the video pacer).
    pub fn now_estimate(&self) -> i64 {
        self.position_at_out(self.now_out())
    }

    /// The output sample index estimated to be leaving the DAC now. The timeline sample
    /// due `k` output samples from now is `position_at_out(out + k)`, which is how the
    /// video pacer looks ahead.
    pub fn now_out(&self) -> u64 {
        let since = self.epoch.elapsed().as_nanos().saturating_sub(self.rendered_at.load(Ordering::Relaxed) as u128);
        let ahead = (since * SAMPLE_RATE as u128 / 1_000_000_000) as u64;
        (self.rendered() + ahead).saturating_sub(self.latency.load(Ordering::Relaxed) + 1)
    }

    pub fn latency_samples(&self) -> u64 {
        self.latency.load(Ordering::Relaxed)
    }

    // Written by the audio callback only.

    pub(crate) fn publish(&self, s: Segment) {
        let old = self.segment.load();
        if old.id != s.id {
            self.previous.store(old);
        }
        self.segment.store(s);
    }

    /// The latency alone, for frames mixed ahead of the device (played through a resampler).
    pub(crate) fn set_latency(&self, latency: u64) {
        self.latency.store(latency, Ordering::Relaxed);
    }

    pub(crate) fn advance(&self, frames: u64, latency: u64) {
        self.latency.store(latency, Ordering::Relaxed);
        self.rendered_at.store(self.epoch.elapsed().as_nanos() as u64, Ordering::Relaxed);
        self.rendered.fetch_add(frames, Ordering::AcqRel);
    }
}

impl Default for Clock {
    fn default() -> Self {
        Clock::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_loop_goes_back_to_its_start() {
        // [48_000, 48_100), starting 30 in.
        let lap = Segment { id: 1, start_out: 1000, origin: 48_030, num: 1, den: 1, stop_after: NO_STOP, rest: 0, loop_from: 48_000, loop_len: 100 };
        assert_eq!(lap.position_at(1000), 48_030);
        assert_eq!(lap.position_at(1069), 48_099);
        assert_eq!(lap.position_at(1070), 48_000);
        assert_eq!(lap.position_at(1070 + 250), 48_050);
        assert_eq!(lap.until_wrap(0), 70);
        assert_eq!(lap.until_wrap(70), 100);
        assert_eq!(lap.until_wrap(71), 99);
    }

    #[test]
    fn segment_maps_output_to_timeline() {
        let play = Segment { id: 1, start_out: 1000, origin: 48_000, num: 1, den: 1, stop_after: NO_STOP, rest: 0, loop_from: 0, loop_len: 0 };
        assert_eq!(play.position_at(1000), 48_000);
        assert_eq!(play.position_at(1480), 48_480);
        let reverse = Segment { num: -1, ..play };
        assert_eq!(reverse.position_at(1480), 47_520);
        let half = Segment { num: 1, den: 2, ..play };
        assert_eq!(half.position_at(1003), 48_001);
        let half_back = Segment { num: -1, den: 2, ..play };
        assert_eq!(half_back.position_at(1001), 47_999);
        let paused = Segment { num: 0, ..play };
        assert_eq!(paused.position_at(9_999_999), 48_000);
        let scrub = Segment { stop_after: 2002, rest: 48_000 + 2002, ..play };
        assert_eq!(scrub.position_at(1000 + 2001), 48_000 + 2001);
        assert_eq!(scrub.position_at(1000 + 2002), 48_000 + 2002);
        assert_eq!(scrub.position_at(1000 + 5000), 48_000 + 2002);
    }

    #[test]
    fn clock_reports_last_rendered_sample() {
        let c = Clock::new();
        c.publish(Segment { id: 1, start_out: 0, origin: 100, num: 1, den: 1, stop_after: NO_STOP, rest: 0, loop_from: 0, loop_len: 0 });
        c.advance(512, 256);
        assert_eq!(c.rendered_position(), 100 + 511);
        assert_eq!(c.dac_position(), 100 + 511 - 256);
        assert_eq!(c.segment().id, 1);
        // A new segment from output sample 512: the DAC is still playing the old one.
        c.publish(Segment { id: 2, start_out: 512, origin: 5000, num: 1, den: 1, stop_after: NO_STOP, rest: 0, loop_from: 0, loop_len: 0 });
        c.advance(512, 256);
        assert_eq!(c.rendered_position(), 5000 + 511);
        assert_eq!(c.dac_position(), 5000 + 511 - 256);
        assert_eq!(c.position_at_out(511), 100 + 511);
        assert_eq!(c.position_at_out(512), 5000);
        assert_eq!(c.segment_at(100).id, 1);
    }
}
