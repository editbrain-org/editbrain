//! The plugin host driven as the engine's chains drive it, with the test plugins
//! (crates/test-plugins, built by `cargo build --release`): skipped when they aren't built.
//! On Windows the same, but for LV2 (not hosted there yet): CLAP and VST3 as DLLs, the VST3
//! bundle's Contents\x86_64-win.

use std::path::PathBuf;

/// A library's file name here: libX.so (Linux), X.dll (Windows).
fn lib(name: &str) -> String {
    if cfg!(windows) { format!("{name}.dll") } else { format!("lib{name}.so") }
}

fn setup() -> Option<PathBuf> {
    let host = PathBuf::from(env!("CARGO_BIN_EXE_editbrain-plughost"));
    let so = host.parent()?.join(lib("editbrain_test_plugins"));
    if !so.exists() {
        eprintln!("skipped: {} isn't built", so.display());
        return None;
    }
    let dir = std::env::temp_dir().join(format!("eb-plughost-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join("clap")).ok()?;
    std::fs::copy(&so, dir.join("clap/editbrain-test.clap")).ok()?;
    // The LV2 test plugin: its Turtle, and the same library as its binary (Linux only).
    if cfg!(unix) {
        let bundle = dir.join("lv2/editbrain-test.lv2");
        std::fs::create_dir_all(&bundle).ok()?;
        for f in ["manifest.ttl", "gain.ttl"] {
            std::fs::copy(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../test-plugins/lv2").join(f), bundle.join(f)).ok()?;
        }
        std::fs::copy(&so, bundle.join("editbrain-test.so")).ok()?;
    }
    // The VST3 test plugin, in a bundle.
    let (os, ext) = if cfg!(windows) { ("win", "vst3") } else { ("linux", "so") };
    let v3 = dir.join(format!("vst3/editbrain-test.vst3/Contents/x86_64-{os}"));
    std::fs::create_dir_all(&v3).ok()?;
    std::fs::copy(host.parent()?.join(lib("editbrain_test_vst3")), v3.join(format!("editbrain-test.{ext}"))).ok()?;
    unsafe { std::env::set_var("EDITBRAIN_PLUGHOST", &host) };
    plugins::catalogue::init(&dir);
    plugins::catalogue::set_folders("clap", &[dir.join("clap").to_string_lossy().into_owned()]).ok()?;
    plugins::catalogue::set_folders("lv2", &[dir.join("lv2").to_string_lossy().into_owned()]).ok()?;
    plugins::catalogue::set_folders("vst3", &[dir.join("vst3").to_string_lossy().into_owned()]).ok()?;
    let got = plugins::catalogue::scan(false);
    let lv2 = if cfg!(unix) { got["by_format"]["lv2"].as_u64().unwrap() >= 1 } else { true };
    assert!(got["by_format"]["clap"].as_u64().unwrap() >= 3 && lv2 && got["by_format"]["vst3"].as_u64().unwrap() >= 1, "{got}");
    Some(dir)
}

fn sine(n: usize, f: f32) -> Vec<f32> {
    (0..n).map(|i| 0.5 * (std::f32::consts::TAU * f * i as f32 / 48000.0).sin()).collect()
}

#[test]
fn a_plugin_is_hosted_as_an_insert() {
    let Some(dir) = setup() else { return };
    let gain = "plugin:clap:editbrain.test.gain";
    // Bit-exact against the gain worked out here: +6 dB.
    let mut fx = plugins::create(gain, 48000.0, 2, "1/fx1").unwrap();
    assert!(fx.set_param("p0", 6.0));
    let (mut l, mut r) = (sine(4096, 440.0), sine(4096, 1000.0));
    let (l0, r0) = (l.clone(), r.clone());
    fx.process(&mut [&mut l, &mut r]);
    let g = 10f64.powf(6.0 / 20.0) as f32;
    assert!(l.iter().zip(&l0).all(|(a, b)| *a == b * g) && r.iter().zip(&r0).all(|(a, b)| *a == b * g), "+6 dB exactly");
    // Its state: the gain, kept and put back in a new instance.
    let st = fx.state();
    assert_eq!(st.len(), 8);
    let mut fx2 = plugins::create(gain, 48000.0, 2, "1/fx2").unwrap();
    assert!(fx2.set_state(&st));
    assert_eq!(fx2.param("p0"), Some(6.0), "the state's gain read back as the setting");
    // The same slot found again: no new process for a chain built again.
    let again = plugins::create(gain, 48000.0, 2, "1/fx1").unwrap();
    drop(again);
    // A stereo plugin on a mono chain: fed it on both sides, the two averaged.
    let mut mono = plugins::create(gain, 48000.0, 1, "2/fx1").unwrap();
    mono.set_param("p0", -6.0);
    let mut m = sine(1000, 300.0);
    let m0 = m.clone();
    mono.process(&mut [&mut m]);
    let h = 10f64.powf(-6.0 / 20.0) as f32;
    assert!(m.iter().zip(&m0).all(|(a, b)| (*a - b * h).abs() < 1e-7));
    // Latency said, and the sound that late.
    let mut d = plugins::create("plugin:clap:editbrain.test.delay", 48000.0, 2, "3/fx1").unwrap();
    assert_eq!(d.latency(), 100);
    let (mut a, mut b) = (sine(512, 440.0), sine(512, 440.0));
    let a0 = a.clone();
    d.process(&mut [&mut a, &mut b]);
    assert!(a[..100].iter().all(|s| *s == 0.0) && a[100..].iter().zip(&a0).all(|(x, y)| x == y));
    // A crash takes only its process: the sound let through, and it says it stopped.
    let mut c = plugins::create("plugin:clap:editbrain.test.crash", 48000.0, 2, "4/fx1").unwrap();
    let (mut a, mut b) = (sine(256, 440.0), sine(256, 440.0));
    let a0 = a.clone();
    c.process(&mut [&mut a, &mut b]);
    assert_eq!(a, a0);
    assert!(plugins::stopped("4/fx1").is_none());
    c.set_param("p0", 1.0);
    c.process(&mut [&mut a, &mut b]);
    assert_eq!(a, a0, "let through as it was");
    let why = plugins::stopped("4/fx1").expect("said to have stopped");
    assert!(why.contains("ended") || why.contains("signal") || why.contains("SIG"), "{why}");
    // Gone: the next block still lets the sound through; Reload starts it again.
    c.process(&mut [&mut a, &mut b]);
    plugins::reload("4/fx1");
    assert!(plugins::stopped("4/fx1").is_none());
    let mut c2 = plugins::create("plugin:clap:editbrain.test.crash", 48000.0, 2, "4/fx1").unwrap();
    c2.process(&mut [&mut a, &mut b]);
    assert!(plugins::stopped("4/fx1").is_none(), "started again");
    // Not on this machine: refused (the engine leaves it out, saying why).
    assert!(plugins::create("plugin:clap:nobody.nothing", 48000.0, 2, "5/fx1").is_err());
    // LV2 (Linux): the gain exact, a choice, its state (Turtle text) put back in another.
    #[cfg(unix)]
    {
    let lv2 = "plugin:lv2:urn:editbrain:test:lv2-gain";
    let mut fx = plugins::create(lv2, 48000.0, 2, "6/fx1").unwrap();
    assert!(fx.set_param("gain", -6.0) && fx.set_param("mode", 1.0));
    let (mut l, mut r) = (sine(2048, 440.0), sine(2048, 1000.0));
    let l0 = l.clone();
    fx.process(&mut [&mut l, &mut r]);
    let g = -(10f32.powf(-6.0 / 20.0));
    assert!(l.iter().zip(&l0).all(|(a, b)| (*a - b * g).abs() < 1e-7), "LV2 gain, inverted");
    let st = fx.state();
    assert!(String::from_utf8_lossy(&st).contains("gain"), "{}", String::from_utf8_lossy(&st));
    let mut fx2 = plugins::create(lv2, 48000.0, 1, "6/fx2").unwrap();
    assert!(fx2.set_state(&st));
    assert_eq!((fx2.param("gain"), fx2.param("mode")), (Some(-6.0), Some(1.0)), "the state read back as its settings");
    }
    // VST3: the gain (its setting is the gain itself) exact; its state into another.
    let v3 = "plugin:vst3:6E33225254224A00AA69301AF318797D";
    let mut fx = plugins::create(v3, 48000.0, 2, "7/fx1").unwrap();
    assert!(fx.set_param("p0", 0.25));
    let (mut l, mut r) = (sine(1024, 440.0), sine(1024, 1000.0));
    let l0 = l.clone();
    fx.process(&mut [&mut l, &mut r]);
    assert!(l.iter().zip(&l0).all(|(a, b)| *a == b * 0.25), "VST3 gain a quarter");
    let st = fx.state();
    assert!(st.starts_with(b"EBV3") && st.len() == 16, "{st:?}");
    let mut fx2 = plugins::create(v3, 48000.0, 2, "7/fx2").unwrap();
    assert!(fx2.set_state(&st));
    assert_eq!(fx2.param("p0"), Some(0.25), "the state read back as its setting");
    let (mut l, mut r) = (sine(512, 440.0), sine(512, 440.0));
    let l0 = l.clone();
    fx2.process(&mut [&mut l, &mut r]);
    assert!(l.iter().zip(&l0).all(|(a, b)| *a == b * 0.25), "heard from the state");
    let _ = std::fs::remove_dir_all(dir);
}
