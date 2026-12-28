//! The production's AI policy (docs/ai-policy.md): which synthetic generation a project
//! allows, kept as one of the project file's settings ("ai_policy", beside the journal,
//! never undone) so it travels with it to every machine and everyone who opens it, and
//! optionally locked behind a password.
//!
//! Levels: "none" (no synthetic generation, no Assistant), "local" (models on this
//! machine only: nothing sent to a service), "services" (this machine and services, the
//! Assistant among them). Transcribing, finding speakers, lining up words and finding
//! faces are tools, not generation: every level allows them. A project without a policy
//! is "services", unlocked, as editbrain worked before.
//!
//! Only SetAIPolicy changes it: it is no property, so no edit, undo, redo or going to a
//! version reaches it, and SetAIPolicy is not an undo step. Locked, it needs the password or the recovery
//! code given at locking (a person can lose a password; a studio keeps the code). Both
//! are kept only as salted PBKDF2-SHA256 hashes. This holds editbrain and anything driving
//! it; it is no protection against someone editing the project file by hand.

use text::tx;
use anyhow::{Result, bail, ensure};
use serde_json::{Value, json};

/// The project setting it is kept in.
pub const POLICY: &str = "ai_policy";
pub const LEVELS: [&str; 3] = ["none", "local", "services"];
const ROUNDS: u32 = 200_000;

/// The policy as kept (an empty object: none set).
pub fn read(doc: &project::Document) -> Value {
    doc.setting(POLICY).cloned().filter(Value::is_object).unwrap_or_else(|| json!({}))
}

/// What anyone may read of it: its level, whether locked, by whom and when (no hashes).
pub fn shown(policy: &Value) -> Value {
    json!({"level": level(policy), "locked": locked(policy), "by": policy.get("by").cloned().unwrap_or(json!("")), "at": policy.get("at").cloned().unwrap_or(json!(""))})
}

/// Its level ("services" when none is set).
pub fn level(policy: &Value) -> &str {
    policy.get("level").and_then(Value::as_str).filter(|l| LEVELS.contains(l)).unwrap_or("services")
}

pub fn locked(policy: &Value) -> bool {
    policy.get("locked").and_then(Value::as_bool).unwrap_or(false)
}

fn random(n: usize) -> Result<Vec<u8>> {
    let mut b = vec![0u8; n];
    getrandom::fill(&mut b).map_err(|e| anyhow::anyhow!("no random numbers: {e}"))?;  // not text
    Ok(b)
}

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

fn hash(secret: &str, salt: &str, rounds: u32) -> String {
    let mut out = [0u8; 32];
    pbkdf2::pbkdf2_hmac::<sha2::Sha256>(secret.as_bytes(), salt.as_bytes(), rounds, &mut out);
    hex(&out)
}

/// A recovery code: 20 letters and digits in groups of four (no 0, O, 1, I, L).
fn recovery_code() -> Result<String> {
    const ABC: &[u8] = b"23456789ABCDEFGHJKMNPQRSTUVWXYZ";
    let b = random(20)?;
    let chars: Vec<char> = b.iter().map(|x| ABC[*x as usize % ABC.len()] as char).collect();
    Ok(chars.chunks(4).map(|c| c.iter().collect::<String>()).collect::<Vec<_>>().join("-"))
}

/// A recovery code as typed: upper case, without its dashes or spaces.
fn plain(code: &str) -> String {
    code.chars().filter(|c| c.is_ascii_alphanumeric()).map(|c| c.to_ascii_uppercase()).collect()
}

/// Whether `secret` is the policy's password or its recovery code.
pub fn opens(policy: &Value, secret: &str) -> bool {
    let (Some(salt), Some(pw), Some(rc)) = (policy.get("salt").and_then(Value::as_str), policy.get("password").and_then(Value::as_str), policy.get("recovery").and_then(Value::as_str)) else {
        return false;
    };
    let rounds = policy.get("rounds").and_then(Value::as_u64).unwrap_or(ROUNDS as u64) as u32;
    !secret.is_empty() && (hash(secret, salt, rounds) == pw || hash(&plain(secret), salt, rounds) == rc)
}

/// The policy SetAIPolicy makes from `now`: (the new policy, a recovery code to show if
/// it was just locked). `who` and `when` say who locked it.
pub fn next(now: &Value, x: &api::v1::SetAiPolicy, who: &str, when: &str) -> Result<(Value, Option<String>)> {
    let level = if x.level.is_empty() { level(now).to_string() } else { x.level.clone() };
    ensure!(LEVELS.contains(&level.as_str()), tx!("the AI policy's level is none, local or services, not {level:?}"));
    if locked(now) && !opens(now, &x.unlock) {
        if x.unlock.is_empty() {
            bail!(tx!("the production's AI policy is locked: its password or recovery code unlocks it"));
        }
        bail!(tx!("that isn't the AI policy's password or recovery code"));
    }
    ensure!(!(x.keep_locked && !x.lock.is_empty()), tx!("keep_locked keeps its password: give no new one with it"));
    if x.keep_locked {
        ensure!(locked(now), tx!("keep_locked: the AI policy isn't locked"));
        let mut kept = now.clone();
        kept["level"] = json!(level);
        return Ok((kept, None));
    }
    if x.lock.is_empty() {
        return Ok((json!({"level": level, "locked": false}), None));
    }
    ensure!(x.lock.chars().count() >= 4, tx!("a password of at least 4 characters"));
    let salt = hex(&random(16)?);
    let code = recovery_code()?;
    let p = json!({
        "level": level, "locked": true, "by": who, "at": when, "salt": salt, "rounds": ROUNDS,
        "password": hash(&x.lock, &salt, ROUNDS), "recovery": hash(&plain(&code), &salt, ROUNDS),
    });
    Ok((p, Some(code)))
}

/// The open project's level, for the guard (which sees the project, not its file): set
/// when a project opens and whenever SetAIPolicy changes it.
static LEVEL: std::sync::Mutex<String> = std::sync::Mutex::new(String::new());

pub fn hold(policy: &Value) {
    *LEVEL.lock().unwrap() = level(policy).to_string();
}

/// The open project's level now ("services" with none open, as one without a policy).
pub fn level_now() -> String {
    let l = LEVEL.lock().unwrap().clone();
    if l.is_empty() { "services".into() } else { l }
}

/// Why `what` can't run under the open project's policy (None if it can): `where_` is
/// "local" (a model on this machine) or "service" (anything sent to a service).
pub fn why_not(where_: &str, what: &str) -> Option<String> {
    match level_now().as_str() {
        "services" => None,
        "local" if where_ == "local" => None,
        "none" => Some(format!("This production has no AI: {what} isn't used in it (AI ▸ AI in this production…)")),
        _ => Some(format!("This production keeps AI to this machine: {what} uses a service (AI ▸ AI in this production…)")),
    }
}

/// Refused unless the policy allows `what` (why_not).
pub fn check(where_: &str, what: &str) -> anyhow::Result<()> {
    match why_not(where_, what) {
        Some(why) => Err(crate::editing::Refused(why).into()),
        None => Ok(()),
    }
}

/// Made media coming into the project that the policy doesn't allow (the backstop under
/// the Python checks): a clip marked as generated (gen.where "local" or "elsewhere") or
/// as synthetic speech (synth.recipe, its engine "chatterbox" here, else a service), or a
/// designed voice. Only new objects: what is already in the project stays as it is.
pub fn refuse_made(changes: &[timeline::Change]) -> Option<String> {
    let lv = LEVEL.lock().unwrap().clone();
    if lv.is_empty() || lv == "services" {
        return None;
    }
    let text = |o: &timeline::Object, k: &str| o.props.get(k).and_then(|v| serde_json::to_value(v).ok());
    for c in changes {
        let timeline::Change::AddObject(o) = c else { continue };
        let gen_where = text(o, "gen.where").and_then(|v| v.as_str().map(str::to_string));
        let synth = text(o, "synth.recipe");
        let designed = text(o, "voice.kind").is_some_and(|v| v == "designed");
        let where_ = match (&gen_where, &synth) {
            (Some(w), _) => Some(if w == "local" { "local" } else { "service" }),
            (None, Some(r)) => Some(match r.get("engine").and_then(Value::as_str) {
                None | Some("chatterbox") | Some("qwen3-tts") => "local",
                Some(_) => "service",
            }),
            _ if designed => Some("local"),
            _ => None,
        };
        let Some(w) = where_ else { continue };
        if lv == "none" {
            return Some("this production has no AI: generated or synthetic media isn't brought into it (Project ▸ AI in this production)".into());
        }
        if w == "service" {
            return Some("this production keeps AI to this machine: media made by a service isn't brought into it (Project ▸ AI in this production)".into());
        }
    }
    None
}
