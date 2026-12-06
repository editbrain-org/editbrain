# Faces

Face recognition at ingest: who is in each
take, so Performance search can tell a reading on camera from off, and people can be
named once. It runs on this machine; recognition is a tool, not generation, under the
AI-on-your-terms rules ([ai-policy.md](ai-policy.md)).

## How

- **The worker** (`python/faces_worker.py`, its own venv from `scripts/faces_setup.sh`,
  about 250 MB) reads a file with OpenCV, two frames a second, each seeked to on its own:
  the takes are all-intra (DNxHD here), so it reads about a tenth of the file instead of
  all of it over the network. OpenCV's YuNet finds faces; SFace turns each into 128 numbers
  that are close for the same person. It keeps, for each take, each face's time and box,
  its numbers (float16), and a small picture of the clearest face of each person in it.
- **Kept** in the library beside the transcripts (`faces/<media id>.json`), so a take is
  read once whichever project uses it.
- **The engine does it** (`crates/engine/src/faces.rs`): it queues the files, runs a
  worker for each, gives each face a person, and keeps what is still to read. A script
  with only the engine does all of it: `FindFaces` (named files, a library's files not
  read yet, or the open project's libraries; `again` reads those read already),
  `CancelFaces`, `SetPerson` (a name), `MergePeople` (two are one, in the people and in
  the files), `Ingest`'s `faces`; status `faces` says how far and `GetFaces` which
  files; `GetInView` (who is seen between two moments of a file or of a sequence item,
  on camera or off), `GetPersonPicture` and `MakePersonPicture` (a person's small
  picture, and the bigger one cut from a frame of one of their takes: the clear faces
  nearest a close-up tried, the best lit kept, in this machine's cache). The shell
  (`editbrain_shell/faces.py`) asks by those commands and shows what status says.
- **People**: each face is given the nearest of the project's
  people if it is alike enough (cosine 0.40; SFace's own line is 0.363), else a new one,
  Person N. People whose averages come out alike (0.55) are made one: one face seen in
  different light or from another angle is otherwise found twice. The project's people
  (names, a face each, their average, the takes they are in) are a view value of the
  project: kept with it, not an edit. Faces seen fewer than three times aren't listed.
- **When**: the Project media tab's right-click ▸ Find faces (files already in) or Find faces in
  all not done (FindFaces naming no media: the open project's files not read), the Characters panel's Find faces in every take, and with Settings ▸ Media and ingest ▸ Find faces
  when ingesting, each file as its ingest is done, and File ▸ Import ▸ Avid project… (Find faces, on by default), each batch as it comes in. Sound-only files are left
  out by the engine. Several files at once (Settings ▸ Media and ingest ▸ Faces: files at once,
  the preference `faces.workers`; unset, the engine's count from the machine's cores,
  about 12 a worker, at most 6), each its own worker process; none is started while the
  picture moves or a fast-tracked ingest holds. The jobs pop-up's Faces line says how
  far, how many at once and the time left; the Project media tab's Faces column says found,
  finding, waiting or none. The engine keeps the files still to read (the preference `faces.waiting`),
  and at its next start carries on with them in the background; those read since (by
  the library worker, say) are not read again, only given their people. Faces found
  while the project was closed (the library worker's, another project's on a shared
  library) are given their people when it opens, in the background, none while the
  picture moves, each file once (remembered in the people as "given"). The people are
  the project's, which only the engine's own thread changes: the thread that gives
  faces their people works from a copy and hands the whole back, kept only if the
  people have not changed meanwhile, else worked out again.
- **On camera**: a reading is on camera when a face is seen in at least half the frames
  read across it, off camera when none is.

## How long it takes

Several at once (a feature project's DNxHD on a NAS over 10GbE, 50 takes a run,
80 cores): one at a time about 4 s a minute of footage, 4 at once 1.3 s, 6 at once 1.0 s,
8 no faster (the processor about 80% busy, the NAS about 270 MB/s). The card isn't used.
Keeping the models loaded between files gained only 7%. See docs/media-tool.md, The Work tab.

Before (one file at a time):

Measured on a feature's takes (DNxHD 2048×1152 23.976, about 200 Mbit/s, on the NAS),
the worker alone, one file at a time:

| Take | Footage | Took | Reading frames | Finding faces | Faces |
| --- | --- | --- | --- | --- | --- |
| 1AB-2 | 86 s | 9.9 s | 6.5 s | 3.4 s | 174 |
| 1A-1 | 164 s | 21.2 s | 16.0 s | 5.2 s | 136 |
| 1AG-1 | 115 s | 17.6 s | 10.9 s | 6.7 s | 583 |
| 1AF-2 | 128 s | 21.6 s | 14.1 s | 7.5 s | 553 |

About 0.12 to 0.17 of the footage's length, most of it reading frames from the NAS. The
project's 331 takes (458 GB, about five hours of footage) come to about 45 minutes. At
ingest it adds a few seconds a take, after the take is in.

On five of those takes, grouping found five main people and a few faces seen rarely; a
face found twice before averages were compared is why people alike at 0.55 are merged.

## Characters

The People panel is the **Characters** panel (docs/characters-spec.md; the engine's
`characters.rs`, shown by `editbrain_shell/characters.py`, `kinds/people.py` and
`kinds/found.py`): each person is a character with a name (`SetPerson`), an actor
(`SetCharacter`) and a voice (a transcript's speaker of the same name; Name their voice,
`NameVoice`, names it where an unnamed speaker talks while they alone are in shot), or
is marked Not a character. From the faces kept here, with nothing more read from the
footage, each take is cut into stretches by shot size (the face's height against the
frame's) and how many are in the shot, and footage is found by character, scene, shot,
Reframes, speaking or off camera (`GetTakeShots`, `FindShots`). Each take's shots are
kept on this machine (`~/.cache/editbrain/shots/<a hash of the project's id>.json`: by its id, so a new project made where another was has none of the other's, nor of its people's bigger pictures in `face-pictures`)
and worked out again only when its faces change. The Performances panel has the shot and character filters too. What is found opens as a panel that lasts while it is open; Keep as a bin makes
a bin of whole takes with marks and a marker at each match.

A bin has Characters and Shots columns; the panel's In the sequence says who is on
screen at the playhead and each character's screen time and speaking time; a script's
character names are offered as names.

## Not yet

- Multicam suggested takes (cut to whoever speaks on camera) and a character's voice for
  dialogue fixes (docs/characters-spec.md, step 5).
- Reading with the graphics card (the CPU is quick enough: the network is the limit).
