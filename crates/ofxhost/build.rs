//! The OpenFX names from the standard's own headers (openfx/include, BSD 3-Clause) as
//! Rust constants; the C part of the host (the calls the standard declares with a
//! variable number of arguments, which Rust cannot define); and the host's test plugin.

use std::collections::BTreeMap;
use std::path::PathBuf;

fn main() {
    let out = PathBuf::from(std::env::var("OUT_DIR").unwrap());
    let include = PathBuf::from("openfx/include");
    println!("cargo:rerun-if-changed=openfx/include");
    println!("cargo:rerun-if-changed=src/shim.c");
    println!("cargo:rerun-if-changed=test-plugin/eb_test.c");

    // #define kOfxName "text" in every header, each name once.
    let mut names: BTreeMap<String, String> = BTreeMap::new();
    for entry in std::fs::read_dir(&include).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().is_none_or(|e| e != "h") {
            continue;
        }
        for line in std::fs::read_to_string(&path).unwrap().lines() {
            let mut words = line.split_whitespace();
            if words.next() != Some("#define") {
                continue;
            }
            let Some(name) = words.next().filter(|n| n.starts_with("kOfx") && n.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')) else { continue };
            let rest = line[line.find(name).unwrap() + name.len()..].trim();
            if let Some(text) = rest.strip_prefix('"').and_then(|r| r.split('"').next()) {
                names.entry(name.to_string()).or_insert_with(|| text.to_string());
            }
        }
    }
    let mut code = String::from("// Made by build.rs from openfx/include.\n");
    for (name, text) in &names {
        code.push_str(&format!("pub const {name}: &std::ffi::CStr = c\"{text}\";\n"));
    }
    std::fs::write(out.join("names.rs"), code).unwrap();

    cc::Build::new().file("src/shim.c").include(&include).warnings(true).compile("ebofxshim");

    // The test plugin, a shared library as a plugin is (tests/host.rs loads it).
    let test = out.join("eb_test.ofx");
    let compiler = cc::Build::new().include(&include).get_compiler();
    let mut cmd = compiler.to_command();
    if compiler.is_like_msvc() {
        // cl: a DLL (/LD), its object file beside it in OUT_DIR, not in the crate's folder.
        let flag = |f: &str, p: &std::path::Path| {
            let mut a = std::ffi::OsString::from(f);
            a.push(p);
            a
        };
        cmd.args(["/nologo", "/LD", "/O1"]).arg(flag("/Fe:", &test)).arg(flag("/Fo:", &out.join("eb_test.obj")));
        cmd.arg("test-plugin/eb_test.c").arg(flag("/I", &include));
    } else {
        cmd.args(["-shared", "-fPIC", "-O1", "-o"]).arg(&test).arg("test-plugin/eb_test.c").arg("-I").arg(&include).arg("-lm");
    }
    let built = cmd.status().map(|s| s.success()).unwrap_or(false);
    // And as a bundle in a folder of its own beside the programs (target/<profile>/
    // ofx-test), for the engine's check to scan. The profile folder is the one holding
    // `build`, however deep cargo puts this script's own folder under it.
    if built && let Some(profile) = out.ancestors().find(|a| a.file_name().is_some_and(|n| n == "build")).and_then(|b| b.parent()) {
        let system = if cfg!(windows) { "Win64" } else if cfg!(target_os = "macos") { "MacOS" } else if cfg!(target_arch = "aarch64") { "Linux-aarch64" } else { "Linux-x86-64" };
        let dir = profile.join("ofx-test").join("eb_test.ofx.bundle").join("Contents").join(system);
        if std::fs::create_dir_all(&dir).is_ok() {
            let _ = std::fs::copy(&test, dir.join("eb_test.ofx"));
        }
    }
    println!("cargo:rustc-env=EB_TEST_OFX={}", if built { test.display().to_string() } else { String::new() });
}
