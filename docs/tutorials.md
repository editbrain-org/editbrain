# Tutorials

Short videos of editbrain doing what a help page describes, made from a script so they are
made again whenever editbrain changes.

## Decided

- **Footage:** scene 16 of The Cosmonaut (Riot Cinema Collective, CC BY-NC-SA 3.0) as it
  was shot: its dailies, whole takes from before the slate to after the cut, in a project
  of their own. Two men argue over who asks a woman out, in a wide shot, a close-up of
  each and a shot of her; three or four takes of each, the two close-ups shot at once by
  two cameras, with the recorder's sound beside them. Kept outside the repo, in
  `~/editbrain-tutorials/cosmonaut/` (a copy of a project with the dailies in it, with its
  library, transcribed); every tutorial ends with its credit. Three projects are made
  ready from it (`scripts/make_tutorial.py --footage <name>`), each in
  `~/editbrain-tutorials/footage/<name>/`, and a run starts from a copy of one:
  - `scene16`: the bin Scene 16, the takes named by what they show (Cap CU 1 to 3, Jacket
    CU 1 to 3, Wide 1 to 4, Woman 1 and 2);
  - `takes`: the same takes named by slate (16A-1 to 16D-3: the wide shot, the woman, the
    cap, the jacket), for the script's page and performances, with a page of script
    written from what the takes say (`footage/script/Scene 16.fountain`);
  - `shoot`: take 3 of the close-ups as it was shot, Camera A, Camera B and Recorder, for
    Sync, Multicam and Live editing.
- **Footage made for one tutorial:** in `~/editbrain-tutorials/media/`: `more` (four takes
  of another scene as H.264, for ingest to convert) and `alpha` (a lower third in ProRes
  4444 with its own alpha), both made with ffmpeg.
- **A clean library each run:** what a run ingests or makes (titles, voice-overs, the
  footage above) goes in a part of the footage's library of its own. The parts the
  footage came with are listed in `~/editbrain-tutorials/cosmonaut/footage-parts.txt`
  (written when a footage project is first made ready); any other part there is removed
  before a run starts, so an ingest never meets a file an earlier run left.
- **No line heard cut off:** a mark falls in the quiet between two lines. The cut a
  tutorial that plays its sequence starts from is three lines of take 3 from the two
  close-ups, each whole (`SCENE16_CUT`); one about the picture, or one needing media past
  each cut (Trimming, Transitions), starts from three shots in picture only
  (`SCENE16_SHOTS`).
- **Voice:** the stock narrator f1 (a woman, 30s, warm and measured), English accent,
  spoken by the speech worker (`vo`), at -23 LUFS.
- **Order:** basic edits first, then the help's tasks in turn.

## How one is made

1. **The script** (`python/tutorials/<name>.py`): steps, each a line said and what is done
   while it is said: a key pressed, a command run, a clip double-clicked, the playhead
   moved, a pause to watch. Written in the help's words; a tutorial teaches one task.
2. **The voice:** every line spoken first (`vo`), so each step knows how long it lasts.
   Lines are cached by their text: changing one line makes only that one again.
3. **The run:** a shell on the checks' own engine and settings (never the user's), in a
   project made for it from the clips (or a fresh copy of its footage project), filling
   the monitor it is recorded from, laid out as on a 1920×1080 screen. Each step: its
   line's time starts, what it does is done as a person would, and the step waits out its
   line. A key is pressed, and shown in a caption at the foot ("V · Splice in"). What is
   done with the mouse is shown by the pointer, the real one drawn large with a ring as it
   clicks: it goes to a clip in the bin and double-clicks it, to a monitor or a track's
   box, to the place on the bar under a monitor that a line goes to, to a command's button
   where it has one on the screen, and otherwise opens the menu bar's menus down to the
   command's entry. It sets off while the line is still being said, so the click lands as
   the line ends. A drag is the real thing: the button goes down on the widget
   under the pointer, which then has every move until it is let go, so a title is moved, a
   wheel's puck pushed, a slider pulled, a cut trimmed and a frame dropped on a stack as a
   hand does it. A drag the toolkit carries itself (a bin onto a folder in the Bins panel)
   is done by the window system's own mouse, since nothing else lets it go. A right-click's menu and a
   box that waits for its answer are worked from a timer while they are open. Tooltips are kept off while it runs.
   Nothing is faked: the edits are editbrain's own.
4. **The recording:** gpu-screen-recorder takes the monitor as it runs, with the sound
   editbrain plays (the scene's dialogue when it plays); where it isn't installed (X11),
   FFmpeg takes the monitor instead. What editbrain plays goes to a sound sink of its own
   (`editbrain_tutorial`), so it is recorded and not heard, and nothing else the desktop
   plays is in the video. The run writes when each line starts.
5. **Put together:** by FFmpeg: a title card, the recording scaled to 1080p with each
   line laid in at its time over the sound editbrain played, and the credit at the end;
   H.264 and AAC.
6. **Where it shows:** `~/editbrain-tutorials/out/<name>.mp4`, then published by
   `scripts/publish_tutorials.py`: uploaded to the GitHub release `tutorials` (H.264 and
   AAC, the index first, so they play on a phone as they download) and listed in
   `docs/help/tutorials.json`. Help shows "Watch the tutorial" under the title of the page
   each teaches; the link plays the copy installed in `tutorials/` beside `docs/` (where an
   install puts them), else the one on the release, in the desktop's video player.

## The list

Each is one to three minutes: one task, shown once. How editbrain is built is an
explainer: diagrams, not a recording. The list and each estimate come from the scripts (`scripts/make_tutorial.py --check`); each
script's NEEDS says what it can't show yet.

| # | Tutorial | Script | Help page | Footage | Minutes |
| ---: | --- | --- | --- | --- | ---: |
| 1 | Setting up: where projects and media go | `setting_up.py` | task/ingesting | scene16 | 1.9 |
| 2 | Basic edits | `basic_edits.py` | task/cutting | scene16 | 1.9 |
| 3 | Overwrite, lift and extract | `overwrite_lift_extract.py` | task/cutting | scene16 | 1.9 |
| 4 | Bins | `bins.py` | panel/bin | scene16 | 2.0 |
| 5 | Stacks | `stacks.py` | panel/bin | scene16 | 1.7 |
| 6 | Playing and marking | `playing_marking.py` | task/playing-and-marking | scene16 | 2.3 |
| 7 | Trimming | `trimming.py` | task/trimming | scene16 | 3.0 |
| 8 | Transitions | `transitions.py` | task/transitions | scene16 | 1.6 |
| 9 | Sound levels | `sound_levels.py` | task/sound | scene16 | 2.3 |
| 10 | Sound effects and buses | `sound_effects.py` | task/sound | scene16 | 2.2 |
| 11 | Titles | `titles.py` | task/titles | scene16 | 2.0 |
| 12 | The Titler | `titler.py` | panel/titler | scene16 | 2.0 |
| 13 | Color | `colour.py` | task/colour | scene16 | 1.8 |
| 14 | Speed changes | `speed.py` | task/speed | scene16 | 2.7 |
| 15 | Markers | `markers.py` | panel/markers | scene16 | 1.9 |
| 16 | Masks | `masks.py` | task/masks | scene16 | 2.5 |
| 17 | Keying | `keying.py` | panel/keyer | greenscreen | 2.1 |
| 18 | Painting | `painting.py` | task/paint | scene16 | 2.0 |
| 19 | Stabilizing | `stabilizing.py` | task/stabilize | scene16 | 2.4 |
| 20 | Transcription: words and speakers | `transcription.py` | panel/transcript | scene16 | 2.0 |
| 21 | Cutting by transcript | `transcript.py` | panel/transcript | scene16 | 2.2 |
| 22 | Captions | `captions.py` | panel/captions | scene16 | 1.8 |
| 23 | Finding performances | `performances.py` | panel/performances | takes | 1.9 |
| 24 | Rendering | `rendering.py` | task/rendering | scene16 | 1.7 |
| 25 | Bringing in media | `ingesting.py` | task/ingesting | scene16 | 2.1 |
| 26 | Projects | `projects.py` | task/projects | scene16 | 1.9 |
| 27 | Shared projects | `shared_projects.py` | task/shared-projects | scene16 | 1.8 |
| 28 | Layouts and keys | `layouts_keys.py` | task/layouts-and-keys | scene16 | 2.2 |
| 29 | Another edit system | `interchange.py` | panel/interchange | scene16 | 2.1 |
| 30 | Converting an Avid project | `avid_conversion.py` | task/avid-conversion | diagrams | 2.3 |
| 31 | Alpha | `alpha.py` | task/alpha | scene16 | 2.1 |
| 32 | Sync | `sync.py` | panel/sync | shoot | 2.7 |
| 33 | Multicam | `multicam.py` | panel/sync | shoot | 2.8 |
| 34 | Live editing | `live_edit.py` | panel/sync | shoot | 1.8 |
| 35 | Script pages | `pages.py` | panel/pages | takes | 2.2 |
| 36 | AI in this production | `ai_policy.py` | task/ai-in-a-production | scene16 | 2.0 |
| 37 | Generative AI: shots and stills from words | `generative_ai.py` | panel/generate | bridge | 1.5 |
| 38 | The Assistant | `assistant.py` | panel/assistant | bridge | 1.5 |
| 39 | Dialogue | `dialogue.py` | panel/dialogue | scene16 | 2.5 |
| 40 | Tracking and particles | `tracking_particles.py` | panel/tracking | scene16 | 2.0 |
| 41 | How editbrain is built | `architecture.py` | start | diagrams | 3.3 |

A folder chooser is never shown: it lists the folders of whoever records. Where a
command asks for a folder (a project folder, a media location), the script gives it, and
the menu and the box asking for its name are shown.

Not recorded: **Keying** (it needs a green screen shot, and these dailies have none),
**Generative AI** (it needs ComfyUI set up on the recording machine, or a service that
costs money) and **The Assistant** (it needs a Claude key, and each run costs a little).
Dialogue plans a line's fix but makes no take of it: a take is spoken in the actor's own
voice, which needs the actor's agreement. Converting an Avid project and How editbrain is
built are described with diagrams.

## The first two: basic edits, then overwrite, lift and extract

Basic edits is three splices, each a whole line of take 3, making an exchange, so no line
is heard cut off:

1. The man in the cap: "No, I should go first. I'm the oldest." (his close-up)
2. The man in the jacket: "Oh no, you're not playing that card again. Besides, she looked
   at me first." (his close-up)
3. The man in the cap: "You're out of your mind."

Each take is loaded and played, the line found in it and marked (in and out in the quiet
either side of it) and spliced; then undo and redo, and the cut played.

Overwrite, lift and extract starts from that cut: "you're not playing that card again,
besides," marked on the record monitor, lifted (a gap), undone, extracted (closed up: "Oh
no. She looked at me first."), and the jump that leaves covered by the woman listening,
overwritten with B on picture only, so his words run on under her.

Steps the runner has (python/tutorials/__init__.py): Say, Key, Hold, Load, Focus, Seek, Wait, Type, Run (an argument "@Name" is that object's id), OpenBin, Track (a source track's box or a record track's selector clicked), Pick (a choice clicked in a drop-down list on the screen), Press, Tick and Fill (a panel's button, tick box or field, by its words), Row (a row of a panel's list clicked or double-clicked), Click and Drag (the mouse at a place: a part of a monitor's picture, the title being edited, an item, a cut or a level line in the timeline, a button in a track's header, a clip's frame or a stack's count in the bin, a widget or a tab in a panel; a click can open a menu and walk it), Context (a right-click there, its menu walked to an entry), With (a step that opens a box, and what is done in the box), Answer (the next question editbrain asks), Engine (where the shell's way is a chooser the runner can't fill), Other (Sam, on another machine).

A script is tried out before it is recorded: `TUTORIAL_FAST=1 TUTORIAL_SHOTS=<folder>` with
`--no-record` runs it without waiting out the lines and keeps the screen after each line,
as numbered sheets, to look over.

## Not yet

- Tutorials in other languages (the voice has American and Australian accents too).
