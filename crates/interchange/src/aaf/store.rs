//! AAF's storage: objects in a Microsoft compound file (structured storage).
//!
//! Each object is a storage whose CLSID is its class, holding a "properties" stream: a
//! header (byte order 0x4c, little-endian; version 0x20; the count) then for each
//! property its id (pid), stored form and size, then their data. A property's data is
//! its value (ints little-endian, strings UTF-16LE ending in a nul, AUIDs as GUIDs are
//! stored), or names where the value is kept: a strong reference names the child
//! storage holding the object; a vector or set of them names an index stream ("<name>
//! index") and children "<name>{n}"; a weak reference is an index into the file's
//! "referenced properties" table (the path of pids to a set of objects) and the key of
//! the one meant. Laid out as pyaaf2 lays it (MIT, github.com/markreidvfx/pyaaf2), whose
//! files Media Composer and Pro Tools open.

use text::tx;
use std::collections::HashMap;
use std::fs::File;
use std::io::{Read, Seek, Write};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, anyhow, bail, ensure};
use cfb::CompoundFile;

/// An AUID as stored: a GUID's bytes, its first three fields little-endian.
pub type Auid = [u8; 16];
/// A mob's id: SMPTE's 32-byte UMID.
pub type MobId = [u8; 32];

/// "0d010101-0101-2f00-060e-2b3402060101" as stored.
pub const fn auid(s: &str) -> Auid {
    let b = s.as_bytes();
    let mut hex = [0u8; 16];
    let (mut i, mut n) = (0, 0);
    while i < b.len() {
        if b[i] != b'-' {
            let v = match b[i] {
                b'0'..=b'9' => b[i] - b'0',
                b'a'..=b'f' => b[i] - b'a' + 10,
                b'A'..=b'F' => b[i] - b'A' + 10,
                _ => panic!("not hex"),
            };
            hex[n / 2] |= if n % 2 == 0 { v << 4 } else { v };
            n += 1;
        }
        i += 1;
    }
    assert!(n == 32, "an AUID is 32 hex digits");
    [hex[3], hex[2], hex[1], hex[0], hex[5], hex[4], hex[7], hex[6], hex[8], hex[9], hex[10], hex[11], hex[12], hex[13], hex[14], hex[15]]
}

/// An AUID as text, the way `auid` reads it.
pub fn auid_text(a: &Auid) -> String {
    let h = [a[3], a[2], a[1], a[0], a[5], a[4], a[7], a[6], a[8], a[9], a[10], a[11], a[12], a[13], a[14], a[15]];
    let x: Vec<String> = h.iter().map(|b| format!("{b:02x}")).collect();
    format!("{}-{}-{}-{}-{}", x[..4].concat(), x[4..6].concat(), x[6..8].concat(), x[8..10].concat(), x[10..].concat())
}

/// 128 bits nobody else will make: hashes seeded afresh by the standard library, a
/// clock and a count.
pub fn fresh_bits() -> [u8; 16] {
    use std::hash::{BuildHasher, Hasher};
    use std::sync::atomic::{AtomicU64, Ordering};
    static COUNT: AtomicU64 = AtomicU64::new(0);
    let n = COUNT.fetch_add(1, Ordering::Relaxed);
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
    let mut out = [0u8; 16];
    for (k, half) in out.chunks_mut(8).enumerate() {
        let mut h = std::collections::hash_map::RandomState::new().build_hasher();
        h.write_u128(now);
        h.write_u64(n);
        h.write_usize(k);
        h.write_u32(std::process::id());
        half.copy_from_slice(&h.finish().to_le_bytes());
    }
    // A version 4 (random) UUID's marks.
    out[7] = (out[7] & 0x0f) | 0x40;
    out[8] = (out[8] & 0x3f) | 0x80;
    out
}

/// A new UMID: SMPTE's label for one made from a UUID, then the UUID.
pub fn new_mob_id() -> MobId {
    let mut m = [0u8; 32];
    m[..12].copy_from_slice(&[0x06, 0x0a, 0x2b, 0x34, 0x01, 0x01, 0x01, 0x05, 0x01, 0x01, 0x0f, 0x20]);
    m[12] = 0x13;
    m[16..].copy_from_slice(&fresh_bits());
    m
}

// Stored forms.
pub const SF_DATA: u16 = 0x82;
pub const SF_STREAM: u16 = 0x42;
pub const SF_STRONG: u16 = 0x22;
pub const SF_STRONG_VECTOR: u16 = 0x32;
pub const SF_STRONG_SET: u16 = 0x3a;
pub const SF_WEAK: u16 = 0x02;
pub const SF_WEAK_VECTOR: u16 = 0x12;
pub const SF_WEAK_SET: u16 = 0x1a;

/// A name for where a property is kept: its name squeezed to fit, a dash and its pid.
pub fn mangle(name: &str, pid: u16, size: usize) -> String {
    let p = format!("{pid:x}");
    let max = size - p.len() - 2;
    let chars: Vec<char> = name.chars().collect();
    let squeezed: String = if chars.len() <= max {
        name.to_string()
    } else {
        let half = max / 2;
        (0..max).map(|i| if i < half { chars[i] } else if i == half { '-' } else { chars[chars.len() - (max - i)] }).collect()
    };
    format!("{squeezed}-{p}")
}

pub fn utf16z(s: &str) -> Vec<u8> {
    let mut out = Vec::with_capacity(s.len() * 2 + 2);
    for u in s.encode_utf16() {
        out.extend_from_slice(&u.to_le_bytes());
    }
    out.extend_from_slice(&[0, 0]);
    out
}

pub fn from_utf16z(b: &[u8]) -> String {
    let units: Vec<u16> = b.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).take_while(|&u| u != 0).collect();
    String::from_utf16_lossy(&units)
}

// ---------------------------------------------------------------------------------
// Writing.

/// Where a stream's bytes come from.
pub enum StreamData {
    Bytes(Vec<u8>),
    /// A file's bytes from this offset on (a WAV file's samples after its header).
    File(PathBuf, u64),
}

/// A property's value as it will be written.
pub enum Val {
    Data(Vec<u8>),
    Strong(Box<Obj>),
    Vector(Vec<Obj>),
    /// Objects keyed by their unique property (`key_pid`), keys `key_size` long.
    Set { key_pid: u16, key_size: u8, items: Vec<(Vec<u8>, Obj)> },
    /// The object with `key` in the set at `table` in the referenced properties.
    Weak { table: u16, key_pid: u16, key: Vec<u8> },
    WeakSet { table: u16, key_pid: u16, keys: Vec<Vec<u8>> },
    Stream(StreamData),
}

/// An object to write: its class and its properties (pid, name, value).
pub struct Obj {
    pub class: Auid,
    pub props: Vec<(u16, &'static str, Val)>,
}

impl Obj {
    pub fn new(class: Auid) -> Obj {
        Obj { class, props: Vec::new() }
    }

    pub fn set(&mut self, pid: u16, name: &'static str, v: Val) -> &mut Obj {
        self.props.retain(|p| p.0 != pid);
        self.props.push((pid, name, v));
        self
    }

    pub fn with(mut self, pid: u16, name: &'static str, v: Val) -> Obj {
        self.set(pid, name, v);
        self
    }

    pub fn data(self, pid: u16, name: &'static str, d: Vec<u8>) -> Obj {
        self.with(pid, name, Val::Data(d))
    }
}

/// The file's "referenced properties" table: the pid paths weak references go through.
#[derive(Default)]
pub struct Table {
    pub paths: Vec<Vec<u16>>,
}

impl Table {
    /// `path`'s index, added if new.
    pub fn index(&mut self, path: &[u16]) -> u16 {
        match self.paths.iter().position(|p| p == path) {
            Some(i) => i as u16,
            None => {
                self.paths.push(path.to_vec());
                (self.paths.len() - 1) as u16
            }
        }
    }

    fn bytes(&self) -> Vec<u8> {
        let mut out = vec![0x4c];
        out.extend_from_slice(&(self.paths.len() as u16).to_le_bytes());
        let count: usize = self.paths.iter().map(|p| p.len() + 1).sum();
        out.extend_from_slice(&(count as u32).to_le_bytes());
        for p in &self.paths {
            for pid in p {
                out.extend_from_slice(&pid.to_le_bytes());
            }
            out.extend_from_slice(&[0, 0]);
        }
        out
    }
}

pub fn clsid(a: &Auid) -> uuid::Uuid {
    uuid::Uuid::from_bytes_le(*a)
}

/// Writes `root`'s properties at "/", the MetaDictionary from `metadict` (see
/// metadict.bin) and the table, into a new file at `path`.
pub fn write_file(path: &Path, root_class: Auid, root: Vec<(u16, &'static str, Val)>, metadict: &[u8], table: &Table) -> Result<()> {
    let file = File::create(path).with_context(|| tx!("creating {path}", path = path.display()))?;
    let mut cf = CompoundFile::create_with_version(cfb::Version::V4, file).with_context(|| tx!("starting {path}", path = path.display()))?;
    cf.set_storage_clsid("/", clsid(&root_class))?;
    write_metadict(&mut cf, metadict)?;
    let obj = Obj { class: root_class, props: root };
    write_props(&mut cf, "", &obj)?;
    let mut s = cf.create_stream("/referenced properties")?;
    s.write_all(&table.bytes())?;
    drop(s);
    cf.flush()?;
    Ok(())
}

fn write_metadict<F: Read + Write + Seek>(cf: &mut CompoundFile<F>, blob: &[u8]) -> Result<()> {
    let mut at = 0;
    let take = |at: &mut usize, n: usize| -> Result<&[u8]> {
        let s = blob.get(*at..*at + n).ok_or_else(|| anyhow!("the MetaDictionary data is cut short"))?;  // not text
        *at += n;
        Ok(s)
    };
    while at < blob.len() {
        let n = u16::from_le_bytes(take(&mut at, 2)?.try_into()?) as usize;
        let rel = std::str::from_utf8(take(&mut at, n)?)?.to_string();
        let kind = take(&mut at, 1)?[0];
        let path = if rel.is_empty() { "/MetaDictionary-1".to_string() } else { format!("/MetaDictionary-1/{rel}") };
        if kind == 0 {
            let id: Auid = take(&mut at, 16)?.try_into()?;
            cf.create_storage(&path)?;
            cf.set_storage_clsid(&path, clsid(&id))?;
        } else {
            let len = u32::from_le_bytes(take(&mut at, 4)?.try_into()?) as usize;
            let data = take(&mut at, len)?;
            cf.create_stream(&path)?.write_all(data)?;
        }
    }
    Ok(())
}

fn index_stream<F: Read + Write + Seek>(cf: &mut CompoundFile<F>, path: &str, bytes: &[u8]) -> Result<()> {
    cf.create_stream(path)?.write_all(bytes)?;
    Ok(())
}

/// `obj`'s properties into the storage at `dir` ("" for the root), its children below.
fn write_props<F: Read + Write + Seek>(cf: &mut CompoundFile<F>, dir: &str, obj: &Obj) -> Result<()> {
    let mut heads: Vec<(u16, u16, Vec<u8>)> = Vec::new();
    for (pid, name, v) in &obj.props {
        let (pid, name) = (*pid, *name);
        match v {
            Val::Data(d) => heads.push((pid, SF_DATA, d.clone())),
            Val::Strong(child) => {
                let n = mangle(name, pid, 32);
                write_child(cf, &format!("{dir}/{n}"), child)?;
                heads.push((pid, SF_STRONG, utf16z(&n)));
            }
            Val::Vector(items) => {
                let n = mangle(name, pid, 22);
                let mut index = Vec::new();
                index.extend_from_slice(&(items.len() as u32).to_le_bytes());
                index.extend_from_slice(&(items.len() as u32).to_le_bytes());
                index.extend_from_slice(&u32::MAX.to_le_bytes());
                for (k, child) in items.iter().enumerate() {
                    write_child(cf, &format!("{dir}/{n}{{{k:x}}}"), child)?;
                    index.extend_from_slice(&(k as u32).to_le_bytes());
                }
                index_stream(cf, &format!("{dir}/{n} index"), &index)?;
                heads.push((pid, SF_STRONG_VECTOR, utf16z(&n)));
            }
            Val::Set { key_pid, key_size, items } => {
                let n = mangle(name, pid, 22);
                let mut index = Vec::new();
                index.extend_from_slice(&(items.len() as u32).to_le_bytes());
                index.extend_from_slice(&(items.len() as u32).to_le_bytes());
                index.extend_from_slice(&u32::MAX.to_le_bytes());
                index.extend_from_slice(&key_pid.to_le_bytes());
                index.push(*key_size);
                for (k, (key, child)) in items.iter().enumerate() {
                    ensure!(key.len() == *key_size as usize, "a set key of {key} bytes, not {key_size}", key = key.len());  // not text
                    write_child(cf, &format!("{dir}/{n}{{{k:x}}}"), child)?;
                    index.extend_from_slice(&(k as u32).to_le_bytes());
                    index.extend_from_slice(&1u32.to_le_bytes());
                    index.extend_from_slice(key);
                }
                index_stream(cf, &format!("{dir}/{n} index"), &index)?;
                heads.push((pid, SF_STRONG_SET, utf16z(&n)));
            }
            Val::Weak { table, key_pid, key } => {
                let mut d = Vec::new();
                d.extend_from_slice(&table.to_le_bytes());
                d.extend_from_slice(&key_pid.to_le_bytes());
                d.push(key.len() as u8);
                d.extend_from_slice(key);
                heads.push((pid, SF_WEAK, d));
            }
            Val::WeakSet { table, key_pid, keys } => {
                let n = mangle(name, pid, 22);
                let mut index = Vec::new();
                index.extend_from_slice(&(keys.len() as u32).to_le_bytes());
                index.extend_from_slice(&table.to_le_bytes());
                index.extend_from_slice(&key_pid.to_le_bytes());
                index.push(keys.first().map_or(16, |k| k.len()) as u8);
                for k in keys {
                    index.extend_from_slice(k);
                }
                index_stream(cf, &format!("{dir}/{n} index"), &index)?;
                heads.push((pid, SF_WEAK_SET, utf16z(&n)));
            }
            Val::Stream(data) => {
                let n = mangle(name, pid, 32);
                let mut s = cf.create_stream(format!("{dir}/{n}"))?;
                match data {
                    StreamData::Bytes(b) => s.write_all(b)?,
                    StreamData::File(path, skip) => {
                        let mut f = File::open(path).with_context(|| tx!("opening {path}", path = path.display()))?;
                        f.seek(std::io::SeekFrom::Start(*skip))?;
                        std::io::copy(&mut f, &mut s).with_context(|| tx!("copying {path} in", path = path.display()))?;
                    }
                }
                drop(s);
                let mut d = vec![0x55];
                d.extend_from_slice(&utf16z(&n));
                heads.push((pid, SF_STREAM, d));
            }
        }
    }
    let mut out = vec![0x4c, 0x20];
    out.extend_from_slice(&(heads.len() as u16).to_le_bytes());
    for (pid, form, d) in &heads {
        ensure!(d.len() <= u16::MAX as usize, "property {pid:#x} is too long to store ({what} bytes)", what = d.len());  // not text
        out.extend_from_slice(&pid.to_le_bytes());
        out.extend_from_slice(&form.to_le_bytes());
        out.extend_from_slice(&(d.len() as u16).to_le_bytes());
    }
    for (_, _, d) in &heads {
        out.extend_from_slice(d);
    }
    cf.create_stream(format!("{dir}/properties"))?.write_all(&out)?;
    Ok(())
}

fn write_child<F: Read + Write + Seek>(cf: &mut CompoundFile<F>, path: &str, obj: &Obj) -> Result<()> {
    cf.create_storage(path).with_context(|| format!("making {path}"))?;  // not text
    cf.set_storage_clsid(path, clsid(&obj.class))?;
    write_props(cf, path, obj)
}

// ---------------------------------------------------------------------------------
// Reading.

/// An object read from a file.
#[derive(Clone, Debug)]
pub struct RObj {
    /// Its storage ("" the root).
    pub dir: String,
    pub class: Auid,
    pub props: HashMap<u16, (u16, Vec<u8>)>,
}

impl RObj {
    pub fn raw(&self, pid: u16) -> Option<&[u8]> {
        self.props.get(&pid).filter(|p| p.0 == SF_DATA).map(|p| p.1.as_slice())
    }

    pub fn has(&self, pid: u16) -> bool {
        self.props.contains_key(&pid)
    }

    pub fn u8(&self, pid: u16) -> Option<u8> {
        self.raw(pid).and_then(|d| d.first().copied())
    }

    pub fn u16(&self, pid: u16) -> Option<u16> {
        self.raw(pid).filter(|d| d.len() >= 2).map(|d| u16::from_le_bytes([d[0], d[1]]))
    }

    pub fn u32(&self, pid: u16) -> Option<u32> {
        self.raw(pid).filter(|d| d.len() >= 4).map(|d| u32::from_le_bytes([d[0], d[1], d[2], d[3]]))
    }

    pub fn i32(&self, pid: u16) -> Option<i32> {
        self.u32(pid).map(|v| v as i32)
    }

    pub fn i64(&self, pid: u16) -> Option<i64> {
        let d = self.raw(pid)?;
        match d.len() {
            8.. => Some(i64::from_le_bytes(d[..8].try_into().ok()?)),
            4 => Some(i32::from_le_bytes(d[..4].try_into().ok()?) as i64),
            _ => None,
        }
    }

    pub fn string(&self, pid: u16) -> Option<String> {
        self.raw(pid).map(from_utf16z)
    }

    /// A Rational as (numerator, denominator).
    pub fn rational(&self, pid: u16) -> Option<(i64, i64)> {
        let d = self.raw(pid)?;
        (d.len() >= 8).then(|| (i32::from_le_bytes(d[..4].try_into().unwrap()) as i64, i32::from_le_bytes(d[4..8].try_into().unwrap()) as i64))
    }

    pub fn auid(&self, pid: u16) -> Option<Auid> {
        self.raw(pid).and_then(|d| d.get(..16)).map(|d| d.try_into().unwrap())
    }

    pub fn mob_id(&self, pid: u16) -> Option<MobId> {
        self.raw(pid).and_then(|d| d.get(..32)).map(|d| d.try_into().unwrap())
    }

    /// A weak reference's key: the unique id of the object it means.
    pub fn weak_key(&self, pid: u16) -> Option<Vec<u8>> {
        let (form, d) = self.props.get(&pid)?;
        if *form != SF_WEAK || d.len() < 5 {
            return None;
        }
        let size = d[4] as usize;
        d.get(5..5 + size).map(<[u8]>::to_vec)
    }

    pub fn weak_auid(&self, pid: u16) -> Option<Auid> {
        self.weak_key(pid).filter(|k| k.len() == 16).map(|k| k.try_into().unwrap())
    }

    /// An indirect value: its type and its bytes.
    pub fn indirect(&self, pid: u16) -> Option<(Auid, Vec<u8>)> {
        let d = self.raw(pid)?;
        (d.len() >= 17 && d[0] == 0x4c).then(|| (d[1..17].try_into().unwrap(), d[17..].to_vec()))
    }
}

/// An AAF file open for reading.
pub struct Reader {
    cf: CompoundFile<File>,
    /// Each class's parent, from the file's MetaDictionary and the baseline.
    pub parents: HashMap<Auid, Auid>,
    /// Properties with pids the file chose (0x8000 and up), by name.
    pub dynamic: HashMap<String, u16>,
}

impl Reader {
    pub fn open(path: &Path) -> Result<Reader> {
        let file = File::open(path).with_context(|| tx!("opening {path}", path = path.display()))?;
        let cf = CompoundFile::open(file).with_context(|| tx!("{path} is not an AAF file (not a compound file)", path = path.display()))?;
        let mut r = Reader { cf, parents: HashMap::new(), dynamic: HashMap::new() };
        r.read_metadict()?;
        Ok(r)
    }

    fn read_metadict(&mut self) -> Result<()> {
        let root = self.obj("")?;
        let Some(md) = self.strong(&root, 0x0001)? else { return Ok(()) };
        for cd in self.set(&md, 0x0003)? {
            let Some(id) = cd.auid(0x0005) else { continue };
            if let Some(parent) = cd.weak_auid(0x0008).filter(|p| p != &id) {
                self.parents.insert(id, parent);
            }
            for pd in self.set(&cd, 0x0009)? {
                if let (Some(name), Some(pid)) = (pd.string(0x0006), pd.u16(0x000d))
                    && pid >= 0x8000
                {
                    self.dynamic.insert(name, pid);
                }
            }
        }
        Ok(())
    }

    fn read_stream(&mut self, path: &str) -> Result<Vec<u8>> {
        let mut s = self.cf.open_stream(path).with_context(|| format!("no {path} in the file"))?;  // not text
        let mut out = Vec::new();
        s.read_to_end(&mut out)?;
        Ok(out)
    }

    /// The object at `dir` ("" the root).
    pub fn obj(&mut self, dir: &str) -> Result<RObj> {
        let entry = self.cf.entry(if dir.is_empty() { "/" } else { dir }).with_context(|| format!("no {dir} in the file"))?;  // not text
        let class = entry.clsid().to_bytes_le();
        let data = self.read_stream(&format!("{dir}/properties"))?;
        ensure!(data.len() >= 4, "{dir}/properties is too short");  // not text
        if data[0] != 0x4c {
            bail!(tx!("a big-endian AAF file, which editbrain can't read yet"));
        }
        let n = u16::from_le_bytes([data[2], data[3]]) as usize;
        let mut at = 4 + 6 * n;
        ensure!(data.len() >= at, "{dir}/properties is cut short");  // not text
        let mut props = HashMap::new();
        for i in 0..n {
            let h = &data[4 + 6 * i..10 + 6 * i];
            let (pid, form, size) = (u16::from_le_bytes([h[0], h[1]]), u16::from_le_bytes([h[2], h[3]]), u16::from_le_bytes([h[4], h[5]]) as usize);
            let d = data.get(at..at + size).ok_or_else(|| anyhow!("{dir}/properties is cut short"))?;  // not text
            props.insert(pid, (form, d.to_vec()));
            at += size;
        }
        Ok(RObj { dir: dir.to_string(), class, props })
    }

    fn name_of(o: &RObj, pid: u16, form: u16) -> Option<String> {
        let (f, d) = o.props.get(&pid)?;
        (*f == form).then(|| from_utf16z(d))
    }

    pub fn strong(&mut self, o: &RObj, pid: u16) -> Result<Option<RObj>> {
        let Some(n) = Self::name_of(o, pid, SF_STRONG) else { return Ok(None) };
        self.obj(&format!("{}/{n}", o.dir)).map(Some)
    }

    /// A strong vector's objects in order, or a set's.
    pub fn vector(&mut self, o: &RObj, pid: u16) -> Result<Vec<RObj>> {
        let (form, set) = match o.props.get(&pid) {
            Some((SF_STRONG_VECTOR, _)) => (SF_STRONG_VECTOR, false),
            Some((SF_STRONG_SET, _)) => (SF_STRONG_SET, true),
            _ => return Ok(vec![]),
        };
        let n = Self::name_of(o, pid, form).unwrap_or_default();
        let index = self.read_stream(&format!("{}/{n} index", o.dir))?;
        ensure!(index.len() >= 12, "{dir}/{n} index is too short", dir = o.dir);  // not text
        let count = u32::from_le_bytes(index[..4].try_into()?) as usize;
        // No more than the index has room for, whatever a damaged file's count says.
        let mut out = Vec::with_capacity(count.min(index.len() / 4));
        if set {
            let size = *index.get(14).ok_or_else(|| anyhow!("{dir}/{n} index is too short", dir = o.dir))? as usize;  // not text
            let mut at = 15;
            for _ in 0..count {
                let e = index.get(at..at + 8 + size).ok_or_else(|| anyhow!("{dir}/{n} index is cut short", dir = o.dir))?;  // not text
                let local = u32::from_le_bytes(e[..4].try_into()?);
                out.push(self.obj(&format!("{}/{n}{{{local:x}}}", o.dir))?);
                at += 8 + size;
            }
        } else {
            for k in 0..count {
                let e = index.get(12 + 4 * k..16 + 4 * k).ok_or_else(|| anyhow!("{dir}/{n} index is cut short", dir = o.dir))?;  // not text
                let local = u32::from_le_bytes(e.try_into()?);
                out.push(self.obj(&format!("{}/{n}{{{local:x}}}", o.dir))?);
            }
        }
        Ok(out)
    }

    pub fn set(&mut self, o: &RObj, pid: u16) -> Result<Vec<RObj>> {
        self.vector(o, pid)
    }

    /// The keys of a weak reference vector or set (OperationDef's parameters).
    pub fn weak_keys(&mut self, o: &RObj, pid: u16) -> Result<Vec<Vec<u8>>> {
        let Some((form, d)) = o.props.get(&pid) else { return Ok(vec![]) };
        if *form != SF_WEAK_SET && *form != SF_WEAK_VECTOR {
            return Ok(vec![]);
        }
        let n = from_utf16z(d);
        let index = self.read_stream(&format!("{}/{n} index", o.dir))?;
        ensure!(index.len() >= 9, "{dir}/{n} index is too short", dir = o.dir);  // not text
        let count = u32::from_le_bytes(index[..4].try_into()?) as usize;
        let size = index[8] as usize;
        ensure!(size > 0, "{dir}/{n} index has keys of no size", dir = o.dir);  // not text
        let count = count.min((index.len() - 9) / size);
        Ok((0..count).filter_map(|k| index.get(9 + k * size..9 + (k + 1) * size).map(<[u8]>::to_vec)).collect())
    }

    /// A stream property's bytes.
    pub fn stream(&mut self, o: &RObj, pid: u16) -> Result<Option<Vec<u8>>> {
        let Some((SF_STREAM, d)) = o.props.get(&pid) else { return Ok(None) };
        let n = from_utf16z(d.get(1..).unwrap_or_default());
        self.read_stream(&format!("{}/{n}", o.dir)).map(Some)
    }

    /// Whether `class` is `base` or descends from it.
    pub fn is_a(&self, class: &Auid, base: &Auid) -> bool {
        let mut c = *class;
        for _ in 0..64 {
            if &c == base {
                return true;
            }
            match self.parents.get(&c).or_else(|| super::ids::baseline_parent(&c)) {
                Some(p) => c = *p,
                None => return false,
            }
        }
        false
    }
}
