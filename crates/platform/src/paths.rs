//! The folders editbrain keeps things in, as each system has them.
//!
//! Linux (and other Unix but macOS) follows the XDG base directories: `$XDG_CONFIG_HOME`
//! else `~/.config`, `$XDG_DATA_HOME` else `~/.local/share`, `$XDG_CACHE_HOME` else
//! `~/.cache`, `$XDG_RUNTIME_DIR` else the temporary folder. An XDG variable that is empty
//! or not an absolute path is ignored, as the specification says. macOS uses
//! `~/Library/Application Support` and `~/Library/Caches`; Windows `%APPDATA%` and
//! `%LOCALAPPDATA%`. Each is the base: callers add "editbrain" (or what they keep).

use std::path::PathBuf;

/// The user's home folder (`$HOME`, or `%USERPROFILE%` on Windows); empty if not known.
pub fn home() -> PathBuf {
    let var = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    std::env::var_os(var).map(PathBuf::from).unwrap_or_default()
}

fn xdg(var: &str) -> Option<PathBuf> {
    std::env::var_os(var).map(PathBuf::from).filter(|p| p.is_absolute())
}

#[cfg(windows)]
fn windows(var: &str) -> PathBuf {
    std::env::var_os(var).map(PathBuf::from).filter(|p| p.is_absolute()).unwrap_or_else(std::env::temp_dir)
}

/// Where settings are kept.
pub fn config_home() -> PathBuf {
    #[cfg(windows)]
    return windows("APPDATA");
    #[cfg(target_os = "macos")]
    return xdg("XDG_CONFIG_HOME").unwrap_or_else(|| home().join("Library/Application Support"));
    #[cfg(not(any(windows, target_os = "macos")))]
    return xdg("XDG_CONFIG_HOME").unwrap_or_else(|| home().join(".config"));
}

/// Where data that isn't settings is kept (the tools' environments, the Trash on Linux).
pub fn data_home() -> PathBuf {
    #[cfg(windows)]
    return windows("LOCALAPPDATA");
    #[cfg(target_os = "macos")]
    return xdg("XDG_DATA_HOME").unwrap_or_else(|| home().join("Library/Application Support"));
    #[cfg(not(any(windows, target_os = "macos")))]
    return xdg("XDG_DATA_HOME").unwrap_or_else(|| home().join(".local/share"));
}

/// Where what can be made again is kept.
pub fn cache_home() -> PathBuf {
    #[cfg(windows)]
    return windows("LOCALAPPDATA");
    #[cfg(target_os = "macos")]
    return xdg("XDG_CACHE_HOME").unwrap_or_else(|| home().join("Library/Caches"));
    #[cfg(not(any(windows, target_os = "macos")))]
    return xdg("XDG_CACHE_HOME").unwrap_or_else(|| home().join(".cache"));
}

/// Where this login's sockets and other files that go when it ends are kept.
pub fn runtime_dir() -> PathBuf {
    xdg("XDG_RUNTIME_DIR").unwrap_or_else(std::env::temp_dir)
}

/// A Python environment's interpreter in folder `venv` (`bin/python`, or
/// `Scripts\python.exe` on Windows).
pub fn venv_python(venv: &std::path::Path) -> PathBuf {
    if cfg!(windows) { venv.join("Scripts").join("python.exe") } else { venv.join("bin").join("python") }
}

/// This copy of editbrain's own Python, in its folder `home`: a checkout's `.venv`, else
/// an installed release's `runtime` (docs/releases.md), which has the same packages. The
/// workers the engine runs with it are those that need nothing more (the PDF reader, the
/// services' and the title scripts' workers); a tool with an environment of its own
/// (faces, transcription) is found in that. Where neither is there, the checkout's, so
/// what is missing is said by the name people know.
pub fn own_python(home: &std::path::Path) -> PathBuf {
    let venv = venv_python(&home.join(".venv"));
    let runtime = if cfg!(windows) { home.join("runtime").join("python.exe") } else { home.join("runtime").join("bin").join("python") };
    if !venv.exists() && runtime.exists() { runtime } else { venv }
}

/// `path` made absolute with every link followed (std's canonicalize), and on Windows
/// without the verbatim prefix std gives there (`\\?\C:\x` as `C:\x`, `\\?\UNC\host\share`
/// as `\\host\share`), the form people, settings and the other paths here are written in.
/// In a verbatim path `/` is no separator, so a path kept with `/` (Linux's) joined to one
/// would name nothing. Linux's is std's own.
pub fn canonical(path: &std::path::Path) -> std::io::Result<PathBuf> {
    let c = std::fs::canonicalize(path)?;
    #[cfg(windows)]
    return Ok(plain(c));
    #[cfg(not(windows))]
    Ok(c)
}

/// A verbatim Windows path as an ordinary one, where it can be written so; others as given.
#[cfg(windows)]
pub fn plain(p: PathBuf) -> PathBuf {
    let s = p.as_os_str().to_string_lossy();
    if let Some(rest) = s.strip_prefix(r"\\?\UNC\") {
        return PathBuf::from(format!(r"\\{rest}"));
    }
    if let Some(rest) = s.strip_prefix(r"\\?\")
        && rest.as_bytes().get(1) == Some(&b':')
        && rest.as_bytes()[0].is_ascii_alphabetic()
    {
        return PathBuf::from(rest);
    }
    p
}

/// Whether `path` is `base` or inside it: Path::starts_with, and on Windows, whose
/// filesystems ignore case, with names compared without it (and verbatim forms as ordinary).
pub fn starts_with(path: &std::path::Path, base: &std::path::Path) -> bool {
    strip_prefix(path, base).is_some()
}

/// `path` inside `base`, as Path::strip_prefix, and on Windows ignoring case (see
/// `starts_with`).
pub fn strip_prefix<'a>(path: &'a std::path::Path, base: &std::path::Path) -> Option<&'a std::path::Path> {
    #[cfg(not(windows))]
    {
        path.strip_prefix(base).ok()
    }
    #[cfg(windows)]
    {
        if let Ok(rest) = path.strip_prefix(base) {
            return Some(rest);
        }
        let key = |c: std::path::Component| c.as_os_str().to_string_lossy().to_lowercase();
        let (p, b) = (plain(path.to_path_buf()), plain(base.to_path_buf()));
        // The parts compared, then the same number taken off `path` itself (its verbatim
        // prefix, if any, counts as one part as its plain form's does).
        let n = b.components().count();
        if p.components().count() < n || !p.components().zip(b.components()).all(|(x, y)| key(x) == key(y)) {
            return None;
        }
        let mut rest = path.components();
        for _ in 0..n {
            rest.next();
        }
        Some(rest.as_path())
    }
}

#[cfg(all(test, windows))]
mod windows_tests {
    use std::path::{Path, PathBuf};

    #[test]
    fn verbatim_paths_come_out_plain() {
        assert_eq!(super::plain(PathBuf::from(r"\\?\C:\Users\x")), PathBuf::from(r"C:\Users\x"));
        assert_eq!(super::plain(PathBuf::from(r"\\?\UNC\nas\share\eb")), PathBuf::from(r"\\nas\share\eb"));
        assert_eq!(super::plain(PathBuf::from(r"\\?\Volume{0b2f}\x")), PathBuf::from(r"\\?\Volume{0b2f}\x"));
        let c = super::canonical(Path::new(r"C:\Windows\.\System32")).unwrap();
        assert!(c.to_string_lossy().eq_ignore_ascii_case(r"C:\Windows\System32"), "{}", c.display());
    }

    #[test]
    fn prefixes_ignore_case_on_windows() {
        assert!(super::starts_with(Path::new(r"Z:\NAS\eb\media\a.mov"), Path::new(r"z:\nas\EB")));
        assert_eq!(super::strip_prefix(Path::new(r"Z:\NAS\eb\media\a.mov"), Path::new(r"z:\nas\eb")), Some(Path::new(r"media\a.mov")));
        assert!(!super::starts_with(Path::new(r"Z:\NAS\ebx\a.mov"), Path::new(r"Z:\NAS\eb")));
        assert!(super::starts_with(Path::new(r"\\?\UNC\nas\share\eb\x"), Path::new(r"\\nas\share")));
        assert!(super::starts_with(Path::new(r"\\nas\share\eb\x"), Path::new(r"\\NAS\Share\eb")));
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn own_python_in_a_checkout_and_in_a_release() {
        let home = std::env::temp_dir().join(format!("editbrain-own-python-{}", std::process::id()));
        let touch = |p: &std::path::Path| {
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(p, b"").unwrap();
        };
        let venv = super::venv_python(&home.join(".venv"));
        let runtime = if cfg!(windows) { home.join("runtime").join("python.exe") } else { home.join("runtime").join("bin").join("python") };
        assert_eq!(super::own_python(&home), venv, "neither there: the checkout's is named");
        touch(&runtime);
        assert_eq!(super::own_python(&home), runtime, "a release: the Python it carries");
        touch(&venv);
        assert_eq!(super::own_python(&home), venv, "a checkout: its own environment");
        std::fs::remove_dir_all(&home).unwrap();
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn xdg_as_linux_has_it() {
        // One test, so nothing else reads the variables while they are changed.
        let home = super::home();
        // SAFETY: tests in this crate don't read these variables from other threads.
        unsafe {
            std::env::set_var("XDG_CONFIG_HOME", "/x/config");
            std::env::set_var("XDG_DATA_HOME", "relative/is/ignored");
            std::env::remove_var("XDG_CACHE_HOME");
        }
        assert_eq!(super::config_home(), std::path::PathBuf::from("/x/config"));
        assert_eq!(super::data_home(), home.join(".local/share"));
        assert_eq!(super::cache_home(), home.join(".cache"));
    }
}
