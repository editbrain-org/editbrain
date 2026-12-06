//! Clocks and the local time.

/// A moment as people read it here: in this machine's time zone.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Local {
    pub year: i32,
    /// 1 to 12.
    pub month: u32,
    pub day: u32,
    pub hour: u32,
    pub minute: u32,
    pub second: u32,
    /// The zone's short name ("EST"), or empty if not known.
    pub zone: String,
}

/// `secs` since 1970 in this machine's time zone; None if it can't be (out of range).
/// On Windows the zone's short name is its name's initials ("Eastern Daylight Time":
/// "EDT"), Windows having no abbreviations of its own.
pub fn local(secs: i64) -> Option<Local> {
    #[cfg(unix)]
    {
        let t = secs as libc::time_t;
        // SAFETY: localtime_r fills the struct it is given; tm_zone, when set, points at
        // static storage.
        unsafe {
            let mut tm: libc::tm = std::mem::zeroed();
            if libc::localtime_r(&t, &mut tm).is_null() {
                return None;
            }
            let zone = if tm.tm_zone.is_null() { String::new() } else { std::ffi::CStr::from_ptr(tm.tm_zone).to_string_lossy().into_owned() };
            Some(Local {
                year: tm.tm_year + 1900,
                month: (tm.tm_mon + 1) as u32,
                day: tm.tm_mday as u32,
                hour: tm.tm_hour as u32,
                minute: tm.tm_min as u32,
                second: tm.tm_sec as u32,
                zone,
            })
        }
    }
    #[cfg(windows)]
    {
        use windows_sys::Win32::Foundation::{FILETIME, SYSTEMTIME};
        use windows_sys::Win32::System::Time::{DYNAMIC_TIME_ZONE_INFORMATION, FileTimeToSystemTime, GetDynamicTimeZoneInformation, SystemTimeToFileTime, SystemTimeToTzSpecificLocalTimeEx};
        // FILETIME counts 100 ns since 1601.
        let ticks = u64::try_from(secs.checked_add(11_644_473_600)?.checked_mul(10_000_000)?).ok()?;
        let ft = FILETIME { dwLowDateTime: ticks as u32, dwHighDateTime: (ticks >> 32) as u32 };
        // SAFETY: each call only reads and writes the structs it is given.
        unsafe {
            let mut utc: SYSTEMTIME = std::mem::zeroed();
            let mut tm: SYSTEMTIME = std::mem::zeroed();
            let mut tz: DYNAMIC_TIME_ZONE_INFORMATION = std::mem::zeroed();
            if FileTimeToSystemTime(&ft, &mut utc) == 0 {
                return None;
            }
            let _ = GetDynamicTimeZoneInformation(&mut tz);
            if SystemTimeToTzSpecificLocalTimeEx(&tz, &utc, &mut tm) == 0 {
                return None;
            }
            // In daylight time when local is UTC less the bias with daylight's added.
            let mut local_ft: FILETIME = std::mem::zeroed();
            if SystemTimeToFileTime(&tm, &mut local_ft) == 0 {
                return None;
            }
            let local_ticks = (local_ft.dwHighDateTime as u64) << 32 | local_ft.dwLowDateTime as u64;
            let off = (local_ticks as i64 - ticks as i64) / 600_000_000;
            let daylight = tz.DaylightBias != 0 && off == -(tz.Bias + tz.DaylightBias) as i64;
            let name = if daylight { &tz.DaylightName[..] } else { &tz.StandardName[..] };
            let name = String::from_utf16_lossy(&name[..name.iter().position(|&c| c == 0).unwrap_or(name.len())]);
            let zone: String = name.split_whitespace().filter_map(|w| w.chars().next()).filter(|c| c.is_ascii_uppercase()).collect();
            Some(Local {
                year: tm.wYear as i32,
                month: tm.wMonth as u32,
                day: tm.wDay as u32,
                hour: tm.wHour as u32,
                minute: tm.wMinute as u32,
                second: tm.wSecond as u32,
                zone,
            })
        }
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = secs;
        None
    }
}

/// Seconds since 1970, now.
pub fn now_secs() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

/// Microseconds of the system's monotonic clock, which other processes on this machine
/// read the same (unlike `Instant`, whose start is the process's own).
pub fn monotonic_us() -> i64 {
    #[cfg(unix)]
    {
        let mut t = libc::timespec { tv_sec: 0, tv_nsec: 0 };
        // SAFETY: clock_gettime only writes the timespec it is given.
        unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut t) };
        t.tv_sec as i64 * 1_000_000 + t.tv_nsec as i64 / 1000
    }
    #[cfg(windows)]
    {
        // The performance counter: the same for every process on the machine.
        use windows_sys::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};
        let (mut count, mut freq) = (0i64, 0i64);
        // SAFETY: each writes only the integer it is given.
        unsafe {
            QueryPerformanceCounter(&mut count);
            QueryPerformanceFrequency(&mut freq);
        }
        if freq > 0 { (count as i128 * 1_000_000 / freq as i128) as i64 } else { 0 }
    }
    #[cfg(not(any(unix, windows)))]
    {
        use std::sync::OnceLock;
        use std::time::Instant;
        static START: OnceLock<Instant> = OnceLock::new();
        START.get_or_init(Instant::now).elapsed().as_micros() as i64
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn local_time_reads() {
        let l = super::local(super::now_secs());
        if cfg!(unix) {
            let l = l.expect("the local time");
            assert!(l.year >= 2026 && (1..=12).contains(&l.month) && (1..=31).contains(&l.day));
        }
        assert!(super::monotonic_us() > 0);
    }
}

#[cfg(all(test, windows))]
mod windows_tests {
    #[test]
    fn local_time_is_the_zones() {
        // The offset from UTC is whole minutes, at most a day; the zone named.
        let now = super::now_secs();
        let t = super::local(now).expect("local time");
        assert!((1..=12).contains(&t.month) && (1..=31).contains(&t.day) && t.hour < 24 && t.minute < 60);
        let utc_mins = (now / 60).rem_euclid(24 * 60);
        let local_mins = (t.hour * 60 + t.minute) as i64;
        let off = (local_mins - utc_mins).rem_euclid(24 * 60);
        assert!(off % 15 == 0, "offset {off} minutes");
        assert!(!t.zone.is_empty());
    }
}
