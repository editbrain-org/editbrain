//! An OpenFX host for one plugin: the suites a plugin calls (properties, the image
//! effect, parameters, memory, threads, messages), the objects their handles point at,
//! and the actions that load a plugin, describe it, make an instance and render a frame.
//!
//! What it offers a plugin: the filter and general contexts with one source, and the
//! generator context; RGBA pictures in 32-bit float, premultiplied, whole frames at
//! full size (no tiles, no proxies); one value a setting, the one for the frame being
//! made (the engine works out a keyframed setting's value and sends it with the frame).
//! A plugin that asks for a source frame at another time is given the frame it has.
//! It has no overlays, no OpenGL render and no custom setting editors.

#![allow(non_upper_case_globals, non_snake_case)]

use text::tx;
use std::collections::BTreeMap;
use std::ffi::{CStr, CString, c_char, c_double, c_int, c_uint, c_void};
use std::sync::{Condvar, Mutex};

use anyhow::{Result, anyhow, bail};
use serde_json::{Value as Json, json};

/// The standard's names (build.rs, from openfx/include).
#[allow(dead_code)]
mod names {
    include!(concat!(env!("OUT_DIR"), "/names.rs"));
}
use names::*;

pub const OK: c_int = 0;
pub const FAILED: c_int = 1;
pub const ERR_FATAL: c_int = 2;
pub const ERR_UNKNOWN: c_int = 3;
pub const ERR_MISSING_HOST_FEATURE: c_int = 4;
pub const ERR_UNSUPPORTED: c_int = 5;
pub const ERR_MEMORY: c_int = 8;
pub const ERR_BAD_HANDLE: c_int = 9;
pub const ERR_BAD_INDEX: c_int = 10;
pub const ERR_VALUE: c_int = 11;
pub const REPLY_DEFAULT: c_int = 14;

pub fn status_name(st: c_int) -> String {
    match st {
        OK => "ok".into(),
        FAILED => "it failed".into(),
        ERR_FATAL => "a fatal error".into(),
        ERR_UNKNOWN => "an unknown error".into(),
        ERR_MISSING_HOST_FEATURE => "it needs something this host has not".into(),
        ERR_UNSUPPORTED => "not supported".into(),
        ERR_MEMORY => "out of memory".into(),
        ERR_BAD_HANDLE => "a bad handle".into(),
        ERR_BAD_INDEX => "a bad index".into(),
        ERR_VALUE => "a bad value".into(),
        REPLY_DEFAULT => "left to the host".into(),
        1000 => "it cannot take the picture as this host gives it".into(),
        n => format!("status {n}"),
    }
}

// Properties.

#[derive(Clone, Debug)]
pub enum Val {
    Int(c_int),
    Double(c_double),
    Text(CString),
    Pointer(*mut c_void),
}

/// A property set: what every OpenFX object is described by. Its handle is its address.
#[derive(Clone, Debug, Default)]
pub struct Props {
    map: BTreeMap<String, Vec<Val>>,
}

fn text(s: &str) -> Val {
    Val::Text(CString::new(s.replace('\0', "")).unwrap())
}

fn name_of(p: *const c_char) -> Option<String> {
    (!p.is_null()).then(|| unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned())
}

impl Props {
    pub fn set(&mut self, name: &CStr, vals: Vec<Val>) -> &mut Props {
        self.map.insert(name.to_string_lossy().into_owned(), vals);
        self
    }

    pub fn text(&mut self, name: &CStr, vals: &[&str]) -> &mut Props {
        self.set(name, vals.iter().map(|s| text(s)).collect())
    }

    pub fn names(&mut self, name: &CStr, vals: &[&CStr]) -> &mut Props {
        self.set(name, vals.iter().map(|s| Val::Text((*s).to_owned())).collect())
    }

    pub fn ints(&mut self, name: &CStr, vals: &[c_int]) -> &mut Props {
        self.set(name, vals.iter().map(|v| Val::Int(*v)).collect())
    }

    pub fn doubles(&mut self, name: &CStr, vals: &[f64]) -> &mut Props {
        self.set(name, vals.iter().map(|v| Val::Double(*v)).collect())
    }

    pub fn pointer(&mut self, name: &CStr, p: *mut c_void) -> &mut Props {
        self.set(name, vec![Val::Pointer(p)])
    }

    pub fn get(&self, name: &CStr) -> &[Val] {
        self.map.get(name.to_string_lossy().as_ref()).map_or(&[], |v| v.as_slice())
    }

    pub fn strings(&self, name: &CStr) -> Vec<String> {
        self.get(name).iter().filter_map(|v| if let Val::Text(s) = v { Some(s.to_string_lossy().into_owned()) } else { None }).collect()
    }

    pub fn string(&self, name: &CStr) -> String {
        self.strings(name).into_iter().next().unwrap_or_default()
    }

    pub fn numbers(&self, name: &CStr) -> Vec<f64> {
        self.get(name).iter().filter_map(|v| match v { Val::Int(i) => Some(*i as f64), Val::Double(d) => Some(*d), _ => None }).collect()
    }

    pub fn int(&self, name: &CStr) -> c_int {
        self.numbers(name).first().map_or(0, |v| *v as c_int)
    }
}

unsafe fn props<'a>(h: *mut c_void) -> Option<&'a mut Props> {
    unsafe { (h as *mut Props).as_mut() }
}

unsafe fn put(h: *mut c_void, name: *const c_char, index: c_int, v: Val) -> c_int {
    let (Some(p), Some(name)) = (unsafe { props(h) }, name_of(name)) else { return ERR_BAD_HANDLE };
    if index < 0 {
        return ERR_BAD_INDEX;
    }
    let list = p.map.entry(name).or_default();
    let filler = match &v {
        Val::Int(_) => Val::Int(0),
        Val::Double(_) => Val::Double(0.0),
        Val::Text(_) => text(""),
        Val::Pointer(_) => Val::Pointer(std::ptr::null_mut()),
    };
    while list.len() <= index as usize {
        list.push(filler.clone());
    }
    list[index as usize] = v;
    OK
}

unsafe fn got<'a>(h: *mut c_void, name: *const c_char, index: c_int) -> Result<&'a Val, c_int> {
    let (Some(p), Some(name)) = (unsafe { props(h) }, name_of(name)) else { return Err(ERR_BAD_HANDLE) };
    let Some(list) = p.map.get(&name) else { return Err(ERR_UNKNOWN) };
    list.get(index.max(0) as usize).filter(|_| index >= 0).ok_or(ERR_BAD_INDEX)
}

unsafe extern "C" fn prop_set_pointer(h: *mut c_void, name: *const c_char, index: c_int, v: *mut c_void) -> c_int {
    unsafe { put(h, name, index, Val::Pointer(v)) }
}

unsafe extern "C" fn prop_set_string(h: *mut c_void, name: *const c_char, index: c_int, v: *const c_char) -> c_int {
    let v = if v.is_null() { CString::default() } else { unsafe { CStr::from_ptr(v) }.to_owned() };
    unsafe { put(h, name, index, Val::Text(v)) }
}

unsafe extern "C" fn prop_set_double(h: *mut c_void, name: *const c_char, index: c_int, v: c_double) -> c_int {
    unsafe { put(h, name, index, Val::Double(v)) }
}

unsafe extern "C" fn prop_set_int(h: *mut c_void, name: *const c_char, index: c_int, v: c_int) -> c_int {
    unsafe { put(h, name, index, Val::Int(v)) }
}

unsafe extern "C" fn prop_set_pointer_n(h: *mut c_void, name: *const c_char, count: c_int, v: *const *mut c_void) -> c_int {
    (0..count).map(|i| unsafe { put(h, name, i, Val::Pointer(*v.add(i as usize))) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_set_string_n(h: *mut c_void, name: *const c_char, count: c_int, v: *const *const c_char) -> c_int {
    (0..count).map(|i| unsafe { prop_set_string(h, name, i, *v.add(i as usize)) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_set_double_n(h: *mut c_void, name: *const c_char, count: c_int, v: *const c_double) -> c_int {
    (0..count).map(|i| unsafe { put(h, name, i, Val::Double(*v.add(i as usize))) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_set_int_n(h: *mut c_void, name: *const c_char, count: c_int, v: *const c_int) -> c_int {
    (0..count).map(|i| unsafe { put(h, name, i, Val::Int(*v.add(i as usize))) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_get_pointer(h: *mut c_void, name: *const c_char, index: c_int, out: *mut *mut c_void) -> c_int {
    match unsafe { got(h, name, index) } {
        Ok(Val::Pointer(p)) => unsafe { *out = *p },
        Ok(_) => return ERR_VALUE,
        Err(e) => return e,
    }
    OK
}

unsafe extern "C" fn prop_get_string(h: *mut c_void, name: *const c_char, index: c_int, out: *mut *mut c_char) -> c_int {
    match unsafe { got(h, name, index) } {
        // The plugin reads it until the property next changes, as the standard says.
        Ok(Val::Text(s)) => unsafe { *out = s.as_ptr() as *mut c_char },
        Ok(_) => return ERR_VALUE,
        Err(e) => return e,
    }
    OK
}

unsafe extern "C" fn prop_get_double(h: *mut c_void, name: *const c_char, index: c_int, out: *mut c_double) -> c_int {
    match unsafe { got(h, name, index) } {
        Ok(Val::Double(d)) => unsafe { *out = *d },
        Ok(Val::Int(i)) => unsafe { *out = *i as c_double },
        Ok(_) => return ERR_VALUE,
        Err(e) => return e,
    }
    OK
}

unsafe extern "C" fn prop_get_int(h: *mut c_void, name: *const c_char, index: c_int, out: *mut c_int) -> c_int {
    match unsafe { got(h, name, index) } {
        Ok(Val::Int(i)) => unsafe { *out = *i },
        Ok(Val::Double(d)) => unsafe { *out = *d as c_int },
        Ok(_) => return ERR_VALUE,
        Err(e) => return e,
    }
    OK
}

unsafe extern "C" fn prop_get_pointer_n(h: *mut c_void, name: *const c_char, count: c_int, out: *mut *mut c_void) -> c_int {
    (0..count).map(|i| unsafe { prop_get_pointer(h, name, i, out.add(i as usize)) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_get_string_n(h: *mut c_void, name: *const c_char, count: c_int, out: *mut *mut c_char) -> c_int {
    (0..count).map(|i| unsafe { prop_get_string(h, name, i, out.add(i as usize)) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_get_double_n(h: *mut c_void, name: *const c_char, count: c_int, out: *mut c_double) -> c_int {
    (0..count).map(|i| unsafe { prop_get_double(h, name, i, out.add(i as usize)) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_get_int_n(h: *mut c_void, name: *const c_char, count: c_int, out: *mut c_int) -> c_int {
    (0..count).map(|i| unsafe { prop_get_int(h, name, i, out.add(i as usize)) }).find(|s| *s != OK).unwrap_or(OK)
}

unsafe extern "C" fn prop_reset(h: *mut c_void, name: *const c_char) -> c_int {
    let (Some(p), Some(name)) = (unsafe { props(h) }, name_of(name)) else { return ERR_BAD_HANDLE };
    p.map.remove(&name);
    OK
}

unsafe extern "C" fn prop_get_dimension(h: *mut c_void, name: *const c_char, count: *mut c_int) -> c_int {
    let (Some(p), Some(name)) = (unsafe { props(h) }, name_of(name)) else { return ERR_BAD_HANDLE };
    // A property not set has no values: plugins count a list this way.
    unsafe { *count = p.map.get(&name).map_or(0, |l| l.len() as c_int) };
    OK
}

#[repr(C)]
pub struct PropertySuite {
    set_pointer: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut c_void) -> c_int,
    set_string: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *const c_char) -> c_int,
    set_double: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, c_double) -> c_int,
    set_int: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, c_int) -> c_int,
    set_pointer_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *const *mut c_void) -> c_int,
    set_string_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *const *const c_char) -> c_int,
    set_double_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *const c_double) -> c_int,
    set_int_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *const c_int) -> c_int,
    get_pointer: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut *mut c_void) -> c_int,
    get_string: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut *mut c_char) -> c_int,
    get_double: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut c_double) -> c_int,
    get_int: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut c_int) -> c_int,
    get_pointer_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut *mut c_void) -> c_int,
    get_string_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut *mut c_char) -> c_int,
    get_double_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut c_double) -> c_int,
    get_int_n: unsafe extern "C" fn(*mut c_void, *const c_char, c_int, *mut c_int) -> c_int,
    reset: unsafe extern "C" fn(*mut c_void, *const c_char) -> c_int,
    get_dimension: unsafe extern "C" fn(*mut c_void, *const c_char, *mut c_int) -> c_int,
}

static PROPERTY_SUITE: PropertySuite = PropertySuite {
    set_pointer: prop_set_pointer,
    set_string: prop_set_string,
    set_double: prop_set_double,
    set_int: prop_set_int,
    set_pointer_n: prop_set_pointer_n,
    set_string_n: prop_set_string_n,
    set_double_n: prop_set_double_n,
    set_int_n: prop_set_int_n,
    get_pointer: prop_get_pointer,
    get_string: prop_get_string,
    get_double: prop_get_double,
    get_int: prop_get_int,
    get_pointer_n: prop_get_pointer_n,
    get_string_n: prop_get_string_n,
    get_double_n: prop_get_double_n,
    get_int_n: prop_get_int_n,
    reset: prop_reset,
    get_dimension: prop_get_dimension,
};

// The objects.

/// What a setting's values are: (0 whole numbers, 1 numbers, 2 text, 3 none; how many).
fn shape_of(kind: &str) -> (c_int, usize) {
    let is = |c: &CStr| kind == c.to_string_lossy();
    if is(kOfxParamTypeInteger) || is(kOfxParamTypeBoolean) || is(kOfxParamTypeChoice) {
        (0, 1)
    } else if is(kOfxParamTypeInteger2D) {
        (0, 2)
    } else if is(kOfxParamTypeInteger3D) {
        (0, 3)
    } else if is(kOfxParamTypeDouble) {
        (1, 1)
    } else if is(kOfxParamTypeDouble2D) {
        (1, 2)
    } else if is(kOfxParamTypeDouble3D) || is(kOfxParamTypeRGB) {
        (1, 3)
    } else if is(kOfxParamTypeRGBA) {
        (1, 4)
    } else if is(kOfxParamTypeString) || is(kOfxParamTypeCustom) {
        (2, 1)
    } else {
        (3, 0)
    }
}

#[derive(Clone)]
pub struct Param {
    pub name: String,
    pub kind: String,
    pub props: Box<Props>,
    pub ints: [c_int; 4],
    pub doubles: [c_double; 4],
    pub text: CString,
}

impl Param {
    /// A place or a length in the picture whose default the plugin gives as a fraction
    /// of the frame: what each of its numbers is multiplied by to be the pixels the
    /// plugin reads. None for any other setting. Such a setting is kept as fractions
    /// everywhere outside the plugin, so it means the same at any sequence size.
    fn fraction(&self) -> Option<[f64; 2]> {
        if shape_of(&self.kind).0 != 1 || self.props.string(kOfxParamPropDefaultCoordinateSystem) != kOfxParamCoordinatesNormalised.to_string_lossy() {
            return None;
        }
        let (w, h) = size();
        let (w, h) = (w as f64, h as f64);
        let kind = self.props.string(kOfxParamPropDoubleType);
        let is = |names: &[&CStr]| names.iter().any(|n| kind == n.to_string_lossy());
        if is(&[kOfxParamDoubleTypeX, kOfxParamDoubleTypeXAbsolute]) {
            Some([w, w])
        } else if is(&[kOfxParamDoubleTypeY, kOfxParamDoubleTypeYAbsolute]) {
            Some([h, h])
        } else if is(&[kOfxParamDoubleTypeXY, kOfxParamDoubleTypeXYAbsolute]) {
            Some([w, h])
        } else {
            None
        }
    }

    /// Its values put back to what its description says they start as.
    fn to_default(&mut self) {
        let (shape, n) = shape_of(&self.kind);
        let d = self.props.get(kOfxParamPropDefault).to_vec();
        let by = self.fraction();
        for i in 0..n {
            match (shape, d.get(i)) {
                (0, Some(v)) => self.ints[i] = match v { Val::Int(x) => *x, Val::Double(x) => *x as c_int, _ => 0 },
                (1, Some(v)) => self.doubles[i] = match v { Val::Double(x) => *x, Val::Int(x) => *x as f64, _ => 0.0 } * by.map_or(1.0, |b| b[i % 2]),
                (2, Some(Val::Text(s))) => self.text = s.clone(),
                _ => {}
            }
        }
    }
}

pub struct ParamSet {
    pub props: Box<Props>,
    pub list: Vec<Box<Param>>,
}

/// A source or output picture, rows from the bottom as OpenFX has them.
pub struct Frame {
    pub data: Vec<f32>,
    pub width: usize,
    pub height: usize,
}

pub struct Clip {
    pub name: String,
    pub props: Box<Props>,
    pub frame: Option<Frame>,
}

/// An effect: its description, or an instance of it.
pub struct Effect {
    pub props: Box<Props>,
    pub params: Box<ParamSet>,
    pub clips: Vec<Box<Clip>>,
}

impl Effect {
    fn new() -> Box<Effect> {
        let mut props = Box::<Props>::default();
        props.names(kOfxPropType, &[kOfxTypeImageEffect]);
        let mut set = Box::<Props>::default();
        set.names(kOfxPropType, &[kOfxTypeParameter]);
        Box::new(Effect { props, params: Box::new(ParamSet { props: set, list: Vec::new() }), clips: Vec::new() })
    }

    fn copy(&self) -> Box<Effect> {
        Box::new(Effect {
            props: self.props.clone(),
            params: Box::new(ParamSet { props: self.params.props.clone(), list: self.params.list.clone() }),
            clips: self.clips.iter().map(|c| Box::new(Clip { name: c.name.clone(), props: c.props.clone(), frame: None })).collect(),
        })
    }

    pub fn clip(&mut self, name: &CStr) -> Option<&mut Clip> {
        let name = name.to_string_lossy();
        self.clips.iter_mut().find(|c| c.name == name).map(|c| &mut **c)
    }

    pub fn param(&mut self, name: &str) -> Option<&mut Param> {
        self.params.list.iter_mut().find(|p| p.name == name).map(|p| &mut **p)
    }
}

// The image effect suite.

unsafe fn effect<'a>(h: *mut c_void) -> Option<&'a mut Effect> {
    unsafe { (h as *mut Effect).as_mut() }
}

unsafe extern "C" fn get_property_set(h: *mut c_void, out: *mut *mut c_void) -> c_int {
    let Some(e) = (unsafe { effect(h) }) else { return ERR_BAD_HANDLE };
    unsafe { *out = &mut *e.props as *mut Props as *mut c_void };
    OK
}

unsafe extern "C" fn get_param_set(h: *mut c_void, out: *mut *mut c_void) -> c_int {
    let Some(e) = (unsafe { effect(h) }) else { return ERR_BAD_HANDLE };
    unsafe { *out = &mut *e.params as *mut ParamSet as *mut c_void };
    OK
}

unsafe extern "C" fn clip_define(h: *mut c_void, name: *const c_char, out: *mut *mut c_void) -> c_int {
    let (Some(e), Some(name)) = (unsafe { effect(h) }, name_of(name)) else { return ERR_BAD_HANDLE };
    if !e.clips.iter().any(|c| c.name == name) {
        let mut props = Box::<Props>::default();
        props.names(kOfxPropType, &[kOfxTypeClip]).text(kOfxPropName, &[&name]).text(kOfxPropLabel, &[&name]);
        props.ints(kOfxImageClipPropOptional, &[0]).ints(kOfxImageClipPropIsMask, &[0]).ints(kOfxImageEffectPropSupportsTiles, &[1]).ints(kOfxImageEffectPropTemporalClipAccess, &[0]);
        e.clips.push(Box::new(Clip { name: name.clone(), props, frame: None }));
    }
    let c = e.clips.iter_mut().find(|c| c.name == name).unwrap();
    if !out.is_null() {
        unsafe { *out = &mut *c.props as *mut Props as *mut c_void };
    }
    OK
}

unsafe extern "C" fn clip_get_handle(h: *mut c_void, name: *const c_char, clip: *mut *mut c_void, out: *mut *mut c_void) -> c_int {
    let (Some(e), Some(name)) = (unsafe { effect(h) }, name_of(name)) else { return ERR_BAD_HANDLE };
    let Some(c) = e.clips.iter_mut().find(|c| c.name == name) else { return ERR_BAD_HANDLE };
    if !clip.is_null() {
        unsafe { *clip = &mut **c as *mut Clip as *mut c_void };
    }
    if !out.is_null() {
        unsafe { *out = &mut *c.props as *mut Props as *mut c_void };
    }
    OK
}

unsafe extern "C" fn clip_get_property_set(clip: *mut c_void, out: *mut *mut c_void) -> c_int {
    let Some(c) = (unsafe { (clip as *mut Clip).as_mut() }) else { return ERR_BAD_HANDLE };
    unsafe { *out = &mut *c.props as *mut Props as *mut c_void };
    OK
}

/// A picture's property set, made for each clipGetImage and freed by clipReleaseImage.
fn image_props(clip: &mut Clip) -> Option<Box<Props>> {
    let f = clip.frame.as_mut()?;
    let mut p = Box::<Props>::default();
    p.names(kOfxPropType, &[kOfxTypeImage]);
    p.names(kOfxImageEffectPropPixelDepth, &[kOfxBitDepthFloat]).names(kOfxImageEffectPropComponents, &[kOfxImageComponentRGBA]);
    p.names(kOfxImageEffectPropPreMultiplication, &[kOfxImagePreMultiplied]).names(kOfxImagePropField, &[kOfxImageFieldNone]);
    p.doubles(kOfxImageEffectPropRenderScale, &[1.0, 1.0]).doubles(kOfxImagePropPixelAspectRatio, &[1.0]);
    p.pointer(kOfxImagePropData, f.data.as_mut_ptr() as *mut c_void);
    let rect = [0, 0, f.width as c_int, f.height as c_int];
    p.ints(kOfxImagePropBounds, &rect).ints(kOfxImagePropRegionOfDefinition, &rect).ints(kOfxImagePropRowBytes, &[(f.width * 16) as c_int]);
    p.text(kOfxImagePropUniqueIdentifier, &[&format!("{}-{:p}", clip.name, f.data.as_ptr())]);
    Some(p)
}

unsafe extern "C" fn clip_get_image(clip: *mut c_void, _time: c_double, _region: *const c_void, out: *mut *mut c_void) -> c_int {
    let Some(c) = (unsafe { (clip as *mut Clip).as_mut() }) else { return ERR_BAD_HANDLE };
    let Some(p) = image_props(c) else { return FAILED };
    unsafe { *out = Box::into_raw(p) as *mut c_void };
    OK
}

unsafe extern "C" fn clip_release_image(image: *mut c_void) -> c_int {
    if image.is_null() {
        return ERR_BAD_HANDLE;
    }
    drop(unsafe { Box::from_raw(image as *mut Props) });
    OK
}

#[repr(C)]
struct RectD {
    x1: c_double,
    y1: c_double,
    x2: c_double,
    y2: c_double,
}

unsafe extern "C" fn clip_get_rod(clip: *mut c_void, _time: c_double, out: *mut RectD) -> c_int {
    let Some(c) = (unsafe { (clip as *mut Clip).as_mut() }) else { return ERR_BAD_HANDLE };
    let (w, h) = c.frame.as_ref().map_or_else(|| size(), |f| (f.width, f.height));
    unsafe { *out = RectD { x1: 0.0, y1: 0.0, x2: w as f64, y2: h as f64 } };
    OK
}

unsafe extern "C" fn abort(_effect: *mut c_void) -> c_int {
    0
}

unsafe extern "C" fn image_memory_alloc(_instance: *mut c_void, bytes: usize, out: *mut *mut c_void) -> c_int {
    let mut block = vec![0u64; bytes.div_ceil(8).max(1)].into_boxed_slice();
    let p = block.as_mut_ptr();
    std::mem::forget(block);
    // The handle is the block: a u64 before it holds how long it is.
    let boxed = Box::new((p, bytes.div_ceil(8).max(1)));
    unsafe { *out = Box::into_raw(boxed) as *mut c_void };
    OK
}

unsafe extern "C" fn image_memory_free(handle: *mut c_void) -> c_int {
    if handle.is_null() {
        return ERR_BAD_HANDLE;
    }
    let (p, n) = *unsafe { Box::from_raw(handle as *mut (*mut u64, usize)) };
    drop(unsafe { Vec::from_raw_parts(p, n, n) });
    OK
}

unsafe extern "C" fn image_memory_lock(handle: *mut c_void, out: *mut *mut c_void) -> c_int {
    let Some(b) = (unsafe { (handle as *mut (*mut u64, usize)).as_ref() }) else { return ERR_BAD_HANDLE };
    unsafe { *out = b.0 as *mut c_void };
    OK
}

unsafe extern "C" fn image_memory_unlock(_handle: *mut c_void) -> c_int {
    OK
}

#[repr(C)]
pub struct ImageEffectSuite {
    get_property_set: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> c_int,
    get_param_set: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> c_int,
    clip_define: unsafe extern "C" fn(*mut c_void, *const c_char, *mut *mut c_void) -> c_int,
    clip_get_handle: unsafe extern "C" fn(*mut c_void, *const c_char, *mut *mut c_void, *mut *mut c_void) -> c_int,
    clip_get_property_set: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> c_int,
    clip_get_image: unsafe extern "C" fn(*mut c_void, c_double, *const c_void, *mut *mut c_void) -> c_int,
    clip_release_image: unsafe extern "C" fn(*mut c_void) -> c_int,
    clip_get_rod: unsafe extern "C" fn(*mut c_void, c_double, *mut RectD) -> c_int,
    abort: unsafe extern "C" fn(*mut c_void) -> c_int,
    image_memory_alloc: unsafe extern "C" fn(*mut c_void, usize, *mut *mut c_void) -> c_int,
    image_memory_free: unsafe extern "C" fn(*mut c_void) -> c_int,
    image_memory_lock: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> c_int,
    image_memory_unlock: unsafe extern "C" fn(*mut c_void) -> c_int,
}

static IMAGE_EFFECT_SUITE: ImageEffectSuite = ImageEffectSuite {
    get_property_set,
    get_param_set,
    clip_define,
    clip_get_handle,
    clip_get_property_set,
    clip_get_image,
    clip_release_image,
    clip_get_rod,
    abort,
    image_memory_alloc,
    image_memory_free,
    image_memory_lock,
    image_memory_unlock,
};

// The parameter suite.

unsafe extern "C" fn param_define(set: *mut c_void, kind: *const c_char, name: *const c_char, out: *mut *mut c_void) -> c_int {
    let (Some(s), Some(kind), Some(name)) = (unsafe { (set as *mut ParamSet).as_mut() }, name_of(kind), name_of(name)) else { return ERR_BAD_HANDLE };
    if s.list.iter().any(|p| p.name == name) {
        return ERR_VALUE; // kOfxStatErrExists is 6; a name twice is the plugin's mistake either way
    }
    let (shape, n) = shape_of(&kind);
    let mut props = Box::<Props>::default();
    props.names(kOfxPropType, &[kOfxTypeParameter]).text(kOfxPropName, &[&name]).text(kOfxPropLabel, &[&name]).text(kOfxParamPropType, &[&kind]);
    props.text(kOfxParamPropScriptName, &[&name]).text(kOfxParamPropHint, &[""]).text(kOfxParamPropParent, &[""]);
    props.ints(kOfxParamPropSecret, &[0]).ints(kOfxParamPropEnabled, &[1]).ints(kOfxParamPropAnimates, &[1]).ints(kOfxParamPropEvaluateOnChange, &[1]).ints(kOfxParamPropPersistant, &[1]);
    props.ints(kOfxParamPropIsAnimating, &[0]).ints(kOfxParamPropIsAutoKeying, &[0]).ints(kOfxParamPropPluginMayWrite, &[0]);
    match shape {
        0 => {
            props.ints(kOfxParamPropDefault, &vec![0; n]).ints(kOfxParamPropMin, &vec![c_int::MIN; n]).ints(kOfxParamPropMax, &vec![c_int::MAX; n]);
            props.ints(kOfxParamPropDisplayMin, &vec![c_int::MIN; n]).ints(kOfxParamPropDisplayMax, &vec![c_int::MAX; n]);
        }
        1 => {
            props.doubles(kOfxParamPropDefault, &vec![0.0; n]).doubles(kOfxParamPropMin, &vec![-f64::MAX; n]).doubles(kOfxParamPropMax, &vec![f64::MAX; n]);
            props.doubles(kOfxParamPropDisplayMin, &vec![-f64::MAX; n]).doubles(kOfxParamPropDisplayMax, &vec![f64::MAX; n]);
            props.doubles(kOfxParamPropIncrement, &[1.0]).ints(kOfxParamPropDigits, &[2]).names(kOfxParamPropDoubleType, &[kOfxParamDoubleTypePlain]);
            // There from the start, as the standard has it since 1.2: a plugin asks whether a
            // host takes defaults given as fractions of the frame by reading this, and one
            // that finds it missing works the fractions out itself behind a hidden setting
            // (Natron's rectangles: their numbers then meant fractions while saying pixels).
            props.names(kOfxParamPropDefaultCoordinateSystem, &[kOfxParamCoordinatesCanonical]);
        }
        2 => {
            props.text(kOfxParamPropDefault, &[""]).names(kOfxParamPropStringMode, &[kOfxParamStringIsSingleLine]);
        }
        _ => {}
    }
    s.list.push(Box::new(Param { name, kind, props, ints: [0; 4], doubles: [0.0; 4], text: CString::default() }));
    if !out.is_null() {
        let p = s.list.last_mut().unwrap();
        unsafe { *out = &mut *p.props as *mut Props as *mut c_void };
    }
    OK
}

unsafe extern "C" fn param_get_handle(set: *mut c_void, name: *const c_char, param: *mut *mut c_void, out: *mut *mut c_void) -> c_int {
    let (Some(s), Some(name)) = (unsafe { (set as *mut ParamSet).as_mut() }, name_of(name)) else { return ERR_BAD_HANDLE };
    let Some(p) = s.list.iter_mut().find(|p| p.name == name) else { return ERR_UNKNOWN };
    if !param.is_null() {
        unsafe { *param = &mut **p as *mut Param as *mut c_void };
    }
    if !out.is_null() {
        unsafe { *out = &mut *p.props as *mut Props as *mut c_void };
    }
    OK
}

unsafe extern "C" fn param_set_get_property_set(set: *mut c_void, out: *mut *mut c_void) -> c_int {
    let Some(s) = (unsafe { (set as *mut ParamSet).as_mut() }) else { return ERR_BAD_HANDLE };
    unsafe { *out = &mut *s.props as *mut Props as *mut c_void };
    OK
}

unsafe extern "C" fn param_get_property_set(param: *mut c_void, out: *mut *mut c_void) -> c_int {
    let Some(p) = (unsafe { (param as *mut Param).as_mut() }) else { return ERR_BAD_HANDLE };
    unsafe { *out = &mut *p.props as *mut Props as *mut c_void };
    OK
}

/// For the C part (shim.c): a parameter's shape.
#[unsafe(no_mangle)]
unsafe extern "C" fn eb_param_shape(param: *mut c_void, kind: *mut c_int, count: *mut c_int) -> c_int {
    let Some(p) = (unsafe { (param as *mut Param).as_ref() }) else { return 1 };
    let (shape, n) = shape_of(&p.kind);
    unsafe {
        *kind = shape;
        *count = n as c_int;
    }
    0
}

#[unsafe(no_mangle)]
unsafe extern "C" fn eb_param_get(param: *mut c_void, ints: *mut c_int, doubles: *mut c_double, text: *mut *const c_char) -> c_int {
    let Some(p) = (unsafe { (param as *mut Param).as_ref() }) else { return 1 };
    unsafe {
        std::ptr::copy_nonoverlapping(p.ints.as_ptr(), ints, 4);
        std::ptr::copy_nonoverlapping(p.doubles.as_ptr(), doubles, 4);
        *text = p.text.as_ptr();
    }
    0
}

#[unsafe(no_mangle)]
unsafe extern "C" fn eb_param_set(param: *mut c_void, ints: *const c_int, doubles: *const c_double, text: *const c_char) -> c_int {
    let Some(p) = (unsafe { (param as *mut Param).as_mut() }) else { return 1 };
    unsafe {
        std::ptr::copy_nonoverlapping(ints, p.ints.as_mut_ptr(), 4);
        std::ptr::copy_nonoverlapping(doubles, p.doubles.as_mut_ptr(), 4);
        if !text.is_null() {
            p.text = CStr::from_ptr(text).to_owned();
        }
    }
    0
}

/// What a plugin said (its messages), until the reply that carries them.
pub static SAID: Mutex<Vec<String>> = Mutex::new(Vec::new());

#[unsafe(no_mangle)]
unsafe extern "C" fn eb_message(_handle: *mut c_void, kind: *const c_char, _id: *const c_char, text: *const c_char, _persistent: c_int) -> c_int {
    let kind = name_of(kind).unwrap_or_default();
    let said = name_of(text).unwrap_or_default();
    if !said.is_empty() {
        SAID.lock().unwrap().push(said);
    }
    // A question has no one to answer it here: yes.
    if kind == kOfxMessageQuestion.to_string_lossy() { 12 /* kOfxStatReplyYes */ } else { OK }
}

unsafe extern "C" {
    fn eb_paramGetValue(param: *mut c_void, ...) -> c_int;
    fn eb_paramGetValueAtTime(param: *mut c_void, time: c_double, ...) -> c_int;
    fn eb_paramGetDerivative(param: *mut c_void, time: c_double, ...) -> c_int;
    fn eb_paramGetIntegral(param: *mut c_void, time1: c_double, time2: c_double, ...) -> c_int;
    fn eb_paramSetValue(param: *mut c_void, ...) -> c_int;
    fn eb_paramSetValueAtTime(param: *mut c_void, time: c_double, ...) -> c_int;
    fn eb_message_v(handle: *mut c_void, kind: *const c_char, id: *const c_char, format: *const c_char, ...) -> c_int;
    fn eb_persistent_message_v(handle: *mut c_void, kind: *const c_char, id: *const c_char, format: *const c_char, ...) -> c_int;
}

unsafe extern "C" fn param_get_num_keys(_param: *mut c_void, out: *mut c_uint) -> c_int {
    unsafe { *out = 0 };
    OK
}

unsafe extern "C" fn param_get_key_time(_param: *mut c_void, _nth: c_uint, _out: *mut c_double) -> c_int {
    ERR_BAD_INDEX
}

unsafe extern "C" fn param_get_key_index(_param: *mut c_void, _time: c_double, _direction: c_int, _out: *mut c_int) -> c_int {
    FAILED
}

unsafe extern "C" fn param_delete_key(_param: *mut c_void, _time: c_double) -> c_int {
    ERR_BAD_INDEX
}

unsafe extern "C" fn param_delete_all_keys(_param: *mut c_void) -> c_int {
    OK
}

unsafe extern "C" fn param_copy(to: *mut c_void, from: *mut c_void, _offset: c_double, _range: *const c_void) -> c_int {
    let (Some(to), Some(from)) = (unsafe { (to as *mut Param).as_mut() }, unsafe { (from as *mut Param).as_ref() }) else { return ERR_BAD_HANDLE };
    (to.ints, to.doubles, to.text) = (from.ints, from.doubles, from.text.clone());
    OK
}

unsafe extern "C" fn param_edit_begin(_set: *mut c_void, _name: *const c_char) -> c_int {
    OK
}

unsafe extern "C" fn param_edit_end(_set: *mut c_void) -> c_int {
    OK
}

#[repr(C)]
pub struct ParameterSuite {
    define: unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *mut *mut c_void) -> c_int,
    get_handle: unsafe extern "C" fn(*mut c_void, *const c_char, *mut *mut c_void, *mut *mut c_void) -> c_int,
    set_get_property_set: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> c_int,
    get_property_set: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> c_int,
    get_value: unsafe extern "C" fn(*mut c_void, ...) -> c_int,
    get_value_at_time: unsafe extern "C" fn(*mut c_void, c_double, ...) -> c_int,
    get_derivative: unsafe extern "C" fn(*mut c_void, c_double, ...) -> c_int,
    get_integral: unsafe extern "C" fn(*mut c_void, c_double, c_double, ...) -> c_int,
    set_value: unsafe extern "C" fn(*mut c_void, ...) -> c_int,
    set_value_at_time: unsafe extern "C" fn(*mut c_void, c_double, ...) -> c_int,
    get_num_keys: unsafe extern "C" fn(*mut c_void, *mut c_uint) -> c_int,
    get_key_time: unsafe extern "C" fn(*mut c_void, c_uint, *mut c_double) -> c_int,
    get_key_index: unsafe extern "C" fn(*mut c_void, c_double, c_int, *mut c_int) -> c_int,
    delete_key: unsafe extern "C" fn(*mut c_void, c_double) -> c_int,
    delete_all_keys: unsafe extern "C" fn(*mut c_void) -> c_int,
    copy: unsafe extern "C" fn(*mut c_void, *mut c_void, c_double, *const c_void) -> c_int,
    edit_begin: unsafe extern "C" fn(*mut c_void, *const c_char) -> c_int,
    edit_end: unsafe extern "C" fn(*mut c_void) -> c_int,
}

static PARAMETER_SUITE: ParameterSuite = ParameterSuite {
    define: param_define,
    get_handle: param_get_handle,
    set_get_property_set: param_set_get_property_set,
    get_property_set: param_get_property_set,
    get_value: eb_paramGetValue,
    get_value_at_time: eb_paramGetValueAtTime,
    get_derivative: eb_paramGetDerivative,
    get_integral: eb_paramGetIntegral,
    set_value: eb_paramSetValue,
    set_value_at_time: eb_paramSetValueAtTime,
    get_num_keys: param_get_num_keys,
    get_key_time: param_get_key_time,
    get_key_index: param_get_key_index,
    delete_key: param_delete_key,
    delete_all_keys: param_delete_all_keys,
    copy: param_copy,
    edit_begin: param_edit_begin,
    edit_end: param_edit_end,
};

// Memory, threads, messages.

unsafe extern "C" fn memory_alloc(_handle: *mut c_void, bytes: usize, out: *mut *mut c_void) -> c_int {
    let words = bytes.div_ceil(16) + 1;
    let mut block = vec![0u128; words].into_boxed_slice();
    block[0] = words as u128;
    let p = block.as_mut_ptr();
    std::mem::forget(block);
    unsafe { *out = p.add(1) as *mut c_void };
    OK
}

unsafe extern "C" fn memory_free(data: *mut c_void) -> c_int {
    if data.is_null() {
        return OK;
    }
    let p = unsafe { (data as *mut u128).sub(1) };
    let words = unsafe { *p } as usize;
    drop(unsafe { Vec::from_raw_parts(p, words, words) });
    OK
}

#[repr(C)]
pub struct MemorySuite {
    alloc: unsafe extern "C" fn(*mut c_void, usize, *mut *mut c_void) -> c_int,
    free: unsafe extern "C" fn(*mut c_void) -> c_int,
}

static MEMORY_SUITE: MemorySuite = MemorySuite { alloc: memory_alloc, free: memory_free };

thread_local! {
    /// Which of a multiThread call's threads this is (None: not one of them).
    static THREAD: std::cell::Cell<Option<c_uint>> = const { std::cell::Cell::new(None) };
}

struct SendPtr(*mut c_void);
unsafe impl Send for SendPtr {}
unsafe impl Sync for SendPtr {}

unsafe extern "C" fn multi_thread(func: Option<unsafe extern "C" fn(c_uint, c_uint, *mut c_void)>, n: c_uint, arg: *mut c_void) -> c_int {
    let Some(func) = func else { return FAILED };
    // One call at a time, as the standard has it: a thread of one may not start another.
    if THREAD.with(|t| t.get()).is_some() {
        return 13; // kOfxStatErrExists
    }
    let n = n.max(1);
    let arg = SendPtr(arg);
    std::thread::scope(|s| {
        for i in 0..n {
            let arg = &arg;
            s.spawn(move || {
                THREAD.with(|t| t.set(Some(i)));
                unsafe { func(i, n, arg.0) };
            });
        }
    });
    OK
}

unsafe extern "C" fn multi_thread_num_cpus(out: *mut c_uint) -> c_int {
    unsafe { *out = std::thread::available_parallelism().map_or(1, |n| n.get() as c_uint) };
    OK
}

unsafe extern "C" fn multi_thread_index(out: *mut c_uint) -> c_int {
    unsafe { *out = THREAD.with(|t| t.get()).unwrap_or(0) };
    OK
}

unsafe extern "C" fn multi_thread_is_spawned() -> c_int {
    THREAD.with(|t| t.get()).is_some() as c_int
}

/// A lock a thread may take again while it holds it, as OpenFX's are.
struct Lock {
    held: Mutex<(Option<std::thread::ThreadId>, u32)>,
    free: Condvar,
}

unsafe extern "C" fn mutex_create(out: *mut *mut c_void, count: c_int) -> c_int {
    let me = std::thread::current().id();
    let held = if count > 0 { (Some(me), count as u32) } else { (None, 0) };
    unsafe { *out = Box::into_raw(Box::new(Lock { held: Mutex::new(held), free: Condvar::new() })) as *mut c_void };
    OK
}

unsafe extern "C" fn mutex_destroy(m: *mut c_void) -> c_int {
    if m.is_null() {
        return ERR_BAD_HANDLE;
    }
    drop(unsafe { Box::from_raw(m as *mut Lock) });
    OK
}

unsafe extern "C" fn mutex_lock(m: *mut c_void) -> c_int {
    let Some(l) = (unsafe { (m as *mut Lock).as_ref() }) else { return ERR_BAD_HANDLE };
    let me = std::thread::current().id();
    let mut h = l.held.lock().unwrap();
    while h.0.is_some_and(|o| o != me) {
        h = l.free.wait(h).unwrap();
    }
    *h = (Some(me), h.1 + 1);
    OK
}

unsafe extern "C" fn mutex_unlock(m: *mut c_void) -> c_int {
    let Some(l) = (unsafe { (m as *mut Lock).as_ref() }) else { return ERR_BAD_HANDLE };
    let mut h = l.held.lock().unwrap();
    if h.1 > 0 {
        h.1 -= 1;
    }
    if h.1 == 0 {
        h.0 = None;
        l.free.notify_one();
    }
    OK
}

unsafe extern "C" fn mutex_try_lock(m: *mut c_void) -> c_int {
    let Some(l) = (unsafe { (m as *mut Lock).as_ref() }) else { return ERR_BAD_HANDLE };
    let me = std::thread::current().id();
    let mut h = l.held.lock().unwrap();
    if h.0.is_some_and(|o| o != me) {
        return FAILED;
    }
    *h = (Some(me), h.1 + 1);
    OK
}

#[repr(C)]
pub struct MultiThreadSuite {
    multi_thread: unsafe extern "C" fn(Option<unsafe extern "C" fn(c_uint, c_uint, *mut c_void)>, c_uint, *mut c_void) -> c_int,
    num_cpus: unsafe extern "C" fn(*mut c_uint) -> c_int,
    index: unsafe extern "C" fn(*mut c_uint) -> c_int,
    is_spawned: unsafe extern "C" fn() -> c_int,
    mutex_create: unsafe extern "C" fn(*mut *mut c_void, c_int) -> c_int,
    mutex_destroy: unsafe extern "C" fn(*mut c_void) -> c_int,
    mutex_lock: unsafe extern "C" fn(*mut c_void) -> c_int,
    mutex_unlock: unsafe extern "C" fn(*mut c_void) -> c_int,
    mutex_try_lock: unsafe extern "C" fn(*mut c_void) -> c_int,
}

static MULTI_THREAD_SUITE: MultiThreadSuite = MultiThreadSuite {
    multi_thread,
    num_cpus: multi_thread_num_cpus,
    index: multi_thread_index,
    is_spawned: multi_thread_is_spawned,
    mutex_create,
    mutex_destroy,
    mutex_lock,
    mutex_unlock,
    mutex_try_lock,
};

unsafe extern "C" fn clear_persistent_message(_handle: *mut c_void) -> c_int {
    OK
}

#[repr(C)]
pub struct MessageSuite {
    message: unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *const c_char, ...) -> c_int,
    set_persistent: unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *const c_char, ...) -> c_int,
    clear_persistent: unsafe extern "C" fn(*mut c_void) -> c_int,
}

static MESSAGE_SUITE: MessageSuite = MessageSuite { message: eb_message_v, set_persistent: eb_persistent_message_v, clear_persistent: clear_persistent_message };

// Progress and the timeline: asked for by many plugins, with little to them here.

unsafe extern "C" fn progress_start(_effect: *mut c_void, _label: *const c_char) -> c_int {
    OK
}

unsafe extern "C" fn progress_update(_effect: *mut c_void, _progress: c_double) -> c_int {
    OK
}

unsafe extern "C" fn progress_end(_effect: *mut c_void) -> c_int {
    OK
}

#[repr(C)]
pub struct ProgressSuite {
    start: unsafe extern "C" fn(*mut c_void, *const c_char) -> c_int,
    update: unsafe extern "C" fn(*mut c_void, c_double) -> c_int,
    end: unsafe extern "C" fn(*mut c_void) -> c_int,
}

static PROGRESS_SUITE: ProgressSuite = ProgressSuite { start: progress_start, update: progress_update, end: progress_end };

/// The frame being made, and how long the item is: what the timeline suite answers.
pub static NOW: Mutex<(f64, f64)> = Mutex::new((0.0, 1.0));

unsafe extern "C" fn timeline_get_time(_effect: *mut c_void, out: *mut c_double) -> c_int {
    unsafe { *out = NOW.lock().unwrap().0 };
    OK
}

unsafe extern "C" fn timeline_goto_time(_effect: *mut c_void, _time: c_double) -> c_int {
    OK
}

unsafe extern "C" fn timeline_get_bounds(_effect: *mut c_void, first: *mut c_double, last: *mut c_double) -> c_int {
    unsafe {
        *first = 0.0;
        *last = NOW.lock().unwrap().1;
    }
    OK
}

#[repr(C)]
pub struct TimeLineSuite {
    get_time: unsafe extern "C" fn(*mut c_void, *mut c_double) -> c_int,
    goto_time: unsafe extern "C" fn(*mut c_void, c_double) -> c_int,
    get_bounds: unsafe extern "C" fn(*mut c_void, *mut c_double, *mut c_double) -> c_int,
}

static TIMELINE_SUITE: TimeLineSuite = TimeLineSuite { get_time: timeline_get_time, goto_time: timeline_goto_time, get_bounds: timeline_get_bounds };

unsafe extern "C" fn fetch_suite(_host: *mut c_void, name: *const c_char, version: c_int) -> *const c_void {
    let Some(name) = name_of(name) else { return std::ptr::null() };
    let is = |c: &CStr| name == c.to_string_lossy();
    if is(kOfxPropertySuite) && version == 1 {
        &PROPERTY_SUITE as *const _ as *const c_void
    } else if is(kOfxImageEffectSuite) && version == 1 {
        &IMAGE_EFFECT_SUITE as *const _ as *const c_void
    } else if is(kOfxParameterSuite) && version == 1 {
        &PARAMETER_SUITE as *const _ as *const c_void
    } else if is(kOfxMemorySuite) && version == 1 {
        &MEMORY_SUITE as *const _ as *const c_void
    } else if is(kOfxMultiThreadSuite) && version == 1 {
        &MULTI_THREAD_SUITE as *const _ as *const c_void
    } else if is(kOfxMessageSuite) && (version == 1 || version == 2) {
        &MESSAGE_SUITE as *const _ as *const c_void
    } else if is(kOfxProgressSuite) && version == 1 {
        &PROGRESS_SUITE as *const _ as *const c_void
    } else if is(kOfxTimeLineSuite) && version == 1 {
        &TIMELINE_SUITE as *const _ as *const c_void
    } else {
        std::ptr::null()
    }
}

// The plugin.

#[repr(C)]
pub struct OfxHost {
    host: *mut c_void,
    fetch_suite: unsafe extern "C" fn(*mut c_void, *const c_char, c_int) -> *const c_void,
}

type Entry = unsafe extern "C" fn(*const c_char, *const c_void, *mut c_void, *mut c_void) -> c_int;

#[repr(C)]
pub struct OfxPlugin {
    api: *const c_char,
    api_version: c_int,
    identifier: *const c_char,
    version_major: c_uint,
    version_minor: c_uint,
    set_host: Option<unsafe extern "C" fn(*mut OfxHost)>,
    main_entry: Option<Entry>,
}

/// The size of the pictures an instance is made for.
static SIZE: Mutex<(usize, usize)> = Mutex::new((1920, 1080));

fn size() -> (usize, usize) {
    *SIZE.lock().unwrap()
}

fn host_props() -> Box<Props> {
    let mut p = Box::<Props>::default();
    p.names(kOfxPropType, &[kOfxTypeImageEffectHost]).text(kOfxPropName, &["org.editbrain.host"]).text(kOfxPropLabel, &["editbrain"]);
    p.ints(kOfxPropVersion, &[1, 0, 0]).text(kOfxPropVersionLabel, &["1.0"]).ints(kOfxPropAPIVersion, &[1, 4]);
    p.ints(kOfxImageEffectHostPropIsBackground, &[1]).ints(kOfxImageEffectPropSupportsOverlays, &[0]).ints(kOfxImageEffectPropSupportsMultiResolution, &[0]);
    p.ints(kOfxImageEffectPropSupportsTiles, &[0]).ints(kOfxImageEffectPropTemporalClipAccess, &[0]);
    p.names(kOfxImageEffectPropSupportedComponents, &[kOfxImageComponentRGBA]);
    p.names(kOfxImageEffectPropSupportedContexts, &[kOfxImageEffectContextFilter, kOfxImageEffectContextGeneral, kOfxImageEffectContextGenerator]);
    p.names(kOfxImageEffectPropSupportedPixelDepths, &[kOfxBitDepthFloat]);
    p.ints(kOfxImageEffectPropSupportsMultipleClipDepths, &[0]).ints(kOfxImageEffectPropSupportsMultipleClipPARs, &[0]);
    p.ints(kOfxImageEffectPropSetableFrameRate, &[0]).ints(kOfxImageEffectPropSetableFielding, &[0]);
    p.ints(kOfxParamHostPropSupportsCustomInteract, &[0]).ints(kOfxParamHostPropSupportsStringAnimation, &[0]).ints(kOfxParamHostPropSupportsChoiceAnimation, &[0]);
    p.ints(kOfxParamHostPropSupportsBooleanAnimation, &[0]).ints(kOfxParamHostPropSupportsCustomAnimation, &[0]).ints(kOfxParamHostPropSupportsParametricAnimation, &[0]);
    p.ints(kOfxParamHostPropMaxParameters, &[-1]).ints(kOfxParamHostPropMaxPages, &[0]).ints(kOfxParamHostPropPageRowColumnCount, &[0, 0]);
    p.ints(kOfxImageEffectInstancePropSequentialRender, &[0]).pointer(kOfxPropHostOSHandle, std::ptr::null_mut());
    p.names(kOfxImageEffectHostPropNativeOrigin, &[kOfxHostNativeOriginBottomLeft]).text(kOfxImageEffectPropOpenGLRenderSupported, &["false"]);
    p
}

/// A plugin file loaded, one of its plugins chosen and told the host.
pub struct Plugin {
    _lib: libloading::Library,
    entry: Entry,
    host: *mut OfxHost,
    pub id: String,
    pub version: (u32, u32),
    /// Its description in the context it is used in, and that context.
    pub described: Option<(Box<Effect>, String)>,
    pub instance: Option<Box<Effect>>,
    /// Why no instance of it could be made in any context it describes itself in.
    broken: Option<String>,
}

/// The plugins a file holds: (identifier, major, minor), image effects only.
pub fn list(path: &std::path::Path) -> Result<Vec<(String, u32, u32)>> {
    let lib = unsafe { libloading::Library::new(path) }.map_err(|e| anyhow!(tx!("{path} could not be loaded: {e}", path = path.display())))?;
    plugins_of(&lib).map(|l| l.into_iter().map(|(id, a, b, _)| (id, a, b)).collect())
}

fn plugins_of(lib: &libloading::Library) -> Result<Vec<(String, u32, u32, *const OfxPlugin)>> {
    let count: libloading::Symbol<unsafe extern "C" fn() -> c_int> = unsafe { lib.get(b"OfxGetNumberOfPlugins\0") }.map_err(|_| anyhow!(tx!("not an OpenFX plugin (no OfxGetNumberOfPlugins)")))?;
    let get: libloading::Symbol<unsafe extern "C" fn(c_int) -> *const OfxPlugin> = unsafe { lib.get(b"OfxGetPlugin\0") }.map_err(|_| anyhow!(tx!("not an OpenFX plugin (no OfxGetPlugin)")))?;
    let mut out = Vec::new();
    for i in 0..unsafe { count() } {
        let Some(p) = (unsafe { get(i).as_ref() }) else { continue };
        if name_of(p.api).as_deref() != Some(&*kOfxImageEffectPluginApi.to_string_lossy()) {
            continue;
        }
        out.push((name_of(p.identifier).unwrap_or_default(), p.version_major, p.version_minor, p as *const OfxPlugin));
    }
    Ok(out)
}

impl Plugin {
    /// Load plugin `id` of the file at `path` (its highest version there) and tell it
    /// the host: its load action.
    pub fn load(path: &std::path::Path, id: &str) -> Result<Plugin> {
        // A bundle's resources are found from its own folder by some plugins.
        let lib = unsafe { libloading::Library::new(path) }.map_err(|e| anyhow!(tx!("{path} could not be loaded: {e}", path = path.display())))?;
        let all = plugins_of(&lib)?;
        let Some((id, major, minor, p)) = all.into_iter().filter(|p| p.0 == id).max_by_key(|p| (p.1, p.2)) else { bail!(tx!("{path} has no plugin {id}", path = path.display())) };
        let p = unsafe { &*p };
        let entry = p.main_entry.ok_or_else(|| anyhow!(tx!("plugin {id} has no entry point")))?;
        let host = Box::into_raw(Box::new(OfxHost { host: Box::into_raw(host_props()) as *mut c_void, fetch_suite }));
        if let Some(set_host) = p.set_host {
            unsafe { set_host(host) };
        }
        let plugin = Plugin { _lib: lib, entry, host, id, version: (major, minor), described: None, instance: None, broken: None };
        plugin.act(kOfxActionLoad, std::ptr::null(), None, None, "load")?;
        Ok(plugin)
    }

    /// One action. A plugin that leaves an action to the host (ReplyDefault) has done it.
    fn act(&self, action: &CStr, handle: *const c_void, inp: Option<&mut Props>, out: Option<&mut Props>, what: &str) -> Result<c_int> {
        let inp = inp.map_or(std::ptr::null_mut(), |p| p as *mut Props as *mut c_void);
        let out = out.map_or(std::ptr::null_mut(), |p| p as *mut Props as *mut c_void);
        let st = unsafe { (self.entry)(action.as_ptr(), handle, inp, out) };
        if st == OK || st == REPLY_DEFAULT {
            return Ok(st);
        }
        let said = std::mem::take(&mut *SAID.lock().unwrap());
        bail!(if said.is_empty() { tx!("the plugin could not {what}: {status}", status = status_name(st)) } else { tx!("the plugin could not {what}: {status} ({said})", status = status_name(st), said = said.join("; ")) })
    }

    /// Describe it, and again in the context it is used in: the first of filter, general
    /// and generator that it names, that this host can run it in, and that an instance
    /// of it can be made in (some plugins describe a context they cannot start in). If
    /// there is none, the first it described itself in, with why it cannot be used.
    pub fn describe(&mut self) -> Result<()> {
        let mut d = Effect::new();
        d.props.text(kOfxPropLabel, &[&self.id]).text(kOfxImageEffectPluginPropGrouping, &[""]);
        d.props.ints(kOfxImageEffectPropSupportsTiles, &[1]).ints(kOfxImageEffectPropSupportsMultiResolution, &[1]).ints(kOfxImageEffectPropTemporalClipAccess, &[0]);
        d.props.ints(kOfxImageEffectPluginPropHostFrameThreading, &[0]).ints(kOfxImageEffectPluginPropFieldRenderTwiceAlways, &[0]).ints(kOfxImageEffectPluginPropSingleInstance, &[0]);
        d.props.names(kOfxImageEffectPluginRenderThreadSafety, &[kOfxImageEffectRenderInstanceSafe]);
        self.act(kOfxActionDescribe, &*d as *const Effect as *const c_void, None, None, "describe itself")?;
        let contexts = d.props.strings(kOfxImageEffectPropSupportedContexts);
        let ours: Vec<String> = [kOfxImageEffectContextFilter, kOfxImageEffectContextGeneral, kOfxImageEffectContextGenerator].into_iter().map(|c| c.to_string_lossy().into_owned()).filter(|c| contexts.contains(c)).collect();
        if ours.is_empty() {
            bail!(if contexts.is_empty() { tx!("it works only as nothing it names: this host has filters, general effects and generators") } else { tx!("it works only as {contexts}: this host has filters, general effects and generators", contexts = contexts.join(", ")) })
        }
        // The first it described itself in but cannot be used in, and why it would not start.
        let mut kept: Option<((Box<Effect>, String), Option<String>)> = None;
        let mut failed: Option<anyhow::Error> = None;
        for context in ours {
            let d = d.copy();
            let mut inp = Props::default();
            inp.text(kOfxImageEffectPropContext, &[&context]);
            if let Err(e) = self.act(kOfxImageEffectActionDescribeInContext, &*d as *const Effect as *const c_void, Some(&mut inp), None, "describe itself in its context") {
                failed.get_or_insert(e);
                continue;
            }
            self.described = Some((d, context));
            self.broken = None;
            let why = match self.unusable() {
                Some(_) => None,
                None => {
                    let (w, h) = size();
                    match self.instantiate(w, h, 24.0, 1.0) {
                        Ok(()) => {
                            self.end_instance();
                            return Ok(());
                        }
                        Err(e) => Some(format!("it could not start: {e:#}")),
                    }
                }
            };
            let this = self.described.take().unwrap();
            if kept.is_none() {
                kept = Some((this, why));
            }
        }
        match kept {
            Some((described, why)) => {
                self.described = Some(described);
                self.broken = why;
                Ok(())
            }
            None => Err(failed.unwrap_or_else(|| anyhow!(tx!("it described itself in no context")))),
        }
    }

    fn end_instance(&mut self) {
        if let Some(e) = self.instance.take() {
            let _ = self.act(kOfxActionDestroyInstance, &*e as *const Effect as *const c_void, None, None, "end its instance");
        }
    }

    /// Why this host cannot run it as described, if it cannot.
    pub fn unusable(&self) -> Option<String> {
        let (d, context) = self.described.as_ref()?;
        if let Some(why) = &self.broken {
            return Some(why.clone());
        }
        let depths = d.props.strings(kOfxImageEffectPropSupportedPixelDepths);
        if !depths.is_empty() && !depths.contains(&kOfxBitDepthFloat.to_string_lossy().into_owned()) {
            return Some("it takes no 32-bit float pictures".into());
        }
        let source = self.source();
        let output = kOfxImageEffectOutputClipName.to_string_lossy();
        for c in &d.clips {
            let comps = c.props.strings(kOfxImageEffectPropSupportedComponents);
            if (c.name == source || c.name == output) && !comps.is_empty() && !comps.contains(&kOfxImageComponentRGBA.to_string_lossy().into_owned()) {
                return Some(format!("its {} takes no RGBA pictures", c.name));
            }
        }
        // One picture besides the source is given (what lies under the clip): a plugin
        // that must have more is not run.
        let needed: Vec<&str> = d.clips.iter().filter(|c| c.name != source && c.name != output && c.props.int(kOfxImageClipPropOptional) == 0).map(|c| c.name.as_str()).collect();
        if needed.len() > 1 {
            return Some(format!("it needs more than two pictures ({})", needed.join(", ")));
        }
        if let Some(c) = d.clips.iter().find(|c| Some(c.name.as_str()) == needed.first().copied()) {
            let comps = c.props.strings(kOfxImageEffectPropSupportedComponents);
            if !comps.is_empty() && !comps.contains(&kOfxImageComponentRGBA.to_string_lossy().into_owned()) {
                return Some(format!("its {} takes no RGBA pictures", c.name));
            }
        }
        if !d.clips.iter().any(|c| c.name == output) {
            return Some("it has no output".into());
        }
        if *context != kOfxImageEffectContextGenerator.to_string_lossy() && !d.clips.iter().any(|c| c.name == source) {
            return Some("it has no source".into());
        }
        None
    }

    /// What it is and its settings, as the catalog and the engine have them.
    pub fn info(&self) -> Json {
        let Some((d, context)) = &self.described else { return json!({"id": self.id}) };
        let params: Vec<Json> = d.params.list.iter().map(|p| param_json(p)).collect();
        let why = self.unusable();
        json!({
            "id": self.id, "version": [self.version.0, self.version.1], "label": d.props.string(kOfxPropLabel), "group": d.props.string(kOfxImageEffectPluginPropGrouping),
            "context": context.trim_start_matches("OfxImageEffectContext").to_lowercase(), "generator": *context == kOfxImageEffectContextGenerator.to_string_lossy(),
            "usable": why.is_none(), "why": why, "params": params, "second": self.second(),
        })
    }

    /// The clip that takes the item's picture: "Source", or for a plugin of two pictures
    /// that has none of that name, its "A" (A over B: the item is A, what lies under it B).
    pub fn source(&self) -> String {
        let named = kOfxImageEffectSimpleSourceClipName.to_string_lossy().into_owned();
        match &self.described {
            Some((d, _)) if !d.clips.iter().any(|c| c.name == named) && d.clips.iter().any(|c| c.name == "A") => "A".into(),
            _ => named,
        }
    }

    /// The clip that takes a second picture ("" for none): the one besides its source
    /// the plugin says it must have.
    pub fn second(&self) -> String {
        let source = self.source();
        let Some((d, _)) = &self.described else { return String::new() };
        let output = kOfxImageEffectOutputClipName.to_string_lossy();
        let needed = d.clips.iter().find(|c| c.name != source && c.name != output && c.props.int(kOfxImageClipPropOptional) == 0).map(|c| c.name.clone());
        // A plugin of an A and a B is a merge whether or not it says it must have its B.
        needed.or_else(|| (source == "A" && d.clips.iter().any(|c| c.name == "B")).then(|| "B".to_string())).unwrap_or_default()
    }

    /// An instance for pictures `width` by `height` at `rate` frames a second, of an
    /// item `frames` long.
    pub fn instantiate(&mut self, width: usize, height: usize, rate: f64, frames: f64) -> Result<()> {
        if self.described.is_none() {
            self.describe()?;
        }
        if let Some(why) = self.unusable() {
            bail!("{why}");
        }
        *SIZE.lock().unwrap() = (width, height);
        NOW.lock().unwrap().1 = frames;
        let (first, second) = (self.source(), self.second());
        let (d, context) = self.described.as_ref().unwrap();
        let mut e = d.copy();
        let (w, h) = (width as f64, height as f64);
        e.props.text(kOfxImageEffectPropContext, &[context]).doubles(kOfxImageEffectPropProjectSize, &[w, h]).doubles(kOfxImageEffectPropProjectExtent, &[w, h]);
        e.props.doubles(kOfxImageEffectPropProjectOffset, &[0.0, 0.0]).doubles(kOfxImageEffectPropProjectPixelAspectRatio, &[1.0]).doubles(kOfxImageEffectInstancePropEffectDuration, &[frames]);
        e.props.doubles(kOfxImageEffectPropFrameRate, &[rate]).ints(kOfxPropIsInteractive, &[0]).ints(kOfxImageEffectInstancePropSequentialRender, &[0]);
        e.props.pointer(kOfxPropInstanceData, std::ptr::null_mut());
        for p in e.params.list.iter_mut() {
            p.to_default();
        }
        for c in e.clips.iter_mut() {
            c.props.names(kOfxImageEffectPropPixelDepth, &[kOfxBitDepthFloat]).names(kOfxImageEffectPropComponents, &[kOfxImageComponentRGBA]);
            c.props.names(kOfxImageClipPropUnmappedPixelDepth, &[kOfxBitDepthFloat]).names(kOfxImageClipPropUnmappedComponents, &[kOfxImageComponentRGBA]);
            c.props.names(kOfxImageEffectPropPreMultiplication, &[kOfxImagePreMultiplied]).names(kOfxImageClipPropFieldOrder, &[kOfxImageFieldNone]);
            c.props.doubles(kOfxImagePropPixelAspectRatio, &[1.0]).doubles(kOfxImageEffectPropFrameRate, &[rate]).doubles(kOfxImageEffectPropUnmappedFrameRate, &[rate]);
            c.props.doubles(kOfxImageEffectPropFrameRange, &[0.0, frames]).doubles(kOfxImageEffectPropUnmappedFrameRange, &[0.0, frames]);
            let source = c.name == first || c.name == kOfxImageEffectOutputClipName.to_string_lossy() || c.name == second;
            c.props.ints(kOfxImageClipPropConnected, &[source as c_int]).ints(kOfxImageClipPropContinuousSamples, &[0]);
        }
        self.act(kOfxActionCreateInstance, &*e as *const Effect as *const c_void, None, None, "make an instance")?;
        // What it would rather have of its clips: asked, as hosts do, and held to RGBA float.
        let mut prefs = Props::default();
        let _ = self.act(kOfxImageEffectActionGetClipPreferences, &*e as *const Effect as *const c_void, None, Some(&mut prefs), "say what its clips are");
        self.instance = Some(e);
        Ok(())
    }

    /// Set the instance's settings from {name: value}: a number, true or false, text, or
    /// a list of numbers, as its kind takes. A name it has not is refused.
    pub fn set(&mut self, values: &serde_json::Map<String, Json>) -> Result<()> {
        let e = self.instance.as_mut().ok_or_else(|| anyhow!("no instance"))?;  // not text
        for (name, v) in values {
            let p = e.param(name).ok_or_else(|| anyhow!(tx!("the plugin has no setting {name:?}")))?;
            let (shape, n) = shape_of(&p.kind);
            let nums: Vec<f64> = match v {
                Json::Bool(b) => vec![*b as u8 as f64],
                Json::Number(x) => vec![x.as_f64().unwrap_or(0.0)],
                Json::Array(a) => a.iter().filter_map(|x| x.as_f64()).collect(),
                _ => Vec::new(),
            };
            let by = p.fraction();
            match shape {
                0 | 1 if nums.len() == n => {
                    for (i, x) in nums.iter().enumerate() {
                        if shape == 0 {
                            p.ints[i] = x.round() as c_int;
                        } else {
                            p.doubles[i] = *x * by.map_or(1.0, |b| b[i % 2]);
                        }
                    }
                }
                2 if v.is_string() => p.text = CString::new(v.as_str().unwrap().replace('\0', "")).unwrap(),
                3 => bail!(tx!("setting {name:?} holds no value")),
                _ => bail!(match (shape, n) { (2, _) => tx!("setting {name:?} takes text, not {v}"), (_, 1) => tx!("setting {name:?} takes a number, not {v}"), (_, n) => tx!("setting {name:?} takes {n} numbers, not {v}") }),
            }
        }
        Ok(())
    }

    /// Render the frame at `time` (frames from the item's start): `source` RGBA float
    /// rows from the top (none for a generator), the result the same. `under` is the
    /// second picture, for a plugin that takes one (none given: a transparent one).
    pub fn render(&mut self, time: f64, source: Option<&[f32]>, under: Option<&[f32]>) -> Result<Vec<f32>> {
        let (w, h) = size();
        let (first, second) = (self.source(), self.second());
        let e = self.instance.as_mut().ok_or_else(|| anyhow!("no instance"))?;  // not text
        NOW.lock().unwrap().0 = time;
        let flipped = |rows: &[f32]| -> Vec<f32> { rows.chunks_exact(w * 4).rev().flatten().copied().collect() };
        if let Some(c) = e.clips.iter_mut().find(|c| c.name == first) {
            let src = source.ok_or_else(|| anyhow!(tx!("the plugin takes a source picture")))?;
            anyhow::ensure!(src.len() == w * h * 4, tx!("a picture of {values} values for {w} by {h}", values = src.len()));
            c.frame = Some(Frame { data: flipped(src), width: w, height: h });
        }
        if let Some(c) = e.clips.iter_mut().find(|c| !second.is_empty() && c.name == second) {
            if let Some(u) = under {
                anyhow::ensure!(u.len() == w * h * 4, tx!("a second picture of {values} values for {w} by {h}", values = u.len()));
            }
            c.frame = Some(Frame { data: under.map_or_else(|| vec![0.0; w * h * 4], flipped), width: w, height: h });
        }
        e.clip(kOfxImageEffectOutputClipName).ok_or_else(|| anyhow!(tx!("the plugin has no output")))?.frame = Some(Frame { data: vec![0.0; w * h * 4], width: w, height: h });
        let handle = &**e as *const Effect as *const c_void;
        let window = [0, 0, w as c_int, h as c_int];
        let mut seq = Props::default();
        seq.doubles(kOfxImageEffectPropFrameRange, &[time, time]).doubles(kOfxImageEffectPropFrameStep, &[1.0]).ints(kOfxPropIsInteractive, &[0]);
        seq.doubles(kOfxImageEffectPropRenderScale, &[1.0, 1.0]).ints(kOfxImageEffectPropSequentialRenderStatus, &[0]).ints(kOfxImageEffectPropInteractiveRenderStatus, &[0]);
        let mut inp = Props::default();
        inp.doubles(kOfxPropTime, &[time]).names(kOfxImageEffectPropFieldToRender, &[kOfxImageFieldNone]).ints(kOfxImageEffectPropRenderWindow, &window);
        inp.doubles(kOfxImageEffectPropRenderScale, &[1.0, 1.0]).ints(kOfxImageEffectPropSequentialRenderStatus, &[0]).ints(kOfxImageEffectPropInteractiveRenderStatus, &[0]);
        inp.ints(kOfxImageEffectPropRenderQualityDraft, &[0]);
        let entry = self.entry;
        let act = |action: &CStr, p: &mut Props, what: &str| -> Result<c_int> {
            let st = unsafe { entry(action.as_ptr(), handle, p as *mut Props as *mut c_void, std::ptr::null_mut()) };
            if st == OK || st == REPLY_DEFAULT {
                return Ok(st);
            }
            let said = std::mem::take(&mut *SAID.lock().unwrap());
            bail!(if said.is_empty() { tx!("the plugin could not {what}: {status}", status = status_name(st)) } else { tx!("the plugin could not {what}: {status} ({said})", status = status_name(st), said = said.join("; ")) })
        };
        // A plugin that says the frame is its source untouched is not asked to render it
        // (some have no render for that case).
        if let Some(src) = source {
            let mut ask = Props::default();
            ask.doubles(kOfxPropTime, &[time]).names(kOfxImageEffectPropFieldToRender, &[kOfxImageFieldNone]).ints(kOfxImageEffectPropRenderWindow, &window).doubles(kOfxImageEffectPropRenderScale, &[1.0, 1.0]);
            let mut same = Props::default();
            let st = unsafe { entry(kOfxImageEffectActionIsIdentity.as_ptr(), handle, &mut ask as *mut Props as *mut c_void, &mut same as *mut Props as *mut c_void) };
            SAID.lock().unwrap().clear();
            let named = same.string(kOfxPropName);
            let is_source = named == first;
            if st == OK && (is_source || (!second.is_empty() && named == second)) {
                let e = self.instance.as_mut().unwrap();
                for c in e.clips.iter_mut() {
                    c.frame = None;
                }
                // Its source untouched, or the second picture untouched.
                return Ok(if is_source { src.to_vec() } else { under.map_or_else(|| vec![0.0; w * h * 4], |u| u.to_vec()) });
            }
        }
        act(kOfxImageEffectActionBeginSequenceRender, &mut seq, "begin a render")?;
        let made = act(kOfxImageEffectActionRender, &mut inp, "render the frame");
        let ended = act(kOfxImageEffectActionEndSequenceRender, &mut seq, "end a render");
        let e = self.instance.as_mut().unwrap();
        let out = e.clip(kOfxImageEffectOutputClipName).and_then(|c| c.frame.take());
        for c in e.clips.iter_mut() {
            c.frame = None;
        }
        made?;
        ended?;
        Ok(flipped(&out.ok_or_else(|| anyhow!("no output"))?.data))  // not text
    }
}

impl Drop for Plugin {
    fn drop(&mut self) {
        self.end_instance();
        let _ = self.act(kOfxActionUnload, std::ptr::null(), None, None, "unload");
        unsafe {
            let host = Box::from_raw(self.host);
            drop(Box::from_raw(host.host as *mut Props));
        }
    }
}

/// A setting as the catalog and the engine have it: {"name", "label", "kind", "count",
/// "default", "min", "max" (what the plugin shows as its range, else what it allows),
/// "choices", "hint", "parent", "fraction" (a place in the picture, its numbers fractions
/// of the frame's width and height), "hidden", "enabled", "animates"}. `kind` is "integer",
/// "double", "boolean", "choice", "rgb", "rgba", "double2d", "double3d", "integer2d",
/// "integer3d", "string", "custom", "group", "page", "pushbutton" or "parametric".
fn param_json(p: &Param) -> Json {
    let (shape, n) = shape_of(&p.kind);
    let nums = |name: &CStr| -> Vec<f64> { p.props.numbers(name) };
    let (lo, hi) = (nums(kOfxParamPropMin), nums(kOfxParamPropMax));
    let (dlo, dhi) = (nums(kOfxParamPropDisplayMin), nums(kOfxParamPropDisplayMax));
    // A range the plugin did not give is no range: null.
    let bound = |shown: &[f64], allowed: &[f64], i: usize| -> Json {
        let big = |v: f64| v.abs() >= 1e30 || v.abs() >= c_int::MAX as f64;
        let v = shown.get(i).copied().filter(|v| !big(*v)).or(allowed.get(i).copied().filter(|v| !big(*v)));
        v.map_or(Json::Null, |v| json!(v))
    };
    let default: Json = match shape {
        0 | 1 => {
            let d = nums(kOfxParamPropDefault);
            if n == 1 { json!(d.first().copied().unwrap_or(0.0)) } else { json!((0..n).map(|i| d.get(i).copied().unwrap_or(0.0)).collect::<Vec<_>>()) }
        }
        2 => json!(p.props.string(kOfxParamPropDefault)),
        _ => Json::Null,
    };
    json!({
        "name": p.name, "label": p.props.string(kOfxPropLabel), "kind": p.kind.trim_start_matches("OfxParamType").to_lowercase(), "count": n,
        "default": default, "min": bound(&dlo, &lo, 0), "max": bound(&dhi, &hi, 0),
        "choices": p.props.strings(kOfxParamPropChoiceOption), "hint": p.props.string(kOfxParamPropHint), "parent": p.props.string(kOfxParamPropParent),
        "fraction": p.fraction().is_some(),
        "hidden": p.props.int(kOfxParamPropSecret) != 0, "enabled": p.props.int(kOfxParamPropEnabled) != 0, "animates": p.props.int(kOfxParamPropAnimates) != 0,
    })
}
