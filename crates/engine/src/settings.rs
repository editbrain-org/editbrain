//! Engine defaults kept between runs, in `$XDG_CONFIG_HOME/editbrain/engine.conf`
//! (`key = value` lines). Commands can change them and save them back.

use std::collections::BTreeMap;
use std::path::PathBuf;

use compositor::WorkingSpace;

use crate::keymap::{self, Action, KeyMap};

#[derive(Clone, Debug)]
pub struct Settings {
    pub working_space: WorkingSpace,
    /// Samples the picture is held back relative to the DAC. `None` means one refresh.
    pub display_latency: Option<i64>,
    /// Samples for gear downstream: positive holds the sound back, negative the picture.
    pub sync_offset: i64,
    pub keys: KeyMap,
    /// A decode thread's time over one frame with every decode thread at work,
    /// microseconds, by kind of clip ("3840x2160 Yuv422p10"): measured on this machine the
    /// first time it is needed. Kept as `decode_busy_us` lines; the `decode_us` lines of
    /// before, one thread measured alone, are let go.
    pub decode_us: BTreeMap<String, f64>,
    /// Fast shuttle's pictures a second, capped for sessions with a layer at least this
    /// tall: (height, pictures a second). The lowest cap that applies wins.
    pub shuttle_caps: BTreeMap<u32, u32>,
    /// Fast shuttle shows proxies where made, even where they do not cover the screen.
    pub shuttle_proxies: bool,
    /// Milliseconds of crossfade at each sound join, so a cut never ticks; 0 cuts straight.
    pub join_fade_ms: f64,
    /// Edits keep sync by the engine's rules (sync locks, sync points); off for an
    /// interface that keeps sync its own way.
    pub sync_rules: bool,
    /// When layers play from proxies, unless a project says otherwise: "auto",
    /// "originals", "proxies" or a kind of proxy.
    pub proxy_mode: String,
    /// Per media location: what plays from it, in place of proxy_mode (a mode's name).
    pub location_proxy: BTreeMap<String, String>,
    /// Per media location: the proxy kind made of what is ingested into it.
    pub location_ingest_proxy: BTreeMap<String, String>,
    /// Per media location: how fast it reads on this machine, MB/s (measured or set).
    pub location_read_mb_s: BTreeMap<String, f64>,
    /// Copying frames to the GPU while playing, MB/s (bytes a microsecond): measured,
    /// for auto's budget.
    pub copy_mb_s: Option<f64>,
    /// Named folders media lives in on this machine (ingest::locations): catalogs keep
    /// paths inside one as its name and the rest, so moving media changes only these.
    pub media_locations: ingest::locations::Locations,
    /// Where ingest puts media on this machine, in order: each media location and the
    /// gigabytes to keep free on its drive (`storage <name> = <GB>`). Ingest fills the
    /// first with room, then the next. Empty: every media location by name, keeping
    /// DEFAULT_KEEP_GB.
    pub storage: Vec<(String, f64)>,
    /// Named folders projects are kept in on this machine: the Projects and libraries window lists the
    /// projects in them, and media use is found across them.
    pub project_folders: BTreeMap<String, PathBuf>,
    /// Projects opened, the latest first (at most RECENT).
    pub recent_projects: Vec<PathBuf>,
    /// Where renders go by default (`output_folder = <path>`); unset, ~/Videos.
    pub output_folder: Option<PathBuf>,
    /// Renders take over (full speed, never held) rather than run in the background.
    pub render_takeover: bool,
    /// Each monitor's guides ("source", "record"), as SetMonitorGuides' JSON.
    pub guides: BTreeMap<String, String>,
    /// Each monitor's waveform ("source", "record"), as SetMonitorWaveform's JSON.
    pub waveforms: BTreeMap<String, String>,
    /// Where the measured figures read (decode_us, copy_mb_s, location_read_mb_s) were
    /// measured, when that was another machine: they were let go at load, to be measured
    /// here again ("measured_on" in the file, platform::system::hardware; one with none
    /// is from before machines were recorded). Without this a new machine ran on
    /// the old one's figures, and a NAS on a read speed from its old 1 Gb link.
    pub other_machine: Option<String>,
    /// Never written (the library worker's engine: it can't tell this machine by its
    /// graphics card, so what it saved would say the figures came from another machine).
    pub never_save: bool,
    /// The values a command changes for now and keeps only when asked (save_as_default),
    /// as last kept: what save() writes for them, so saving something else never keeps
    /// one that was meant for now.
    kept: Kept,
}

/// The gigabytes ingest keeps free on a storage destination's drive unless told otherwise.
pub const DEFAULT_KEEP_GB: f64 = 20.0;

impl Settings {
    /// Where ingest puts media, in order: the storage table, or every media location by
    /// name keeping DEFAULT_KEEP_GB; a destination whose location is gone is left out.
    pub fn storage(&self) -> Vec<(String, PathBuf, f64)> {
        let at = &self.media_locations.at;
        // Never a read-only location, nor one made for media used where it lies (the
        // folder is someone's own), whatever the table says.
        let writable = |n: &String| !self.media_locations.read_only.contains(n) && !self.media_locations.linked.contains(n);
        if self.storage.is_empty() {
            return at.iter().filter(|(n, _)| writable(n)).map(|(n, p)| (n.clone(), p.clone(), DEFAULT_KEEP_GB)).collect();
        }
        self.storage.iter().filter(|(n, _)| writable(n)).filter_map(|(n, gb)| Some((n.clone(), at.get(n)?.clone(), *gb))).collect()
    }
}

/// The settings kept only when asked, as last kept (Settings::kept).
#[derive(Clone, Debug, Default)]
struct Kept {
    display_latency: Option<i64>,
    sync_offset: i64,
    keys: KeyMap,
    join_fade_ms: f64,
    sync_rules: bool,
    shuttle_proxies: bool,
    shuttle_caps: BTreeMap<u32, u32>,
}

impl Kept {
    fn of(s: &Settings) -> Kept {
        Kept {
            display_latency: s.display_latency,
            sync_offset: s.sync_offset,
            keys: s.keys.clone(),
            join_fade_ms: s.join_fade_ms,
            sync_rules: s.sync_rules,
            shuttle_proxies: s.shuttle_proxies,
            shuttle_caps: s.shuttle_caps.clone(),
        }
    }
}

/// How many recent projects are remembered.
pub const RECENT: usize = 20;

impl Default for Settings {
    fn default() -> Self {
        let s = Settings { working_space: WorkingSpace::Full, display_latency: None, sync_offset: 0, keys: KeyMap::default(), decode_us: BTreeMap::new(), shuttle_caps: BTreeMap::new(), shuttle_proxies: true, join_fade_ms: 3.0, sync_rules: true, proxy_mode: "auto".into(), location_proxy: BTreeMap::new(), location_ingest_proxy: BTreeMap::new(), location_read_mb_s: BTreeMap::new(), copy_mb_s: None, media_locations: Default::default(), storage: Vec::new(), project_folders: BTreeMap::new(), recent_projects: Vec::new(), output_folder: None, render_takeover: false, guides: BTreeMap::new(), waveforms: BTreeMap::new(), other_machine: None, never_save: false, kept: Kept::default() };
        Settings { kept: Kept::of(&s), ..s }
    }
}

/// The settings file: in `$EDITBRAIN_CONFIG` if set (the checks keep settings of their
/// own there, apart from the user's), else `$XDG_CONFIG_HOME/editbrain`.
pub fn path() -> PathBuf {
    if let Some(dir) = std::env::var_os("EDITBRAIN_CONFIG") {
        return PathBuf::from(dir).join("engine.conf");
    }
    platform::paths::config_home().join("editbrain").join("engine.conf")
}

impl Settings {
    pub fn load() -> Settings {
        Settings::load_with(true)
    }

    /// As load, but the measured figures kept whatever machine they name: the library
    /// worker's engine (--library-only) has no graphics card to tell this machine by, and
    /// must never let go of (or save without) the figures editbrain measured.
    pub fn load_keeping_measured() -> Settings {
        let mut s = Settings::load_with(false);
        s.never_save = true;
        s
    }

    fn load_with(check_machine: bool) -> Settings {
        let mut s = Settings::default();
        let Ok(text) = std::fs::read_to_string(path()) else { return s };
        // A saved key map replaces the defaults whole, so unbound defaults stay unbound.
        let mut keys = KeyMap(Default::default());
        let mut saw_keys = false;
        let mut measured_on: Option<String> = None;
        for line in text.lines() {
            if line.trim() == "keys = none" {
                saw_keys = true;
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("key ")
                && let Some((k, a)) = rest.split_once('=')
            {
                saw_keys = true;
                match (keymap::canonical(k), Action::parse(a.trim())) {
                    (Ok(k), Some(a)) => {
                        keys.0.insert(k, a);
                    }
                    _ => eprintln!("engine settings: ignoring key binding {line:?}"),
                }
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("shuttle_cap ")
                && let Some((h, fps)) = rest.split_once('=')
                && let (Ok(h), Ok(fps)) = (h.trim().parse(), fps.trim().parse())
            {
                s.shuttle_caps.insert(h, fps);
                continue;
            }
            if ["location ", "location_was ", "location_read_only ", "location_linked "].iter().any(|p| line.trim().starts_with(p)) {
                let l = ingest::locations::parse(line);
                s.media_locations.at.extend(l.at);
                s.media_locations.formerly.extend(l.formerly);
                s.media_locations.read_only.extend(l.read_only);
                s.media_locations.linked.extend(l.linked);
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("storage ")
                && let Some((k, v)) = rest.split_once('=')
                && let Ok(gb) = v.trim().parse::<f64>()
            {
                s.storage.push((k.trim().into(), gb));
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("project_folder ")
                && let Some((k, v)) = rest.split_once('=')
            {
                s.project_folders.insert(k.trim().into(), PathBuf::from(v.trim()));
                continue;
            }
            if let Some(v) = line.trim().strip_prefix("measured_on =") {
                measured_on = Some(v.trim().to_string());
                continue;
            }
            if let Some(v) = line.trim().strip_prefix("recent_project =") {
                s.recent_projects.push(PathBuf::from(v.trim()));
                continue;
            }
            if let Some(v) = line.trim().strip_prefix("output_folder =") {
                s.output_folder = Some(PathBuf::from(v.trim()));
                continue;
            }
            if let Some(v) = line.trim().strip_prefix("render_takeover =") {
                s.render_takeover = v.trim() == "true";
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("location_proxy ")
                && let Some((k, v)) = rest.split_once('=')
            {
                s.location_proxy.insert(k.trim().into(), v.trim().into());
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("location_read_mb_s ")
                && let Some((k, v)) = rest.split_once('=')
                && let Ok(v) = v.trim().parse::<f64>()
            {
                s.location_read_mb_s.insert(k.trim().into(), v);
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("location_ingest_proxy ")
                && let Some((k, v)) = rest.split_once('=')
            {
                s.location_ingest_proxy.insert(k.trim().into(), v.trim().into());
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("guides ")
                && let Some((k, v)) = rest.split_once('=')
            {
                s.guides.insert(k.trim().into(), v.trim().into());
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("waveform ")
                && let Some((k, v)) = rest.split_once('=')
            {
                s.waveforms.insert(k.trim().into(), v.trim().into());
                continue;
            }
            if let Some(rest) = line.trim().strip_prefix("decode_busy_us ")
                && let Some((k, v)) = rest.split_once('=')
                && let Ok(us) = v.trim().parse()
            {
                s.decode_us.insert(k.trim().into(), us);
                continue;
            }
            let Some((k, v)) = line.split_once('=') else { continue };
            match (k.trim(), v.trim()) {
                ("working_space", v) => {
                    if let Some(w) = WorkingSpace::parse(v) {
                        s.working_space = w;
                    }
                }
                ("display_latency", v) => s.display_latency = v.parse().ok(),
                ("sync_offset", v) => s.sync_offset = v.parse().unwrap_or(0),
                ("shuttle_proxies", v) => s.shuttle_proxies = v != "false",
                ("join_fade_ms", v) => s.join_fade_ms = v.parse().unwrap_or(3.0),
                ("sync_rules", v) => s.sync_rules = v != "false",
                ("proxy_mode", v) => s.proxy_mode = v.into(),
                ("copy_mb_s", v) => s.copy_mb_s = v.parse().ok(),
                _ => {}
            }
        }
        if saw_keys {
            s.keys = keys;
        }
        if check_machine {
            s.forget_other_machine(measured_on.as_deref(), &crate::analytics::machine());
        }
        s.kept = Kept::of(&s);
        s
    }

    /// The measured figures let go when measured on another machine than `here` (`on`:
    /// the file's measured_on, None from before machines were recorded).
    fn forget_other_machine(&mut self, on: Option<&str>, here: &str) {
        let measured = !self.decode_us.is_empty() || self.copy_mb_s.is_some() || !self.location_read_mb_s.is_empty();
        if !measured || on == Some(here) {
            return;
        }
        let was = on.map_or("a machine not recorded".to_string(), str::to_string);
        eprintln!("engine settings: the decoding, copy and read speeds were measured on {was}, not this {here}: measured here again");
        self.decode_us.clear();
        self.copy_mb_s = None;
        self.location_read_mb_s.clear();
        self.other_machine = Some(was);
    }

    /// Keep the settings changed for now as defaults too (save_as_default), and save.
    pub fn save_defaults(&mut self) -> std::io::Result<()> {
        self.kept = Kept::of(self);
        self.save()
    }

    pub fn save(&self) -> std::io::Result<()> {
        if self.never_save {
            return Ok(());
        }
        let p = path();
        if let Some(dir) = p.parent() {
            std::fs::create_dir_all(dir)?;
        }
        // Whole or not at all: a crash part way would leave the media locations, keys and
        // storage table cut short.
        shared::write_whole(&p, self.text().as_bytes())
    }

    /// The file as save() writes it.
    fn text(&self) -> String {
        let k = &self.kept; // those kept only when asked, as last kept
        let mut text = format!("# editbrain engine defaults\nworking_space = {}\n", self.working_space.name());
        if let Some(l) = k.display_latency {
            text += &format!("display_latency = {l}\n");
        }
        if k.sync_offset != 0 {
            text += &format!("sync_offset = {}\n", k.sync_offset);
        }
        if k.keys != KeyMap::default() {
            if k.keys.0.is_empty() {
                text += "keys = none\n";
            }
            for (k, a) in &k.keys.0 {
                text += &format!("key {k} = {}\n", a.name());
            }
        }
        if k.join_fade_ms != 3.0 {
            text += &format!("join_fade_ms = {}\n", k.join_fade_ms);
        }
        if !k.sync_rules {
            text += "sync_rules = false\n";
        }
        if !k.shuttle_proxies {
            text += "shuttle_proxies = false\n";
        }
        if self.proxy_mode != "auto" {
            text += &format!("proxy_mode = {}\n", self.proxy_mode);
        }
        // The measured figures below are this machine's (load let go of any that weren't).
        text += &format!("measured_on = {}\n", crate::analytics::machine());
        if let Some(c) = self.copy_mb_s {
            text += &format!("copy_mb_s = {c:.0}\n");
        }
        for (h, fps) in &k.shuttle_caps {
            text += &format!("shuttle_cap {h} = {fps}\n");
        }
        for (k, g) in &self.guides {
            text += &format!("guides {k} = {g}\n");
        }
        for (k, w) in &self.waveforms {
            text += &format!("waveform {k} = {w}\n");
        }
        for (k, us) in &self.decode_us {
            text += &format!("decode_busy_us {k} = {us:.0}\n");
        }
        text += &self.media_locations.to_text();
        for (k, m) in &self.location_proxy {
            text += &format!("location_proxy {k} = {m}\n");
        }
        for (k, v) in &self.location_read_mb_s {
            text += &format!("location_read_mb_s {k} = {v:.0}\n");
        }
        for (k, m) in &self.location_ingest_proxy {
            text += &format!("location_ingest_proxy {k} = {m}\n");
        }
        for (name, gb) in &self.storage {
            text += &format!("storage {name} = {gb}\n");
        }
        for (name, at) in &self.project_folders {
            text += &format!("project_folder {name} = {}\n", at.display());
        }
        for at in &self.recent_projects {
            text += &format!("recent_project = {}\n", at.display());
        }
        if let Some(at) = &self.output_folder {
            text += &format!("output_folder = {}\n", at.display());
        }
        if self.render_takeover {
            text += "render_takeover = true\n";
        }
        text
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_setting_for_now_is_kept_only_when_asked() {
        let mut s = Settings::default();
        s.sync_offset = -96000;
        s.join_fade_ms = 10.0;
        s.output_folder = Some(PathBuf::from("/renders"));
        let t = s.text();
        assert!(!t.contains("sync_offset") && !t.contains("join_fade_ms"), "saving something else keeps neither: {t}");
        assert!(t.contains("output_folder = /renders") && !t.contains("sync_rules"), "the rest as it is: {t}");
        s.kept = Kept::of(&s); // as save_defaults
        let t = s.text();
        assert!(t.contains("sync_offset = -96000") && t.contains("join_fade_ms = 10"), "asked, both are kept: {t}");
    }

    #[test]
    fn figures_measured_on_another_machine_are_let_go() {
        let measured = || {
            let mut s = Settings::default();
            s.decode_us.insert("1920x1080 Yuv422p8".into(), 20977.0);
            s.copy_mb_s = Some(2531.0);
            s.location_read_mb_s.insert("NAS".into(), 128.0);
            s.output_folder = Some(PathBuf::from("/renders"));
            s
        };
        let mut s = measured();
        s.forget_other_machine(Some("Xeon, 80 threads, 96 GB"), "Xeon, 80 threads, 96 GB");
        assert!(s.other_machine.is_none() && s.copy_mb_s.is_some() && !s.decode_us.is_empty(), "this machine's: kept");
        let mut s = measured();
        s.forget_other_machine(Some("Xeon W-2123, 8 threads, 64 GB"), "Xeon, 80 threads, 96 GB");
        assert!(s.decode_us.is_empty() && s.copy_mb_s.is_none() && s.location_read_mb_s.is_empty(), "another's: let go");
        assert_eq!(s.other_machine.as_deref(), Some("Xeon W-2123, 8 threads, 64 GB"));
        assert_eq!(s.output_folder, Some(PathBuf::from("/renders")), "settings that aren't measured stay");
        let mut s = measured();
        s.forget_other_machine(None, "Xeon, 80 threads, 96 GB");
        assert!(s.decode_us.is_empty() && s.other_machine.is_some(), "from before machines were recorded: let go");
        let mut s = Settings::default();
        s.forget_other_machine(None, "Xeon, 80 threads, 96 GB");
        assert!(s.other_machine.is_none(), "nothing measured: nothing to say");
        assert!(measured().text().contains(&format!("measured_on = {}\n", crate::analytics::machine())), "saved with this machine's");
    }
}
