//! Generated shots and stills, the parts that touch neither the project nor a process
//! (docs/generative-ai.md; the commands are generate_glue.rs's): what a made shot is
//! called, what a make would do given the models and the project as it stands (the
//! sequence it is for, the frame or the piece of video it starts from, what is asked
//! before footage leaves the machine), the month's spending and its limit, how a made
//! file is conformed to its sequence, what the clip keeps of what made it, and the mask
//! of a tracked plane.

use text::tx;
use std::collections::HashSet;

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value, json};

pub const FLICKS: i64 = 705_600_000;
/// The bin made shots and stills come into.
pub const BIN: &str = "Generated";
/// Preferences: the month's limit for services in US dollars (20 unless set; null, 0 or
/// "none" for no limit) and what was spent by month ({"2026-10": 3.5}).
pub const LIMIT: &str = "gen.spend_limit_usd";
pub const SPENT: &str = "gen.spent";
pub const DEFAULT_LIMIT: f64 = 20.0;
/// Preferences: a shot is being made on this machine (editing waits while it is set);
/// ask before footage goes to a service (on unless false); how long each model's last
/// makes took ({model: [seconds]}); the least card memory local generation needs (GB).
pub const MAKING: &str = "gen.making";
pub const ASK_OFFSITE: &str = "gen.ask_offsite";
pub const TOOK: &str = "gen.took";
pub const FLOOR: &str = "gen.local_min_gb";
/// The model that repaints inside a mask.
pub const INSIDE_MODEL: &str = "fal_wan_vace_inside";
/// The most a frame sent to it is high.
const INSIDE_TALL: f64 = 720.0;

/// The month's limit as its preference says: None for no limit.
pub fn limit_of(pref: Option<&Value>) -> Option<f64> {
    match pref {
        None => Some(DEFAULT_LIMIT),
        Some(v) if v.is_null() || v == "none" || v.as_f64() == Some(0.0) => None,
        Some(v) => v.as_f64(),
    }
}

/// What the month has spent, from the preference.
pub fn spent_of(pref: Option<&Value>, month: &str) -> f64 {
    pref.and_then(|s| s[month].as_f64()).unwrap_or(0.0)
}

/// The preference with `usd` more spent this month.
pub fn spent_with(pref: Option<Value>, month: &str, usd: f64) -> Value {
    let mut spent = pref.filter(Value::is_object).unwrap_or_else(|| json!({}));
    spent[month] = (((spent[month].as_f64().unwrap_or(0.0) + usd) * 10000.0).round() / 10000.0).into();
    spent
}

/// Why something costing `usd` (None: the service does not say) is refused by the
/// month's limit, or "".
pub fn over(limit: Option<f64>, spent: f64, usd: Option<f64>) -> String {
    match (limit, usd) {
        (Some(lim), Some(usd)) if spent + usd > lim + 1e-9 => format!("it costs ${usd:.2} and ${spent:.2} of this month's ${lim:.0} limit is spent (Settings ▸ Generative AI)"),
        (Some(lim), None) if spent >= lim => format!("this month's ${lim:.0} limit is spent (Settings ▸ Generative AI)"),
        _ => String::new(),
    }
}

/// Why a price now is refused against the one agreed to, or None.
pub fn risen(usd: Option<f64>, agreed: Option<f64>) -> Option<String> {
    match (usd, agreed) {
        (Some(usd), Some(agreed)) if usd > agreed + 0.005 => Some(format!("not sent: it costs ${usd:.2} now, more than the ${agreed:.2} agreed")),
        _ => None,
    }
}

// What a made shot is called: a title as given (versioned up, "_v002", if a clip has
// it or a version of it), else "<shot>_Gen_v001" after the shot it is made from, else a shot id,
// "Gen_7F3A9C". Never the prompt: that is in its recipe. The clip takes the name of the
// file it is ingested from.

/// `name` as a file name without its extension, by the rule every name editbrain makes
/// goes through (each character a file name can't hold made "-"), at most 120 characters.
pub fn file_name(name: &str) -> String {
    ingest::names::file_name(&name.trim().chars().take(120).collect::<String>(), "Gen")
}

/// `base` + mark + the next free three-digit version among `names` (folded to compare).
pub fn next_version(base: &str, names: &HashSet<String>, mark: &str, first: u32) -> String {
    let head = format!("{base}{mark}").to_lowercase();
    let used = names.iter().filter_map(|n| n.strip_prefix(head.as_str())).filter(|d| !d.is_empty() && d.chars().all(|c| c.is_ascii_digit())).filter_map(|d| d.parse::<u32>().ok());
    let n = used.chain([first.saturating_sub(1)]).max().unwrap_or(0) + 1;
    format!("{base}{mark}{n:03}")
}

/// `name` without the version a made shot's name ends in ("Capsule_v002" is "Capsule"):
/// the title that, made again, gives its next version.
pub fn unversioned(name: &str) -> &str {
    match name.rfind("_v") {
        Some(i) if name.len() > i + 2 && i > 0 && name[i + 2..].chars().all(|c| c.is_ascii_digit()) => &name[..i],
        _ => name,
    }
}

/// The name for a made shot. `names`: every clip's, in lower case. `id`: gives shot ids
/// ("Gen_7F3A9C") until one is free.
pub fn choose(title: &str, shot: &str, names: &HashSet<String>, mut id: impl FnMut() -> String) -> String {
    let (title, shot) = (title.trim(), shot.trim());
    if !title.is_empty() {
        let low = title.to_lowercase();
        let versions = names.iter().any(|n| n.strip_prefix(low.as_str()).and_then(|r| r.strip_prefix("_v")).is_some_and(|d| !d.is_empty() && d.chars().all(|c| c.is_ascii_digit())));
        return if names.contains(&low) || versions { next_version(title, names, "_v", 2) } else { title.to_string() };
    }
    if !shot.is_empty() {
        return next_version(shot, names, "_Gen_v", 1);
    }
    loop {
        let n = id();
        if !names.contains(&n.to_lowercase()) {
            return n;
        }
    }
}

/// A frame of a sequence at about `fps` as timecode from its start.
pub fn timecode(frame: i64, fps: i64) -> String {
    let fps = fps.max(1);
    format!("{:02}:{:02}:{:02}:{:02}", frame / (fps * 3600) % 24, frame / (fps * 60) % 60, frame / fps % 60, frame % fps)
}

fn secs(flicks: i64) -> f64 {
    flicks as f64 / FLICKS as f64
}

fn round3(x: f64) -> f64 {
    (x * 1000.0).round() / 1000.0
}

/// Which monitor a model given a video takes it from when not said: the active one,
/// unless it has no marks and the other has.
pub fn marked_monitor(snap: &Value) -> &'static str {
    let has = |m: &Value| !m["marks"][0].is_null() || !m["marks"][1].is_null();
    let active = if snap["active"] == "source" { "source" } else { "record" };
    let (mine, other, other_name) = if active == "record" { (&snap["record"], &snap["source"], "source") } else { (&snap["source"], &snap["record"], "record") };
    if !has(mine) && has(other) { other_name } else { active }
}

/// Where a model given a video takes it from: where the made clip it is made again from
/// took it, else as asked, else the monitor with marks.
fn video_where(snap: &Value, req: &Value) -> &'static str {
    let given = &req["video_from"];
    if given["sequence"].as_u64().is_some_and(|s| s != 0) {
        return "record";
    }
    if given["clip"].as_u64().is_some_and(|c| c != 0) {
        return "source";
    }
    match req["video_where"].as_str() {
        Some("record") => "record",
        Some("source") => "source",
        _ => marked_monitor(snap),
    }
}

/// The piece of video a model is given: from `given` (a made clip's "gen.video_from",
/// made again; the snapshot's "given_video" says what it names) or the monitor's marks.
/// Err says why there is none yet.
fn video_range(m: &Value, facts: &Value, snap: &Value, req: &Value) -> Result<Value> {
    let most = facts["video_most_s"].as_f64().unwrap_or(30.0);
    let (least, most) = match m["video_s"].as_array() {
        Some(v) => (v[0].as_f64().unwrap_or(2.0), v[1].as_f64().unwrap_or(most)),
        None => (2.0, most),
    };
    let who = m["model_title"].as_str().unwrap_or("it");
    let given = &req["video_from"];
    let from_given = given["sequence"].as_u64().is_some_and(|s| s != 0) || given["clip"].as_u64().is_some_and(|c| c != 0);
    let where_ = video_where(snap, req);
    if where_ == "record" {
        let (seq, a, b) = if from_given {
            let g = &snap["given_video"];
            ensure!(g["sequence"].is_u64(), tx!("the sequence it was made from isn't in the project"));
            (g, given["in_s"].as_f64(), given["out_s"].as_f64().filter(|b| *b > 0.0))
        } else {
            let rec = &snap["record"];
            ensure!(rec["sequence"].is_u64(), tx!("put a sequence on the record monitor and mark the piece of it to send"));
            let (mi, mo) = (rec["marks"][0].as_i64(), rec["marks"][1].as_i64());
            ensure!(mi.is_some() || mo.is_some(), tx!("mark in and out on the record monitor round the piece of the cut to send"));
            (rec, mi.map(secs), mo.filter(|o| *o != 0).map(secs))
        };
        let name = seq["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("the sequence");
        let a = a.unwrap_or(0.0).max(0.0);
        let b = b.unwrap_or(a + most).min(a + most);
        ensure!(b - a >= least, tx!("the marked range of {name} is {secs:.1} s; {who} needs {least} to {most} s of video: mark a longer piece", secs = b - a));
        return Ok(json!({"sequence": seq["sequence"], "name": name, "in_s": round3(a), "out_s": round3(b), "dur_s": round3(b - a), "rate": seq["rate"], "where": "record",
                         "shot": seq["shot_at_in"], "limits": [least, most]}));
    }
    let (src, a, b) = if from_given {
        let g = &snap["given_video"];
        ensure!(g["clip"].is_u64(), tx!("the clip it was made from isn't in the project"));
        (g, given["in_s"].as_f64(), given["out_s"].as_f64().filter(|b| *b > 0.0))
    } else {
        let src = &snap["source"];
        ensure!(src["clip"].is_u64(), tx!("load a clip in the source monitor (its marked range is what goes)"));
        (src, src["marks"][0].as_i64().map(secs), src["marks"][1].as_i64().filter(|o| *o != 0).map(secs))
    };
    ensure!(src["media"].is_string(), tx!("the source monitor's clip has no picture or sound to send"));
    let length = secs(src["length"].as_i64().unwrap_or(0));
    let a = a.unwrap_or(0.0).max(0.0);
    let b = if length > 0.0 { b.unwrap_or(length).min(length) } else { b.unwrap_or(a + most) };
    let b = b.min(a + most);
    ensure!(b - a >= least, tx!("the marked range is {secs:.1} s; {who} needs {least} to {most} s of video: mark a longer piece", secs = b - a));
    Ok(json!({"clip": src["clip"], "name": src["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("the clip"), "media": src["media"], "in_s": round3(a), "out_s": round3(b),
              "dur_s": round3(b - a), "where": "source", "limits": [least, most]}))
}

/// The median of a model's last makes, seconds, from the "gen.took" preference.
pub fn usual(took: &Value, model: &str) -> Option<f64> {
    let mut xs: Vec<f64> = took[model].as_array().into_iter().flatten().filter_map(Value::as_f64).collect();
    xs.sort_by(f64::total_cmp);
    xs.get(xs.len() / 2).copied()
}

/// "gen.took" with one more make of `model` (its last eight kept).
pub fn took_with(took: Option<Value>, model: &str, seconds: f64) -> Value {
    let mut t = took.filter(Value::is_object).unwrap_or_else(|| json!({}));
    let mut xs: Vec<Value> = t[model].as_array().cloned().unwrap_or_default();
    xs.push(((seconds * 10.0).round() / 10.0).into());
    let from = xs.len().saturating_sub(8);
    t[model] = xs[from..].to_vec().into();
    t
}

/// What a Generate would do. `req`: its fields ({"model", "prompt", "seconds", "seed",
/// "title", "sound", "from_frame", "image", "start_frame_file", "started_from",
/// "video_where", "video_from", "width", "height", "inside"}). `facts`: the worker's
/// (the models). `snap`: the project as it stands ({"target", "record", "source",
/// "active", "given_video", "started_shot", "inside_name", "ask_offsite", "took"}).
/// `names`: every clip's name in lower case. Err for a model there is none of, or one
/// asked what it can't do; what is only missing yet (marks, a longer range) is the
/// answer's "missing".
pub fn plan(req: &Value, facts: &Value, snap: &Value, names: &HashSet<String>, id: impl FnMut() -> String) -> Result<Value> {
    let model = req["model"].as_str().unwrap_or_default();
    ensure!(!model.is_empty(), tx!("nothing to make it with on this machine"));
    let m = &facts["models"][model];
    ensure!(m.is_object(), tx!("no model {model}: GetGenerators lists them"));
    let service = m["service"] == true;
    let inside = req["inside"].is_object();
    if inside != (m["inside"] == true) {
        bail!("{}", if inside { format!("made inside a plane is {INSIDE_MODEL}'s") } else { format!("{model} is sent from a tracked plane (Generate's inside)") });
    }
    let title = m["title"].as_str().unwrap_or(model);
    let given_image = req["image"].as_str().is_some_and(|i| !i.is_empty());
    let kept_frame = req["start_frame_file"].as_u64().is_some_and(|f| f != 0);
    let asked_frame = req["from_frame"] == true || given_image || kept_frame;
    let starts = if service {
        m["from_frame"] == true
    } else {
        ensure!(!asked_frame || m["takes_frame"] == true, tx!("{title} doesn't start from a frame"));
        ensure!(asked_frame || m["needs_frame"] != true, tx!("{title} needs a frame to start from"));
        asked_frame
    };
    let mut missing = String::new();
    // The frame: a file given, a made clip's kept one, or the record monitor's as it stands.
    let rec = &snap["record"];
    let (frame, started) = if !starts {
        (Value::Null, Value::Null)
    } else if given_image {
        (json!({"image": req["image"]}), Value::Null)
    } else if kept_frame {
        (json!({"file": req["start_frame_file"]}), if req["started_from"].is_object() { req["started_from"].clone() } else { json!({}) })
    } else if rec["sequence"].is_u64() {
        let fps = (rec["rate"][0].as_f64().unwrap_or(24000.0) / rec["rate"][1].as_f64().unwrap_or(1001.0)).round() as i64;
        let f = rec["frame"].as_i64().unwrap_or(0);
        (json!({"sequence": rec["sequence"], "at": f}), json!({"sequence": rec["sequence"], "name": rec["name"], "frame": f, "timecode": timecode(f, fps)}))
    } else {
        missing = "no sequence on the record monitor to take a frame from".into();
        (Value::Null, Value::Null)
    };
    // The video: a piece of the cut or of a clip; inside a plane, the plane's frames.
    let video = if inside {
        let x = &req["inside"];
        let (first, mut last) = (x["first"].as_i64().unwrap_or(0), x["last"].as_i64().unwrap_or(0));
        ensure!(last > first, tx!("made inside a plane needs the frames it is tracked over"));
        let clip = &snap["inside"];
        ensure!(clip["media"].is_string(), tx!("the shot's clip has no picture to send"));
        let fps = clip["rate"][0].as_f64().unwrap_or(24000.0) / clip["rate"][1].as_f64().unwrap_or(1001.0).max(1.0);
        // The model makes so many frames at most: the first of the plane's are sent.
        let most = facts["inside"]["frames"][1].as_f64().unwrap_or(241.0) / facts["inside"]["fps"].as_f64().unwrap_or(16.0);
        if (last - first + 1) as f64 / fps > most {
            last = first + (most * fps) as i64 - 1;
        }
        json!({"clip": x["clip"], "name": clip["name"], "media": clip["media"], "first": first, "last": last, "rate": clip["rate"], "size": clip["size"],
               "dur_s": (last - first + 1) as f64 / fps, "where": "inside", "plane_name": clip["plane_name"], "corners": clip["corners"]})
    } else if service && m["video"] == true {
        match video_range(m, facts, snap, req) {
            Ok(v) => v,
            Err(e) => {
                missing = format!("{e:#}");
                Value::Null
            }
        }
    } else {
        Value::Null
    };
    // Its name, after the shot it is made from.
    let shot = if inside {
        ""
    } else if video.is_object() {
        if video["sequence"].is_u64() { video["shot"].as_str().filter(|s| !s.is_empty()).or(video["name"].as_str()).unwrap_or("") } else { video["name"].as_str().unwrap_or("") }
    } else if starts && !given_image {
        snap["started_shot"].as_str().unwrap_or("")
    } else {
        ""
    };
    let name = choose(req["title"].as_str().unwrap_or(""), shot, names, id);
    let seconds = if inside {
        video["dur_s"].clone()
    } else if service && m["seconds"].as_array().is_none_or(Vec::is_empty) && m["frames16"] != true {
        Value::Null // as long as the video it is given
    } else if m["kind"] != "video" {
        Value::Null
    } else {
        req["seconds"].clone()
    };
    let about = if service {
        usual(&snap["took"], model).map_or(Value::Null, Value::from)
    } else {
        let (start, per) = (m["about_s"][0].as_f64().unwrap_or(45.0), m["about_s"][1].as_f64().unwrap_or(60.0));
        (start + if m["kind"] == "video" { per * seconds.as_f64().unwrap_or(4.0) } else { per }).into()
    };
    // What is asked before footage leaves the machine.
    let offsite = if service && (m["from_frame"] == true || m["video"] == true) && snap["ask_offsite"] != false {
        let vendor = m["vendor_title"].as_str().unwrap_or("the service");
        let mut what = Vec::new();
        if video.is_object() {
            let piece = if video["sequence"].is_u64() { "the record monitor's marked piece of the cut" } else { "the source monitor's marked range" };
            what.push(format!("{:.1} seconds of your footage, picture only, no sound ({}, {piece})", video["dur_s"].as_f64().unwrap_or(0.0), video["name"].as_str().unwrap_or("the clip")));
        }
        if m["from_frame"] == true {
            what.push("the record monitor's frame, a picture from your footage".into());
        }
        format!(
            "This sends {} to {vendor}, outside this machine. {vendor} keeps it a short while to make the shot. Some productions don't allow footage to leave their machines: send it only if yours does.",
            what.join(" and ")
        )
    } else {
        String::new()
    };
    Ok(json!({"model": model, "service": service, "title": title, "kind": m["kind"], "for": snap["target"], "name": name, "seconds": seconds, "about_s": about,
              "from_frame": starts, "kept_frame": starts && kept_frame && !given_image, "frame": frame, "started_from": started, "video": video, "missing": missing,
              "offsite": offsite, "vendor_title": m["vendor_title"], "video_where": if service && m["video"] == true && !inside { video_where(snap, req).into() } else { Value::Null }}))
}

// A made file conformed to its sequence.

/// A frame rate as words: "23.976 fps".
pub fn fps_text(rate: (i64, i64)) -> String {
    let r = format!("{:.3}", rate.0 as f64 / rate.1.max(1) as f64);
    format!("{} fps", r.trim_end_matches('0').trim_end_matches('.'))
}

/// What ffprobe says of a made file ("-show_streams" as JSON): its picture's size and
/// rate, and whether it has sound.
pub struct Probed {
    pub width: u32,
    pub height: u32,
    pub rate: (i64, i64),
    pub sound: bool,
}

pub fn probed(ffprobe: &Value) -> Result<Probed> {
    let streams = ffprobe["streams"].as_array().ok_or_else(|| anyhow!(tx!("the made file can't be read")))?;
    let v = streams.iter().find(|s| s["codec_type"] == "video").ok_or_else(|| anyhow!(tx!("the made file has no picture")))?;
    let (num, den) = v["r_frame_rate"].as_str().and_then(|r| r.split_once('/')).map_or((0, 1), |(n, d)| (n.parse().unwrap_or(0), d.parse().unwrap_or(1)));
    Ok(Probed {
        width: v["width"].as_u64().unwrap_or(0) as u32,
        height: v["height"].as_u64().unwrap_or(0) as u32,
        rate: (num, if den == 0 { 1 } else { den }),
        sound: streams.iter().any(|s| s["codec_type"] == "audio"),
    })
}

/// FFmpeg's arguments (after the program's name) that conform the made file `path` to
/// `size` and `rate`, the delivered file's extension, and what was done, in words. The
/// picture is scaled to cover the frame and centered (the aspect is asked for already, so
/// little is lost); a rate within 5% is retimed frame for frame (sound kept in pitch), as
/// film is for PAL, a farther one converted by repeating or dropping frames. A shot
/// becomes lossless FFV1 with 24-bit sound, never the house format, so ingest always
/// makes the library's own copy; a still a PNG. `out`: the delivered file less its
/// extension.
pub fn deliver(path: &str, made: &Probed, still: bool, size: (u32, u32), rate: (i64, i64), seconds: Option<f64>, out: &str) -> (Vec<String>, &'static str, String) {
    let (tw, th) = size;
    let picture = [format!("scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos"), format!("crop={tw}:{th}"), "setsar=1".to_string()];
    let s = |x: &str| x.to_string();
    let mut args = vec![s("-v"), s("error"), s("-y"), s("-i"), s(path)];
    if still {
        args.extend([s("-vf"), picture.join(","), s("-frames:v"), s("1"), format!("{out}.png")]);
        return (args, "png", format!("{}x{} made, {tw}x{th} delivered", made.width, made.height));
    }
    let (num, den) = rate;
    let ratio = (num as f64 / den as f64) / (made.rate.0 as f64 / made.rate.1 as f64);
    let (how, mut vf, af) = if (ratio - 1.0).abs() < 1e-6 {
        ("", Vec::new(), None)
    } else if (ratio - 1.0).abs() <= 0.05 {
        ("retimed", vec![format!("setpts=N/({num}/{den})/TB")], Some(format!("atempo={ratio:.6}")))
    } else {
        ("converted", vec![format!("fps={num}/{den}")], None)
    };
    vf.extend(picture);
    vf.push(s("format=yuv444p10le"));
    args.extend([s("-vf"), vf.join(","), s("-r"), format!("{num}/{den}")]);
    if let Some(secs) = seconds.filter(|x| *x > 0.0) {
        args.extend([s("-frames:v"), ((secs * num as f64 / den as f64).round() as i64).max(1).to_string()]);
    }
    args.extend(["-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "16"].map(s));
    if made.sound {
        if let Some(af) = af {
            args.extend([s("-af"), af]);
        }
        args.extend(["-c:a", "pcm_s24le", "-ar", "48000"].map(s));
    }
    args.push(format!("{out}.mkv"));
    let said = format!("{}x{} at {} made, {tw}x{th} at {} delivered", made.width, made.height, fps_text(made.rate), fps_text(rate));
    (args, "mkv", if how.is_empty() { said } else { format!("{said} ({how})") })
}

/// What a clip keeps of what made it (its gen.* properties, the whole recipe among
/// them), from what the worker answered (`out`), the plan and the request. `made`:
/// when, "2026-10-30 14:05:09". `format`: what was made and delivered, in words.
pub fn props(plan: &Value, req: &Value, out: &Value, usd: Option<f64>, took: f64, made: &str, format: &str, name: &str) -> Value {
    let took = (took * 10.0).round() / 10.0;
    let mut p = if plan["service"] == true {
        let mut asked = out["asked"].clone();
        let mut whole = json!({"prompt": req["prompt"], "seconds": out["seconds"], "seed": req["seed"]});
        let mut short = json!({"seconds": out["seconds"]});
        for (k, v) in asked.as_object_mut().into_iter().flatten() {
            (whole[k.as_str()], short[k.as_str()]) = (v.clone(), v.clone());
        }
        let recipe = json!({"service": out["vendor"], "where": "elsewhere", "server": out["server"], "workflow": plan["model"], "title": out["title"], "endpoint": out["endpoint"],
                            "asked": whole, "request_id": out["request_id"], "seconds_taken": took, "made": made, "usd": usd, "format": format, "for_sequence": plan["for"]});
        json!({"gen.service": out["vendor"], "gen.where": "elsewhere", "gen.workflow": plan["model"], "gen.prompt": req["prompt"], "gen.seed": req["seed"], "gen.asked": short,
               "gen.made": made, "gen.recipe": recipe, "gen.format": format, "gen.cost_usd": usd, "gen.name": name})
    } else {
        let used = &out["used"];
        let mut short = used.clone();
        if let Some(o) = short.as_object_mut() {
            o.remove("prompt");
            o.remove("seed");
        }
        let recipe = json!({"service": "comfyui", "where": "local", "server": out["server"], "workflow": plan["model"], "title": out["title"], "asked": used,
                            "prompt_id": out["prompt_id"], "seconds_taken": took, "made": made, "licence": out["licence"], "api_workflow": out["api_workflow"], "format": format,
                            "for_sequence": plan["for"]});
        json!({"gen.service": "comfyui", "gen.where": "local", "gen.workflow": plan["model"], "gen.prompt": used["prompt"], "gen.seed": used["seed"], "gen.asked": short,
               "gen.made": made, "gen.recipe": recipe, "gen.format": format})
    };
    if let Some(v) = plan["video"].as_object().filter(|v| v.get("where").is_some_and(|w| w != "inside")) {
        let mut from = json!({});
        for k in ["clip", "sequence", "name", "in_s", "out_s", "dur_s"] {
            if let Some(x) = v.get(k) {
                from[k] = x.clone();
            }
        }
        p["gen.video_from"] = from;
    }
    if let Some(x) = req["inside"].as_object() {
        p["gen.inside"] = json!({"clip": x.get("clip"), "first": x.get("first"), "last": plan["video"]["last"], "plane": x.get("plane"), "plane_name": plan["video"]["plane_name"], "sequence": x.get("sequence")});
    }
    p
}

/// A made clip's settings, from its gen.* properties, as Generate takes them; None for a
/// clip nothing made. Its "title" is the clip's name without its version, so made again
/// it is that name's next version; what made it is "made_with".
pub fn recipe_of(props: &Value, facts: &Value) -> Option<Value> {
    let model = props["gen.workflow"].as_str()?;
    let (asked, started) = (&props["gen.asked"], &props["gen.started_from"]);
    let mut from = started.clone();
    if let Some(o) = from.as_object_mut() {
        o.remove("file");
    }
    let m = &facts["models"][model];
    Some(json!({"model": model, "prompt": props["gen.prompt"].as_str().unwrap_or(""), "seed": props["gen.seed"], "seconds": asked["seconds"], "sound": asked["sound_choice"],
                "from_frame": started.is_object(), "start_frame_file": started["file"], "started_from": if from.as_object().is_some_and(|o| !o.is_empty()) { from } else { Value::Null },
                "video_from": props["gen.video_from"], "title": unversioned(props["editbrain.name"].as_str().unwrap_or("")), "made_with": m["title"].as_str().unwrap_or(model), "kind": m["kind"].as_str().unwrap_or("video"), "service": m["service"] == true,
                "where": props["gen.where"], "made": props["gen.made"], "format": props["gen.format"], "asked": asked, "cost_usd": props["gen.cost_usd"],
                "name": props["editbrain.name"], "inside": props["gen.inside"]}))
}

// Made inside a tracked plane: the shot's frames and a mask of the plane (white inside
// its corners, frame by frame) go to a model that repaints only the white.

/// A w x h mask, 255 inside the corners (fractions of the picture, in order round the
/// quad; by the even-odd rule, convex or not), else 0. None: all 0.
pub fn quad_mask(w: usize, h: usize, corners: Option<&[(f64, f64)]>) -> Vec<u8> {
    let mut out = vec![0u8; w * h];
    let Some(cs) = corners.filter(|c| c.len() >= 3) else { return out };
    for y in 0..h {
        let py = (y as f64 + 0.5) / h as f64;
        // Where the row crosses each edge.
        let mut xs: Vec<f64> = Vec::with_capacity(cs.len());
        for i in 0..cs.len() {
            let ((x0, y0), (x1, y1)) = (cs[i], cs[(i + 1) % cs.len()]);
            if (y0 > py) != (y1 > py) {
                xs.push((x1 - x0) * (py - y0) / (y1 - y0) + x0);
            }
        }
        xs.sort_by(f64::total_cmp);
        for pair in xs.chunks_exact(2) {
            // A pixel is inside when its center is left of an odd number of crossings.
            let from = ((pair[0] * w as f64 - 0.5).ceil().max(0.0)) as usize;
            let to = ((pair[1] * w as f64 - 0.5).ceil().max(0.0) as usize).min(w);
            if from < to {
                out[y * w + from..y * w + to].fill(255);
            }
        }
    }
    out
}

/// The size a shot is sent at: at most 720 high, even sides, its shape kept.
pub fn inside_size(w: u32, h: u32) -> (u32, u32) {
    let (mut w, mut h) = (w as f64, h as f64);
    if h > INSIDE_TALL {
        (w, h) = (w * INSIDE_TALL / h, INSIDE_TALL);
    }
    (((w / 2.0).round_ties_even() * 2.0) as u32, ((h / 2.0).round_ties_even() * 2.0) as u32)
}

/// A plane's corners on a frame: its reference corners (fractions of the picture) through
/// the frame's homography (row-major, 9 numbers).
pub fn plane_corners(reference: &[[f64; 2]], h: &[f64]) -> Vec<[f64; 2]> {
    reference
        .iter()
        .map(|c| {
            let w = h[6] * c[0] + h[7] * c[1] + h[8];
            [(h[0] * c[0] + h[1] * c[1] + h[2]) / w, (h[3] * c[0] + h[4] * c[1] + h[5]) / w]
        })
        .collect()
}

/// A plane's corners as a make keeps them ([[[x, y] x 4] or null, ...], a frame each):
/// None where the plane is not tracked.
pub fn corners(v: &Value) -> Result<Vec<Option<Vec<(f64, f64)>>>> {
    let rows = v.as_array().ok_or_else(|| anyhow!(tx!("the plane's corners are a list, a frame each")))?;
    let mut out = Vec::with_capacity(rows.len());
    for r in rows {
        if r.is_null() {
            out.push(None);
            continue;
        }
        let cs: Vec<(f64, f64)> = r.as_array().into_iter().flatten().filter_map(|c| Some((c[0].as_f64()?, c[1].as_f64()?))).collect();
        if cs.len() != 4 {
            bail!(tx!("a plane has four corners, each [x, y]"));
        }
        out.push(Some(cs));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn names(xs: &[&str]) -> HashSet<String> {
        xs.iter().map(|x| x.to_lowercase()).collect()
    }

    #[test]
    fn the_months_limit() {
        assert_eq!(limit_of(None), Some(20.0));
        assert_eq!(limit_of(Some(&json!(5))), Some(5.0));
        for none in [json!(null), json!(0), json!("none")] {
            assert_eq!(limit_of(Some(&none)), None);
        }
        assert_eq!(over(Some(5.0), 4.8, Some(0.5)), "it costs $0.50 and $4.80 of this month's $5 limit is spent (Settings ▸ Generative AI)");
        assert_eq!(over(Some(5.0), 4.5, Some(0.5)), "");
        assert_eq!(over(None, 400.0, Some(0.5)), "");
        assert_eq!(over(Some(5.0), 5.0, None), "this month's $5 limit is spent (Settings ▸ Generative AI)");
        assert_eq!(over(Some(5.0), 4.0, None), "");
        assert_eq!(risen(Some(0.5), Some(0.25)).unwrap(), "not sent: it costs $0.50 now, more than the $0.25 agreed");
        assert!(risen(Some(0.5), Some(0.5)).is_none() && risen(None, Some(0.1)).is_none() && risen(Some(9.0), None).is_none());
        let s = spent_with(Some(json!({"2026-10": 3.5})), "2026-11", 0.5);
        assert_eq!(s, json!({"2026-10": 3.5, "2026-11": 0.5}));
        assert_eq!(spent_of(Some(&spent_with(Some(s), "2026-11", 0.4)), "2026-11"), 0.9);
    }

    #[test]
    fn a_shot_is_named() {
        let mut ids = ["Gen_AAAAAA", "Gen_BBBBBB"].into_iter();
        let have = names(&["cam", "cam_Gen_v001", "Big bang", "gen_aaaaaa"]);
        assert_eq!(choose("", "", &have, || ids.next().unwrap().to_string()), "Gen_BBBBBB");
        assert_eq!(choose("", "cam", &have, String::new), "cam_Gen_v002");
        assert_eq!(choose("", "walk", &have, String::new), "walk_Gen_v001");
        assert_eq!(choose(" Big bang ", "cam", &have, String::new), "Big bang_v002");
        assert_eq!(choose("New", "cam", &have, String::new), "New");
        assert_eq!(choose("Big bang", "", &names(&["big bang", "big bang_v002", "big bang_v007"]), String::new), "Big bang_v008");
        // A version of it there, the first renamed or gone: the next version all the same.
        assert_eq!(choose("Capsule", "", &names(&["capsule_v002"]), String::new), "Capsule_v003");
        assert_eq!(choose("cam_Gen", "", &names(&["cam_gen_v001"]), String::new), "cam_Gen_v002");
        assert_eq!(choose("Cap", "", &names(&["capsule_v002", "cap_view"]), String::new), "Cap");
        assert_eq!((unversioned("Capsule_v002"), unversioned("Capsule"), unversioned("cam_Gen_v001"), unversioned("_v2"), unversioned("Rev_vamp")), ("Capsule", "Capsule", "cam_Gen", "_v2", "Rev_vamp"));
        assert_eq!(file_name("a/b:c?. "), "a-b-c-");
        assert_eq!(file_name(" . "), "Gen");
        assert_eq!(file_name(&"x".repeat(200)).len(), 120);
    }

    fn facts() -> Value {
        json!({"video_most_s": 30, "models": {
            "wan": {"service": false, "title": "Wan", "kind": "video", "takes_frame": true, "needs_frame": false, "about_s": [45, 56]},
            "still": {"service": false, "title": "SDXL", "kind": "still", "takes_frame": false, "needs_frame": false, "about_s": [45, 30]},
            "words": {"service": true, "title": "Words · V", "model_title": "Words", "kind": "video", "vendor_title": "V", "seconds": [4, 6, 8], "from_frame": false, "video": false},
            "frame": {"service": true, "title": "Frame · V", "model_title": "Frame", "kind": "video", "vendor_title": "V", "seconds": [5], "from_frame": true, "video": false},
            "edit": {"service": true, "title": "Edit · V", "model_title": "Edit", "kind": "video", "vendor_title": "V", "seconds": [], "from_frame": false, "video": true, "video_s": [3, 10]},
        }})
    }

    fn snap() -> Value {
        json!({"target": {"sequence": 7, "name": "Cut", "size": [1920, 1080], "rate": [24000, 1001]}, "active": "record", "ask_offsite": true, "took": {"words": [30, 50, 40]},
               "record": {"sequence": 7, "name": "Cut", "frame": 48, "rate": [24000, 1001], "marks": [FLICKS / 2, FLICKS * 7 / 2], "shot_at_in": "cam"},
               "source": {"clip": 9, "name": "walk", "marks": [2 * FLICKS, 5 * FLICKS], "length": 20 * FLICKS, "media": "lib#3"}, "started_shot": "cam"})
    }

    #[test]
    fn a_make_is_planned() {
        let none = HashSet::new();
        let id = || "Gen_123456".to_string();
        let p = plan(&json!({"model": "words", "prompt": "a road", "seconds": 5}), &facts(), &snap(), &none, id).unwrap();
        assert_eq!((p["name"].as_str(), p["service"].as_bool(), p["about_s"].as_f64(), p["offsite"].as_str()), (Some("Gen_123456"), Some(true), Some(40.0), Some("")));
        assert!(p["video"].is_null() && p["frame"].is_null() && p["missing"] == "");
        // From the record monitor's frame: named after the shot there, asked about first.
        let p = plan(&json!({"model": "frame", "prompt": "push in"}), &facts(), &snap(), &none, id).unwrap();
        assert_eq!(p["name"], "cam_Gen_v001");
        assert_eq!(p["started_from"], json!({"sequence": 7, "name": "Cut", "frame": 48, "timecode": "00:00:02:00"}));
        assert!(p["offsite"].as_str().unwrap().starts_with("This sends the record monitor's frame, a picture from your footage to V, outside this machine."));
        // A kept frame is the one it starts from; with the preference off nothing is asked.
        let mut quiet = snap();
        quiet["ask_offsite"] = false.into();
        let p = plan(&json!({"model": "frame", "start_frame_file": 12, "started_from": {"sequence": 7, "name": "Cut", "frame": 3, "timecode": "00:00:00:03"}}), &facts(), &quiet, &none, id).unwrap();
        assert_eq!((p["frame"]["file"].as_u64(), p["kept_frame"].as_bool(), p["offsite"].as_str()), (Some(12), Some(true), Some("")));
        // A video: the active monitor's marks, the record monitor's piece of the cut.
        let p = plan(&json!({"model": "edit", "prompt": "night"}), &facts(), &snap(), &none, id).unwrap();
        assert_eq!((p["video"]["sequence"].as_u64(), p["video"]["in_s"].as_f64(), p["video"]["dur_s"].as_f64(), p["seconds"].is_null()), (Some(7), Some(0.5), Some(3.0), true));
        assert_eq!(p["name"], "cam_Gen_v001");
        assert!(p["offsite"].as_str().unwrap().contains("3.0 seconds of your footage, picture only, no sound (Cut, the record monitor's marked piece of the cut)"));
        let p = plan(&json!({"model": "edit", "video_where": "source"}), &facts(), &snap(), &names(&["walk_gen_v001"]), id).unwrap();
        assert_eq!((p["video"]["clip"].as_u64(), p["video"]["dur_s"].as_f64(), p["name"].as_str()), (Some(9), Some(3.0), Some("walk_Gen_v002")));
        // Too short for the model, or no marks: said as missing, nothing refused.
        let mut short = snap();
        short["source"]["marks"] = json!([2 * FLICKS, FLICKS * 13 / 4]);
        let p = plan(&json!({"model": "edit", "video_where": "source"}), &facts(), &short, &none, id).unwrap();
        assert_eq!(p["missing"], "the marked range is 1.2 s; Edit needs 3 to 10 s of video: mark a longer piece");
        short["record"]["marks"] = json!([null, null]);
        assert_eq!(marked_monitor(&short), "source");
        let p = plan(&json!({"model": "edit", "video_where": "record"}), &facts(), &short, &none, id).unwrap();
        assert_eq!(p["missing"], "mark in and out on the record monitor round the piece of the cut to send");
        // A long range is cut to the most the model takes.
        let mut long = snap();
        long["source"]["marks"] = json!([null, null]);
        let p = plan(&json!({"model": "edit", "video_where": "source"}), &facts(), &long, &none, id).unwrap();
        assert_eq!((p["video"]["in_s"].as_f64(), p["video"]["out_s"].as_f64()), (Some(0.0), Some(10.0)));
        // This machine's: about how long, a frame only for a model that takes one.
        let p = plan(&json!({"model": "wan", "prompt": "fog", "seconds": 2, "from_frame": true}), &facts(), &snap(), &none, id).unwrap();
        assert_eq!((p["about_s"].as_f64(), p["frame"]["at"].as_i64(), p["started_from"]["frame"].as_i64(), p["offsite"].as_str()), (Some(157.0), Some(48), Some(48), Some("")));
        assert_eq!(plan(&json!({"model": "still", "prompt": "x"}), &facts(), &snap(), &none, id).unwrap()["about_s"], 75.0);
        assert!(plan(&json!({"model": "still", "from_frame": true}), &facts(), &snap(), &none, id).unwrap_err().to_string().contains("doesn't start from a frame"));
        assert!(plan(&json!({"model": "nothing"}), &facts(), &snap(), &none, id).unwrap_err().to_string().contains("no model nothing"));
    }

    #[test]
    fn a_made_file_is_delivered() {
        let made = Probed { width: 832, height: 480, rate: (24, 1), sound: true };
        let (args, ext, said) = deliver("/w/a (as made).mp4", &made, false, (1920, 1080), (24000, 1001), Some(2.0), "/w/a");
        assert_eq!(ext, "mkv");
        assert_eq!(said, "832x480 at 24 fps made, 1920x1080 at 23.976 fps delivered (retimed)");
        let line = args.join(" ");
        assert!(line.contains("setpts=N/(24000/1001)/TB,scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1,format=yuv444p10le"));
        assert!(line.contains("-frames:v 48 -c:v ffv1") && line.contains("-af atempo=0.999001 -c:a pcm_s24le -ar 48000") && line.ends_with("/w/a.mkv"));
        let (args, _, said) = deliver("a.mp4", &Probed { sound: false, rate: (30, 1), ..made }, false, (1280, 720), (24, 1), None, "a");
        assert!(said.ends_with("(converted)") && args.join(" ").contains("fps=24/1,scale") && !args.contains(&"-c:a".to_string()));
        let (args, ext, said) = deliver("a.png", &made, true, (1280, 720), (24, 1), None, "a");
        assert_eq!((ext, said.as_str(), args.last().map(String::as_str)), ("png", "832x480 made, 1280x720 delivered", Some("a.png")));
        assert_eq!(fps_text((25, 1)), "25 fps");
        let p = probed(&json!({"streams": [{"codec_type": "audio"}, {"codec_type": "video", "width": 1280, "height": 720, "r_frame_rate": "24000/1001", "nb_read_packets": "72"}]})).unwrap();
        assert_eq!((p.width, p.rate, p.sound), (1280, (24000, 1001), true));
    }

    #[test]
    fn a_clip_keeps_what_made_it() {
        let plan = json!({"service": true, "model": "fal_veo31", "for": {"sequence": 7, "name": "Cut", "size": [1920, 1080], "rate": [24000, 1001]},
                          "video": {"clip": 9, "name": "walk", "in_s": 2.0, "out_s": 5.0, "dur_s": 3.0, "where": "source", "media": "lib#3"}});
        let req = json!({"prompt": "rain", "seed": null});
        let out = json!({"vendor": "fal", "server": "https://queue.fal.run", "title": "Veo 3.1 · fal.ai", "endpoint": "fal-ai/veo3.1", "request_id": "r1", "seconds": 4,
                         "asked": {"duration": "4s", "sound_choice": "no_music"}});
        let p = props(&plan, &req, &out, Some(0.4), 12.34, "2026-10-30 14:05:09", "as made", "Gen_1");
        assert_eq!(p["gen.asked"], json!({"seconds": 4, "duration": "4s", "sound_choice": "no_music"}));
        assert_eq!(p["gen.recipe"]["asked"], json!({"prompt": "rain", "seconds": 4, "seed": null, "duration": "4s", "sound_choice": "no_music"}));
        assert_eq!((p["gen.cost_usd"].as_f64(), p["gen.where"].as_str(), p["gen.recipe"]["seconds_taken"].as_f64(), p["gen.name"].as_str()), (Some(0.4), Some("elsewhere"), Some(12.3), Some("Gen_1")));
        assert_eq!(p["gen.video_from"], json!({"clip": 9, "name": "walk", "in_s": 2.0, "out_s": 5.0, "dur_s": 3.0}));
        let local = props(&json!({"service": false, "model": "wan22_5b", "for": null}), &json!({}), &json!({"used": {"prompt": "fog", "seed": 7, "seconds": 2, "image": "/f.png"},
                          "server": "http://127.0.0.1:8188", "title": "Wan", "prompt_id": "p1", "licence": "Apache", "api_workflow": {"6": {}}}), None, 3.0, "now", "kept", "Gen_2");
        assert_eq!((local["gen.prompt"].as_str(), local["gen.seed"].as_i64(), &local["gen.asked"]), (Some("fog"), Some(7), &json!({"seconds": 2, "image": "/f.png"})));
        assert!(local.get("gen.cost_usd").is_none() && local["gen.recipe"]["api_workflow"].is_object() && local["gen.where"] == "local");
        // And gives them back as Generate takes them.
        let mut kept = p.clone();
        kept["gen.started_from"] = json!({"sequence": 7, "name": "Cut", "frame": 3, "timecode": "00:00:00:03", "file": 12});
        let r = recipe_of(&kept, &json!({"models": {"fal_veo31": {"title": "Veo 3.1 · fal.ai", "kind": "video", "service": true}}})).unwrap();
        assert_eq!((r["model"].as_str(), r["prompt"].as_str(), r["seconds"].as_i64(), r["sound"].as_str(), r["start_frame_file"].as_u64()), (Some("fal_veo31"), Some("rain"), Some(4), Some("no_music"), Some(12)));
        assert_eq!(r["started_from"], json!({"sequence": 7, "name": "Cut", "frame": 3, "timecode": "00:00:00:03"}));
        // Its title is the clip's name without its version; what made it is apart.
        kept["editbrain.name"] = json!("Capsule_v002");
        let r = recipe_of(&kept, &json!({"models": {"fal_veo31": {"title": "Veo 3.1 · fal.ai", "kind": "video", "service": true}}})).unwrap();
        assert_eq!((r["title"].as_str(), r["made_with"].as_str(), r["name"].as_str()), (Some("Capsule"), Some("Veo 3.1 · fal.ai"), Some("Capsule_v002")));
        assert!(recipe_of(&json!({"editbrain.name": "cam"}), &json!({})).is_none());
    }

    #[test]
    fn a_planes_mask() {
        let square = [(0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)];
        let m = quad_mask(8, 8, Some(&square));
        let row = |y: usize| m[y * 8..y * 8 + 8].to_vec();
        assert_eq!(row(1), vec![0; 8]);
        assert_eq!(row(2), vec![0, 0, 255, 255, 255, 255, 0, 0]);
        assert_eq!(row(5), row(2));
        assert_eq!(row(6), vec![0; 8]);
        assert!(quad_mask(4, 4, None).iter().all(|p| *p == 0));
        assert_eq!(inside_size(1920, 1080), (1280, 720));
        assert_eq!(inside_size(641, 359), (640, 360));
        let cs = corners(&json!([null, [[0, 0], [1, 0], [1, 1], [0, 1]]])).unwrap();
        assert!(cs[0].is_none() && cs[1].as_ref().unwrap().len() == 4);
        assert!(corners(&json!([[[0, 0]]])).is_err());
        // A plane moved half its width right: its corners with it.
        let moved = plane_corners(&[[0.0, 0.0], [0.5, 0.0], [0.5, 0.5], [0.0, 0.5]], &[1.0, 0.0, 0.25, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]);
        assert_eq!(moved, vec![[0.25, 0.0], [0.75, 0.0], [0.75, 0.5], [0.25, 0.5]]);
    }
}
