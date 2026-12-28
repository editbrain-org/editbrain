//! A gettext catalog (.po) read as it is, as the interface reads it (editbrain/text.py).

pub struct Entry {
    pub context: String,
    pub id: String,
    /// One text, or a counted text's forms in their order.
    pub text: Vec<String>,
    pub counted: bool,
    pub fuzzy: bool,
}

/// A line's quoted part as text.
fn unquote(s: &str) -> Result<String, String> {
    let s = s.trim();
    if s.len() < 2 || !s.starts_with('"') || !s.ends_with('"') {
        return Err(format!("not a quoted text: {s}"));
    }
    let mut out = String::new();
    let mut chars = s[1..s.len() - 1].chars();
    while let Some(c) = chars.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        match chars.next() {
            Some('n') => out.push('\n'),
            Some('t') => out.push('\t'),
            Some('r') => out.push('\r'),
            Some(other) => out.push(other),
            None => {}
        }
    }
    Ok(out)
}

#[derive(Default)]
struct Open {
    context: String,
    id: Option<String>,
    plural: bool,
    text: Option<String>,
    many: Vec<(usize, String)>,
    fuzzy: bool,
}

#[derive(Clone, Copy)]
enum Key {
    Context,
    Id,
    Plural,
    Text,
    Many(usize),
}

pub fn read(source: &str) -> Result<Vec<Entry>, String> {
    let mut out = Vec::new();
    let mut cur: Option<Open> = None;
    let mut key: Option<Key> = None;
    let mut fuzzy = false;
    let mut ignored = String::new();
    fn close(cur: &mut Option<Open>, out: &mut Vec<Entry>) {
        if let Some(mut c) = cur.take() {
            if let Some(id) = c.id {
                let counted = !c.many.is_empty();
                c.many.sort_by_key(|(i, _)| *i);
                let text = if counted { c.many.into_iter().map(|(_, t)| t).collect() } else { c.text.into_iter().collect() };
                out.push(Entry { context: c.context, id, text, counted, fuzzy: c.fuzzy });
            }
        }
    }
    for (n, line) in source.lines().enumerate() {
        let line = line.trim();
        let at = |e: String| format!("line {}: {e}", n + 1);
        if line.is_empty() {
            close(&mut cur, &mut out);
            fuzzy = false;
        } else if line.starts_with('#') {
            if line.starts_with("#,") && line.contains("fuzzy") {
                fuzzy = true;
            }
        } else if line.starts_with('"') {
            let (Some(c), Some(k)) = (cur.as_mut(), key) else {
                return Err(at("a text with nothing before it".into()));
            };
            let more = unquote(line).map_err(at)?;
            match k {
                Key::Context => c.context.push_str(&more),
                Key::Id => c.id.get_or_insert_default().push_str(&more),
                Key::Plural => ignored.push_str(&more),
                Key::Text => c.text.get_or_insert_default().push_str(&more),
                Key::Many(i) => {
                    if let Some((_, t)) = c.many.iter_mut().find(|(j, _)| *j == i) {
                        t.push_str(&more);
                    }
                }
            }
        } else {
            let (word, rest) = line.split_once(' ').unwrap_or((line, ""));
            if matches!(word, "msgctxt" | "msgid") && cur.as_ref().is_some_and(|c| c.id.is_some() && (word == "msgctxt" || c.text.is_some() || !c.many.is_empty())) {
                close(&mut cur, &mut out);
            }
            let c = cur.get_or_insert_with(|| Open { fuzzy, ..Default::default() });
            let value = unquote(rest).map_err(at)?;
            let index = word.strip_prefix("msgstr[").and_then(|w| w.strip_suffix(']')).and_then(|i| i.parse::<usize>().ok());
            key = Some(match (word, index) {
                (_, Some(i)) => {
                    c.many.push((i, value));
                    Key::Many(i)
                }
                ("msgctxt", _) => {
                    c.context = value;
                    Key::Context
                }
                ("msgid", _) => {
                    c.id = Some(value);
                    Key::Id
                }
                ("msgid_plural", _) => {
                    c.plural = true;
                    Key::Plural
                }
                ("msgstr", _) => {
                    c.text = Some(value);
                    Key::Text
                }
                _ => return Err(at(format!("not a line of a catalog: {}", line.chars().take(60).collect::<String>()))),
            });
        }
    }
    close(&mut cur, &mut out);
    Ok(out)
}
