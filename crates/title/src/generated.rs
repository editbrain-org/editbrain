//! Generated test pictures on the title model: SMPTE color bars (a still) and a
//! countdown leader (a still a second: the numbers, the 2 for one frame, then black).
//! Their sound is generated too, by the engine: bars with 1 kHz tone at -20 dBFS, the
//! leader with its 2-pop on the 2's frame.

use serde::{Deserialize, Serialize};

use crate::{Colour, Drawn, Layout, Title};

/// SMPTE color bars (as EG 1-1990 lays them, at 75%, for full-range R'G'B').
#[derive(Clone, Copy, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Bars {}

/// A countdown leader: `from` down to 3 a second each, the 2 for one frame (where its
/// pop is), then black: `from` seconds in all, the last two before the picture starts.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Leader {
    pub from: u8,
}

impl Default for Leader {
    fn default() -> Leader {
        Leader { from: 8 }
    }
}

impl Leader {
    pub fn check(&self) -> Result<(), String> {
        if (3..=10).contains(&self.from) { Ok(()) } else { Err(format!("leader.from is {}: it goes from 3 to 10", self.from)) }
    }

    /// What it shows, in order, and for how many frames at `fps` frames a second (whole,
    /// rounded: 24 for 23.976): Some(number) or None for black.
    pub fn plan(&self, fps: i64) -> Vec<(Option<u8>, i64)> {
        let mut out: Vec<(Option<u8>, i64)> = (3..=self.from).rev().map(|n| (Some(n), fps)).collect();
        out.push((Some(2), 1));
        out.push((None, 2 * fps - 1));
        out
    }

    /// The frame of the 2 and its pop, from the start.
    pub fn pop_frame(&self, fps: i64) -> i64 {
        (self.from as i64 - 2) * fps
    }
}

fn whole_frame(canvas: (u32, u32)) -> Layout {
    let (w, h) = (canvas.0 as f64, canvas.1 as f64);
    let frame = [[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]];
    Layout { block: frame, backing: frame, anchor: [w / 2.0, h / 2.0], carets: Vec::new(), lines: vec![0], family: String::new() }
}

fn full(canvas: (u32, u32), rgba: Vec<u8>) -> Drawn {
    Drawn { x: 0, y: 0, width: canvas.0, height: canvas.1, rgba, layout: whole_frame(canvas) }
}

/// The bars: seven at 75% over two thirds of the height; the reverse blue bars; then -I,
/// white, +Q, black and the PLUGE (black, black, 4% over black: full-range R'G'B' has
/// nothing below black, so its darker step is black too).
pub fn bars(canvas: (u32, u32)) -> Drawn {
    const L: u8 = 191; // 75%
    let top = [[L, L, L], [L, L, 0], [0, L, L], [0, L, 0], [L, 0, L], [L, 0, 0], [0, 0, L]];
    let mid = [[0, 0, L], [0, 0, 0], [L, 0, L], [0, 0, 0], [0, L, L], [0, 0, 0], [L, L, L]];
    // In sevenths of the width: -I, white, +Q, black at 5/4 a bar each; the PLUGE's
    // three at a third of a bar each; black for the last bar.
    let bottom: [([u8; 3], f64); 8] = [
        ([0, 63, 105], 1.25),
        ([255, 255, 255], 1.25),
        ([58, 0, 126], 1.25),
        ([0, 0, 0], 1.25),
        ([0, 0, 0], 1.0 / 3.0),
        ([0, 0, 0], 1.0 / 3.0),
        ([10, 10, 10], 1.0 / 3.0),
        ([0, 0, 0], 1.0),
    ];
    let (w, h) = canvas;
    let (y1, y2) = ((h as f64 * 2.0 / 3.0).round() as u32, (h as f64 * 0.75).round() as u32);
    let bar = w as f64 / 7.0;
    let mut rgba = vec![0u8; (w as usize) * (h as usize) * 4];
    for (y, row) in rgba.chunks_exact_mut((w * 4) as usize).enumerate() {
        let y = y as u32;
        for (x, px) in row.chunks_exact_mut(4).enumerate() {
            let k = ((x as f64 + 0.5) / bar) as usize;
            let c = if y < y1 {
                top[k.min(6)]
            } else if y < y2 {
                mid[k.min(6)]
            } else {
                let mut at = (x as f64 + 0.5) / bar;
                let mut c = bottom[7].0;
                for (col, wide) in bottom {
                    if at < wide {
                        c = col;
                        break;
                    }
                    at -= wide;
                }
                c
            };
            px.copy_from_slice(&[c[0], c[1], c[2], 255]);
        }
    }
    full(canvas, rgba)
}

/// One of the leader's stills: `number` in a ring with cross hairs on gray, or black.
pub fn leader(t: &Title, canvas: (u32, u32), number: Option<u8>) -> Result<Drawn, String> {
    let (w, h) = canvas;
    let mut rgba = vec![0u8; (w as usize) * (h as usize) * 4];
    for px in rgba.chunks_exact_mut(4) {
        px[3] = 255;
    }
    let Some(n) = number else { return Ok(full(canvas, rgba)) };
    let (fw, fh) = (w as f64, h as f64);
    let (cx, cy) = (fw / 2.0, fh / 2.0);
    let line = (fh * 0.006).max(1.0);
    let rings = [fh * 0.40, fh * 0.34];
    let back = [48u8, 48, 48];
    let ink = [200.0f64, 200.0, 200.0];
    for (y, row) in rgba.chunks_exact_mut((w * 4) as usize).enumerate() {
        let py = y as f64 + 0.5;
        for (x, px) in row.chunks_exact_mut(4).enumerate() {
            let px_ = x as f64 + 0.5;
            let r = ((px_ - cx).powi(2) + (py - cy).powi(2)).sqrt();
            // Coverage of the rings and the cross hairs, by distance, smoothed a pixel.
            let mut cover = 0.0f64;
            for ring in rings {
                cover = cover.max((line / 2.0 + 0.5 - (r - ring).abs()).clamp(0.0, 1.0));
            }
            for d in [(px_ - cx).abs(), (py - cy).abs()] {
                cover = cover.max(((line / 2.0 + 0.5 - d).clamp(0.0, 1.0)) * 0.6);
            }
            for i in 0..3 {
                px[i] = (back[i] as f64 * (1.0 - cover) + ink[i] * cover).round() as u8;
            }
        }
    }
    // The number, big, in the middle, laid over.
    let digit = Title { text: n.to_string(), size: 0.5 * crate::LINES, colour: Colour([235, 235, 235]), bold: true, font: t.font.clone(), ..Title::default() };
    let d = crate::draw(&digit, canvas)?;
    for row in 0..d.height {
        for col in 0..d.width {
            let (x, y) = (d.x + col as i32, d.y + row as i32);
            if x < 0 || y < 0 || x >= w as i32 || y >= h as i32 {
                continue;
            }
            let s = &d.rgba[((row * d.width + col) * 4) as usize..][..4];
            let a = s[3] as f64 / 255.0;
            let o = &mut rgba[((y as u32 * w + x as u32) * 4) as usize..][..3];
            for i in 0..3 {
                o[i] = (s[i] as f64 * a + o[i] as f64 * (1.0 - a)).round() as u8;
            }
        }
    }
    Ok(full(canvas, rgba))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bars_are_where_smpte_puts_them() {
        let (w, h) = (700u32, 480u32);
        let d = bars((w, h));
        let px = |x: u32, y: u32| [d.rgba[((y * w + x) * 4) as usize], d.rgba[((y * w + x) * 4 + 1) as usize], d.rgba[((y * w + x) * 4 + 2) as usize]];
        assert_eq!(px(50, 100), [191, 191, 191], "gray first");
        assert_eq!(px(150, 100), [191, 191, 0], "then yellow");
        assert_eq!(px(650, 100), [0, 0, 191], "blue last");
        assert_eq!(px(150, 340), [0, 0, 0], "the reverse bars: black under yellow");
        assert_eq!(px(150, 400), [255, 255, 255], "100% white below the second bar");
    }

    #[test]
    fn a_leader_counts_down_to_a_single_frame_of_2_then_black() {
        let l = Leader::default();
        let plan = l.plan(24);
        assert_eq!(plan.first(), Some(&(Some(8), 24)));
        assert_eq!(plan.iter().map(|p| p.1).sum::<i64>(), 8 * 24, "8 seconds in all");
        let two = plan.iter().position(|p| p.0 == Some(2)).unwrap();
        assert_eq!(plan[two].1, 1, "the 2 for one frame");
        assert_eq!(plan[..two].iter().map(|p| p.1).sum::<i64>(), l.pop_frame(24), "the pop on the 2's frame, 2 seconds before the end");
        assert!(Leader { from: 2 }.check().is_err());
    }
}
