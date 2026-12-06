# editbrain

To do anything by script (make a project, ingest, cut, render), start the engine alone and use `editbrain.client.Engine`; never start the shell for it: [AGENTS.md](AGENTS.md) and [docs/api-start.md](docs/api-start.md).

## Shell work

Before adding or changing anything a person sees in the shell (`python/editbrain_shell/`:
a panel, a control, a menu, a banner, a dialog, a color, a size, a label), read
[docs/design-guide.md](docs/design-guide.md) and follow it: sizes and colors from the
theme's tokens, only the controls in `editbrain_shell/controls.py`, view controls in the
panel's `header()` and its right-click menu behind ⋯ (`more_menu`, built with
`menus.Menu`), one primary per area, no keys typed into labels, notices as
`controls.Banner`. Run `python/style_check.py` before committing; it is in the suite.

A feature's logic goes in the engine, as one command a script can send; the shell shows, asks and sends it. A new action gets its line in `python/engine_line.py` (the command it asks, or why it is the interface's own); `python/engine_line_check.py` holds the shell to it ([docs/testing.md](docs/testing.md), The engine line).

The same guide is given to the in-app Assistant (the connector's `design_guide` tool), so
keep it true: when a change alters a rule, a token or a control, update the guide in the
same commit.

## Documents

The documents in `docs/` were cleaned up for open-sourcing on Nov 14, 2026. Keep them that way:

- A document says what is, in the present tense. No dated notes of who asked or decided
  ("the user, Nov 12"), no quotes of what was said, no branch names or commit hashes, no
  "as built" diaries. The decision and its reason stay; who and when do not.
- No machine names, production names, private paths or private links. The example project
  is MyFilm; example machines are edit1 and edit2.
- Open work goes in Open now at the top of `docs/future.md`; a finished item
  is removed from it, not ticked and kept. A later idea goes in the same page, under
  Agreed for later and its heading. What a design describes but does not have goes in that page's Not built section.
- How to use a feature goes in the help (`docs/help/`); how it is designed and why goes in
  its design page. Do not write the same thing in both.
- The same holds for comments in code.
