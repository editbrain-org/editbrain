# Contributing to editbrain

Start with [docs/architecture.md](docs/architecture.md): it says what each part is and which page explains it. What the project holds to, and why, is in [docs/philosophy.md](docs/philosophy.md). This page is how to build, how to check a change, and the rules a change keeps.

## Building and running

```
scripts/recover.sh --check     # what this machine still needs (system packages, Rust, the Python environment)
cargo build --release
scripts/editbrain              # starts the engine if it isn't running, then the shell
```

The Python client's protobuf modules are generated: after changing a file in `proto/`, run `scripts/gen_python_api.sh`.

Releases to install (an AppImage, a Debian package, Windows' installer) are made by `scripts/make_release.py`: [docs/releases.md](docs/releases.md). A release is a folder laid out as a checkout is, so code that looks for its own files finds them in both; where the two differ, ask `editbrain.runtime.programs()` (or `scripts/where.sh` in a launcher), never `target/release` or `.venv` by name.

## Checking a change

Every feature has a check in `python/` that drives a real engine through the API (and, for the shell's, a real shell), and each crate has its own tests.

```
bash scripts/quick_checks.sh                                   # no engine, screen or test media needed: a few minutes
cargo test --release -p <crate>
DISPLAY=:0 ONLY="<check names>" bash scripts/all_checks.sh <a scratch folder>
DISPLAY=:0 bash scripts/all_checks.sh <a scratch folder>      # everything: about an hour
```

The checks run on an engine, settings and libraries of their own, so they never touch yours, and on Linux their sound goes to a sink of the run's own, so nothing is heard (on Windows and macOS a run is heard); quit editbrain first, and run with the screen on at 100% scale. A check's name is the word after `run` in `scripts/all_checks.sh`. On Windows and macOS the same checks are run by `scripts/windows_checks.py <a scratch folder>` (`--only <check names>` for some): [docs/testing.md](docs/testing.md), Two suites.

- A check that fails now and then is a bug to find, not a run to repeat.

## The rules a change keeps

**Everything goes through the API.** The engine has no setting or action that is not a command or a query, and the shell uses the same API as any script. A feature is built in the engine first and is complete there: the shell adds no ability of its own.

**A new command:**

1. The message in `proto/editbrain/v1/` with a comment that says what it does, what it refuses and what it replies. The API reference is generated from those comments, and a check fails on one left out.
2. Its handler in `crates/engine`.
3. A method in `python/editbrain_api/editbrain/client.py`.
4. A line in [docs/api.md](docs/api.md), then `python/make_api_reference.py`.
5. A check, or a section of one, that proves it through the API.

**In the shell:**

- Read [docs/design-guide.md](docs/design-guide.md) before changing anything a person sees, and run `python/style_check.py`.
- Every action is a named action in a menu, with its key beside it. Every setting is reachable from Settings. Every key and gesture is in [docs/keys-and-mouse.md](docs/keys-and-mouse.md). Checks enforce all three.
- A panel is one Python file on the panel API: [docs/panels.md](docs/panels.md).
- Text a person reads is written inside `tr()` so it can be translated, and a help page is checked in a second with `python/help_pages_check.py`: [docs/text.md](docs/text.md).

**Edits keep sync, and one action is one undo step.** The sync rules are the engine's, the same for every client (`crates/sync`).

**Media enters by ingest only**, and nothing the project needs is kept outside its libraries.

**Plugins run in a process of their own.** Audio plugins (CLAP, LV2, VST3) and OpenFX picture plugins are hosted outside the engine, so one that crashes takes only itself: [docs/ofx.md](docs/ofx.md), [docs/compositing-audio-spec.md](docs/compositing-audio-spec.md).

## Documents

- A document says what is, in the present tense: the decision and its reason, not who made it or when.
- How to use a feature goes in the help (`docs/help/`); how it is designed and why goes in its design page. Not both.
- Open work is in Open now at the top of [docs/future.md](docs/future.md); a finished item is removed from it. A later idea goes in the same page, under Agreed for later. What a design describes but does not have goes in that page's Not built section.
- American spelling.
- A change that alters what a document says changes the document in the same commit.

## Signing off

Every commit in a pull request ends with a sign-off line, your name and an email address:

```
Signed-off-by: Your Name <you@example.com>
```

`git commit -s` adds it. By signing off you certify the [Developer Certificate of Origin](DCO): that you wrote the change, or otherwise have the right to give it under editbrain's license, and that the sign-off is kept with it publicly. There is no other agreement to sign. A check on each pull request (the sign-off workflow) names any commit without the line, and the pull request is not merged until it has one (`git rebase --signoff` adds the line to commits already made). GitHub's no-reply address will do for the email.

## Licenses

editbrain is under the GNU General Public License, version 3 or later, with additional terms (see the README). A dependency or copied code needs a license compatible with it, and a line in [docs/dependencies.md](docs/dependencies.md).
