# Bug notes, and how they reach the project

A bug note is what someone writes down the moment something goes wrong, with what a fix
needs beside it. This page says what a note holds, what is taken out of it before it is
sent, the two ways it is sent, and how the relay that takes it is set up. How to use it is
in the help (Help ▸ Note a bug…, Help ▸ Send a bug note…).

## What a note is

Help ▸ Note a bug… (F12) makes a folder under `bugs/`, beside the logs, holding `note.md`
and `screenshot.png` (`python/editbrain_shell/bug_notes.py`): the words typed, the version
and system, the machine (the computer's model, its processor, memory, graphics card and
screens; never its name on the network), the project and its history step, what led up to it (the last commands run,
the project's steps by the names Undo shows, what the status bar said, errors), what was
chosen, and the ends of the shell's and the engine's logs. The picture is of the window as
it was before the box showed.

Making a note sends nothing. It is a file on the machine until someone sends it.

## What is taken out

A note is full of what belongs to the production: where the project is, what its clips and
bins are called, and, in the picture, the footage. So before a note is shown to be sent it
is cleaned (`bug_send.clean`):

- the project's name and folder become `<project>`;
- the home folder, the login and the machine's name are replaced;
- every other path is cut to `<path>` and its extension, so the kind of file is still said;
- the names of the clips, sequences and bins on screen (the open bins, the bin list, the
  timeline, the monitors) become `<name 1>`, `<name 2>`…;
- editbrain's own files keep their place in the source, since a traceback is read by them.

The picture is left out unless Send the picture too is switched on.

Cleaning is by pattern and by what is on screen, so it is not a promise: a name typed into
the note, or one that was not on screen, is still there. That is why the note is shown
whole, in a box where it can be changed, and why nothing goes until a button there is
pressed. The file-name part of a path with spaces in it can also be left behind.

A project can keep its notes on the machine altogether (Settings ▸ Project ▸ Keep bug notes
on this machine, the project's `editbrain.bug_notes_stay`): the box then only saves a file.

## The two ways to send

Both start from the same box (`bug_send.SendBox`), on a note already saved.

**Send to editbrain** posts the note to the relay at `https://editbrain.org/bug-notes`. No
account is needed, which is the point: most editors have none on GitHub. An email address
may be given for a question back; left empty, nobody can ask. What the relay files, only
the project reads.

**Open a GitHub issue** opens the browser on a new issue in the public repository, with the
title and as much of the text as an address holds; the whole note is put on the clipboard
to paste. It is for someone who has an account there and would rather file under their own
name and follow the talk. What is filed that way anyone can read, and the box says so. The
picture does not go this way: it is saved as a file and dragged onto the issue if wanted.

**Save as a file…** writes the note as shown, with the picture if that is on, as a `.zip`.

A note sent, or saved to send, is marked (`sent.json` in its folder) and no longer waits;
Help ▸ Send a bug note… takes the newest that does.

## Notes of the same thing

An error editbrain caught itself (one the shell did not expect: the notice at the bottom
right, which has **Note it as a bug…**) has a fingerprint: the kind of error and what it
said, with numbers and quoted names left out, so the same fault in another project is the
same fingerprint. The box asks the relay whether it knows it and says how many have sent
it. Sent, it is added to the note already there rather than filed again.

A note someone typed, with no caught error in it, has no fingerprint, and is filed on its
own. Finding the ones that are alike is done by whoever reads them.

## The relay

`services/bug-relay/worker.js`: a small hosted function (a Cloudflare Worker) on
editbrain.org. It exists so that no copy of editbrain holds a key to anything: the relay
holds the one secret, a GitHub token for one repository.

- `POST /bug-notes` with `{version, build, title, text, fingerprint, email, picture?}`
  (the picture a PNG in base64). It files an issue labeled `bug note` in the repository
  named by `REPO`; a picture is kept in that repository under `pictures/` and linked. A
  note with a fingerprint that an issue already has (its label `fp-<fingerprint>`) is
  added to that issue as a comment. It answers `{ok, known}`, `known` being how many have
  sent it.
- `GET /bug-notes?fingerprint=…` answers `{known}`.
- Refused, with why in `said`: an empty note, one over 200,000 characters, a picture over
  about 6.5 MB, and more than 12 notes in an hour from one address.
- When GitHub can't be reached it says only that it could not file the note just now.

`services/bug-relay/test.mjs` runs all of that against a stand-in for GitHub
(`node test.mjs`); `python/bug_send_check.py` runs editbrain's side against a relay of its
own. Neither reaches the network.

## Setting the relay up

Done once, by whoever holds the project's accounts.

1. Make a private repository for the notes (`editbrain-org/bug-notes`, as `wrangler.toml`
   names it) and a label `bug note` in it.
2. Make a fine-grained GitHub token for that repository alone, with read and write on
   Issues and on Contents.
3. In `services/bug-relay`: `npx wrangler login`, then `npx wrangler kv namespace create LIMITS`
   and put the id it gives into `wrangler.toml`, then `npx wrangler secret put GITHUB_TOKEN`
   (paste the token), then `npx wrangler deploy`.
4. Try it: `curl "https://editbrain.org/bug-notes?fingerprint=000000000000"` answers
   `{"known":0}`.

## Not built

- **Notes that are alike found for a typed note.** Only a caught error is matched.
- **The fingerprint asked of the public repository's issues** before a GitHub issue is
  opened: only the relay is asked.
- **A note sent by itself** when editbrain meets an error. Nothing is ever sent unasked.
