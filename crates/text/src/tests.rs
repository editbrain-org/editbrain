use super::*;

const FRENCH: &str = r#"
msgid ""
msgstr ""
"Language: fr\n"
"Plural-Forms: nplurals=2; plural=(n > 1);\n"

msgid "no clip {clip}"
msgstr "pas de clip {clip}"

msgid "{name} can't be read"
msgstr "impossible de lire {name}"

msgid "{n} item moved"
msgid_plural "{n} items moved"
msgstr[0] "{n} élément déplacé"
msgstr[1] "{n} éléments déplacés"

msgctxt "verb"
msgid "Open"
msgstr "Ouvrir"

#, fuzzy
msgid "a guess"
msgstr "une supposition"

msgid "New bin"
msgstr "Nouveau "
"chutier"
"#;

fn french() -> Catalog {
    Catalog::parse("fr", FRENCH).unwrap()
}

#[test]
fn a_text_reads_as_english_and_shows_in_the_language() {
    let clip = 7;
    let t = tx!("no clip {clip}");
    assert_eq!(t.to_string(), "no clip 7");
    assert_eq!(t.in_catalog(&french()), "pas de clip 7");
    assert_eq!(t.in_catalog(&Catalog::test()), "⟦no clip 7⟧");
    assert_eq!(t.in_catalog(&Catalog::english()), "no clip 7");
}

#[test]
fn a_value_is_given_by_name_and_formatted_as_rust_would() {
    let t = tx!("{name:?} can't be read", name = "a.mov");
    assert_eq!(t.one, "{name} can't be read");
    assert_eq!(t.to_string(), "\"a.mov\" can't be read");
    assert_eq!(t.in_catalog(&french()), "impossible de lire \"a.mov\"");
    let secs = 1.25f64;
    assert_eq!(tx!("{secs:.1} s and {{braces}}").to_string(), "1.2 s and {braces}");
}

#[test]
fn a_counted_text_counts_as_the_language_does() {
    let moved = |n: usize| txn!("{n} item moved", "{n} items moved", n);
    assert_eq!(moved(1).to_string(), "1 item moved");
    assert_eq!(moved(0).to_string(), "0 items moved");
    assert_eq!(moved(0).in_catalog(&french()), "0 élément déplacé");
    assert_eq!(moved(1).in_catalog(&french()), "1 élément déplacé");
    assert_eq!(moved(2).in_catalog(&french()), "2 éléments déplacés");
}

#[test]
fn a_context_tells_two_meanings_apart_and_a_fuzzy_entry_is_not_shown() {
    assert_eq!(txc!("verb", "Open").in_catalog(&french()), "Ouvrir");
    assert_eq!(tx!("Open").in_catalog(&french()), "Open");
    assert_eq!(tx!("a guess").in_catalog(&french()), "a guess");
    assert_eq!(french().tr(tx_later!("New bin")), "Nouveau chutier");
    assert_eq!(Catalog::test().tr("New bin"), "⟦New bin⟧");
}

fn refused(seq: u64) -> anyhow::Result<u64> {
    anyhow::ensure!(seq != 0, tx!("no clip {clip}", clip = seq));
    if seq == 2 {
        anyhow::bail!(tx!("no clip {seq}", seq = "two"));
    }
    Ok(seq)
}

/// The test language for the errors here: the one catalog the tests may set.
fn in_test_language<T>(f: impl FnOnce() -> T) -> T {
    static ONE: std::sync::Mutex<()> = std::sync::Mutex::new(());
    let _one = ONE.lock().unwrap();
    *CATALOG.write().unwrap() = Catalog::test();
    let out = f();
    *CATALOG.write().unwrap() = Catalog::english();
    out
}

#[test]
fn an_error_keeps_its_english_and_is_shown_in_the_language() {
    use anyhow::Context;
    let e = refused(0).unwrap_err();
    assert_eq!(refused(3).unwrap(), 3);
    assert_eq!(refused(2).unwrap_err().to_string(), "no clip two");
    let io: Result<(), std::io::Error> = Err(std::io::Error::other("disk gone"));
    let e2 = io.with_context(|| tx!("{name} can't be read", name = "a.mov")).unwrap_err();
    // Said over said, and under an unmarked context.
    let clip = 4;
    let e3 = Err::<(), _>(std::io::Error::other("disk gone")).context(tx!("{name} can't be read", name = "a.mov")).context(tx!("no clip {clip}")).context("while saving").unwrap_err();
    in_test_language(|| {
        assert_eq!(format!("{e:#}"), "no clip 0");
        assert_eq!(shown(&e), "⟦no clip 0⟧");
        assert_eq!(format!("{e2:#}"), "a.mov can't be read: disk gone");
        assert_eq!(shown(&e2), "⟦a.mov can't be read⟧: disk gone");
        assert_eq!(format!("{e3:#}"), "while saving: no clip 4: a.mov can't be read: disk gone");
        assert_eq!(shown(&e3), "while saving: ⟦no clip 4⟧: ⟦a.mov can't be read⟧: disk gone");
        // Written out for a script again after it was shown: English.
        assert_eq!(e3.to_string(), "while saving");
        assert_eq!(anyhow::anyhow!(tx!("no clip {clip}")).to_string(), "no clip 4");
    });
    // What a helper said, in both, under what the engine says of it.
    let e4 = Err::<(), _>(anyhow::anyhow!(both("it wouldn't start", "⟦it wouldn't start⟧"))).context(tx!("no clip {clip}")).unwrap_err();
    in_test_language(|| {
        assert_eq!(format!("{e4:#}"), "no clip 4: it wouldn't start");
        assert_eq!(shown(&e4), "⟦no clip 4⟧: ⟦it wouldn't start⟧");
    });
    assert_eq!(both("only English", "").to_string(), "only English");
    // What an error is made of is still found under what was said over it.
    assert!(e2.downcast_ref::<std::io::Error>().is_some());
}

#[test]
fn languages_count_their_own_way() {
    let rule = |s: &str| plural::Rule::parse(s).unwrap();
    let english = rule("n != 1");
    assert_eq!([english.of(0), english.of(1), english.of(2)], [1, 0, 1]);
    let russian = rule("(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2)");
    assert_eq!([1, 2, 5, 11, 21, 22, 25, 111].map(|n| russian.of(n)), [0, 1, 2, 2, 0, 1, 2, 2]);
    let arabic = rule("n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5");
    assert_eq!([0, 1, 2, 5, 11, 100].map(|n| arabic.of(n)), [0, 1, 2, 3, 4, 5]);
    assert!(plural::Rule::parse("n +").is_err());
}

#[test]
fn a_catalog_that_cannot_be_read_says_where() {
    assert!(Catalog::parse("fr", "msgid \"a\"\nnonsense here\n").unwrap_err().contains("line 2"));
}
