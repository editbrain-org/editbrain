# Characters: spec

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

The Characters panel was the People panel (the faces one). That panel only named the
people found by face and merged two that are one; the only thing that used its names was
Performance search's on-camera filter (docs/faces.md). File ▸ People… (who is working in
a project) is a different thing and is not part of this.

What is built and what is not: see As built and Not built.

## The idea in one line

A character is one thing editbrain knows about (a face, a voice, a name, an actor), and
you can ask for footage by character, by scene and by the kind of shot: "every close-up
of Jane in scene 36", "every two-shot with Jane and Tom", project wide or in one scene, worked out
from the faces and voices already found: no further pass over the footage.

## A character

One entry in the Characters panel holds:

- **Its name** (Jane) and, if wanted, **the actor's** name.
- **Its face**: what Find faces already gives (docs/faces.md).
- **Its voice**: the speaker transcription already finds. Before this, a face and a
  speaker were named separately and never joined. Here they are one: naming a speaker
  Jane and a face Jane makes them the same character (the voice is a transcript's speaker
  of the same name). Right-click ▸ Name their voice names an unnamed speaker who talks
  mostly (70%) while the character alone is in the shot.
- **Its takes**: every take it is seen or heard in.

Kept as people were before: with the project, not as an edit, and per project (no cast
carried across projects at this time). Same person as… stays.
**Who is a character.** Faces are found for everyone a camera catches: bit players,
extras, crew. The project keeps a rule that tells the cast from these occasional faces
(with its people, "rule": the same for everyone working in the project; set by
`SetCharacter`'s `rule_share` and `rule_takes`, shown in Settings ▸ Project):

- A character is seen at least a share (5%) as often as the most seen person, and in at
  least so many takes (5). Both, because each alone fails: an extra can be on screen a
  long time in one setup, and someone glimpsed in many takes is still not cast.
- The share is of the most seen person, not a count, so the rule means the same on a
  short and on a long project. The takes are counted once twice as many as the rule asks
  have been read for faces: in a project just begun everyone is in few takes, and how
  often decides alone.
- Someone named is a character whatever the rule says, and so is one marked a character
  by hand; one marked **Not a character** is not. So nobody a person has named or
  marked changes standing as footage is added.
- An occasional face is left out of every list, of how many are in a shot (a two-shot
  stays one when crew cross behind), of on and off camera and of every search, as one
  marked Not a character is. None is deleted: `GetCharacters` with `everyone` lists
  them with their standing.

A face seen fewer than three times is not listed at all.

## Finding footage

**Nothing new is read from the footage** (no pass that looks for bodies the way Find
faces looks for faces). Everything here is worked out from the faces and voices already
kept.

One set of filters, any of them left open. They live in the Characters panel, and the
same filters work in Performance search too, which already reads
scenes from slate names and has On camera and Off camera: one set of filters, one answer,
whichever panel asks. The Assistant can run the same searches when asked in words ("find
me every close-up of Jane in 36"): they are ordinary commands (`characters.search`).

| Filter | Choices | Comes from |
| --- | --- | --- |
| Character | one or more; "with" (all of them in the shot) or "any of" | faces, voices |
| Scene | a scene number, several, or the whole project | the take's slate name (`36A-4b` is scene 36), as Performance search reads it |
| Shot | extreme close-up, close-up, medium close-up, medium, wide, two-shot; also three-shot, group, no one | how big the face is in the frame, and how many faces are held |
| Reframes | yes or no; "likely a camera move" within it | the shot changes size, or who is in it, during the take |
| On camera / off camera | who says it is seen saying it, or not | the speaker's own face seen while their voice speaks |
| Speaking | the character is the one talking | voice joined to face |

**Scene narrows everything**: any other filter can be kept to a scene
or left project wide.

**One Shot list.** Sizes and
two-shot are picked from the same list, one or several at once: Two-shot alone is every
two-shot whatever its size; Two-shot with Medium is a medium two-shot (sized by the
larger face). With a character chosen, Two-shot means that character and one other.
Three-shot, group and no one are further down the same list.

**No one in shot is a search in its own right**: inserts, hands,
props, an empty room, a wide with nobody near enough to find. Asked for by itself or
within a scene, it brings back the stretches where no face is held. It has no shot size,
so a shot-size search never returns them.

**Reframes** is what the faces already kept can honestly say about
movement: within one take a character's shot size changes (a wide becoming a close-up),
or who is in the shot changes (a single becoming a two-shot). It does not say why: with
one face on screen a push-in and an actor walking to camera look the same. Where two or
more faces slide or grow together it is flagged **likely a camera move**, since actors
rarely move in step. It is not called "camera move", and it sees nothing in a shot with
no face.

**Over the shoulder is a close-up.** It is not a kind of its
own: the face toward camera sets the size, and the person with their back to camera has
no face, so the shot counts as a single close-up of the one who is seen. That is why no
body pass is needed.

**What comes back is whole takes, marked.** A camera moves and
zooms: one take can be a wide for twenty seconds and then a close-up. So each result is
the whole take with its in and out set round the stretch that matches (36A-4, marked 0:12
to 0:40, close-up, Jane): nothing is cut down, and the rest of the take is there to play
past the marks.

**A take that matches in more than one place** (a close-up of Jane at 0:12 and again at
1:30) is listed once. Its in and out are set round the first
match, and every match gets a marker at its start, the first one too: so after marking
one of the others you can step back to the first. The markers say what matched ("Jane ·
close-up") and how long it holds. They are clip markers, so they travel with the take
into the kept bin; in a transitory results panel that is closed, they go with it.

**The results are a panel of their own, and transitory.** A
search opens a results panel that behaves like any other panel: it docks, tabs and
floats, and it shows its takes as a bin shows clips (list or frames).
It lasts only as long as it is open: close it and it is gone, with nothing left in the
project. Its one primary button, **Keep as a bin**, turns it into an ordinary, permanent
bin holding those takes with their marks; without that it changes nothing.

From the results panel you can:

- load a take into the source monitor with its in and out marked;
- cut from it, drag from it and mark in it as from a bin;
- lay all of them, in to out, end to end in a new sequence to look through;
- press **Keep as a bin**.

Several searches can be open at once, each its own panel, named for what was asked
("Jane · close-up · sc 36"). Being transitory, a results panel is not part of the
project: it is not shared with others working in it, takes no lock, and is not an undo
step. It is never kept in a layout: a layout saved with one open comes back without it,
and changing layout closes it.

## Where characters show elsewhere

- **Bins**: a Characters column (who is in the take) and a Shots column (its sizes), both
  sortable and searchable.
- **Timeline and record monitor**: who is on screen at the playhead, said in the
  Characters panel. A character's stretches lit on the timeline when it is chosen: not
  built.
- **Screen time**: for a sequence, how long each character is on screen and how long each
  speaks.
- **The script**: character names taken from the script (Final Draft, Fountain) offered
  as the names to give. A scene's page showing which characters the takes cover: not
  built.
- **Multicam**: the suggested take that cuts to whoever is speaking on camera (step 8 of
  docs/sync-multicam-spec.md) has been waiting for exactly this. Not built.
- **Voices**: a character's voice for dialogue fixes and temp lines chosen from the same
  entry (docs: dialogue synthesis). Not built.

## How the shot kinds are worked out

All on this machine, from what Find faces already keeps (each face's time and box, two
frames a second), so nothing new is read from the footage:

- **Shot size**: the face's height against the frame's. First guess at the lines, to be
  set against real takes: over 60% extreme close-up, 35 to 60% close-up, 22 to 35% medium
  close-up, 12 to 22% medium, under 12% wide.
- **How many**: the faces held through a stretch (seen in most of its frames), so someone
  crossing the back of the shot does not make a single a two-shot. A face under 45% of
  the largest's height is in the background and is not counted.
- **Reframes**: a take whose stretches differ in size or in who is held; likely a camera
  move where the faces in a stretch change place or size together between samples: two
  or more faces sliding (2% of the frame's width) or growing (6%) together, the same
  way, for a second.
- **Stretches**: a take is cut into stretches where size and count hold steady for at
  least two seconds; shorter wobbles join the stretch around them.

Each take's shots are kept in `~/.cache/editbrain/shots/<project>.json`
(the engine's `characters.rs` works them out). Takes already read for faces get sizes and counts
without being read again.

A wrong call is corrected by hand (right-click a result ▸ It is a… ) and the correction
is kept and never overwritten by a later run. Corrections are kept with the project's
characters, not beside the faces in the library: characters are each project's own.

## Order of building

1. **Rename** People to Characters everywhere (panel, menu, help, docs); join face and
   voice into one character; Not a character.
2. **Shot size, how many and Reframes**, worked out from the faces already kept; the
   stretches.
3. **The search**: character, scene, size, count, Reframes, on/off camera, speaking; the
   transitory results panel of whole takes with marks; Keep as a bin.
4. **Bins and timeline**: the columns, who is on screen, screen time.
5. **Script names, multicam suggested takes, voices.**

Each step is usable on its own and gets its check in the suite.

## Settled

- The shot list: extreme close-up, close-up, medium close-up, medium, wide and two-shot
  (three-shot, group and no one below them), in one list.
- Reframes, from the faces already kept, with "likely a camera move" where faces move
  together. Real camera moves are a possible option later (see Not built).
- Over the shoulder is a close-up; no pass over the footage looking for bodies.
- Results are a transitory panel; Keep as a bin makes it permanent.
- Whole takes with marks, not subclips; a take matching more than once is listed once,
  a marker on every match.
- Characters are kept per project: no cast across projects at this time.
- Shots with no face are a search in their own right (No one in shot).
- The filters live in the Characters panel, and work in Performance search too.
- The Assistant may run these searches when asked in words.

## As built

The engine works it out (`crates/engine/src/characters.rs`, `performances.rs` and
`characters_glue.rs`; [engine.md](engine.md), Characters and performance search), so a
script with only the engine does all of it: `GetCharacters`, `SetCharacter`,
`GetTakeShots`, `FixShot`, `GetInView`, `FindShots`, `KeepShotsAsBin`, `LayOutShots`,
`NameVoice`, `GetClipCharacters`, `GetOnScreen`, `GetScreenTime`, and for readings
`FindReadings`, `CutReadings` and `TryReading`. The shell asks and shows (`editbrain_shell/characters.py`,
`kinds/people.py`, `kinds/found.py`, `kinds/performances.py`); the checks are
`python/characters_check.py`, `python/performances_check.py` and the Characters section
of `python/engine_alone_check.py`. Steps 1 to 4 are built, and of step 5 the
script's names. Where the built thing differs from the design, the text above says what
exists; by step:

- **Step 1.** The panel is Characters (its kind is still `people`, so layouts and keys
  kept from before find it; a kept layout's People tab shows as Characters). A character
  has a name, an actor and Not a character. Its voice is a transcript's speaker of the
  same name; right-click ▸ Name their voice names an unnamed speaker who talks mostly
  (70%) while the character alone is in the shot.
- **Step 2.** `GetTakeShots`. Each take's shots are kept per project in this machine's
  cache, not beside the faces in the library.
- **Step 3.** Find in the panel (`FindShots`), and the shell's command
  `characters.search` (the Assistant). The results panel's kind is `found`. The Performances panel has the shot
  and character filters.
- **Step 4.** A bin's Characters and Shots columns; In the sequence: who is on screen at
  the playhead, screen time and speaking time.
- **Step 5.** Only the script's names (offered as a name is typed, and Name from the
  script). The rest is under Not built.

## On camera in a readings search

A reading (`FindReadings`) is on camera when the character who says it is seen in half
of it or more. Who says it is asked of the script first: in a take lined up with its
scene, each line a pass says is its script character's, and the reading is whoever's
lines cover most of its words; that character is the face of the same name. The script
is asked first because it is written, where a voice is told apart take by take and
named only by hand. In a take not lined up, or for a line the script gives to no face,
it is the transcript's speaker of most of its words, a character when named as one is. Off camera: the speaker is a character and
is not seen, or no character at all is seen in half of it, whoever speaks. Otherwise it
is not known, and says why: the take was not read for faces, or a character is seen and
neither the script nor a named voice says who speaks. Not known is never guessed at: neither filter keeps it, and
the panel counts it apart.

## Not built

- Voices named from the script: a transcript's speaker given its character's name where
  a lined-up take shows which lines it says, so the Characters panel's Speaking and Off
  camera searches (which go by voice) know it too, in takes not lined up as well.

Of step 5 and of Where characters show elsewhere:

- Multicam suggested takes (cutting to whoever is speaking on camera).
- A character's voice for dialogue fixes and temp lines.
- A scene's page showing which characters its takes cover.
- A character's stretches lit on the timeline.

Also not built: a cast carried across projects, and real camera moves (below).

### Possibly later: real camera moves

Not planned; kept here so the numbers are not lost. Reframes can't tell a camera move
from an actor's with one face on screen, and sees nothing with none. A true answer (pan,
tilt, push-in, pull-out, locked off, probably handheld) needs the background, so it
would be worked out inside the Find faces pass, from the frames it already reads.

Measured (one short DNxHD 1080p clip on the test machine, speed only):

- About 6 ms a sample to work out slide and zoom against the frame before, 2 ms to
  shrink the frame, and 3.5 ms to read the next frame too (needed to see handheld
  shake): 9 to 12 ms on top of about 58 ms a sample today, so 15 to 20% longer. The
  five hours of takes in docs/faces.md would go from about 45 minutes to about 53, one
  file at a time.
- About 3 KB a minute of footage (four numbers a sample): under 1 MB for those five
  hours, little beside the faces kept now.
- Takes already read would have to be read again, at about two thirds of the first
  pass's time.
- How well it tells a pan from a push-in from handheld on real takes is not measured.
