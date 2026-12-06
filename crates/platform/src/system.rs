//! This machine: its name, how busy its processors are.

/// This machine's name, lower case; empty if not known.
pub fn hostname() -> String {
    #[cfg(unix)]
    {
        let mut buf = [0u8; 256];
        // SAFETY: gethostname writes at most buf.len() bytes.
        if unsafe { libc::gethostname(buf.as_mut_ptr() as *mut libc::c_char, buf.len()) } != 0 {
            return String::new();
        }
        let n = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
        String::from_utf8_lossy(&buf[..n]).trim().to_lowercase()
    }
    #[cfg(not(unix))]
    {
        std::env::var("COMPUTERNAME").unwrap_or_default().trim().to_lowercase()
    }
}

/// This machine's hardware in a line ("Intel(R) Xeon(R) Gold 6230 CPU @ 2.10GHz, 80
/// threads, 96 GB"), for telling measurements made on another machine from this one's:
/// the processor, its threads, the memory to the nearest 8 GB (what the system reports
/// moves by megabytes with its version). Windows has no memory size here.
pub fn hardware() -> String {
    #[cfg(target_os = "linux")]
    {
        let info = std::fs::read_to_string("/proc/cpuinfo").unwrap_or_default();
        let model = info
            .lines()
            .find_map(|l| l.strip_prefix("model name").and_then(|r| r.split_once(':')).map(|(_, v)| v.trim().to_string()))
            .unwrap_or_default();
        let threads = info.lines().filter(|l| l.starts_with("processor")).count();
        let gb = std::fs::read_to_string("/proc/meminfo")
            .ok()
            .and_then(|m| m.lines().find_map(|l| l.strip_prefix("MemTotal:").and_then(|r| r.split_whitespace().next()?.parse::<f64>().ok())))
            .map(|kb| ((kb / 1024.0 / 1024.0 / 8.0).round() * 8.0) as u64)
            .unwrap_or(0);
        format!("{}, {threads} threads, {gb} GB", if model.is_empty() { "a processor" } else { &model })
    }
    #[cfg(not(target_os = "linux"))]
    {
        let model = std::env::var("PROCESSOR_IDENTIFIER").unwrap_or_default();
        let threads = std::thread::available_parallelism().map_or(0, |n| n.get());
        format!("{}, {threads} threads", if model.is_empty() { "a processor" } else { model.trim() })
    }
}

/// The processors' time so far, idle (with waiting on the disk) and in all, in the
/// system's ticks; None where it can't be read (Linux has it in /proc/stat).
pub fn cpu_ticks() -> Option<(u64, u64)> {
    let text = std::fs::read_to_string("/proc/stat").ok()?;
    let line = text.lines().next()?;
    let v: Vec<u64> = line.split_whitespace().skip(1).filter_map(|x| x.parse().ok()).collect();
    if v.len() < 5 {
        return None;
    }
    // idle + iowait, of everything.
    Some((v[3] + v[4], v.iter().take(8).sum()))
}

#[cfg(test)]
mod tests {
    #[test]
    fn this_machine() {
        if cfg!(target_os = "linux") {
            let (idle, total) = super::cpu_ticks().expect("/proc/stat");
            assert!(idle <= total && total > 0);
            assert!(!super::hostname().is_empty());
            let h = super::hardware();
            assert!(h.contains(" threads, ") && h.ends_with(" GB") && !h.contains(", 0 threads"), "{h}");
        }
    }
}
