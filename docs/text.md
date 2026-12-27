# Text and languages

Everything a person reads in editbrain can be reworded without changing code, and shown in another language. This page says how text is written in the code, where translations live, and how to edit a help page safely.

## How text is written

Text stays in the code, in English, inside a marker (`python/editbrain_api/editbrain/text.py`):

```python
from editbrain.text import tr, trn, trc, tr_later

tr("Nothing found")                                  # the text in the language chosen
tr("{key} (in {panel})", key=shown, panel=title)     # values go in by name
trn("{n} key changed", "{n} keys changed", n)        # one or many, as the language counts
trc("verb", "Open")                                  # a word that means two things
SECTIONS = (tr_later("Tasks"), tr_later("Panels"))   # kept as written; tr(section) where shown
```

The English is in the code because a line that reads `tr("Relink media")` says what the button says; a name such as `relink.title` would not. The rules that make a text translatable:

- **A sentence is written whole.** `tr("{n} of {total} copied", n=n, total=total)`, never `tr("copied") + …` or an f-string: another language orders the words its own way, and puts the values where its grammar wants them.
- **Values go in by name.** A translator sees `{total}` and knows what it is.
- **A count uses `trn`.** English has one and many; other languages have three forms or more, and the catalog says which.
- **A word with two meanings uses `trc`**, its first value saying which ("verb"). The translator sees it; the screen never does.
- **A text in a list or a constant uses `tr_later`**, which only marks it; `tr()` gives it in the language where it is shown. Code that compares such a text compares the English.
- **A line that is not for reading** but looks it says so at its end: `# not text`. A table that is not for reading (the reasons a check keeps, what a theme value is for scripts) says it once, on its first line.
- A comment on the line above a text, starting `# translators:`, goes into the catalog for whoever translates.

A command needs no marker. The title given where it is declared (`action(name, title)`, `panel_action(name, title)`) and the help written under it are in the catalog as they stand, and are given in the language wherever the command is shown: a menu, the palette, Help, the list of keys.

Commands made in a loop keep the rule that a sentence is written whole. Each one's title and help are written out in a table beside the loop, marked with `tr_later`. Where only a name or a number differs (a tool's name, a slot's number), the title is a function that puts it in by name: `lambda: tr("Mask tool: {tool}", tool=tr(title))`. A help whose first sentence differs and whose rest is shared is `sentences(first, rest)`.

Menus follow one rule each. A menu built where it is shown (`menus.Menu`) is given its texts in the language: `m.add(tr("Reveal in bin"), …)`, a reason an entry is grey included. The menu bar, and the groups a panel kind names for its commands (`menu_groups`, `menu_more`), are tables read as the program starts, so their texts are marked with `tr_later` and given in the language as the menu is built. A group inside a group is marked part by part: `tr_later("Track selections") + "/" + tr_later("Call up")`. An entry that is only a name or a number (a sequence's name, a slot's number) has no marker.

A panel's title is given where its kind is declared (`registry.panel(kind, title)`) and where a layout places it (`layout.panel(id, kind, tr_later("Source"))`), and is in the catalog by that. A layout keeps the English title beside each panel, so one layout reads right in any language: `layout.shown(panel)` gives a kept title in the language as a tab, a tool's button or a menu shows it, and `PanelKind.shown` gives a kind's. A title the person gave is not in the catalog and shows as it is; a bin's tab, named for its bin, is never looked up.

A setting's area, title, help and choices are written in the table of settings, marked with `tr_later`, and given in the language as the Settings window shows them. The English stays the setting's name: a settings file and a script name a setting by it, and Find looks through both. A help with a value in it (a folder on this machine) is a function, as a command's is.

A text counted with `trn` is not also written as a plain text elsewhere: a catalog holds one entry for a text, and the counted entry would leave the plain one in English.

Names a script uses (a command's name, a preference's key, a page's id) are never translated.

## The engine's text

The engine's words are written the same way, in its Rust, with the markers of the `text` crate:

```rust
bail!(tx!("no clip {clip}"));                                  // a value in scope goes in by its name
ensure!(seq != 0, tx!("load a sequence in the record monitor"));
file.read().with_context(|| tx!("{name:?} can't be read", name = path.display()))?;
txn!("{n} item moved", "{n} items moved", moved.len())        // one or many
txc!("verb", "Open")                                           // told apart by a context
tx_later!("Untitled sequence")                                 // kept in a table; text::tr() where it is shown
```

A marker makes a `Text`: the sentence and its values. A value's format (`{name:?}`, `{secs:.1}`) is applied in the code, so the catalog has the sentence with its values by name alone (`{name} can't be read`), as it has the interface's. The catalog is the same one: `text_catalog.py` reads the Rust with the Python, and a translator works in one file.

The engine reads the catalog of the preference `language` as it starts and whenever the preference is set, from `text/` beside it (`$EDITBRAIN_TEXT` names another folder).

An error is an `anyhow` error as before, made of texts. Written out as the code always has (`{e:#}`), it is English: that is what a log holds and what a script reads. `text::shown(&e)` writes the same error in the engine's language. A reply to a command or a query carries both: `error`, English whatever the language, and `error_shown`. The client library's `EngineError` has them as `.english` and `.shown`; `str()` of it is English in a script, and the shown text in a program that has set its language (`text.set_language`), which the interface and its helper programs do. What the Assistant's model is told of an error is the English (`text.english(e)`).

A message no person can cause (a fault in the protocol, a state that should not be) is not translated: its line ends `// not text`. The crates that are machinery throughout (the frame cache, the compositor, the decoders, the viewer and what joins two programs) are not read for text at all: what goes wrong in them is said in English, under what the engine says in the language about what it was doing.

**Names.** A name the engine makes is made once, in its language, and kept:

- An undo step is named as it is made. A command's `label` is used as given; without one the engine's own name for the step is `step_name(&given, tx_later!("slip"))`, or `tx!("new sequence {name}").shown()` where it has values. The interface names its steps the same way (`label=tr("Level 0 dB")`). A step keeps the name it was made with: after a change of language the history shows the old steps in the old one.
- A name given to a new thing ("Untitled sequence", "Title 3") is in the language, and from then on is the person's own text.
- A name that is also a key stays as it is, with a title beside it in the language: the particle looks (`name`, `title`), the output presets (`name`, `title`, `description`), the built-in voices (`label`, `title`, `group`, `group_title`). A command takes the name; a person is shown the title. The voices' names are in a data file, which `text_catalog.py` reads with the code.

**Helper programs.** A program the engine starts is told the language in `EDITBRAIN_LANGUAGE`. The Python workers (transcribing, passes, speech) set it as they start and say their stages and what went wrong in it. The plug-in host answers what went wrong in both, as the engine does (`error`, `error_shown`), and the engine keeps both (`text::both`).

What is kept as text about work done on a thread of its own (a job's note, why a frame has no picture) is in the engine's language, with no English beside it.

## The language

The language is the preference `language`, kept by the engine with the other preferences, so a script sets it as it sets any (`SetPreference language fr`) and Settings ▸ General ▸ Language shows it. A program reads it once, as it starts. Its value is `en`, a catalog's code, or `zz`.

`zz` is the test language. It has no file: it brackets every text (⟦Nothing found⟧), so on the screen anything still not inside a marker stands out as the text without brackets. Settings lists it only while it is the one chosen.

A language whose catalog is missing or can't be read leaves the program in English and says why where it started.

## Catalogs

A language's translations are one gettext file, `text/<code>.po`, read as it is: nothing is compiled, so an edit shows the next time the program starts. Any gettext tool or translation site reads and writes the format.

- `text/editbrain.pot` is the template: every marked text, with the files it is in. `python/text_catalog.py` writes it from the code; it is never edited by hand. A new language's catalog starts as a copy of it.
- `text/<code>.po` holds a language. Its header names it in its own words (`X-Language-Name`) and gives its rule for counting (`Plural-Forms`).
- `text/en.po` rewords the English itself. An entry there replaces a text as the code has it:

  ```
  msgid "Nothing found"
  msgstr "No page has those words"
  ```

A text with no entry, an empty one, or one a tool has marked as a guess (`fuzzy`) shows as the code has it, so a catalog that is behind the code is never wrong, only partly English.

## Checks

`python/text_check.py` reads the code and the catalogs and starts nothing:

- every marked text is whole and is given the values it names;
- the template is as the code has it;
- every catalog reads, and each translation takes the values its text takes; `text/en.po` has no entry for a text the code no longer has;
- the engine's messages with no marker (`bail!`, `ensure!`, `anyhow!`, `.context`) are counted with the rest;
- text not yet marked is counted file by file and may only fall (`python/text_baseline.json`; `--update` after marking some, `--list <file>` to see a file's). A file whose text is all marked is listed in the check and may have none.

The count is a guess from how a line reads, so it is a measure of what is left, not a list to trust line by line.

## Editing a help page

A help page is a Markdown file in `docs/help/`: `start.md`, a task in `tasks/`, a panel kind's page in `panels/`. Its file name is its id (`tasks/cutting.md` is `help:task/cutting`), so its title can be reworded freely; renaming the file changes every link to it.

- The page starts with its title: `# Cutting`. Sections are `## `. No other line starts with `# `.
- A link to another page is `[Trimming](help:task/trimming)`: `help:start`, `help:keys`, `help:task/<name>`, `help:panel/<kind>`, `help:action/<command>`. A link to a page's file does not open inside the app.
- A panel's page does not list its keys: the app adds them below the page as the keymap has them.

After editing, run:

```
python python/help_pages_check.py
```

It takes a second, starts nothing, and says each fault with its file and line and what was probably meant ("links to help:task/triming, and there is no such task page; did you mean task/trimming?").

## Not built

- Some text is not yet inside a marker (the count the check prints), and some sentences still take an English phrase as a value.
- A person or a speaker not yet named is "Person 4", "Speaker 2" in every language: the engine tells an unnamed one by those words.
- A helper program keeps the language it was started with until the engine starts it again.
- The short name under a button is, in a language other than English, the command's title.
- Dates and times of day are written the English way.
- The help's pages are in English only.
- Text set right to left, and the fonts some languages need.
