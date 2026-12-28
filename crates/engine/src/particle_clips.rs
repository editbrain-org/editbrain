//! Particle clips beyond drawing (docs/tracking-particles-spec.md): the looks a clip
//! starts from (the built-in ones and the person's own), a clip given another look or a
//! sprite, a look kept, and what a bake is called and says of itself. The engine draws
//! a clip's document (crates/particles); particle_glue.rs makes the edits.

use text::{tx, tx_later};
use std::path::Path;

use anyhow::{Result, anyhow, ensure};
use serde_json::{Value, json};

/// The built-in looks in the order they are offered, each with its title; the last four
/// are drawn from a sound (the music looks).
pub const LOOKS: [(&str, &str); 11] = [
    ("snow", tx_later!("Snow")),
    ("rain", tx_later!("Rain")),
    ("sparks", tx_later!("Sparks")),
    ("embers", tx_later!("Embers")),
    ("lights", tx_later!("Lights")),
    ("dust", tx_later!("Dust")),
    ("muzzle_flash", tx_later!("Muzzle flash")),
    ("burst", tx_later!("Burst (music)")),
    ("ring", tx_later!("Ring (music)")),
    ("flow", tx_later!("Flow (music)")),
    ("drift", tx_later!("Drift (music)")),
];
pub const MUSIC: [&str; 4] = ["burst", "ring", "flow", "drift"];
/// A look of the person's own is named "mine:<name>", kept as "<name>.json" in the
/// configuration folder's particle_looks.
pub const MINE: &str = "mine:";
pub const LOOKS_FOLDER: &str = "particle_looks";
/// A clip's frames when its document says none.
pub const FRAMES: i64 = 240;
/// How a bake is written: what each is, as the person is asked.
pub const FORMS: [(&str, &str); 2] = [("prores", "ProRes 4444 with its alpha (one file, for editbrain)"), ("dnxhr", "DNxHR and a DNxHR matte (two files, for other editors)")];
/// The bin baked clips go in, and what a baked clip keeps of where it came from.
pub const BAKED_BIN: &str = "Baked";
pub const RECIPE_PROP: &str = "bake.recipe";
pub const FROM_PROP: &str = "bake.from";

/// A look's title: a built-in one's in the engine's language, or a saved one's name.
pub fn title(look: &str) -> Option<String> {
    match look.strip_prefix(MINE) {
        Some(name) => Some(name.to_string()),
        None => LOOKS.iter().find(|(k, _)| *k == look).map(|(_, t)| text::tr(t)),
    }
}

/// The looks saved in `folder`: (name, document), by name.
pub fn saved(folder: &Path) -> Vec<(String, Value)> {
    let mut files: Vec<String> = std::fs::read_dir(folder).into_iter().flatten().flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json")).collect();
    files.sort();
    files
        .into_iter()
        .filter_map(|file| {
            let doc = serde_json::from_str::<Value>(&std::fs::read_to_string(folder.join(&file)).ok()?).ok().filter(Value::is_object)?;
            Some((file.trim_end_matches(".json").to_string(), doc))
        })
        .collect()
}

/// The looks there are: [{"name", "title", "music", "mine"}], built-in then saved.
pub fn list(folder: &Path) -> Value {
    let built = LOOKS.iter().map(|(k, t)| json!({"name": k, "title": text::tr(t), "music": MUSIC.contains(k), "mine": false}));
    let mine = saved(folder).into_iter().map(|(n, d)| json!({"name": format!("{MINE}{n}"), "title": n, "music": d["music"].as_str().is_some_and(|m| MUSIC.contains(&m)), "mine": true}));
    built.chain(mine).collect()
}

/// A look's document, `frames` long and thrown by `seed`: a built-in one, or a saved
/// one ("mine:<name>") read from `folder`.
pub fn look_doc(look: &str, frames: i64, seed: i64, folder: &Path) -> Result<Value> {
    let mut doc = match look.strip_prefix(MINE) {
        Some(name) => {
            ensure!(!name.is_empty() && ingest::names::check(name).is_none(), tx!("no saved look {look:?}"));
            std::fs::read_to_string(folder.join(format!("{name}.json"))).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()).filter(Value::is_object).ok_or_else(|| anyhow!(tx!("no saved look {look:?}")))?
        }
        None => particles::look(look).filter(|_| LOOKS.iter().any(|(k, _)| *k == look)).ok_or_else(|| anyhow!(tx!("no look {look:?}: {looks}", looks = LOOKS.map(|(k, _)| k).join(", "))))?,
    };
    doc["look"] = look.into();
    doc["seed"] = seed.into();
    doc["frames"] = frames.into();
    Ok(doc)
}

/// `doc` given the look `new` (look_doc's, of `doc`'s length and seed): its settings the
/// look's, where its particles come from kept if placed or tracked, and its bursts for
/// a muzzle flash.
pub fn with_look(doc: &Value, mut new: Value) -> Value {
    let emitter = &doc["emitter"];
    if matches!(emitter["kind"].as_str(), Some("point" | "line" | "track")) {
        new["emitter"] = emitter.clone();
    }
    if new["look"] == "muzzle_flash" && doc["bursts"].as_array().is_some_and(|b| !b.is_empty()) {
        new["bursts"] = doc["bursts"].clone();
    }
    new
}

/// `doc` as a look called `name`: how it looks, not where or when (its sound, bursts,
/// length and performed controls left out, a tracked emitter a point in the middle).
pub fn as_look(doc: &Value, name: &str) -> Value {
    let mut keep = doc.clone();
    if let Some(m) = keep.as_object_mut() {
        for k in ["sound", "bursts", "frames", "keys"] {
            m.remove(k);
        }
    }
    if keep["emitter"]["kind"] == "track" {
        keep["emitter"] = json!({"kind": "point", "x": 0.5, "y": 0.5});
    }
    keep["look"] = format!("{MINE}{name}").into();
    keep
}

/// `doc` drawn as `sprite` says: None for soft dots, else the sprite's settings laid
/// over those it has (its spin and tint kept), `drop` taken out of them. A picture
/// needs room to be seen: particles smaller than a hundredth of the frame are made larger.
pub fn with_sprite(doc: &mut Value, sprite: Option<Value>, drop: &[&str]) {
    let Some(m) = doc.as_object_mut() else { return };
    let Some(set) = sprite else {
        m.remove("sprite");
        return;
    };
    let mut now = m.get("sprite").filter(|s| s.is_object()).cloned().unwrap_or_else(|| json!({}));
    for (k, v) in set.as_object().into_iter().flatten() {
        now[k.as_str()] = v.clone();
    }
    for k in drop {
        now.as_object_mut().expect("an object").remove(*k);
    }
    m.insert("sprite".into(), now);
    let largest = match m.get("size") {
        Some(Value::Array(a)) => a.last().and_then(Value::as_f64).unwrap_or(0.0),
        Some(v) => v.as_f64().unwrap_or(0.0),
        None => 0.0,
    };
    if largest < 0.01 {
        m.insert("size".into(), json!([0.02, 0.04]));
    }
}

/// `doc` with what was heard under it: `rows` (particle_sound's) by the clip's own
/// frame, its first frame in the cut being `source_in`.
pub fn with_sound(doc: &mut Value, source: &str, source_in: usize, rows: Vec<Vec<f64>>) {
    let blank = vec![0.0; rows.first().map_or(0, Vec::len)];
    let frames: Vec<Vec<f64>> = std::iter::repeat_n(blank, source_in).chain(rows).collect();
    doc["sound"] = json!({"source": source, "frames": frames});
}

/// (frames listened, beats among them) of a document's sound.
pub fn heard(doc: &Value) -> (usize, usize) {
    let rows = doc["sound"]["frames"].as_array().map(Vec::as_slice).unwrap_or_default();
    (rows.len(), rows.iter().filter(|r| r[4].as_f64().is_some_and(|b| b >= 0.999)).count())
}

/// The first of "<stem>", "<stem> 2"... that `taken` does not have.
pub fn free_name(stem: &str, taken: &dyn Fn(&str) -> bool) -> String {
    let mut made = stem.to_string();
    let mut n = 2;
    while taken(&made) {
        made = format!("{stem} {n}");
        n += 1;
    }
    made
}

/// What a bake says of itself beside its files: the document, and how it was baked.
pub fn recipe(doc: &Value, form: &str, size: (u32, u32), rate: (i32, i32), frames: i64, picture: &str, matte: Option<&str>) -> Value {
    json!({"particles": doc, "baked": {"form": form, "size": [size.0, size.1], "fps": [rate.0, rate.1], "frames": frames, "picture": picture, "matte": matte}})
}

/// Premultiplied 8-bit RGBA as a picture over black (RGB) and its matte (gray).
pub fn over_black(rgba: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let (mut rgb, mut matte) = (Vec::with_capacity(rgba.len() / 4 * 3), Vec::with_capacity(rgba.len() / 4));
    for px in rgba.chunks_exact(4) {
        rgb.extend_from_slice(&px[..3]);
        matte.push(px[3]);
    }
    (rgb, matte)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder(tag: &str) -> std::path::PathBuf {
        let d = std::env::temp_dir().join(format!("editbrain-particle-looks-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn looks_and_their_documents() {
        let dir = folder("docs");
        for (k, _) in LOOKS {
            let d = look_doc(k, 120, 7, &dir).unwrap();
            assert_eq!((d["look"].as_str(), d["frames"].as_i64(), d["seed"].as_i64()), (Some(k), Some(120), Some(7)));
            assert_eq!(MUSIC.contains(&k), d["music"].is_string(), "{k}");
        }
        assert!(look_doc("nope", 1, 1, &dir).unwrap_err().to_string().contains("snow, rain"));
        assert!(look_doc("mine:none", 1, 1, &dir).is_err() && look_doc("mine:../x", 1, 1, &dir).is_err() && look_doc("mine:", 1, 1, &dir).is_err());
        assert_eq!(title("muzzle_flash").as_deref(), Some("Muzzle flash"));
        assert_eq!(title("mine:Fog").as_deref(), Some("Fog"));
        assert_eq!(title("nope"), None);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn another_look_keeps_where_they_come_from() {
        let dir = folder("with");
        let mut snow = look_doc("snow", 96, 3, &dir).unwrap();
        snow["emitter"] = json!({"kind": "track", "track": 9, "map": [0, 1]});
        snow["bursts"] = json!([[4, 120]]);
        snow["sound"] = json!({"frames": [[0.0]]});
        let sparks = with_look(&snow, look_doc("sparks", 96, 3, &dir).unwrap());
        assert_eq!(sparks["emitter"], snow["emitter"]);
        assert!(sparks["look"] == "sparks" && sparks["frames"] == 96 && sparks["seed"] == 3 && sparks.get("bursts").is_none() && sparks.get("sound").is_none());
        let flash = with_look(&snow, look_doc("muzzle_flash", 96, 3, &dir).unwrap());
        assert_eq!(flash["bursts"], json!([[4, 120]]));
        // One that comes from the whole frame takes the look's own place.
        let mut rain = look_doc("rain", 96, 3, &dir).unwrap();
        rain["emitter"] = json!({"kind": "above"});
        assert_eq!(with_look(&rain, look_doc("sparks", 96, 3, &dir).unwrap())["emitter"], look_doc("sparks", 96, 3, &dir).unwrap()["emitter"]);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn a_look_kept_listed_and_read_back() {
        let dir = folder("kept");
        let mut d = look_doc("snow", 96, 3, &dir).unwrap();
        d["emitter"] = json!({"kind": "track", "track": 9});
        d["sound"] = json!({"frames": []});
        d["keys"] = json!({"rate": []});
        d["bursts"] = json!([[1, 2]]);
        d["sprite"] = json!({"kind": "flake"});
        let look = as_look(&d, "Fog");
        assert!(["sound", "keys", "bursts", "frames"].iter().all(|k| look.get(k).is_none()));
        assert!(look["look"] == "mine:Fog" && look["emitter"] == json!({"kind": "point", "x": 0.5, "y": 0.5}) && look["sprite"]["kind"] == "flake");
        std::fs::write(dir.join("Fog.json"), look.to_string()).unwrap();
        std::fs::write(dir.join("Broken.json"), "{").unwrap();
        std::fs::write(dir.join("notes.txt"), "x").unwrap();
        let all = list(&dir);
        let rows = all.as_array().unwrap();
        assert_eq!(rows.len(), LOOKS.len() + 1);
        assert_eq!(rows[0], json!({"name": "snow", "title": "Snow", "music": false, "mine": false}));
        assert_eq!(rows[7]["music"], true);
        assert_eq!(rows[11], json!({"name": "mine:Fog", "title": "Fog", "music": false, "mine": true}));
        let back = look_doc("mine:Fog", 48, 5, &dir).unwrap();
        assert!(back["look"] == "mine:Fog" && back["frames"] == 48 && back["seed"] == 5 && back["sprite"]["kind"] == "flake");
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn sprites_set() {
        let mut d = json!({"size": [0.002, 0.004], "sprite": {"kind": "file", "src": "/a.png", "spin": [1, 3], "tint": false}});
        with_sprite(&mut d, Some(json!({"kind": "flake"})), &["frames", "src"]);
        assert_eq!(d, json!({"size": [0.02, 0.04], "sprite": {"kind": "flake", "spin": [1, 3], "tint": false}}));
        with_sprite(&mut d, Some(json!({"kind": "file", "frames": ["/f1.png"], "fps": 24.0, "from": "/c.mov"})), &[]);
        assert!(d["sprite"]["frames"] == json!(["/f1.png"]) && d["sprite"]["spin"] == json!([1, 3]));
        with_sprite(&mut d, None, &[]);
        assert_eq!(d, json!({"size": [0.02, 0.04]}));
        let mut big = json!({"size": 0.05});
        with_sprite(&mut big, Some(json!({"kind": "star"})), &[]);
        assert_eq!(big["size"], 0.05);
    }

    #[test]
    fn sound_kept_by_the_clips_own_frame() {
        let mut d = json!({"look": "burst"});
        with_sound(&mut d, "heard", 2, vec![vec![0.5, 0.1, 0.0, 0.0, 1.0], vec![0.2, 0.0, 0.0, 0.0, 0.5]]);
        assert_eq!(d["sound"], json!({"source": "heard", "frames": [[0.0, 0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0, 0.0], [0.5, 0.1, 0.0, 0.0, 1.0], [0.2, 0.0, 0.0, 0.0, 0.5]]}));
        assert_eq!(heard(&d), (4, 1));
        assert_eq!(heard(&json!({})), (0, 0));
    }

    #[test]
    fn bakes_named_and_described() {
        let taken = ["Snow baked", "Snow baked 2"];
        assert_eq!(free_name("Snow baked", &|n| taken.contains(&n)), "Snow baked 3");
        assert_eq!(free_name("Rain baked", &|n| taken.contains(&n)), "Rain baked");
        let r = recipe(&json!({"look": "snow"}), "dnxhr", (1920, 1080), (24000, 1001), 240, "Snow baked.mov", Some("Snow baked matte.mov"));
        assert_eq!(r, json!({"particles": {"look": "snow"}, "baked": {"form": "dnxhr", "size": [1920, 1080], "fps": [24000, 1001], "frames": 240, "picture": "Snow baked.mov", "matte": "Snow baked matte.mov"}}));
        assert_eq!(over_black(&[10, 20, 30, 40, 1, 2, 3, 255]), (vec![10, 20, 30, 1, 2, 3], vec![40, 255]));
    }
}
