//! This machine as projects and libraries know it: a permanent id and a name, made the
//! first time the engine runs here (`machine.json` beside the settings) with nothing
//! asked. The name is the computer's own, lower case and fit for a file name, so a
//! library part this machine writes says so in its folder (`MyFilm_59a60d_edit1`). It is
//! kept as first made: renaming the computer later does not rename what was made here.
//! It can be set (SetMachineName), for new parts; parts made before keep their names.
//! The user is whoever is logged in, by the full name the system has for them (else
//! their login), kept with the machine and changed with SetUserName: what projects'
//! people lists and locks say.

use text::tx;
use std::sync::{Mutex, OnceLock};

use serde_json::{Value, json};

#[derive(Clone)]
pub struct Named {
    pub id: String,
    pub name: String,
    pub user: String,
}

static THIS: OnceLock<Mutex<Named>> = OnceLock::new();

fn file() -> std::path::PathBuf {
    crate::settings::path().with_file_name("machine.json")
}

fn keep(m: &Named) {
    let tmp = file().with_extension("json.part");
    // Its folder made if this is the first thing kept there (a new machine's first run,
    // before any setting is saved).
    let wrote = tmp.parent().map_or(Ok(()), std::fs::create_dir_all).and_then(|_| std::fs::write(&tmp, serde_json::to_string_pretty(&json!({"id": m.id, "name": m.name, "user": m.user})).unwrap_or_default())).and_then(|_| std::fs::rename(&tmp, file()));
    if let Err(e) = wrote {
        eprintln!("remembering this machine: {e}");
    }
}

/// This machine, made the first time it is asked for.
pub fn this() -> Named {
    THIS.get_or_init(|| Mutex::new(first())).lock().unwrap().clone()
}

/// Name the user `name` (as people lists and locks say them), kept.
pub fn set_user(name: &str) -> anyhow::Result<()> {
    let name = name.trim();
    anyhow::ensure!(!name.is_empty(), tx!("a user needs a name"));
    anyhow::ensure!(name.chars().count() <= 64 && !name.chars().any(char::is_control), tx!("a user's name is a line of up to 64 letters"));
    let m = THIS.get_or_init(|| Mutex::new(first()));
    let mut g = m.lock().unwrap();
    g.user = name.into();
    keep(&g);
    Ok(())
}

/// The logged-in user's full name as the system has it (the first part of its
/// description), else their login name, else "someone".
fn login_user() -> String {
    if let Some(name) = platform::user::name() {
        return name;
    }
    std::env::var("USER").unwrap_or_else(|_| "someone".into())
}

/// Name this machine `name` (for library parts made from now on), kept.
pub fn set_name(name: &str) -> anyhow::Result<()> {
    if let Some(why) = ingest::names::check(name) {
        anyhow::bail!("{why}");
    }
    anyhow::ensure!(!name.contains('_'), tx!("a machine's name can't hold _: library folders are named <project>_<id>_<machine>"));
    let m = THIS.get_or_init(|| Mutex::new(first()));
    let mut g = m.lock().unwrap();
    g.name = name.into();
    keep(&g);
    Ok(())
}

fn first() -> Named {
    {
        let file = file();
        if let Ok(t) = std::fs::read_to_string(&file)
            && let Ok(v) = serde_json::from_str::<Value>(&t)
            && let (Some(id), Some(name)) = (v["id"].as_str(), v["name"].as_str())
        {
            let m = Named { id: id.into(), name: name.into(), user: v["user"].as_str().map_or_else(login_user, str::to_owned) };
            if v["user"].as_str().is_none() {
                keep(&m);
            }
            return m;
        }
        let host = platform::system::hostname();
        let name = ingest::names::file_name(&host.replace([' ', '_'], "-"), "machine");
        let m = Named { id: ingest::catalog::new_id().unwrap_or_else(|_| format!("{:032x}", std::process::id())), name, user: login_user() };
        keep(&m);
        m
    }
}
