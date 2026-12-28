//! The engine's words, in the person's language (docs/text.md).
//!
//! A text a person reads is written in the code in English inside a marker (`tx!`,
//! `txn!`, `txc!`, `tx_later!`: the text-macros crate), and an error a person can cause
//! is made of one: `bail!(tx!("no clip {clip}"))`, `ensure!(ok, tx!(…))`,
//! `.context(tx!(…))`. A [`Text`] reads as English (`to_string`, and so in a log and to
//! a script) and is `shown()` in the language set; an error made of texts reads as
//! English with `{e:#}` and in the language with [`shown`]. The catalogs are the
//! interface's own, text/<code>.po, read as they are; text/en.po rewords the English
//! shown. The test language "zz" brackets every text.

use std::collections::HashMap;
use std::fmt;
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, RwLock};

extern crate self as text;

pub use text_macros::{tx, tx_later, txc, txn};

mod po;
mod plural;

pub const ENGLISH: &str = "en";
pub const TEST: &str = "zz";
/// The preference that holds the language.
pub const LANGUAGE: &str = "language";
/// What a program the engine starts is told the language by.
pub const LANGUAGE_ENV: &str = "EDITBRAIN_LANGUAGE";

/// A text and its values: English as written, any language when shown.
#[derive(Clone, Debug, PartialEq)]
pub struct Text {
    pub context: &'static str,
    pub one: &'static str,
    /// The text for a count other than one; "" when the text is not counted.
    pub many: &'static str,
    pub n: Option<i64>,
    pub values: Vec<(&'static str, String)>,
}

impl Text {
    pub fn new(context: &'static str, one: &'static str, many: &'static str, n: Option<i64>, values: Vec<(&'static str, String)>) -> Self {
        Text { context, one, many, n, values }
    }

    /// As the code has it.
    pub fn english(&self) -> String {
        fill(if self.n.is_some_and(|n| n != 1) { self.many } else { self.one }, &self.values)
    }

    /// In `catalog`'s language.
    pub fn in_catalog(&self, catalog: &Catalog) -> String {
        let got = catalog.entries.get(&(self.context.to_string(), self.one.to_string()));
        let text = match (self.n, got) {
            (Some(n), Some(Entry::Counted(forms))) if !forms.is_empty() => forms[catalog.which(n).min(forms.len() - 1)].as_str(),
            (Some(n), _) => if n == 1 { self.one } else { self.many },
            (None, Some(Entry::One(t))) => t.as_str(),
            (None, _) => self.one,
        };
        if catalog.language == TEST { fill(&format!("⟦{text}⟧"), &self.values) } else { fill(text, &self.values) }
    }

    /// In the language set.
    pub fn shown(&self) -> String {
        self.in_catalog(&CATALOG.read().unwrap())
    }
}

thread_local! {
    /// Set while an error is written out for a person (`shown`): a text then writes
    /// itself in the language, wherever in the error it is.
    static SHOWING: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

impl fmt::Display for Text {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&if SHOWING.get() { self.shown() } else { self.english() })
    }
}

/// `text` with its {named} values in place. A name there is no value for stays as written.
fn fill(text: &str, values: &[(&'static str, String)]) -> String {
    let mut out = String::with_capacity(text.len() + 16);
    let mut rest = text;
    while let Some(i) = rest.find(['{', '}']) {
        out.push_str(&rest[..i]);
        let tail = &rest[i..];
        if tail.starts_with("{{") || tail.starts_with("}}") {
            out.push_str(&tail[..1]);
            rest = &tail[2..];
        } else if let (true, Some(end)) = (tail.starts_with('{'), tail.find('}')) {
            let name = &tail[1..end];
            match values.iter().find(|(k, _)| *k == name) {
                Some((_, v)) => out.push_str(v),
                None => out.push_str(&tail[..=end]),
            }
            rest = &tail[end + 1..];
        } else {
            out.push_str(&tail[..1]);
            rest = &tail[1..];
        }
    }
    out.push_str(rest);
    out
}

#[derive(Debug)]
pub enum Entry {
    One(String),
    Counted(Vec<String>),
}

/// A language's texts.
#[derive(Debug)]
pub struct Catalog {
    pub language: String,
    entries: HashMap<(String, String), Entry>,
    plural: Option<plural::Rule>,
}

impl Catalog {
    pub fn english() -> Self {
        Catalog { language: String::new(), entries: HashMap::new(), plural: None }
    }

    pub fn test() -> Self {
        Catalog { language: TEST.into(), entries: HashMap::new(), plural: None }
    }

    /// A catalog file as text. An entry marked fuzzy, or with nothing in it, is left out:
    /// its text shows as the code has it.
    pub fn parse(language: &str, source: &str) -> Result<Self, String> {
        let read = po::read(source)?;
        let head = read.iter().find(|e| e.id.is_empty() && e.context.is_empty()).map(|e| e.text.first().cloned().unwrap_or_default()).unwrap_or_default();
        let forms = head.lines().find_map(|l| l.strip_prefix("Plural-Forms:")).and_then(|l| l.split(';').find_map(|p| p.trim().strip_prefix("plural").map(|r| r.trim_start().trim_start_matches('=').trim().to_string())));
        let plural = match forms {
            Some(f) => Some(plural::Rule::parse(&f)?),
            None => None,
        };
        let mut entries = HashMap::new();
        for e in read {
            if e.id.is_empty() || e.fuzzy || e.text.is_empty() || e.text.iter().any(|t| t.is_empty()) {
                continue;
            }
            let entry = if e.counted { Entry::Counted(e.text) } else { Entry::One(e.text.into_iter().next().unwrap()) };
            entries.insert((e.context, e.id), entry);
        }
        Ok(Catalog { language: language.into(), entries, plural })
    }

    /// Which of a counted text's forms the count `n` takes.
    fn which(&self, n: i64) -> usize {
        match &self.plural {
            Some(rule) => rule.of(n.unsigned_abs()) as usize,
            None => (n != 1) as usize,
        }
    }

    /// A text kept as it was written (`tx_later!`), in this language.
    pub fn tr(&self, text: &str) -> String {
        let out = match self.entries.get(&(String::new(), text.to_string())) {
            Some(Entry::One(t)) => t.as_str(),
            _ => text,
        };
        if self.language == TEST { format!("⟦{out}⟧") } else { out.to_string() }
    }
}

static CATALOG: LazyLock<RwLock<Catalog>> = LazyLock::new(|| RwLock::new(Catalog::english()));

/// The language set ("en" until one is).
pub fn language() -> String {
    let c = CATALOG.read().unwrap();
    if c.language.is_empty() { ENGLISH.into() } else { c.language.clone() }
}

/// The folder of catalogs: $EDITBRAIN_TEXT, else text/ beside the program or above it
/// (a checkout's, a release's).
pub fn folder() -> Option<PathBuf> {
    if let Some(given) = std::env::var_os("EDITBRAIN_TEXT").filter(|v| !v.is_empty()) {
        return Some(PathBuf::from(given));
    }
    let exe = std::env::current_exe().ok()?;
    exe.ancestors().skip(1).map(|a| a.join("text")).find(|t| t.join("editbrain.pot").exists())
}

/// Set the language: "en" (or ""), a catalog's code, or "zz". A catalog that isn't
/// there or can't be read leaves English, and the reason is returned.
pub fn set_language(code: &str, folder_given: Option<&Path>) -> Option<String> {
    let code = if code.is_empty() { ENGLISH } else { code };
    let (catalog, why) = load(code, folder_given);
    *CATALOG.write().unwrap() = catalog;
    why
}

fn load(code: &str, folder_given: Option<&Path>) -> (Catalog, Option<String>) {
    if code == TEST {
        return (Catalog::test(), None);
    }
    if !code.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') {
        return (Catalog::english(), Some(format!("{code:?} is not a language's code")));
    }
    let Some(path) = folder_given.map(Path::to_path_buf).or_else(folder).map(|f| f.join(format!("{code}.po"))) else {
        return (Catalog::english(), (code != ENGLISH).then(|| format!("no catalog for the language {code:?}: there is no text folder beside the program")));
    };
    if !path.exists() {
        return (Catalog::english(), (code != ENGLISH).then(|| format!("no catalog for the language {code:?} ({})", path.display())));
    }
    let made = std::fs::read_to_string(&path).map_err(|e| e.to_string()).and_then(|s| Catalog::parse(code, &s));
    match made {
        Ok(c) => (c, None),
        Err(e) => (Catalog::english(), Some(format!("the catalog for {code:?} can't be read: {}: {e}", path.display()))),
    }
}

/// The language a program the engine started was told ($EDITBRAIN_LANGUAGE), set.
pub fn set_language_from_env() -> Option<String> {
    set_language(&std::env::var(LANGUAGE_ENV).unwrap_or_default(), None)
}

/// A text kept as it was written (`tx_later!`), in the language set.
pub fn tr(text: &str) -> String {
    CATALOG.read().unwrap().tr(text)
}

/// What another program said went wrong, as it gave it: in English, and in the language
/// it was told (a helper the engine started, which answers with both). It reads as a
/// [`Text`] does: English, and `shown` when an error is written out for a person.
#[derive(Clone, Debug)]
pub struct Both {
    pub english: String,
    pub shown: String,
}

/// `english` and `shown` as one thing said; an empty `shown` is the English.
pub fn both(english: impl Into<String>, shown: impl Into<String>) -> Both {
    let (english, shown) = (english.into(), shown.into());
    Both { shown: if shown.is_empty() { english.clone() } else { shown }, english }
}

impl fmt::Display for Both {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(if SHOWING.get() { &self.shown } else { &self.english })
    }
}

/// An error in the language set, as `{e:#}` writes it in English: each thing said, then
/// what it came of. What is not a marked text stays as it is.
pub fn shown(e: &anyhow::Error) -> String {
    struct Showing;
    impl Drop for Showing {
        fn drop(&mut self) {
            SHOWING.set(false);
        }
    }
    SHOWING.set(true);
    let _showing = Showing;
    format!("{e:#}")
}

#[cfg(test)]
mod tests;
