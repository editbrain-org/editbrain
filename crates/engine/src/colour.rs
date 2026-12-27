//! Color management: what each clip's picture was recorded as (its input space), and
//! the LUT that takes it to the sequence's own color on the GPU, before it is blended:
//! Rec. 709, or Rec. 2100 PQ or HLG for an HDR sequence, where HDR footage keeps its
//! range and ordinary footage sits at reference white (203 cd/m²).
//! A clip's space is its own setting if it has one (`INPUT_COLOUR`), else what its
//! camera said it recorded (a log curve), else what its file's tags say. A picture already
//! in the sequence's color needs no LUT, and stays exactly as decoded.
//!
//! A project set to ACES (`MANAGEMENT`) composites every sequence in ACEScct instead:
//! each picture's LUT takes it there, what was made for a display going backward through
//! the ACES output transform so it is shown again as it was, and the monitors, picture
//! files and renders for delivery go through the output transform (docs/aces.md).

use text::tx;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};

use anyhow::{Context, Result, bail};
use color::{aces, ColorInfo, ColorPipeline, ColorSpace, InputTransform, Lut, OutputTransform, Primaries, Range, Transfer, WorkingSpace};
use compositor::lut::{self, Cube, Then};
use timeline::clip::{INPUT_COLOUR, SUBCLIP_OF};
use timeline::{Id, Item, Project, Value};

/// Where a cube's axes run, in the decoder's normalized values: log pictures reach past
/// black and white.
const DOMAIN: (f32, f32) = (-0.1, 1.1);
/// Entries along each axis.
const SIZE: u32 = 33;
/// The range of a cube into an HDR sequence: black is one of its entries (the fourth),
/// so the corner a picture's curve turns at black falls on an entry, not between two.
const HDR_DOMAIN: (f32, f32) = (-0.12, 1.16);
/// Entries along each axis of a view LUT: PQ packs the whole range into 0 to 1, so it
/// is cut finer.
const VIEW_SIZE: u32 = 65;
/// The range of ACEScct the output transform's cube is cut over: from below black (0.073)
/// to above what any output shows as its brightest.
const ACES_VIEW_DOMAIN: (f32, f32) = (0.0, 1.0);
/// The folder of a library LUT files are copied into.
pub const LUTS: &str = "luts";

/// What a LUT file is for, kept beside it (`<its name>.json`): the picture it takes and
/// the one it gives. Not said, a LUT is taken as LUTs were before this was asked: one
/// set as a clip's input takes the camera's code values to Rec. 709, a look takes
/// Rec. 709 to Rec. 709.
#[derive(Clone, Debug, Default, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct Purpose {
    /// A color space's id ("rec709", "acescct", a camera's log); empty: not said.
    #[serde(default)]
    pub takes: String,
    /// "rec709" or "acescct"; empty: not said.
    #[serde(default)]
    pub gives: String,
}

impl Purpose {
    pub fn new(takes: &str, gives: &str) -> Result<Purpose> {
        if !takes.is_empty() {
            ColorSpace::parse(takes).with_context(|| tx!("what a LUT takes is a color space ({spaces}), not {takes:?}", spaces = ColorSpace::ALL.map(|c| c.id()).join(", ")))?;
        }
        if !matches!(gives, "" | "rec709" | "acescct") {
            bail!(tx!("what a LUT gives is \"rec709\" or \"acescct\", not {gives:?}"));
        }
        Ok(Purpose { takes: takes.into(), gives: gives.into() })
    }

    fn file(lut: &Path) -> PathBuf {
        let mut name = lut.file_name().unwrap_or_default().to_os_string();
        name.push(".json");
        lut.with_file_name(name)
    }

    /// LUT file `lut`'s, as kept; nothing said if there is none.
    pub fn of(lut: &Path) -> Purpose {
        std::fs::read_to_string(Purpose::file(lut)).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default()
    }

    /// Keep it beside `lut` (nothing said: nothing kept).
    pub fn keep(&self, lut: &Path) -> Result<()> {
        let file = Purpose::file(lut);
        if *self == Purpose::default() {
            return match std::fs::remove_file(&file) {
                Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e).with_context(|| tx!("removing {file}", file = file.display())),
                _ => Ok(()),
            };
        }
        shared::write_whole(&file, serde_json::to_string(self)?.as_bytes()).with_context(|| tx!("writing {file}", file = file.display()))
    }

    pub fn gives_aces(&self) -> bool {
        self.gives == "acescct"
    }

    pub fn takes_aces(&self) -> bool {
        self.takes == "acescct"
    }

    /// As a key says it (a LUT baked for another purpose is another LUT).
    fn key(&self) -> String {
        if *self == Purpose::default() { String::new() } else { format!(" [{} to {}]", self.takes, self.gives) }
    }
}

/// A clip's input color as set.
#[derive(Clone, Debug, PartialEq)]
pub enum Input {
    Auto,
    Space(ColorSpace),
    /// A LUT file in the library's luts folder, by name.
    Lut(String),
}

impl Input {
    pub fn parse(s: &str) -> Result<Input> {
        Ok(match s {
            "" | "auto" => Input::Auto,
            _ => match s.strip_prefix("lut:") {
                Some(name) if !name.is_empty() && !name.contains('/') && !name.contains('\\') => Input::Lut(name.to_string()),
                Some(_) => bail!(tx!("{s:?}: a LUT is named by its file in the library's {LUTS} folder")),
                None => Input::Space(ColorSpace::parse(s).with_context(|| tx!("{s:?} is not a color space ({spaces})", spaces = ColorSpace::ALL.map(|c| c.id()).join(", ")))?),
            },
        })
    }

    /// As said to people: "Sony S-Log3 / S-Gamut3.Cine", "LUT look.cube", "Automatic".
    pub fn label(&self) -> String {
        match self {
            Input::Auto => "Automatic".into(),
            Input::Space(s) => s.label().into(),
            Input::Lut(n) => format!("LUT {n}"),
        }
    }

    pub fn text(&self) -> String {
        match self {
            Input::Auto => "auto".into(),
            Input::Space(s) => s.id().into(),
            Input::Lut(n) => format!("lut:{n}"),
        }
    }
}

/// Clip `clip`'s setting, a subclip's from the clip it plays.
pub fn of_clip(project: &Project, mut clip: Id) -> Input {
    for _ in 0..8 {
        let Ok(o) = project.object(clip) else { break };
        if let Some(Value::Text(s)) = o.props.get(INPUT_COLOUR) {
            return Input::parse(s).unwrap_or(Input::Auto);
        }
        match o.props.get(SUBCLIP_OF) {
            Some(Value::Int(of)) if *of > 0 => clip = *of as Id,
            _ => break,
        }
    }
    Input::Auto
}

/// An item's: its clip's, automatic for media cut in directly.
pub fn of_item(project: &Project, item: &Item) -> Input {
    match &item.source {
        timeline::Source::Clip { clip, .. } => of_clip(project, *clip),
        _ => Input::Auto,
    }
}

/// What a file is when nothing is set: the log its camera said it recorded, else its
/// tags' (H.273 codes: primaries, transfer, matrix).
pub fn detected(camera: &ingest::camera::Camera, (primaries, transfer, matrix): (u8, u8, u8)) -> ColorSpace {
    if let Some(s) = camera.log.as_deref().and_then(ColorSpace::parse) {
        return s;
    }
    let p = match primaries {
        9 => Primaries::Bt2020,
        12 => Primaries::P3D65,
        _ => Primaries::Bt709,
    };
    let info = ColorInfo { matrix: color::Matrix::from_code(matrix).unwrap_or(color::Matrix::Bt709), transfer: Transfer::from_code(transfer).unwrap_or(Transfer::Bt709), primaries: p, range: Range::Limited };
    ColorSpace::from_info(&info)
}

/// What a clip of media `library`'s plays as: its space, or its LUT file.
pub enum Resolved {
    Space(ColorSpace),
    Lut(PathBuf),
}

pub fn resolve(input: &Input, library: &Path, detected: ColorSpace) -> Resolved {
    match input {
        Input::Auto => Resolved::Space(detected),
        Input::Space(s) => Resolved::Space(*s),
        Input::Lut(name) => Resolved::Lut(library.join(LUTS).join(name)),
    }
}

/// A project's property: how its color is managed. "aces": every sequence is composited
/// in ACEScct; unset: each in its own color.
pub const MANAGEMENT: &str = "editbrain.color_management";

/// Whether `project` works in ACES.
pub fn aces(project: &Project) -> bool {
    matches!(project.props.get(MANAGEMENT), Some(Value::Text(s)) if s == "aces")
}

/// The color a sequence is composited in.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct Working {
    /// What the sequence is cut for, from its format's `color`: what its canvas holds,
    /// but in an ACES project, where it says what the sequence is delivered as.
    pub space: WorkingSpace,
    /// Its project works in ACES: the canvas holds ACEScct.
    pub aces: bool,
}

impl Working {
    /// The canvas holds an HDR signal (PQ or HLG), which the monitors tone map.
    pub fn is_hdr(self) -> bool {
        !self.aces && self.space.is_hdr()
    }

    /// The picture is given whole to a file that holds HDR, not made Rec. 709 first.
    pub fn delivers_hdr(self) -> bool {
        self.space.is_hdr()
    }

    /// What the ACES output transform makes for a file: the sequence's HDR if `hdr`
    /// (the file holds it), else Rec. 709.
    fn output(self, hdr: bool) -> aces::Output {
        match self.space {
            WorkingSpace::Rec2100Pq if hdr => aces::Output::Pq1000,
            WorkingSpace::Rec2100Hlg if hdr => aces::Output::Hlg1000,
            _ => aces::Output::Rec709,
        }
    }
}

/// The color `sequence` of `project` is composited in.
pub fn working(project: &Project, sequence: &timeline::Sequence) -> Working {
    Working { space: WorkingSpace::parse(sequence.color()).unwrap_or_default(), aces: aces(project) }
}

/// The compositor's LUT for it in a sequence of `working`, baked the first time (0: none
/// needed). A LUT's name says the sequence's color only when it is not Rec. 709, so the
/// names timeline renders were kept under stay theirs.
///
/// `full`: the picture's values are full range (R'G'B' planes), not video range. A log
/// curve's code values are then the picture's own, where a Y'CbCr file's are spread
/// from 64 to 940; the other curves are the same either way.
pub fn lut_id(r: &Resolved, working: Working, full: bool) -> Result<u32> {
    static BAKED: OnceLock<Mutex<HashMap<String, u32>>> = OnceLock::new();
    let to = if working.aces {
        " to acescct".to_string()
    } else if working.is_hdr() {
        format!(" to {}", working.space.id())
    } else {
        String::new()
    };
    let key = match r {
        Resolved::Space(ColorSpace::AcesCct) if working.aces => return Ok(0),
        Resolved::Space(ColorSpace::Rec709 | ColorSpace::Srgb) if !working.aces && !working.is_hdr() => return Ok(0),
        Resolved::Space(s) if working.is_hdr() && *s == working.space.output_space() => return Ok(0),
        Resolved::Space(s) if full && s.is_log() => format!("{} full{to}", s.id()),
        Resolved::Space(s) => format!("{}{to}", s.id()),
        Resolved::Lut(p) => {
            let m = std::fs::metadata(p).with_context(|| tx!("LUT {path}", path = p.display()))?;
            format!("{}@{:?}{}{to}", p.display(), m.modified().ok(), Purpose::of(p).key())
        }
    };
    let baked = BAKED.get_or_init(Default::default);
    if let Some(id) = baked.lock().unwrap().get(&key) {
        return Ok(*id);
    }
    let cube = match r {
        Resolved::Space(s) if working.aces => aces_cube(*s, full),
        Resolved::Space(s) => space_cube(*s, working.space, full),
        Resolved::Lut(p) => file_cube(p, working)?,
    };
    let id = lut::register(cube);
    named().lock().unwrap().insert(id, key.clone());
    baked.lock().unwrap().insert(key, id);
    Ok(id)
}

/// What each LUT baked this run is, by its number.
fn named() -> &'static Mutex<HashMap<u32, String>> {
    static NAMED: OnceLock<Mutex<HashMap<u32, String>>> = OnceLock::new();
    NAMED.get_or_init(Default::default)
}

/// What LUT `id` is, lasting past this run (its color space, or its file and when it
/// changed): "" for none. Timeline renders are named by it (renders.rs).
pub fn lut_name(id: u32) -> String {
    if id == 0 {
        return String::new();
    }
    if id == lut::ACES_REC709 {
        return "aces output Rec709".into();
    }
    named().lock().unwrap().get(&id).cloned().unwrap_or_else(|| format!("unknown {id}"))
}

/// The compositor's LUT for a look LUT file in a project that works in ACES or not
/// (`aces`), baked the first time (and again once the file changes). A look is applied
/// through the picture it was made for (`Purpose::takes`; Rec. 709 if not said):
///
/// - made for Rec. 709: as it is, or in an ACES project the picture to Rec. 709 through
///   the output transform, the look, and back (what is brighter than white is lost);
/// - made for ACEScct: as it is in an ACES project, refused in any other.
pub fn look_id(path: &Path, aces: bool) -> Result<u32> {
    static BAKED: OnceLock<Mutex<HashMap<String, u32>>> = OnceLock::new();
    let m = std::fs::metadata(path).with_context(|| tx!("look LUT {path}", path = path.display()))?;
    let made_for_aces = Purpose::of(path).takes_aces();
    if made_for_aces && !aces {
        bail!(tx!("look {name} was made for ACEScct: the project is not in ACES", name = path.file_name().unwrap_or_default().to_string_lossy()));
    }
    let through = aces && !made_for_aces;
    let key = format!("{}@{:?}{}", path.display(), m.modified().ok(), if through { " through rec709" } else { "" });
    let baked = BAKED.get_or_init(Default::default);
    if let Some(id) = baked.lock().unwrap().get(&key) {
        return Ok(*id);
    }
    let cube = look_cube(path)?;
    let cube = if through {
        let back = aces::space_to_cct(ColorSpace::Rec709, Range::Full);
        Cube::from_fn_shared(VIEW_SIZE, (0.0, 1.0), move |v| back(cube.apply(aces::cct_to_output(v, aces::Output::Rec709))))
    } else {
        cube
    };
    let id = lut::register(cube);
    named().lock().unwrap().insert(id, format!("look {key}"));
    baked.lock().unwrap().insert(key, id);
    Ok(id)
}

/// A look LUT file as a cube over 0 to 1, as it takes it.
pub fn look_cube(path: &Path) -> Result<Cube> {
    let text = std::fs::read_to_string(path).with_context(|| tx!("look LUT {path}", path = path.display()))?;
    let l = Lut::parse(&text, color::LutFormat::from_path(&path.to_string_lossy())).map_err(|e| anyhow::anyhow!(tx!("LUT {path}: {e}", path = path.display())))?;
    Ok(Cube::from_fn(SIZE, (0.0, 1.0), |v| l.apply(v)))
}

fn pipeline(working: WorkingSpace) -> ColorPipeline {
    ColorPipeline { working, wide_gamut: false, auto_tone_map: true }
}

/// Space `s` to a sequence's color, as the color crate converts it: decoded to linear
/// and into the sequence's primaries, then encoded as the sequence is. Into Rec. 709,
/// HDR and log are tone mapped; into an HDR sequence nothing is, and what was white
/// in an ordinary picture is reference white.
pub fn space_cube(s: ColorSpace, working: WorkingSpace, full: bool) -> Cube {
    let pipe = pipeline(working);
    let input = InputTransform::new(s, if full { Range::Full } else { Range::Limited }, &pipe, None);
    if !working.is_hdr() {
        let output = OutputTransform::new(&pipe, working.output_space());
        return Cube::from_fn(SIZE, DOMAIN, |v| output.encode(input.convert(v)));
    }
    let output = OutputTransform::new(&pipe, working.output_space());
    hdr_cube(working, |v| output.apply(input.convert(v)))
}

/// Space `s` to ACEScct, as the color crate's ACES does it. Its range is that of a cube
/// into an HDR sequence: black and white are entries, where what was made for a display
/// turns.
///
/// What was made for a display is found backward through the output transform, which
/// turns sharply and is slow to solve: its cube is cut finer, on every processor.
pub fn aces_cube(s: ColorSpace, full: bool) -> Cube {
    let f = aces::space_to_cct(s, if full { Range::Full } else { Range::Limited });
    if s.is_log() || s.curve() == color::Curve::Linear {
        Cube::from_fn(SIZE, HDR_DOMAIN, f)
    } else {
        Cube::from_fn_shared(VIEW_SIZE, HDR_DOMAIN, f)
    }
}

/// A cube into an HDR sequence of `working` from `linear`, which gives a color as light
/// in the sequence's primaries (1 is reference white). Its entries hold the light; the
/// sequence's curve is worked out from them where the cube is used (`lut::Then`).
fn hdr_cube(working: WorkingSpace, linear: impl Fn([f32; 3]) -> [f32; 3]) -> Cube {
    let mut cube = Cube::from_fn(SIZE, HDR_DOMAIN, |v| linear(v).map(Then::light));
    cube.then = if working == WorkingSpace::Rec2100Hlg { Then::Hlg } else { Then::Pq };
    cube
}

/// A .cube or .3dl file: it takes full-range code values, as cameras' LUTs do, and
/// gives display Rec. 709, which an HDR sequence then takes as it takes any Rec. 709
/// picture.
pub fn file_cube(path: &Path, working: Working) -> Result<Cube> {
    let text = std::fs::read_to_string(path).with_context(|| tx!("LUT {path}", path = path.display()))?;
    let l = Lut::parse(&text, color::LutFormat::from_path(&path.to_string_lossy())).map_err(|e| anyhow::anyhow!(tx!("LUT {path}: {e}", path = path.display())))?;
    let gives_aces = Purpose::of(path).gives_aces();
    let given = move |v: [f32; 3]| l.apply(v.map(|x| (64.0 + 876.0 * x) / 1023.0));
    // One that gives ACEScct is an ACES project's picture as it is; any other project
    // takes it as its monitors would show it.
    if gives_aces && working.aces {
        return Ok(Cube::from_fn(SIZE, DOMAIN, given));
    }
    let shown = move |v: [f32; 3]| if gives_aces { aces::cct_to_output(given(v), aces::Output::Rec709) } else { given(v) };
    if working.aces {
        let back = aces::space_to_cct(ColorSpace::Rec709, Range::Full);
        return Ok(Cube::from_fn(SIZE, DOMAIN, move |v| back(shown(v))));
    }
    if !working.is_hdr() {
        return Ok(Cube::from_fn(SIZE, DOMAIN, shown));
    }
    let working = working.space;
    let pipe = pipeline(working);
    let input = InputTransform::new(ColorSpace::Rec709, Range::Full, &pipe, None);
    let output = OutputTransform::new(&pipe, working.output_space());
    Ok(hdr_cube(working, move |v| output.apply(input.convert(shown(v)))))
}

/// The compositor's LUT a sequence of `working` is shown through on an ordinary screen
/// (`shown`), baked the first time; 0 for Rec. 709, which is shown as it is.
pub fn view_lut(working: Working) -> u32 {
    static BAKED: OnceLock<Mutex<HashMap<WorkingSpace, u32>>> = OnceLock::new();
    if working.aces {
        return output_lut(working, false);
    }
    if !working.is_hdr() {
        return 0;
    }
    let working = working.space;
    *BAKED.get_or_init(Default::default).lock().unwrap().entry(working).or_insert_with(|| {
        let id = lut::register(Cube::from_fn(VIEW_SIZE, (0.0, 1.0), shower(working)));
        named().lock().unwrap().insert(id, format!("view {}", working.id()));
        id
    })
}

/// The compositor's LUT a sequence's picture goes through into a file that holds its HDR
/// (`hdr`) or does not; 0 where the canvas is given as it is. An ACES sequence's is the
/// ACES output transform, for Rec. 709 or for the HDR it is cut for.
pub fn output_lut(working: Working, hdr: bool) -> u32 {
    static BAKED: OnceLock<Mutex<HashMap<aces::Output, u32>>> = OnceLock::new();
    if !working.aces {
        return if hdr { 0 } else { view_lut(working) };
    }
    let output = working.output(hdr);
    // Rec. 709 is worked out for each pixel: a cube of it is too coarse near the edge of
    // what a display shows.
    if output == aces::Output::Rec709 {
        return lut::ACES_REC709;
    }
    *BAKED.get_or_init(Default::default).lock().unwrap().entry(output).or_insert_with(|| {
        let id = lut::register(aces_output_cube(output));
        named().lock().unwrap().insert(id, format!("aces output {output:?}"));
        id
    })
}

/// The ACES output transform as a cube over ACEScct.
pub fn aces_output_cube(output: aces::Output) -> Cube {
    Cube::from_fn(VIEW_SIZE, ACES_VIEW_DOMAIN, move |v| aces::cct_to_output(v, output))
}

/// The picture of a sequence of `working`, as its values are encoded, shown on an
/// ordinary Rec. 709 screen: an HDR sequence's tone mapped (what the monitors do on
/// the GPU, compositor's blit; this is its twin for measuring, and for renders that
/// hold no HDR).
#[cfg(test)]
pub fn shown(working: WorkingSpace, encoded: [f32; 3]) -> [f32; 3] {
    shower(working)(encoded)
}

/// `shown` for many colors: its tables are made once.
pub fn shower(working: WorkingSpace) -> impl Fn([f32; 3]) -> [f32; 3] {
    let pipe = pipeline(working);
    let input = InputTransform::new(working.output_space(), Range::Full, &pipe, None);
    let output = OutputTransform::display(&pipe);
    move |encoded| if working.is_hdr() { output.encode(input.convert(encoded)) } else { encoded }
}

/// A project's property: its viewing LUT, a LUT file's name in the luts folder of its
/// own library. The monitors show every sequence through it, and nothing else does:
/// not renders, sub-masters, picture files or scopes.
pub const VIEWING_LUT: &str = "editbrain.viewing_lut";
/// Preference (this machine's): "true" turns the viewing LUT off without unsetting it.
pub const VIEWING_LUT_OFF: &str = "color.viewing_lut_off";

static VIEWING_OFF: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// The viewing LUT is turned off on this machine (the preference, as the controller
/// keeps it said).
pub fn set_viewing_off(off: bool) {
    VIEWING_OFF.store(off, std::sync::atomic::Ordering::Relaxed);
}

pub fn viewing_off() -> bool {
    VIEWING_OFF.load(std::sync::atomic::Ordering::Relaxed)
}

/// `project`'s viewing LUT, by name.
pub fn viewing_lut(project: &Project) -> Option<String> {
    match project.props.get(VIEWING_LUT) {
        Some(Value::Text(s)) if !s.is_empty() => Some(s.clone()),
        _ => None,
    }
}

/// Where the open project's LUT `name` is: in the luts folder of one of its library's
/// parts.
pub fn project_lut(name: &str) -> Option<PathBuf> {
    project_libraries().into_iter().map(|l| l.join(LUTS).join(name)).find(|f| f.is_file())
}

/// What the monitors show a sequence of `working` through for `project`'s viewing LUT
/// (`Compositor::set_monitor_lut`): none when it has none or it is turned off; the
/// problem when it cannot be used (it is then left off).
///
/// One made for Rec. 709 (or not said) takes the picture as a screen shows it: a
/// Rec. 709 sequence's as it is, an HDR sequence's after its tone map, an ACES
/// project's after the output transform. One made for ACEScct takes an ACES project's
/// picture in place of the output transform, and no other project's.
pub fn monitor_lut(project: &Project, working: Working) -> (Option<(u32, bool)>, Option<String>) {
    static BAKED: OnceLock<Mutex<HashMap<String, u32>>> = OnceLock::new();
    let Some(name) = viewing_lut(project).filter(|_| !viewing_off()) else { return (None, None) };
    let made = || -> Result<(u32, bool)> {
        let path = project_lut(&name).with_context(|| tx!("viewing LUT {name} is not in the project's library here"))?;
        let m = std::fs::metadata(&path).with_context(|| tx!("viewing LUT {path}", path = path.display()))?;
        let for_aces = Purpose::of(&path).takes_aces();
        if for_aces && !working.aces {
            bail!(tx!("viewing LUT {name} was made for ACEScct: the project is not in ACES"));
        }
        let tone_mapped = working.is_hdr();
        let key = format!("{}@{:?}{}", path.display(), m.modified().ok(), if tone_mapped { format!(" after view {}", working.space.id()) } else { String::new() });
        let baked = BAKED.get_or_init(Default::default);
        let known = baked.lock().unwrap().get(&key).copied();
        let id = match known {
            Some(id) => id,
            None => {
                let cube = look_cube(&path)?;
                let cube = if tone_mapped {
                    let shown = shower(working.space);
                    Cube::from_fn(VIEW_SIZE, (0.0, 1.0), move |v| cube.apply(shown(v)))
                } else {
                    cube
                };
                let id = lut::register(cube);
                named().lock().unwrap().insert(id, format!("viewing {key}"));
                baked.lock().unwrap().insert(key, id);
                id
            }
        };
        Ok((id, working.aces && !for_aces))
    };
    match made() {
        Ok(m) => (Some(m), None),
        Err(e) => (None, Some(format!("{e:#}"))),
    }
}

/// The open project (its uid), and the folders of its own library's parts that are
/// here, found the first time they are asked for.
type OpenProject = (Option<String>, Option<Vec<PathBuf>>);

fn open_project() -> &'static Mutex<OpenProject> {
    static OPEN: OnceLock<Mutex<OpenProject>> = OnceLock::new();
    OPEN.get_or_init(Default::default)
}

/// Which project is open (none: closed): where its own LUTs are is found anew.
pub fn set_project(uid: Option<String>) {
    // What the last project's media was asked about is not this one's to ask.
    ingest::locations::forget_wanted();
    crate::correction::forget();
    *open_project().lock().unwrap() = (uid, None);
}

/// The open project's library has new parts.
pub fn forget_project_libraries() {
    open_project().lock().unwrap().1 = None;
}

/// The parts of the open project's own library that are here, this machine's first: a
/// LUT that belongs to the project, not to one clip's media (an adjustment layer's
/// look, the viewing LUT), is in the luts folder of one of them.
pub fn project_libraries() -> Vec<PathBuf> {
    let uid = {
        let open = open_project().lock().unwrap();
        if let Some(dirs) = &open.1 {
            return dirs.clone();
        }
        open.0.clone()
    };
    let Some(uid) = uid else { return Vec::new() };
    let all = crate::libraries::all();
    let mut own: Vec<&str> = all.iter().filter(|(_, _, g)| g.as_ref().is_some_and(|g| g.info.get(crate::controller::OWN_OF).map(String::as_str) == Some(&uid))).map(|(id, ..)| id.as_str()).collect();
    own.sort();
    let dirs: Vec<PathBuf> = own.first().and_then(|id| crate::libraries::library_of(id).ok()).map(|library| crate::libraries::parts_of(&library).into_iter().filter(|p| p.online).map(|p| p.dir).collect()).unwrap_or_default();
    let mut open = open_project().lock().unwrap();
    if open.0.as_deref() == Some(&uid) {
        open.1 = Some(dirs.clone());
    }
    dirs
}

/// The LUT files in `library`'s luts folder, by name, sorted.
pub fn library_luts(library: &Path) -> Vec<String> {
    let mut luts: Vec<String> = std::fs::read_dir(library.join(LUTS))
        .map(|d| d.flatten().map(|e| e.file_name().to_string_lossy().into_owned()).filter(|n| !n.starts_with('.') && !n.ends_with(".json")).collect())
        .unwrap_or_default();
    luts.sort();
    luts
}

/// Copy LUT file `from` into `library`'s luts folder; its name there. A file of the
/// same name is replaced only if it is the same LUT, else the copy is numbered.
pub fn import(library: &Path, from: &Path) -> Result<String> {
    let text = std::fs::read_to_string(from).with_context(|| tx!("reading {from}", from = from.display()))?;
    Lut::parse(&text, color::LutFormat::from_path(&from.to_string_lossy())).map_err(|e| anyhow::anyhow!(tx!("{from} is not a LUT: {e}", from = from.display())))?;
    let dir = library.join(LUTS);
    std::fs::create_dir_all(&dir)?;
    let stem = ingest::names::file_stem(&from.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "lut");
    let ext = ingest::names::file_name(&from.extension().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "cube");
    for n in 1.. {
        let name = if n == 1 { format!("{stem}.{ext}") } else { format!("{stem} {n}.{ext}") };
        let to = dir.join(&name);
        match std::fs::read_to_string(&to) {
            Ok(there) if there == text => return Ok(name),
            Ok(_) => continue,
            Err(_) => {
                let part = dir.join(format!(".{name}.part"));
                std::fs::write(&part, &text)?;
                std::fs::rename(&part, &to)?;
                return Ok(name);
            }
        }
    }
    unreachable!()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn settings_read_back() {
        for s in ["auto", "slog3-sgamut3cine", "rec2100-hlg", "lut:FX3 to 709.cube"] {
            assert_eq!(Input::parse(s).unwrap().text(), s);
        }
        assert_eq!(Input::parse("").unwrap(), Input::Auto);
        assert!(Input::parse("lut:../x.cube").is_err());
        assert!(Input::parse("nonsense").is_err());
    }

    #[test]
    fn tags_and_cameras_say_the_space() {
        let none = ingest::camera::Camera::default();
        assert_eq!(detected(&none, (1, 1, 1)), ColorSpace::Rec709);
        assert_eq!(detected(&none, (2, 2, 2)), ColorSpace::Rec709);
        assert_eq!(detected(&none, (9, 18, 9)), ColorSpace::Rec2100Hlg);
        assert_eq!(detected(&none, (9, 16, 9)), ColorSpace::Rec2100Pq);
        assert_eq!(detected(&none, (9, 14, 9)), ColorSpace::Rec2020);
        let sony = ingest::camera::Camera { log: Some("slog3-sgamut3cine".into()), ..Default::default() };
        assert_eq!(detected(&sony, (1, 1, 1)), ColorSpace::SLog3SGamut3Cine);
    }

    /// The baked cube gives what the color crate gives, between its entries too.
    /// Into an HDR sequence: an ordinary white is reference white (203 cd/m²: 58% of PQ,
    /// 75% of HLG), HDR of the sequence's own kind needs no LUT, and what the monitors
    /// show of an ordinary picture is that picture again.
    #[test]
    fn hdr_sequences_take_white_as_reference_white() {
        for (w, white) in [(WorkingSpace::Rec2100Pq, 0.5807), (WorkingSpace::Rec2100Hlg, 0.75)] {
            let cube = space_cube(ColorSpace::Rec709, w, false);
            let got = cube.apply([1.0; 3]);
            assert!(got.iter().all(|v| (v - white).abs() < 0.01), "{w:?}: white at {got:?}");
            let black = cube.apply([0.0; 3]);
            assert!(black.iter().all(|v| v.abs() < 0.01), "{w:?}: black at {black:?}");
            assert_eq!(lut_id(&Resolved::Space(w.output_space()), Working { space: w, aces: false }, false).unwrap(), 0);
            assert_ne!(lut_id(&Resolved::Space(ColorSpace::Rec709), Working { space: w, aces: false }, false).unwrap(), 0);
            // Shown on an ordinary screen: black is black, the picture rises with its
            // values, and white sits near 90%, the rest left for what is brighter.
            let greys: Vec<f32> = (0..=10).map(|i| shown(w, cube.apply([i as f32 / 10.0; 3]))[1]).collect();
            assert!(greys[0] < 0.005, "{w:?}: black shown at {}", greys[0]);
            assert!(greys.windows(2).all(|p| p[1] > p[0]), "{w:?}: {greys:?}");
            assert!((0.85..0.95).contains(&greys[10]), "{w:?}: white shown at {}", greys[10]);
            let peak = shown(w, w_peak(w));
            assert!(peak.iter().all(|v| *v > 0.99), "{w:?}: its brightest shown at {peak:?}");
            // Through the view LUT as the GPU has it, a gray never falls as it brightens.
            let view = Cube::from_fn(VIEW_SIZE, (0.0, 1.0), shower(w));
            let through: Vec<f32> = (0..=4000).map(|i| view.apply([i as f32 / 4000.0; 3])[1]).collect();
            let fall = through.windows(2).map(|p| p[0] - p[1]).fold(0.0, f32::max);
            assert!(fall < 1e-6, "{w:?}: the view LUT falls by {fall}");
            let red = shown(w, cube.apply([0.8, 0.3, 0.2]));
            assert!(red[0] > red[1] && red[1] > red[2], "{w:?}: {red:?}");
        }
        assert_eq!(view_lut(Working::default()), 0);
    }

    /// Baked as a picture is opened, so quickly: a space's cube, an HDR sequence's view
    /// LUT and ACES's cube. Timed here alone, so the tests of what they give can run on
    /// a slow machine.
    #[test]
    fn cubes_and_view_luts_bake_quickly() {
        // The limits are for a machine of 16 threads or more, as the tests run on it: all
        // at once, so with fewer threads this one shares them with more of the others, and
        // gets as much longer, up to twice (800 ms for ACES's cube on 8 threads).
        let threads = std::thread::available_parallelism().map_or(1, |n| n.get());
        let scale = (16.0 / threads as f64).clamp(1.0, 2.0);
        let limit = |ms: f64| std::time::Duration::from_secs_f64(ms * scale / 1000.0);
        for s in [ColorSpace::SLog3SGamut3Cine, ColorSpace::Rec2100Hlg, ColorSpace::Rec2100Pq, ColorSpace::Rec2020, ColorSpace::LogC3Awg3] {
            let t0 = std::time::Instant::now();
            space_cube(s, WorkingSpace::Rec709, false);
            assert!(t0.elapsed() < limit(40.0), "{s:?} took {:?} to bake (at most {:?} on {threads} threads)", t0.elapsed(), limit(40.0));
        }
        for w in [WorkingSpace::Rec2100Pq, WorkingSpace::Rec2100Hlg] {
            let t0 = std::time::Instant::now();
            Cube::from_fn(VIEW_SIZE, (0.0, 1.0), shower(w));
            assert!(t0.elapsed() < limit(200.0), "{w:?}: the view LUT took {:?} to bake (at most {:?} on {threads} threads)", t0.elapsed(), limit(200.0));
        }
        let t0 = std::time::Instant::now();
        aces_cube(ColorSpace::Rec709, false);
        assert!(t0.elapsed() < limit(400.0), "ACES's cube took {:?} to bake (at most {:?} on {threads} threads)", t0.elapsed(), limit(400.0));
    }

    /// A 1000 cd/m² white as an HDR sequence holds it.
    fn w_peak(w: WorkingSpace) -> [f32; 3] {
        if w == WorkingSpace::Rec2100Hlg { [1.0; 3] } else { [0.7518; 3] }
    }

    #[test]
    fn cubes_convert_as_the_colour_crate_does() {
        for s in [ColorSpace::SLog3SGamut3Cine, ColorSpace::Rec2100Hlg, ColorSpace::Rec2100Pq, ColorSpace::Rec2020, ColorSpace::LogC3Awg3] {
            let cube = space_cube(s, WorkingSpace::Rec709, false);
            let pipe = ColorPipeline::REC709;
            let (input, output) = (InputTransform::new(s, Range::Limited, &pipe, None), OutputTransform::display(&pipe));
            // Colors out of Rec. 709 are clipped to it, a kink between entries; colors
            // near it share their cells with the kink (2.5 8-bit codes at most).
            let (mut worst, mut clipped) = (0.0f32, 0.0f32);
            for i in 0..=20 {
                let v = i as f32 / 20.0;
                for c in [[v, v, v], [v, 0.3, 0.6], [0.8, v, 0.2]] {
                    let (got, want) = (cube.apply(c), output.encode(input.convert(c)));
                    let e = (0..3).map(|k| (got[k] - want[k]).abs()).fold(0.0, f32::max);
                    if want.iter().any(|&v| v <= 0.0 || v >= 1.0) {
                        clipped = clipped.max(e);
                    } else {
                        worst = worst.max(e);
                    }
                }
            }
            assert!(worst < 0.015, "{s:?}: worst {worst}");
            assert!(clipped < 0.05, "{s:?}: worst clipped {clipped}");
        }
        // Log mid gray (S-Log3 code 420 of 1023) comes out a plausible display gray.
        let grey = space_cube(ColorSpace::SLog3SGamut3Cine, WorkingSpace::Rec709, false).apply([(420.0 - 64.0) / 876.0; 3]);
        // The same gray in full-range R'G'B' planes is the code value itself.
        let full = space_cube(ColorSpace::SLog3SGamut3Cine, WorkingSpace::Rec709, true).apply([420.0 / 1023.0; 3]);
        assert!((full[0] - grey[0]).abs() < 0.004, "{full:?} {grey:?}");
        assert!(grey[0] > 0.3 && grey[0] < 0.55, "{grey:?}");
    }

    /// In an ACES project a picture made for a display is shown again as it was: into
    /// ACEScct through its cube and out through the output transform.
    /// Every picture has a LUT but ACEScct's own, each named apart from the same space's
    /// in a project that is not ACES (timeline renders are named by them).
    #[test]
    fn an_aces_project_shows_a_display_picture_as_it_was() {
        let aces = Working { space: WorkingSpace::Rec709, aces: true };
        let into = aces_cube(ColorSpace::Rec709, false);
        let exact = aces::space_to_cct(ColorSpace::Rec709, Range::Limited);
        let shown = |cct: [f32; 3]| aces::cct_to_output(cct, aces::Output::Rec709);
        let off = |a: [f32; 3], b: [f32; 3]| (0..3).map(|k| (a[k] - b[k]).abs()).fold(0.0, f32::max);
        // Colors between the cube's entries. ACES cannot show a display's brightest
        // saturated colors (a full green with no blue): those come back duller, by the
        // transform itself, and are counted apart.
        let mut hist = [0u32; 10];
        let (mut n, mut reached, mut sum, mut worst, mut worst_cube) = (0, 0, 0.0f32, (0.0f32, [0.0f32; 3]), (0.0f32, [0.0f32; 3]));
        for r in 0..=27 {
            for g in 0..=27 {
                for b in 0..=27 {
                    let c = [r as f32 / 27.0, g as f32 / 27.0, b as f32 / 27.0];
                    let (by_cube, by_math) = (shown(into.apply(c)), shown(exact(c)));
                    n += 1;
                    let e = off(by_cube, by_math);
                    if e > worst_cube.0 {
                        worst_cube = (e, c);
                    }
                    if off(by_math, c) < 0.002 {
                        reached += 1;
                        hist[(off(by_cube, c) * 250.0).min(9.0) as usize] += 1;
                        sum += off(by_cube, c);
                        if off(by_cube, c) > worst.0 {
                            worst = (off(by_cube, c), c);
                        }
                    }
                }
            }
        }
        // Of the colors ACES reaches, all but a few come back within one 8-bit step;
        // the few are beside those it cannot reach, where a weak channel is lost between
        // the cube's entries.
        let (mean, within) = (sum / reached as f32, hist[0] as f32 / reached as f32);
        assert!(reached as f32 / n as f32 > 0.95, "{reached} of {n} colors reached");
        assert!(mean < 0.0015 && within > 0.95, "mean {mean}, {within} within a step; worst {worst:?}, against the math {worst_cube:?}");
        let id = lut_id(&Resolved::Space(ColorSpace::Rec709), aces, false).unwrap();
        assert_ne!(id, 0);
        assert_eq!(lut_name(id), "rec709 to acescct");
        assert_eq!(lut_id(&Resolved::Space(ColorSpace::AcesCct), aces, false).unwrap(), 0);
        assert_ne!(lut_id(&Resolved::Space(ColorSpace::SLog3SGamut3Cine), aces, false).unwrap(), lut_id(&Resolved::Space(ColorSpace::SLog3SGamut3Cine), Working::default(), false).unwrap());
        assert_ne!(view_lut(aces), 0);
        assert_eq!(view_lut(aces), output_lut(aces, false));
        // A sequence cut for HDR is given to a file that holds it through the HDR transform.
        let pq = Working { space: WorkingSpace::Rec2100Pq, aces: true };
        assert_ne!(output_lut(pq, true), output_lut(pq, false));
        assert_eq!(output_lut(Working { space: WorkingSpace::Rec2100Pq, aces: false }, true), 0);
    }

    #[test]
    fn luts_are_copied_in_once() {
        let dir = std::env::temp_dir().join(format!("colour-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let from = dir.join("look.cube");
        std::fs::write(&from, "LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n").unwrap();
        let lib = dir.join("lib");
        assert_eq!(import(&lib, &from).unwrap(), "look.cube");
        assert_eq!(import(&lib, &from).unwrap(), "look.cube", "the same LUT again is the same file");
        std::fs::write(&from, "LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n0.5 0.5 0.5\n").unwrap();
        assert_eq!(import(&lib, &from).unwrap(), "look 2.cube", "another of the same name is numbered");
        let c = file_cube(&lib.join(LUTS).join("look 2.cube"), Working::default()).unwrap();
        // Code value 1023 of 1023 (white, full range) is 1.0947 normalized.
        let top = c.apply([(1023.0 - 64.0) / 876.0; 3]);
        assert!((top[0] - 0.5).abs() < 0.02, "{top:?}");
        std::fs::write(&from, "nonsense").unwrap();
        assert!(import(&lib, &from).is_err());
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
