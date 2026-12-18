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
may be given for a question back and for the link to the note's public issue; left empty,
nobody can ask or tell. What the relay files, only the project reads. A description of
the problem may go on the public issue list (A public issue from a note, below): never
the note itself, and the box says so.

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

## A public issue from a note

The public repository's issues are the list bugs are ranked on and contributions are made
against, so a note that is a real bug has an issue there, filed before it is fixed; the
fix names it. A note is never that issue: it holds a log, paths and a project's names, and
was sent to be read by the project alone. The issue is written from it.

The relay drafts it. For each new note it:

1. **Scrubs a copy by fixed rules.** Everything under a heading goes whole (what led up to
   it, what was chosen, the logs), and the lines naming the project, the panel and the
   picture. Email addresses, paths, network addresses and machine names become
   placeholders, and so does every other use of a name a path or the Project line gave
   away. The version, the system and the machine's make are kept.
2. **Has a model rewrite it as an issue:** a title, what goes wrong or what is asked
   for, version and system; steps to repeat it, what was expected and what happened only
   where the note states them, since a model left to fill those in writes a fault into a
   note that only asks for something. The model runs at the relay's own host (Workers AI), so the copy
   goes to no other company, and it is given only the scrubbed copy. What it answers is
   scrubbed again. With no model bound, or one that fails, the draft is the scrubbed copy.
3. **Puts the draft on the private issue** as a comment, with the label `public draft`.
   GitHub's own notifications tell the project.

Nothing is public yet. The rules cannot know a name someone typed in their own words (a
film's title, a person's), and a model told to leave such things out may not: that is
what the reading is for. The project reads the draft and changes the comment as it likes,
then labels the issue:

- **`publish`** files the draft, as it then stands, in the public repository. The two are
  linked (the label `public-<number>` and a comment on the private issue), and the sender
  is mailed the link if they gave an address and a mail service is set up; if none is, the
  comment says an address was left.
- **`skip`** keeps it private: a note nobody can repeat, a security problem until it is
  fixed, anything its sender wants kept.

A comment of the one word `publish` or `skip` on the private issue, from someone of the
project, does what the label does: a reply is easier than a label on a phone, and can be
made by answering the notification's mail.

A picture is never made public by the relay: the draft says one came, and whoever reads
it adds it by hand if it shows nothing private. A caught error sent again, once its issue
is public, is said there too: the version and the system, nothing else.

The label or the comment reaches the relay as GitHub's webhook, signed with a secret both hold; a hook
that is not signed, or is from another repository, does nothing, and the relay reads the
issue again before filing, so a label taken back is honored.

## The relay

`services/bug-relay/worker.js`: a small hosted function (a Cloudflare Worker) on
editbrain.org. It exists so that no copy of editbrain holds a key to anything: the relay
holds the secrets (the GitHub tokens, the hook's, the mail service's).

- `POST /bug-notes` with `{version, build, title, text, fingerprint, email, picture?}`
  (the picture a PNG in base64). It files an issue labeled `bug note` in the repository
  named by `REPO`; a picture is kept in that repository under `pictures/` and linked. A
  note with a fingerprint that an issue already has (its label `fp-<fingerprint>`) is
  added to that issue as a comment. It answers `{ok, known}`, `known` being how many have
  sent it.
- `GET /bug-notes?fingerprint=…` answers `{known}`.
- `POST /bug-notes/hook` is GitHub's webhook of the notes' repository (above).
- **Who it is to GitHub.** With an app's number and private key (`APP_ID`, `APP_KEY`) the
  relay writes as that GitHub App, asking GitHub for an hour's token for each repository
  as it needs one. What an app files is not written by a person's account, which matters
  twice: GitHub tells nobody of what their own account did, so notes filed with a
  person's token never reach that person as notifications; and a published issue is the
  project's, not one person's. Without them it uses the tokens (`GITHUB_TOKEN`,
  `PUBLIC_TOKEN`).
- Refused, with why in `said`: an empty note, one over 200,000 characters, a picture over
  about 6.5 MB, and more than 12 notes in an hour from one address.
- When GitHub can't be reached it says only that it could not file the note just now.

`services/bug-relay/test.mjs` runs all of that against stand-ins for GitHub, the model
and the mail service (`node test.mjs`); `python/bug_send_check.py` runs editbrain's side against a relay of its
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

For public issues, as well:

5. In the notes' repository make the labels `public draft`, `publish` and `skip`.
6. Make a second fine-grained token for the public repository alone, with read and write
   on Issues: `npx wrangler secret put PUBLIC_TOKEN`.
7. Choose a long random secret: `npx wrangler secret put HOOK_SECRET`. In the notes'
   repository add a webhook to `https://editbrain.org/bug-notes/hook`, content type
   `application/json`, that secret, and the Issues and Issue comments events only.
8. In `wrangler.toml` take the marks off `PUBLIC_REPO` and the `[ai]` binding, and name
   the model in `AI_MODEL` (one of Workers AI's text models). `npx wrangler deploy`.
9. To write as a GitHub App rather than with a person's tokens (so that the project's
   people are notified): in the organization's settings, Developer settings ▸ GitHub Apps
   ▸ New GitHub App. A name, any homepage address, Webhook not active; repository
   permissions Issues and Contents, both read and write; installable only on this
   account. Create it, note its App ID, and generate a private key (a `.pem` file is
   downloaded). Install the app on the notes' repository and the public one. Then put the
   App ID in `APP_ID` (`wrangler.toml`) and the key in by
   `npx wrangler secret put APP_KEY < the-file.pem`, and deploy. The two tokens are then
   unused and can be deleted, here and at GitHub.
10. To mail senders the link, either of two. A mail host that speaks JMAP (Fastmail is
   one): the address of its JMAP session in `MAIL_JMAP` (Fastmail's is
   `https://api.fastmail.com/jmap/session`), the address to send from in `MAIL_FROM`,
   which the account must have as a sending identity, and by `npx wrangler secret put
   MAIL_TOKEN` an API token allowed to read and write mail and to submit it. The message
   is made in Drafts, sent and moved to Sent, so the account keeps a copy. Or a mail
   service that takes `{from, to, subject, text}` as JSON with a bearer token: its
   address in `MAIL_URL`, with `MAIL_FROM` and `MAIL_TOKEN` as before. Left out, nobody
   is mailed.

## Not built

- **Notes that are alike found for a typed note.** Only a caught error is matched.
- **The fingerprint asked of the public repository's issues** before a GitHub issue is
  opened: only the relay is asked.
- **A note sent by itself** when editbrain meets an error. Nothing is ever sent unasked.
