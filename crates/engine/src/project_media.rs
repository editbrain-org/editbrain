//! GetProjectMedia: the open project's media, its own library's files and those it uses
//! from others, each with where the project uses it, and where its library is kept
//! (docs/projects-and-media.md, Project media). Made from what the engine thread hands it
//! (the project's own library, its summary and, for others' use, the projects listed), so
//! it runs on a thread of its own.

use std::collections::{BTreeMap, HashMap, HashSet};

use anyhow::Result;
use api::v1;
use serde_json::{json, Value};

/// What answering needs of the engine, taken on its thread.
pub(super) struct Ask {
    /// The open project's own library, by its whole library's id (None: none yet).
    pub own: Option<String>,
    /// The open project's summary, with its "media" (None: no project open).
    pub summary: Option<Value>,
    /// With others: what listing the projects needs (each one's file is read on this
    /// thread, not the engine's).
    pub projects: Option<super::ProjectsAsk>,
}

fn names(v: &Value) -> Vec<String> {
    v.as_array().into_iter().flatten().filter_map(|s| s.as_str().map(str::to_owned)).collect()
}

/// The keys a file check found missing in `library`, if it was checked here.
fn missing_in(library: &str) -> Option<(Value, HashSet<String>)> {
    let last = super::file_checks::last(library)?;
    let missing = names(&last["missing"]).into_iter().collect();
    Some((last, missing))
}

pub(super) fn answer(ask: &Ask) -> Result<v1::ProjectMedia> {
    let mut known = HashMap::new();
    // This project's use of each file, by its key with the library by id.
    let mut used: BTreeMap<String, (Vec<String>, Vec<String>)> = BTreeMap::new();
    if let Some(media) = ask.summary.as_ref().and_then(|s| s["media"].as_object()) {
        for (k, u) in media {
            used.insert(super::key_by_id(&mut known, k), (names(&u["sequences"]), names(&u["bins"])));
        }
    }
    // The other projects using each file, by name.
    let mut elsewhere: HashMap<String, Vec<String>> = HashMap::new();
    let listed = match &ask.projects {
        Some(p) => Some(super::list_projects(p)?),
        None => None,
    };
    if let Some(listed) = &listed {
        let open = listed["open"].as_str();
        for p in listed["projects"].as_array().into_iter().flatten().filter(|p| p["path"].as_str() != open) {
            let name = p["name"].as_str().unwrap_or_default().to_owned();
            for k in p["summary"]["media"].as_object().into_iter().flat_map(|m| m.keys()) {
                let k = super::key_by_id(&mut known, k);
                if used.contains_key(&k) || ask.own.as_deref().is_some_and(|o| k.starts_with(&format!("{o}#"))) {
                    elsewhere.entry(k).or_default().push(name.clone());
                }
            }
        }
    }
    let mut files = Vec::new();
    let mut checked_at: Option<Value> = None;
    let (mut checked_files, mut checked_missing) = (0u64, 0u64);
    let row = |m: v1::MediaInfo, own: bool, library: &str, missing: &HashSet<String>| {
        let (sequences, bins) = used.get(&m.key).cloned().unwrap_or_default();
        v1::ProjectFile {
            name: ingest::catalog::clip_name(std::path::Path::new(&m.path), std::path::Path::new(&m.source)),
            own,
            library: library.to_owned(),
            sequences,
            bins,
            projects: elsewhere.get(&m.key).cloned().unwrap_or_default(),
            missing: missing.contains(&m.key),
            media: Some(m),
        }
    };
    // Its own library, every part, every file.
    let parts = ask.own.as_deref().map(crate::libraries::parts_of).unwrap_or_default();
    let own_ids: HashSet<String> = parts.iter().map(|p| p.id.clone()).collect();
    if let Some(own) = &ask.own {
        let (last, missing) = missing_in(own).unwrap_or((Value::Null, HashSet::new()));
        if !last.is_null() {
            checked_files += last["files"].as_u64().unwrap_or(0);
            checked_missing += missing.len() as u64;
            checked_at = Some(last["at"].clone());
        }
        for p in parts.iter().filter(|p| p.online) {
            let listed = super::list_media(&v1::ListMedia { library: p.id.clone(), ids: vec![], as_kept: true })?;
            files.extend(listed.media.into_iter().map(|m| row(m, true, &p.id, &missing)));
        }
    }
    // The files it uses from other libraries, by library.
    let mut others: BTreeMap<String, Vec<i64>> = BTreeMap::new();
    for k in used.keys() {
        if let Some((lib, id)) = k.rsplit_once('#')
            && !own_ids.contains(lib)
            && let Ok(id) = id.parse::<i64>()
        {
            others.entry(lib.to_owned()).or_default().push(id);
        }
    }
    let mut other_rows = Vec::new();
    for (lib, ids) in &others {
        let name = crate::libraries::dir(lib).ok().and_then(|d| d.file_name().map(|n| n.to_string_lossy().into_owned()));
        let listed = super::list_media(&v1::ListMedia { library: lib.clone(), ids: ids.clone(), as_kept: true });
        let missing = missing_in(lib).map(|(_, m)| m).unwrap_or_default();
        let n = match listed {
            Ok(l) => {
                let n = l.media.len();
                files.extend(l.media.into_iter().map(|m| row(m, false, lib, &missing)));
                n
            }
            Err(_) => 0, // not on this machine, or its drive away: counted, not listed
        };
        other_rows.push(json!({"id": lib, "name": name, "files": ids.len(), "listed": n}));
    }
    // Where its library is kept: the libraries' listing, its parts' rows.
    let rows: Vec<Value> = match &ask.own {
        Some(own) => super::libraries_info(None).as_array().cloned().unwrap_or_default().into_iter().filter(|r| r["library"].as_str() == Some(own.as_str())).collect(),
        None => Vec::new(),
    };
    let name = rows.iter().find_map(|r| r["name"].as_str().map(str::to_owned)).or_else(|| rows.iter().find_map(|r| r["project"]["name"].as_str().map(str::to_owned)));
    let mut outside: BTreeMap<String, u64> = BTreeMap::new();
    for r in &rows {
        for o in r["outside"].as_array().into_iter().flatten() {
            *outside.entry(o["place"].as_str().unwrap_or_default().to_owned()).or_default() += o["files"].as_u64().unwrap_or(0);
        }
    }
    let parts_json: Vec<Value> = rows
        .iter()
        .map(|r| json!({"id": r["id"], "path": r["path"], "online": r["online"], "location": r["location"], "media": r["media"], "bytes": r["bytes"]}))
        .collect();
    let bytes: u64 = rows.iter().filter_map(|r| r["bytes"].as_u64()).sum();
    // What its files have still to have made, each kind among the files it is for: faces
    // and proxies for picture (stills have no proxies), transcripts and waveforms for sound.
    let mut work = json!({});
    for (kind, of, has) in [
        ("transcripts", (|m: &v1::MediaInfo| m.audio_tracks > 0) as fn(&v1::MediaInfo) -> bool, (|m: &v1::MediaInfo| m.transcribed) as fn(&v1::MediaInfo) -> bool),
        ("faces", |m| m.width > 0, |m| m.faces_found),
        ("proxies", |m| m.width > 0 && m.frames > 1, |m| m.proxies_made),
        ("waveforms", |m| m.audio_tracks > 0, |m| m.peaks_made),
    ] {
        let mine: Vec<&v1::MediaInfo> = files.iter().filter_map(|f| f.media.as_ref()).filter(|m| of(m)).collect();
        let done = mine.iter().filter(|m| has(m)).count();
        work[kind] = json!({"done": done, "left": mine.len() - done});
    }
    let summary = json!({
        "library": ask.own,
        "name": name,
        "parts": parts_json,
        "outside": outside.into_iter().map(|(place, files)| json!({"place": place, "files": files})).collect::<Vec<_>>(),
        "others": other_rows,
        "checked": checked_at.map(|at| json!({"at": at, "files": checked_files, "missing": checked_missing})),
        "files": files.len(),
        "bytes": bytes,
        "work": work,
    });
    Ok(v1::ProjectMedia { files, json: summary.to_string() })
}

/// GetProjectsAndLibraries: the projects, each with its own library's parts, the libraries it
/// uses files of, the files its library has where they lie and the projects it shares media
/// with; and the libraries no project uses. From the projects listed (with their media) and
/// the libraries with what uses each, as GetLibraries with uses lists them. `open_own` is
/// the open project's own library (Controller::own_library); another project's is, of the
/// libraries made for it, the one with the most files, as the engine finds one for a
/// project it opens (project_library_known).
pub(super) fn projects_and_libraries(listed: &Value, libraries: &Value, open_own: Option<&str>) -> Value {
    // The libraries whole: their parts' rows together, and who uses them.
    struct Whole {
        id: String,
        name: Option<String>,
        made_for: Value,
        parts: Vec<Value>,
        outside: BTreeMap<String, u64>,
        bytes: u64,
        media: u64,
        // Each project using it, by path: (name, own, files).
        used_by: BTreeMap<String, (String, bool, u64)>,
    }
    let mut wholes: BTreeMap<String, Whole> = BTreeMap::new();
    for r in libraries.as_array().into_iter().flatten() {
        let id = r["library"].as_str().unwrap_or_default().to_owned();
        let w = wholes.entry(id.clone()).or_insert_with(|| Whole {
            id,
            name: None,
            made_for: Value::Null,
            parts: Vec::new(),
            outside: BTreeMap::new(),
            bytes: 0,
            media: 0,
            used_by: BTreeMap::new(),
        });
        if w.name.is_none() {
            w.name = r["name"].as_str().or_else(|| r["project"]["name"].as_str()).map(str::to_owned);
        }
        if w.made_for.is_null() {
            w.made_for = r["project"].clone();
        }
        w.bytes += r["bytes"].as_u64().unwrap_or(0);
        w.media += r["media"].as_u64().unwrap_or(0);
        for o in r["outside"].as_array().into_iter().flatten() {
            *w.outside.entry(o["place"].as_str().unwrap_or_default().to_owned()).or_default() += o["files"].as_u64().unwrap_or(0);
        }
        for u in r["used_by"].as_array().into_iter().flatten() {
            let path = u["path"].as_str().unwrap_or_default().to_owned();
            let e = w.used_by.entry(path).or_insert_with(|| (u["name"].as_str().unwrap_or_default().to_owned(), false, 0));
            e.1 |= u["own"].as_bool().unwrap_or(false);
            e.2 += u["media"].as_u64().unwrap_or(0);
        }
        w.parts.push(json!({"id": r["id"], "path": r["path"], "online": r["online"], "location": r["location"], "media": r["media"], "bytes": r["bytes"], "machine": r["machine"], "part": r["part"]}));
    }
    let outside = |w: &Whole| w.outside.iter().map(|(place, files)| json!({"place": place, "files": files})).collect::<Vec<_>>();
    let open = listed["open"].as_str();
    // Each project's own library, by its path.
    let own_of: HashMap<&str, &str> = listed["projects"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|p| {
            let path = p["path"].as_str()?;
            let own = if open == Some(path) && open_own.is_some_and(|o| wholes.contains_key(o)) {
                open_own?
            } else {
                wholes.values().filter(|w| w.used_by.get(path).is_some_and(|u| u.1)).max_by_key(|w| (w.media, std::cmp::Reverse(w.id.clone())))?.id.as_str()
            };
            Some((path, own))
        })
        .collect();
    let projects: Vec<Value> = listed["projects"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|p| {
            let path = p["path"].as_str().unwrap_or_default();
            let own = own_of.get(path).and_then(|id| wholes.get(*id));
            let uses: Vec<Value> = wholes
                .values()
                .filter(|w| own.is_none_or(|o| o.id != w.id) && w.used_by.get(path).is_some_and(|u| u.2 > 0))
                .map(|w| json!({"id": w.id, "name": w.name, "files": w.used_by[path].2, "online": w.parts.iter().any(|x| x["online"] == true)}))
                .collect();
            let shares: Vec<Value> = own
                .map(|w| w.used_by.iter().filter(|(q, u)| q.as_str() != path && u.2 > 0).map(|(q, u)| json!({"path": q, "name": u.0, "files": u.2})).collect())
                .unwrap_or_default();
            let s = &p["summary"];
            json!({
                "path": path, "name": p["name"], "folder": p["folder"], "modified": p["modified"], "size": p["size"],
                "open": open == Some(path), "sequences": s["sequences"], "bins": s["bins"], "clips": s["clips"],
                "files": s["media"].as_object().map(|m| m.len()), "error": p["error"], "lock": p["lock"],
                "backup_of": p["backup_of"], "owner": p["owner"],
                "library": own.map(|w| json!({"id": w.id, "name": w.name, "parts": w.parts, "bytes": w.bytes, "media": w.media})),
                "outside": own.map(outside).unwrap_or_default(),
                "uses": uses,
                "shares_with": shares,
            })
        })
        .collect();
    // Unused: no project uses a file of it, and it is no project's own.
    let owned: HashSet<&str> = own_of.values().copied().collect();
    let unused: Vec<Value> = wholes
        .values()
        .filter(|w| !owned.contains(w.id.as_str()) && w.used_by.values().all(|u| u.2 == 0))
        .map(|w| json!({"id": w.id, "name": w.name, "made_for": w.made_for, "parts": w.parts, "bytes": w.bytes, "media": w.media, "outside": outside(w)}))
        .collect();
    let folders: Vec<Value> = listed["folders"].as_object().into_iter().flatten().map(|(n, p)| json!({"name": n, "path": p})).collect();
    json!({"open": listed["open"], "folders": folders, "projects": projects, "unused": unused})
}
