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

- Some text is not yet inside a marker (the count the check prints): the Avid converter's, the generative services' and the helper programs' own. The short name under a button is not: in a language other than English it is the command's title. A few sentences still take an English phrase as a value.
- The Assistant's own text.
- The engine's own messages (refusals, the names of undo steps, the names it gives new things) are English.
- The help's pages are in English only.
- Text set right to left, and the fonts some languages need.
