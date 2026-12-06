//! The host with its own test plugin (test-plugin/eb_test.c): probed, loaded, a frame
//! rendered with its settings, a failure said, all through the process as the engine
//! speaks to it.

use std::io::{Read, Write};
use std::process::{Child, Command, Stdio};

use serde_json::{Value as Json, json};

struct Host {
    child: Child,
}

impl Host {
    fn start() -> Host {
        let child = Command::new(env!("CARGO_BIN_EXE_editbrain-ofxhost")).current_dir(env!("CARGO_TARGET_TMPDIR")).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit()).spawn().unwrap();
        Host { child }
    }

    fn send(&mut self, tag: u8, body: &[u8]) {
        let w = self.child.stdin.as_mut().unwrap();
        w.write_all(&[tag]).unwrap();
        w.write_all(&(body.len() as u64).to_le_bytes()).unwrap();
        w.write_all(body).unwrap();
        w.flush().unwrap();
    }

    fn recv(&mut self) -> (u8, Vec<u8>) {
        let r = self.child.stdout.as_mut().unwrap();
        let mut head = [0u8; 9];
        r.read_exact(&mut head).unwrap();
        let mut body = vec![0u8; u64::from_le_bytes(head[1..].try_into().unwrap()) as usize];
        r.read_exact(&mut body).unwrap();
        (head[0], body)
    }

    fn ask(&mut self, req: Json, picture: Option<&[f32]>) -> (Json, Option<Vec<f32>>) {
        self.send(b'J', req.to_string().as_bytes());
        if let Some(px) = picture {
            let bytes: Vec<u8> = px.iter().flat_map(|v| v.to_le_bytes()).collect();
            self.send(b'F', &bytes);
        }
        let (tag, body) = self.recv();
        assert_eq!(tag, b'J');
        let reply: Json = serde_json::from_slice(&body).unwrap();
        let made = (reply["ok"] == true && req["op"] == "render").then(|| {
            let (tag, body) = self.recv();
            assert_eq!(tag, b'F');
            body.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect()
        });
        (reply, made)
    }
}

impl Drop for Host {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[test]
fn a_plugin_is_probed_loaded_and_renders_with_its_settings() {
    let plugin = env!("EB_TEST_OFX");
    if plugin.is_empty() {
        eprintln!("no C compiler made the test plugin: skipped");
        return;
    }
    let mut h = Host::start();
    let (r, _) = h.ask(json!({"op": "probe", "path": plugin}), None);
    assert_eq!(r["ok"], true, "{r}");
    let p = &r["plugins"][0];
    assert_eq!((p["id"].as_str(), p["label"].as_str(), p["group"].as_str(), p["context"].as_str(), p["usable"].as_bool()), (Some("com.editbrain.test.filter"), Some("Editbrain Test"), Some("Test"), Some("filter"), Some(true)), "{p}");
    let params = p["params"].as_array().unwrap();
    let by = |name: &str| params.iter().find(|q| q["name"] == name).unwrap_or_else(|| panic!("no {name}"));
    assert_eq!((by("gain")["kind"].as_str(), by("gain")["default"].as_f64(), by("gain")["min"].as_f64(), by("gain")["max"].as_f64()), (Some("double"), Some(1.0), Some(0.0), Some(2.0)), "the range it shows");
    assert_eq!(by("gain")["hint"], "Every color times this");
    assert_eq!((by("invert")["kind"].as_str(), by("tint")["kind"].as_str(), by("tint")["count"].as_u64(), by("tint")["default"].clone()), (Some("boolean"), Some("rgb"), Some(3), json!([1.0, 1.0, 1.0])));
    assert_eq!(by("mode")["choices"], json!(["As it is", "Mirrored"]));
    assert_eq!((by("note")["kind"].as_str(), by("note")["default"].as_str(), by("shift")["count"].as_u64(), by("shift")["min"].clone()), (Some("string"), Some("none"), Some(2), Json::Null));

    // A 4 by 3 picture, each pixel its own color, rows from the top.
    let (w, hgt) = (4usize, 3usize);
    let src: Vec<f32> = (0..w * hgt).flat_map(|i| [i as f32 / 12.0, (i % w) as f32 / 4.0, (i / w) as f32 / 3.0, 1.0]).collect();
    let (r, _) = h.ask(json!({"op": "load", "path": plugin, "id": "com.editbrain.test.filter", "width": w, "height": hgt, "rate": 24.0, "frames": 48}), None);
    assert_eq!(r["ok"], true, "{r}");
    let (r, out) = h.ask(json!({"op": "render", "time": 3.0, "values": {}, "source": true}), Some(&src));
    assert_eq!(r["ok"], true, "{r}");
    assert_eq!(out.unwrap(), src, "at its defaults the picture is the source's, the right way up");

    let (r, out) = h.ask(json!({"op": "render", "time": 4.0, "values": {"gain": 0.5, "invert": true, "tint": [1.0, 0.5, 2.0], "mode": 1}, "source": true}), Some(&src));
    assert_eq!(r["ok"], true, "{r}");
    let out = out.unwrap();
    for y in 0..hgt {
        for x in 0..w {
            let from = (y * w + (w - 1 - x)) * 4;
            let at = (y * w + x) * 4;
            for (c, tint) in [1.0f32, 0.5, 2.0].into_iter().enumerate() {
                let want = (1.0 - src[from + c]) * 0.5 * tint;
                assert!((out[at + c] - want).abs() < 1e-6, "pixel {x},{y} channel {c}: {} for {want}", out[at + c]);
            }
            assert_eq!(out[at + 3], 1.0);
        }
    }
    // Settings stay as set; a whole-number pair moves the picture, up being up.
    let (r, out) = h.ask(json!({"op": "render", "time": 5.0, "values": {"gain": 1.0, "invert": false, "tint": [1.0, 1.0, 1.0], "mode": 0, "shift": [1, 1]}, "source": true}), Some(&src));
    assert_eq!(r["ok"], true, "{r}");
    let out = out.unwrap();
    assert_eq!(&out[(0 * w + 1) * 4..(0 * w + 1) * 4 + 4], &src[(1 * w + 0) * 4..(1 * w + 0) * 4 + 4], "one right and one up: the top row holds the row below's");
    assert_eq!(&out[(2 * w) * 4..(2 * w) * 4 + 4], &[0.0; 4], "what came from outside the picture is clear");

    // What it says when it fails; a setting it has not; then it still renders.
    let (r, out) = h.ask(json!({"op": "render", "time": 6.0, "values": {"note": "fail"}, "source": true}), Some(&src));
    assert!(r["ok"] == false && out.is_none() && r["error"].as_str().unwrap().contains("asked to fail"), "{r}");
    let (r, _) = h.ask(json!({"op": "render", "time": 6.0, "values": {"nonesuch": 1}, "source": true}), Some(&src));
    assert!(r["ok"] == false && r["error"].as_str().unwrap().contains("nonesuch"), "{r}");
    let (r, _) = h.ask(json!({"op": "render", "time": 6.0, "values": {"gain": "much"}, "source": true}), Some(&src));
    assert!(r["ok"] == false && r["error"].as_str().unwrap().contains("a number"), "{r}");
    let (r, out) = h.ask(json!({"op": "render", "time": 7.0, "values": {"note": "fine", "shift": [0, 0]}, "source": true}), Some(&src));
    assert!(r["ok"] == true && out.unwrap() == src, "{r}");

    let (r, _) = h.ask(json!({"op": "probe", "path": "/nonesuch.ofx"}), None);
    assert!(r["ok"] == false && r["error"].as_str().unwrap().contains("could not be loaded"), "{r}");
    let (r, _) = h.ask(json!({"op": "quit"}), None);
    assert_eq!(r["ok"], true);
}

#[test]
fn a_plugin_that_takes_a_second_picture_is_given_it() {
    let plugin = env!("EB_TEST_OFX");
    if plugin.is_empty() {
        eprintln!("no C compiler made the test plugin: skipped");
        return;
    }
    let mut h = Host::start();
    let (r, _) = h.ask(json!({"op": "probe", "path": plugin}), None);
    let p = r["plugins"].as_array().unwrap().iter().find(|p| p["id"] == "com.editbrain.test.mix").expect("the mix plugin listed").clone();
    assert!(p["usable"] == true && p["second"] == "B" && p["context"] == "general", "{p}");
    let one = r["plugins"].as_array().unwrap().iter().find(|p| p["id"] == "com.editbrain.test.filter").unwrap();
    assert_eq!(one["second"], "", "a plugin of one picture names no second");

    let (w, hgt) = (8usize, 4usize);
    let (r, _) = h.ask(json!({"op": "load", "path": plugin, "id": "com.editbrain.test.mix", "width": w, "height": hgt, "rate": 24.0, "frames": 10.0}), None);
    assert_eq!(r["ok"], true, "{r}");
    // The source's rows count up from the top, the second picture's down: a flipped
    // or swapped picture shows.
    let src: Vec<f32> = (0..w * hgt * 4).map(|i| (i / (w * 4)) as f32).collect();
    let under: Vec<f32> = (0..w * hgt * 4).map(|i| 10.0 - (i / (w * 4)) as f32 * 2.0).collect();
    let both = |h: &mut Host, mix: f64, with_under: bool| {
        h.send(b'J', json!({"op": "render", "time": 0.0, "values": {"mix": mix}, "source": true, "under": with_under}).to_string().as_bytes());
        for px in [Some(&src), with_under.then_some(&under)].into_iter().flatten() {
            let bytes: Vec<u8> = px.iter().flat_map(|v| v.to_le_bytes()).collect();
            h.send(b'F', &bytes);
        }
        let (tag, body) = h.recv();
        assert_eq!(tag, b'J');
        let reply: Json = serde_json::from_slice(&body).unwrap();
        assert_eq!(reply["ok"], true, "{reply}");
        let (tag, body) = h.recv();
        assert_eq!(tag, b'F');
        body.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect::<Vec<f32>>()
    };
    let half = both(&mut h, 0.5, true);
    let want: Vec<f32> = src.iter().zip(&under).map(|(a, b)| a * 0.5 + b * 0.5).collect();
    assert_eq!(half, want, "half of each, row for row");
    let quarter = both(&mut h, 0.25, true);
    assert_eq!(quarter[0], src[0] * 0.75 + under[0] * 0.25);
    assert_eq!(both(&mut h, 0.0, true), src, "all source: the source untouched");
    assert_eq!(both(&mut h, 1.0, true), under, "all second: the second picture untouched");
    // None given: a transparent picture stands in.
    let alone = both(&mut h, 0.5, false);
    assert_eq!(alone, src.iter().map(|a| a * 0.5).collect::<Vec<f32>>());
}
