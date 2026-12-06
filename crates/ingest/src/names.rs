//! File and folder names that work on every system a library or render may reach: Linux,
//! macOS, Windows and the SMB shares of a NAS. Every name editbrain makes from something
//! else (a project's, a sequence's, a source file's) goes through `file_name`; a name typed
//! as a file's own goes through `check`, so what is kept is what was typed or nothing.

/// Characters never in a name: Windows and SMB refuse them, and `/` separates folders.
pub const RESERVED: &[char] = &['/', '\\', ':', '*', '?', '"', '<', '>', '|'];

/// Names Windows keeps for devices, with or without an extension.
const DEVICES: &[&str] = &["CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"];

/// The most a name may hold, in bytes (ext4, APFS and NTFS all allow 255).
pub const MOST: usize = 255;

fn device(name: &str) -> bool {
    let stem = name.split('.').next().unwrap_or("");
    DEVICES.iter().any(|d| d.eq_ignore_ascii_case(stem.trim_end()))
}

/// Why `name` cannot be a file's name as it is, or None if it can.
pub fn check(name: &str) -> Option<String> {
    if name.trim().is_empty() {
        return Some("a name can't be empty".into());
    }
    if let Some(c) = name.chars().find(|c| RESERVED.contains(c)) {
        return Some(format!("a name can't hold {c}: other systems and shared drives refuse it"));
    }
    if name.chars().any(char::is_control) {
        return Some("a name can't hold control characters".into());
    }
    if name.ends_with(' ') || name.ends_with('.') {
        return Some("a name can't end with a space or a dot: Windows drops them".into());
    }
    if name.starts_with('.') {
        return Some("a name can't start with a dot: it would be hidden".into());
    }
    if device(name) {
        return Some(format!("{} is a name Windows keeps for a device", name.split('.').next().unwrap_or(name)));
    }
    if name.len() > MOST {
        return Some(format!("a name can be at most {MOST} bytes; this one is {}", name.len()));
    }
    None
}

/// `text` made into a name that passes `check`: each reserved or control character
/// becomes `-`, a leading dot and trailing spaces and dots go, a device name gets `-`
/// after it, and anything past 255 bytes is cut at a character's end. Empty becomes
/// `fallback`.
pub fn file_name(text: &str, fallback: &str) -> String {
    let mut s: String = text.chars().map(|c| if RESERVED.contains(&c) || c.is_control() { '-' } else { c }).collect();
    s = s.trim().trim_start_matches('.').to_string();
    while s.ends_with(' ') || s.ends_with('.') {
        s.pop();
    }
    if s.is_empty() {
        return fallback.into();
    }
    if device(&s) {
        let (stem, rest) = s.split_once('.').map(|(a, b)| (a.to_string(), format!(".{b}"))).unwrap_or((s.clone(), String::new()));
        s = format!("{stem}-{rest}");
    }
    if s.len() > MOST {
        let mut end = MOST;
        while !s.is_char_boundary(end) {
            end -= 1;
        }
        s.truncate(end);
        while s.ends_with(' ') || s.ends_with('.') {
            s.pop();
        }
    }
    s
}

/// Room kept after a stem for what is added to it: a number, an extension, `.part`.
const ROOM: usize = 24;

/// `file_name` for the stem of a name editbrain finishes itself (adding a number or an
/// extension), short enough that the finished name still fits.
pub fn file_stem(text: &str, fallback: &str) -> String {
    let mut s = file_name(text, fallback);
    if s.len() > MOST - ROOM {
        let mut end = MOST - ROOM;
        while !s.is_char_boundary(end) {
            end -= 1;
        }
        s.truncate(end);
        s = file_name(&s, fallback);
    }
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn made_names_pass() {
        for t in ["Act 1: Open", "a/b\\c", "what?*", "  .hidden. ", "CON", "con.txt", "LPT9 ", "tab\there", "", "...", "é".repeat(200).as_str(), "MyFilm"] {
            let n = file_name(t, "untitled");
            assert_eq!(check(&n), None, "{t:?} made {n:?}");
        }
        assert_eq!(file_name("Act 1: Open", "x"), "Act 1- Open");
        assert_eq!(file_name("MyFilm", "x"), "MyFilm");
        assert_eq!(file_name("con.txt", "x"), "con-.txt");
        assert_eq!(file_name("", "untitled"), "untitled");
        assert!(file_stem(&"x".repeat(400), "y").len() <= MOST - ROOM);
    }

    #[test]
    fn typed_names_refused() {
        assert!(check("Act 1: Open").unwrap().contains(':'));
        assert!(check("Final.").is_some());
        assert!(check("NUL").is_some());
        assert!(check("Scene 3 take 2").is_none());
        assert!(check("Jewelry Test").is_none());
    }
}
