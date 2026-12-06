//! Captions drawn over the picture (docs/compositing-audio-spec.md, step 3: burn-in and
//! the viewer): a caption track as one layer on top of the picture tracks below it, each
//! cue a piece of a clip drawn as it plays (the titler's text drawing: a caption is a
//! one-layer title in its style), the whole frame, so a track is one layer however many
//! cues it has. The monitor shows a caption track unless it is muted; a render draws one
//! only when asked to burn it in (Render's `captions`).
//!
//! The project's caption styles are its settings, which what plays doesn't read: the
//! controller keeps them here (`set_styles`) when a project opens and when one changes.

use std::sync::{Arc, Mutex};

use cache::clip::Clip;
use media::frame::{ColorInfo, FrameDescriptor};
use media::time::Rate;
use serde_json::{Value, json};
use timeline::{Item, Source, Track};

static STYLES: Mutex<Vec<Value>> = Mutex::new(Vec::new());

/// The open project's caption styles (the default first).
pub fn set_styles(styles: Vec<Value>) {
    *STYLES.lock().unwrap_or_else(|e| e.into_inner()) = styles;
}

fn style(id: Option<&str>) -> Value {
    let s = STYLES.lock().unwrap_or_else(|e| e.into_inner());
    id.and_then(|id| s.iter().find(|x| x["id"] == id)).or_else(|| s.first()).cloned().unwrap_or_else(|| json!({}))
}

/// A cue as a title spec (the title crate's), in its style: its lines centered, bottom
/// edge `margin` up from the foot (or where the cue is placed), sizes for 1080 lines.
pub fn spec(text: &str, italic: bool, position: Option<(f64, f64)>, st: &Value) -> Value {
    let f = |k: &str, d: f64| st.get(k).and_then(Value::as_f64).unwrap_or(d);
    let s = |k: &str, d: &str| st.get(k).and_then(Value::as_str).unwrap_or(d).to_string();
    let size = f("size", 0.045) * title::LINES;
    let (x, y) = position.unwrap_or((0.5, 1.0 - f("margin", 0.1)));
    json!({
        "text": text, "font": s("font", "Noto Sans"), "bold": false, "italic": italic, "size": size,
        "colour": s("colour", "#ffffff"), "align": match s("align", "center").as_str() { "left" => "left", "right" => "right", _ => "centre" },
        "transform": {"x": x, "y": y, "anchor_x": 0.5, "anchor_y": 1.0},
        "outline": {"on": f("outline", 0.0) > 0.0, "colour": "#000000", "width": f("outline", 0.0) * size * 0.1, "opacity": 1.0},
        "shadow": {"on": f("shadow", 0.0) > 0.0, "colour": "#000000", "opacity": f("shadow", 0.6), "distance": size * 0.04, "angle": 45.0, "softness": size * 0.05},
        "box": {"on": st.get("box").and_then(Value::as_bool).unwrap_or(true), "colour": s("box_colour", "#000000"), "opacity": f("box_opacity", 0.6), "padding": size * 0.25},
    })
}

/// One cue's text, italics, place and style id, if `it` is a caption.
fn cue(it: &Item) -> Option<(String, bool, Option<(f64, f64)>, Option<String>)> {
    let Source::Caption { text, style, .. } = &it.source else { return None };
    let italic = matches!(it.props.get("editbrain.italic"), Some(timeline::Value::Bool(true)));
    let position = match it.props.get("editbrain.position") {
        Some(timeline::Value::List(v)) if v.len() == 2 => match (&v[0], &v[1]) {
            (timeline::Value::Float(x), timeline::Value::Float(y)) => Some((*x, *y)),
            _ => None,
        },
        _ => None,
    };
    Some((text.clone(), italic, position, style.clone()))
}

/// A caption track's clip (the whole frame, drawn as it plays: frame n the cue there, a
/// timeline frame) and each cue's frames [start, end); None with no cues.
pub fn track_clip(t: &Track, frame: i64, canvas: (u32, u32), rate: Rate, id: u64, step: u32) -> Option<(Arc<Clip>, Vec<(i64, i64)>)> {
    let track_style = match t.props.get("editbrain.caption_style") {
        Some(timeline::Value::Text(s)) => Some(s.clone()),
        _ => None,
    };
    let mut cues = Vec::new();
    for it in t.items.iter().filter(|it| !matches!(it.props.get("editbrain.off"), Some(timeline::Value::Bool(true)))) {
        let Some((text, italic, position, st)) = cue(it) else { continue };
        let style = style(st.as_deref().or(track_style.as_deref()));
        cues.push((it.start / frame, it.end() / frame, spec(&text, italic, position, &style)));
    }
    if cues.is_empty() {
        return None;
    }
    let spans: Vec<(i64, i64)> = cues.iter().map(|c| (c.0, c.1)).collect();
    let frames = cues.iter().map(|c| c.1).max().unwrap_or(1);
    let (cw, ch) = canvas;
    let (w, h) = (cw.next_multiple_of(step), ch.next_multiple_of(step));
    let ident = {
        use std::hash::{Hash, Hasher};
        let mut hs = std::collections::hash_map::DefaultHasher::new();
        for c in &cues {
            (c.0, c.1, c.2.to_string()).hash(&mut hs);
        }
        format!("captions {:016x} {cw}x{ch}", hs.finish())
    };
    // The cue last drawn, kept: every frame of a cue is the same picture.
    let last: Arc<Mutex<Option<(usize, Arc<Vec<u8>>)>>> = Arc::new(Mutex::new(None));
    let draw = move |n: i64| -> Vec<u8> {
        let Some(k) = cues.iter().position(|c| c.0 <= n && n < c.1) else { return vec![0u8; (w * h * 4) as usize] };
        if let Some((i, data)) = last.lock().unwrap_or_else(|e| e.into_inner()).as_ref()
            && *i == k
        {
            return data.as_ref().clone();
        }
        let mut data = vec![0u8; (w * h * 4) as usize];
        if let Ok(t) = title::Title::from_json(&cues[k].2)
            && let Ok(d) = title::draw(&t, canvas)
        {
            for row in 0..d.height as i32 {
                let y = d.y + row;
                if y < 0 || y >= ch as i32 {
                    continue;
                }
                for col in 0..d.width as i32 {
                    let x = d.x + col;
                    if x < 0 || x >= cw as i32 {
                        continue;
                    }
                    let s = ((row as u32 * d.width + col as u32) * 4) as usize;
                    let o = ((y as u32 * w + x as u32) * 4) as usize;
                    data[o..o + 4].copy_from_slice(&d.rgba[s..s + 4]);
                }
            }
        }
        let data = Arc::new(data);
        *last.lock().unwrap_or_else(|e| e.into_inner()) = Some((k, data.clone()));
        data.as_ref().clone()
    };
    let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
    let clip = Clip::drawn(id as i64, timeline::clip::TITLE_MEDIA, descriptor, rate, cache::clip::Drawn::new(frames, ident, draw));
    Some((Arc::new(clip), spans))
}
