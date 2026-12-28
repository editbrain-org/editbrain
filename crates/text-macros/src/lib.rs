//! The markers around the engine's words (docs/text.md): `tx!`, `txn!`, `txc!` and
//! `tx_later!`.
//!
//! A text is written whole, in English, with its values by name:
//!
//! ```ignore
//! tx!("no clip {clip}")                        // `clip` is a value in scope
//! tx!("no curve {name:?}", name = c.name)      // or given, and formatted as Rust would
//! txn!("{n} item moved", "{n} items moved", count)
//! ensure!(seq != 0, tx!("load a sequence in the record monitor"));
//! ```
//!
//! The catalog's text is the literal without its formats ("no curve {name}"): the format
//! is applied here, to the value, and a translation places the value by its name.

use proc_macro::{Delimiter, Group, Ident, Spacing, Span, TokenStream, TokenTree};

/// A literal's fields: (the literal's source with the formats taken out, [(name, format)]).
fn fields(source: &str) -> Result<(String, Vec<(String, String)>), String> {
    let raw = source.starts_with('r');
    let c: Vec<char> = source.chars().collect();
    let (mut out, mut found, mut i) = (String::new(), Vec::<(String, String)>::new(), 0);
    while i < c.len() {
        match c[i] {
            '\\' if !raw && i + 1 < c.len() => {
                // An escape is not a field: \u{1F600} has braces of its own.
                out.push(c[i]);
                out.push(c[i + 1]);
                i += 2;
                if c[i - 1] == 'u' {
                    while i < c.len() && c[i - 1] != '}' {
                        out.push(c[i]);
                        i += 1;
                    }
                }
            }
            '{' if c.get(i + 1) == Some(&'{') => {
                out.push_str("{{");
                i += 2;
            }
            '}' if c.get(i + 1) == Some(&'}') => {
                out.push_str("}}");
                i += 2;
            }
            '{' => {
                let end = (i..c.len()).find(|&j| c[j] == '}').ok_or("a { with no }")?;
                let inside: String = c[i + 1..end].iter().collect();
                let (name, format) = match inside.split_once(':') {
                    Some((n, f)) => (n.trim().to_string(), f.to_string()),
                    None => (inside.trim().to_string(), String::new()),
                };
                if name.is_empty() || !name.chars().all(|ch| ch.is_alphanumeric() || ch == '_') || name.chars().next().is_some_and(|ch| ch.is_numeric()) {
                    return Err(format!("a value goes in by name: {{{inside}}} is not one (write {{name}} and give name = …)"));
                }
                match found.iter().find(|(n, _)| *n == name) {
                    Some((_, f)) if *f != format => return Err(format!("{{{name}}} is formatted two ways in one text")),
                    Some(_) => {}
                    None => found.push((name.clone(), format)),
                }
                out.push('{');
                out.push_str(&name);
                out.push('}');
                i = end + 1;
            }
            ch => {
                out.push(ch);
                i += 1;
            }
        }
    }
    Ok((out, found))
}

fn error(message: &str) -> TokenStream {
    format!("compile_error!({message:?})").parse().unwrap()
}

/// The arguments, apart at their commas.
fn parts(input: TokenStream) -> Vec<Vec<TokenTree>> {
    let mut out = vec![Vec::new()];
    for t in input {
        match &t {
            TokenTree::Punct(p) if p.as_char() == ',' => out.push(Vec::new()),
            _ => out.last_mut().unwrap().push(t),
        }
    }
    if out.last().is_some_and(|p| p.is_empty()) {
        out.pop();
    }
    out
}

fn literal(part: &[TokenTree]) -> Result<String, String> {
    match part {
        [TokenTree::Literal(l)] if l.to_string().starts_with('"') || l.to_string().starts_with('r') => Ok(l.to_string()),
        // A literal that came through another macro is in a group of its own.
        [TokenTree::Group(g)] if g.delimiter() == Delimiter::None => literal(&g.stream().into_iter().collect::<Vec<_>>()),
        _ => Err("a text is written here whole, as a literal: its values go in by name".into()),
    }
}

fn stream(tokens: &[TokenTree]) -> TokenStream {
    tokens.iter().cloned().collect()
}

/// `name = value` arguments: [(name, value)].
fn named(parts: &[Vec<TokenTree>]) -> Result<Vec<(String, TokenStream)>, String> {
    let mut out = Vec::new();
    for p in parts {
        match p.as_slice() {
            [TokenTree::Ident(name), TokenTree::Punct(eq), rest @ ..] if eq.as_char() == '=' && eq.spacing() == Spacing::Alone && !rest.is_empty() => {
                out.push((name.to_string(), stream(rest)));
            }
            _ => return Err(format!("a value is given by name (name = value), not as `{}`", stream(p))),
        }
    }
    Ok(out)
}

/// The Text made of `texts` (one, or one and many), `context`, the count if it is
/// counted, and the values given: `::text::Text::new(…)`.
fn text(context: &str, texts: &[String], n: Option<TokenStream>, given: Vec<(String, TokenStream)>) -> Result<TokenStream, String> {
    let (mut stripped, mut all) = (Vec::new(), Vec::<(String, String)>::new());
    for t in texts {
        let (s, found) = fields(t)?;
        stripped.push(s);
        for (name, format) in found {
            match all.iter().find(|(k, _)| *k == name) {
                Some((_, f)) if *f != format => return Err(format!("{{{name}}} is formatted two ways in one text")),
                Some(_) => {}
                None => all.push((name, format)),
            }
        }
    }
    for (name, _) in &given {
        if !all.iter().any(|(k, _)| k == name) {
            return Err(format!("{name} is given and the text has no {{{name}}}"));
        }
    }
    let mut values = String::new();
    let mut exprs: Vec<TokenStream> = Vec::new();
    for (name, format) in &all {
        let value: TokenStream = match given.iter().find(|(k, _)| k == name) {
            Some((_, v)) => v.clone(),
            None if name == "n" && n.is_some() => "__text_n".parse().unwrap(),
            None => TokenTree::Ident(Ident::new(name, Span::call_site())).into(),
        };
        // Each value's place is held by a name the generated code never spells out.
        let how = if format.is_empty() { "{}".to_string() } else { format!("{{:{format}}}") };
        values.push_str(&format!("({name:?}, ::std::format!({how:?}, __TEXT_VALUE_{})),", exprs.len()));
        exprs.push(value);
    }
    let many = stripped.get(1).cloned().unwrap_or_else(|| "\"\"".into());
    let count = if n.is_some() { "::std::option::Option::Some(__text_n as i64)" } else { "::std::option::Option::None" };
    let code = format!("::text::Text::new({context}, {}, {many}, {count}, ::std::vec![{values}])", stripped[0]);
    let mut out = splice(code.parse::<TokenStream>().map_err(|e| e.to_string())?, &exprs);
    if let Some(n) = n {
        let mut block: TokenStream = "let __text_n = ".parse().unwrap();
        block.extend(TokenStream::from(TokenTree::Group(Group::new(Delimiter::Parenthesis, n))));
        block.extend(";".parse::<TokenStream>().unwrap());
        block.extend(out);
        out = TokenTree::Group(Group::new(Delimiter::Brace, block)).into();
    }
    Ok(out)
}

/// `code` with each __TEXT_VALUE_i put in its place: the caller's own tokens, so a
/// value's names are found where the text is written.
fn splice(code: TokenStream, exprs: &[TokenStream]) -> TokenStream {
    code.into_iter()
        .map(|t| match t {
            TokenTree::Ident(i) if i.to_string().starts_with("__TEXT_VALUE_") => {
                let n: usize = i.to_string()["__TEXT_VALUE_".len()..].parse().unwrap();
                TokenTree::Group(Group::new(Delimiter::Parenthesis, exprs[n].clone()))
            }
            TokenTree::Group(g) => {
                let mut ng = Group::new(g.delimiter(), splice(g.stream(), exprs));
                ng.set_span(g.span());
                TokenTree::Group(ng)
            }
            other => other,
        })
        .collect()
}

fn plain(input: TokenStream) -> Result<TokenStream, String> {
    let p = parts(input);
    let first = p.first().ok_or("a text is missing")?;
    text("\"\"", &[literal(first)?], None, named(&p[1..])?)
}

/// A text: `tx!("no clip {clip}")`, `tx!("{n} of {total}", n = done, total = all.len())`.
#[proc_macro]
pub fn tx(input: TokenStream) -> TokenStream {
    plain(input).unwrap_or_else(|e| error(&e))
}

/// A counted text: `txn!("{n} item", "{n} items", count)`; {n} is the count.
#[proc_macro]
pub fn txn(input: TokenStream) -> TokenStream {
    let p = parts(input);
    let made = (|| {
        if p.len() < 3 {
            return Err("txn!(one, many, count, …)".to_string());
        }
        text("\"\"", &[literal(&p[0])?, literal(&p[1])?], Some(stream(&p[2])), named(&p[3..])?)
    })();
    made.unwrap_or_else(|e| error(&e))
}

/// A text that means different things in different places: `txc!("verb", "Open")`.
#[proc_macro]
pub fn txc(input: TokenStream) -> TokenStream {
    let p = parts(input);
    let made = (|| {
        if p.len() < 2 {
            return Err("txc!(context, text, …)".to_string());
        }
        text(&literal(&p[0])?, &[literal(&p[1])?], None, named(&p[2..])?)
    })();
    made.unwrap_or_else(|e| error(&e))
}

/// A text kept as it is in a table or a constant, for the catalog: `text::tr` gives it
/// in the language where it is shown.
#[proc_macro]
pub fn tx_later(input: TokenStream) -> TokenStream {
    let p = parts(input);
    match p.as_slice() {
        [one] => match literal(one) {
            Ok(l) => l.parse().unwrap(),
            Err(e) => error(&e),
        },
        _ => error("tx_later!(text)"),
    }
}
