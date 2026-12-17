# The Engine API

An edit system on editbrain is the engine plus an interface that talks to it. The default interface (Python and Qt) is one flavor: anything it does, another interface in any language does through the same socket, with no back door. A feature's work is the engine's, so a client sends one command for one thing done ([engine.md](engine.md), What the engine does and what an interface does); the procedures the default interface still puts together from several commands are listed in [future.md](future.md) and are to become commands too. This page is what such an interface needs: how to talk to the engine, which connections every edit system must make, and which are optional. The messages themselves are in `proto/editbrain/v1/*.proto`, which are the contract; `docs/engine.md` goes into each part in depth.

`python/m7_api_check.py` holds this page to account: it fails if a command or query in the protos is missing from the tables below, and it builds a bare edit system from the mandatory connections alone (a socket, the protobuf modules generated from `proto/`, and a Tk window), which opens a project, ingests and cuts, plays, shows the picture and undoes.

**Where to start.** [api-start.md](api-start.md) has each common job as a few lines of Python with the engine alone (an engine started, a project, an ingest, a cut, a render), each a script in `python/recipes/` that a check runs.

**The reference and the examples.** `docs/api-reference.md` is every command, query, reply, status field and stream event with its fields' types and meanings, generated from the protos' comments by `python/make_api_reference.py` (never edited by hand). `python/examples/` holds worked examples, each a whole task in a short script: the wire with nothing but a socket (`01_the_wire.py`), a project made and a sequence cut (`02`), the state stream (`03`), playing and seeking (`04`), rendering (`05`). `python/api_reference_check.py` fails if anything in the protos has no comment, if the reference is not what they make now, or if an example stops working.

**The Python client.** `python/editbrain_api/editbrain/client.py` is the default interface's own client, and the examples from `02` use it: `Engine()` opens the socket, has a method for the commands and queries (`e.play()`, `e.status()`), with `e.command(**kind)` and `e.query(**kind)` for sending any message as it is (`e.command(seek=cmd.Seek(...))`), and raises `EngineError` when a command fails or a query has `error` set, `Refused` (an `EngineError`) when a sync rule refused it. `e.subscribe(topics, positions_hz)` opens the state stream on a connection of its own and returns once the engine has subscribed it; iterating it gives the `Event`s, or `get(timeout)` takes the next. An interface in another language needs none of it.

## Talking to the engine

**The socket.** `editbrain-engine` listens on a Unix stream socket, by default `$EDITBRAIN_SOCKET` if set, else `$XDG_RUNTIME_DIR/editbrain/engine.sock` (`--socket` to choose). Every message either way is a 4-byte little-endian length, then that many bytes of protobuf. A client sends `ClientMessage` and reads `ServerMessage` (`wire.proto`).

**Commands and queries.** A `Command` changes state; a `Query` reads it. Each carries an id the client chooses, and each is answered by exactly one reply with that id, in the order sent; the engine applies every connection's commands one at a time, in the order they arrive. A `CommandReply` has:

| Field | Meaning |
| --- | --- |
| `ok` | It was done |
| `refused` | A sync rule would not make the edit: nothing changed, and `error` says why and what else could be done (trim the other track too, unlock it, cut through). Show it to the editor |
| `error` | Why it failed, when not `ok` |
| `created` | The id of what it made (a sequence, track, item, clip), else 0 |
| `result_json` | More about what it did, for the commands that say so (warnings, what an edit left out) |
| `state_version` | The project's version after it, bumped by every edit, undo and redo |

A `QueryReply` has the answer, or `error` set.

**The state stream.** A second connection whose first message is `Subscribe` carries `Event`s from then on: everything that changes, whoever changed it. Its `topics` choose which kinds (`status`, `transport`, `project`, `commands`, `view`, `preferences`; none for all), but the state as it is (a `Status`, a `Transport` and a `ProjectUpdate` with `reload`) comes first whatever they are. Commands and queries stay on the first connection. Events carry `seq` (from 1, no gaps) and `at_us` (the engine's monotonic clock). An event is published before the reply to the command that caused it.

**Units.** Timeline times are flicks, 1/705,600,000 s, in which every common frame rate and every 48 kHz sample is a whole number: a frame at 24000/1001 is 29,429,400 flicks, a sample 14,700. Playback positions are frames of the session's rate (`frame`) and samples (`position`). Media is named by key, `<library>#<media id>`, the library by its id (its folder is taken too, when a library is in it: a key naming a folder with none is refused, and only ingest and `MakeLibrary` make a library); ingest and `ListMedia` give each file's key ready made. Project content crosses as the timeline's own JSON, so a new kind of property or annotation needs no protocol change.

**What the engine keeps, so the interface need not.** The project (every change written as it is made: nothing waits for a save), undo history, marks, every timeline's position, bins and how each was left (the view), settings. An interface can be closed and reopened, or replaced, and find everything where it was.

## Mandatory connections

Every edit system makes these. Each subsection lists what it sends and what it must honor.

### Connection and state

Open the socket; read `GetStatus` for where things stand; subscribe on a second connection and keep reading it (a client that stops reading is sent `Resync` when it reads again, and must then read the state afresh). Draw from the stream, not by polling.

| Message | Use |
| --- | --- |
| `GetStatus` | Everything that is not the project: the session, the playhead, motion, layers, monitors and windows, ingest, preview, settings, and the engine's statistics |

`Subscribe` (in `stream.proto`) is the stream itself; `Status`, `Transport`, `ProjectUpdate`, `CommandDone`, `ViewUpdate`, `PreferenceUpdate`, `MediaReplaced` and `Resync` are its events.

**Whole-project work.** A bin is read only when it is opened. `GetObjects` by kind and `GetClips` with no ids answer from the project's index of its bins, reading none; only bins whose index rows are behind (an older engine wrote them, or someone else changed the bin) are read first, a few at once, and if there are more than a few the reply waits as below. `MoveMedia`, `TakeInMedia`, relinking moved media and `ExportInterchange`/`ImportInterchange` still need every bin: while some aren't read, the reply waits while a background thread reads them (pausing while the picture moves), and other requests, on this connection's neighbors or the stream, carry on. `Status.bin_reading` says what's waiting and how many bins are read of how many.

### Projects and the timeline

Open a project and read it; draw sequences from `GetTimeline`; make edits; undo. Edits go through the engine's sync rules, on by default: an interface shows a refusal's reason rather than working round it, and turns the rules off (see Optional) only if its own editing keeps sync another way. A `ProjectUpdate` on the stream says what changed; with `reload`, read the project again.

| Message | Use |
| --- | --- |
| `OpenProject`, `CloseProject` | Open a project file, making it if missing; anyone may open it, on any number of machines at once, and each bin and sequence is changed only by whoever holds it (`Hold`); close it, letting go of everything held |
| `SaveProject` | Save now: everything into the file, its log folded in and synced (edits are written as made anyway) |
| `SaveProjectAs` | A copy of the open project, which becomes the open one |
| `RestoreBackup` | A backup kept from before bins (GetProjects' `backup_of`, which `OpenProject` refuses) copied as a project of its own, to open; with `open`, opened once it is made |
| `CopyProject`, `RenameProject`, `TrashProject` | Duplicate a project (open or closed), rename or move one (the open one stays open), move a closed one to the Trash; with its media, the copies ingest made of what it uses go too (never an original used in place, a file other projects use only if named, rendered files only if asked), the project's name typed, a manifest with them; a dry run says what would go |
| `TrashMedia` | Media files into the Trash, all or none: only the copies ingest made, refused for an original used in place or a file cut into any project's sequence, a file in bins only if allowed; a dry run says what would happen and why. A refusal names the clips (not the library's numbered files) and where they are used: each sequence with the bins holding it, and its project |
| `GetProjects` | The projects in this machine's project folders and the recent ones, with what each holds |
| `CheckFileName` | Whether a name can be a file's or folder's on every system (no `/ \ : * ? " < > \|`, control characters, leading dot, trailing space or dot, device names, over 255 bytes), and the name the engine would make of it; the engine refuses such names wherever it makes a file |
| `GetMediaUse` | For each media key (or every one used), the projects using it: the sequences it is cut into and the bins holding it |
| `GetProject` | The project: every sequence (each read for it), the bins and objects read now, its version, undo and redo labels, and `read` (how many bins and sequences are read; the rest are read as they are needed) With `header` and `sequence_names`, every sequence's id and name from the project's index, none read for it: what naming a new sequence or listing them to choose one needs |
| `GetChanges` | The steps since a version, to catch up |
| `GetTimeline` | A sequence's tracks and the items in a time range, each with what it plays; with `preview`, as an open preview has it |
| `NewVersion` | A copy of a sequence as a new version of it (same family, its parent the sequence, every item keeping its origin), one undo step; the reply's `created` is its id, put in no bin. With `at` (a history step, `GetProject`'s `head`) or `as_of` (a named version), of the sequence as it was then. With no name it takes the next version number no sequence has ("Reel 2 v2"); with `sequences`, a version of each as one undo step; with `bin` each is listed after the one it was made of, with `new_bin` in a new bin made for them |
| `CompareSequences` | Two versions of a cut (each a sequence or reels in order) compared by what is in them: added, removed, replaced, moved, trimmed, slipped, sound, transition, off, finishing and shifted (a track sitting earlier or later) changes, grouped into blocks, with every matched piece for drawing and the pieces whose sync differs; with a `base`, three-way: both sides' changes since it and the conflicts between them |
| `TakeChanges` | Changes `CompareSequences` found, by key, made in a version of one side as the other has them, literally (cut out, spliced in, slipped, filler put in or taken out, properties set): never refused for sync; what it puts out of sync, or back in, is flagged after; one undo step. With `make_of` the result is made in the same step, a new version of side a's sequence (or reels) listed beside it in `bin` |
| `AddSequence`, `AddTrack` | New sequences (with a format, in the same undo step) and tracks. Each track has a number among its kind (`number`, the 3 of V3, and `label` in GetTimeline) kept apart from its name: patching goes by it and renaming keeps it. A track is numbered as asked (one taken refused, or with `close_gaps` making room), else the next above the highest; `props_json` gives it properties as it is made (a caption track's language and purpose), the same undo step |
| `RemoveSequence` | A sequence deleted: its items, tracks and markers, and it out of every bin, as one undo step. Refused while another sequence plays it as an item, naming that sequence |
| `RemoveTrack`, `RenameTrack` | A track removed with everything on it (one undo step; the others keep their numbers, or with `close_gaps` those above it move down one, V3 becoming V2), several with `tracks` as one undo step, or renamed. Muting and soloing are the sequence's view values `editbrain.muted` and `editbrain.soloed` (lists of track ids, through `SetView`; the client's `set_track_monitoring`): playback and renders leave muted tracks out, and while any track of a kind is soloed, the others of that kind |
| `SetSequenceFormat` | A sequence's size, pixel aspect, default fit and color (Rec. 709, or HDR as Rec. 2100 PQ or HLG); its rate only while it is empty; with `name`, named too, one undo step |
| `GetSequencePresets` | The common formats for a new sequence: HD, UHD, 720, DCI, vertical, 4:5, square, with their rates |
| `EditSource` | Insert or overwrite a range of a clip's tracks into a sequence through a patch: the cut from the source monitor; `unpatched` says what happens to a source track with nowhere to go (left out, tracks added, or refused for the interface to ask); refused where it asks for a frame or more of source the clip's media does not have |
| `EditByMarks` | Splice-in, Overwrite or Fit to fill of the source monitor's clip or sequence (or one named) into the record monitor's sequence (or one named) by their marks: the three-point rules, the tracks through the patch, the selectors and the locks, the first clip's format, the record marks cleared in the same undo step, the record playhead at the end. A question it has (tracks with nowhere to go, the first clip's format) is answered by a field or the preference; told to ask, it changes nothing and replies with the question (engine.md, A command that has a question) |
| `RemoveByMarks` | Lift or Extract of the record marks' range on the tracks whose selectors are on, the marks cleared in the same undo step, the record playhead at the in |
| `Storyboard` | Clips into a sequence one after another, each from its marks or a range given, placed as `EditByMarks` places them; one undo step |
| `MatchSequence` | A sequence takes a clip's size and rate (its rate only while empty); with `first`, the rule for the first clip into an empty sequence of another format |
| `NewSequence`, `GetNewSequenceName` | A sequence made with its name, format and tracks at the end of a bin, one undo step; the name one made without a name gets, and the format a new one starts at (the record monitor's sequence's, else the source's, else the one used last) |
| `PutInBin`, `TakeOutOfBin`, `DeleteFromBin` | What a bin lists changed by one command, one undo step each: clips and sequences put in, each once, at the end or after one named (and a clip made of each library file named, listed too); taken out, still in the project; deleted from the project, one another bin lists too only taken out, said first with `dry_run` |
| `MoveBins` | Bins and folders moved in the Bins tree, one undo step: into a folder, to the top, or with `trash` into the project's Trash (made when there is none; a folder's bins go with it); a folder into itself is refused |
| `Attach` | Pictures and documents attached to a clip, one undo step: a picture's bytes kept in the project (64 MB at most), a document linked where it is and named for its file or its site |
| `MakeSubclip` | A subclip of a clip (or of the source monitor's) between its marks, an end not marked the clip's own: named "<clip>.Sub.<nn>" by how many the clip has, a subclip of a subclip playing the first clip, listed in a bin after the clip. One undo step |
| `GetThumbnails` | Small frames of clips for bins, made in the background from the smallest proxy and kept in the library; one not made yet is pending |
| `GetClips` | What a bin shows of clips: tracks, length, rate, start, size, reel, whether their media is there; from the catalogs, quickly |
| `GetPatch` | Where each of a clip's source tracks would go in a sequence through a patch, and which have nowhere to go: to show the patch before the edit |
| `Insert`, `Overwrite`, `Lift`, `Cut` | The edits on the timeline itself. `Lift` and `Cut` with `items` take each of those items out, its own stretch of its own track, as one undo step |
| `AddEdit`, `JoinEdit` | Split what plays at a time on tracks into two (a through edit, marked `through` in GetTimeline), or join through edits back into one item (at several times with `points`); one undo step each |
| `Trim`, `SlipContent`, `Slide` | Edit points (ripple, roll, overwrite trim, asymmetric), slips and slides; as far as they go, stopping at the limit |
| `SetSpeed` | Items' speed: faster, slower, backwards or a freeze, keeping their length or what plays; how frames between the clip's are made (nearest, blended, optical flow) and what sound does (left out, varispeed, pitch kept) (docs/speed-spec.md) |
| `AddSpeedKey`, `FreezeFrame` | A speed keyframe at a time on items, at the speed each plays at there (a ramp begun or added to); the picture at a time held for a length, cut in there on its track over what follows or spliced in. One undo step each (docs/speed-spec.md) |
| `SetKey`, `MoveKeys`, `DeleteKeys`, `SetKeyInterp`, `SetKeyHandle` | Keyframes of an item's, a track's or a clip's settings, one at a time: a key added or changed at a time (given as its own or the sequence's), at a value or at the one the setting has there; keys moved in time and value; keys deleted (some, a setting's, all); how keys move (linear, hold, bezier, auto, ease in, ease out); a bezier key's handle. One undo step each, or part of a drag's preview (engine.md, Keyframes). `SetKey` with `also` sets the same key on several settings as one undo step. A key given no value takes the value the setting has there; a speed's first key takes the speed the item plays at, as `AddSpeedKey`'s does |
| `ReduceKeys` | Fewer keyframes, the shape kept: every key of a setting or a stretch of them, lightly, as the preference says, or hard (audio-engine.md, Automation) |
| `RecordAutomation` | A mixer automation pass, step by step: controls held, where they are as they move, let go, the pass made. The engine records a track's level, pan and place at its record playhead by the track's mode (Touch, Latch, Write), between In and Out, shows the keys so far as it plays and keeps the pass as one undo step when playback stops; with times given, a script records with nothing playing (audio-engine.md, Automation) |
| `AddInsert`, `RemoveInsert`, `MoveInsert`, `SetInsert` | Audio effects on a sound item's insert chain (its clip's sound, in its own time) or a sound track's (its mix, before its fader): put on (with `replace`, in the place of one taken off), taken off with their keyframes, moved, bypassed, their settings changed; one undo step each (docs/compositing-audio-spec.md) |
| `AddBus`, `RemoveBus`, `SetBus`, `SetRoute`, `SetFader`, `SetPanner` | A sequence's submix buses (layout, fader, mute, solo, inserts through the insert commands with the sequence as target) into the master, the bus each sound track feeds, a track's or bus's fader and a track's pan; one undo step each (docs/compositing-audio-spec.md) |
| `StoreChainSnapshot`, `RecallChainSnapshot` | An insert chain kept as A or B and put back, to compare two settings; one undo step each (docs/compositing-audio-spec.md) |
| `LearnNoise`, `SetChainPreset`, `ApplyChainPreset` | A noise reducer's floor learned from room tone; a chain kept as a preset (beside the engine's settings) or one put on a chain; one undo step each but SetChainPreset (docs/compositing-audio-spec.md) |
| `MakeCaptions`, `AddCaption`, `SetCaption`, `SplitCaption`, `JoinCaptions` | Caption cues on a caption track: made from the transcript's words by the reading rules (lines, characters, seconds, reading speed, speaker changes, picture edits), added, changed (text, speaker, style, place, italics, a sound described), cut in two, made one; one undo step each (docs/compositing-audio-spec.md) |
| `ConformCaptions` | A caption track kept to its broadcast standard (US: FCC, CEA-608; UK: Ofcom; streaming): lines re-broken, long cues split, short ones held, gaps opened, starts and ends on shot changes; what can't be fixed reported |
| `SetCaptionStyle`, `ImportCaptions`, `ExportCaptions` | The project's caption styles; caption files in (SRT, WebVTT, SBV, SCC) and out (those and TTML/IMSC1, SCC to 608's 32 columns and 4 rows) |
| `Move` | Move items or everything after a point, safe, insert or overwrite, keeping their ids |
| `SetTransition` | A dissolve, dip or wipe on the edit nearest a time on each track named (on sound, a dissolve, equal power or linear), or none: a cut, or an item's start or end with nothing against it (in from or out to what is below, black, or silence, inside the item); one undo step, replying with what plays, shortened to the handles if it must be |
| `TransitionAtCut`, `GetNearestCut`, `GetTransitionDefaults` | The quick transition: one on the edit nearest a time (else the record playhead) on the tracks whose selectors are on, picture tracks the kind asked or the default, sound tracks a dissolve, with the default lengths, alignment and curve, or those there taken off; one undo step. Where that edit is and which tracks have it; what the defaults are (the preference `transitions.defaults` over the built-in ones); `GetTransitionDefaults` also counts lengths given (those a transition box offers) in frames at the rate |
| `GetTransitions` | A sequence's transitions as they play: each one's kind (and a sound dissolve's curve), whether at a cut or an item's start or end, the length asked and the frames either side of the cut it gets, to draw them. With `so_far` it never waits for sound files still being opened: the transitions against them are left out, and `opening` says how many files are to come |
| `BeginTransaction`, `CommitTransaction`, `AbortTransaction` | Several edits as one undo step; with `preview`, tried first while the record monitor plays them (trims, moves); `AbortTransaction` with `reopen` tries again |
| `Undo`, `Redo` | Step back and forward; undo skips a step on what someone else holds for the latest one before it that's apart from it (`{"undid": label}` says so) |
| `SetMarks` | Mark in and out on a clip or sequence: kept in the project, never an undo step of their own (inside a transaction they go with its edits) |
| `MatchFrame`, `ReverseMatchFrame`, `GetPlaying` | Match frame: the clip under the active monitor's playhead (or an item and a time named) loaded in the source monitor at the frame that plays there, marked in at it; from the source monitor on a subclip, the clip it was made from. Reverse match frame: the source monitor's frame found in the record monitor's sequence on the tracks whose selectors are on, the record playhead put at the next place it plays, round to the first. `GetPlaying`: what plays at a time as a clip and its time (the item on the topmost track whose selector is on), the clip whose file plays (a multicam's angle's), the clip a subclip was made from, and the bins each is listed in (Find bin) |
| `SetProperty`, `SetProperties` | Any named property on any object: a track's lock (`editbrain.locked`, refusing edits to it), its sync lock, gain, pan or fit, a clip's name or color, an item's keyframes (`editbrain.keys`, checked; engine.md, Keyframes). `SetProperties` sets several as one undo step (a level on each chosen item, a lock on each track), refused whole if one is; with a `path`, one member inside a property that is a map (a clip's source levels) |
| `SetSyncPoint` | A sync point: a time on a track tied to the same time on a reference track (the first picture track unless named), as its two `editbrain.sync_point` annotations in one undo step; with `remove`, a point taken off with its reference's (engine.md, Sync rules) |
| `SetAIPolicy` | The production's AI policy (docs/ai-policy.md): none, this machine only, or this machine and services, kept as a project setting outside undo; locked with a password (a recovery code given once), unlocked with either. Status `ai_policy_json` says it |
| `StartPass` | A background pass over a clip's frames (a tracker), in a worker process, held while a monitor plays, writing a track annotation on the clip (`track.point`, `track.plane`: samples in the file's frames, its recipe) as one undo step when it ends; picks up from the track's nearest checkpoint (docs/tracking-particles-spec.md). Status `passes` follows it. A pass started by naming a sequence item: the engine finds the clip it plays (a multicam piece: its angle's), the clip's picture file and, by `range`, the frames (`item`: those the item plays at its speed, a stabilize pass with twelve more either side; `clip`: the whole file; `marks`: those between the record monitor's marks); a stabilize pass on an item sets the item to use its track. With no `path`, the clip's picture file is found. With `correct_json` a point track is put right by hand on the pass's first frame (its sample set there, sure) and the pass goes on from it over what was tracked after; with the last frame the same, only that |
| `StopPass` | Stop a pass: what it found so far is written into its track |
| `GetShot` | The shot a monitor is on (or an item's, or a clip's file), as tracking, masks and stabilizing need it: the clip, the file, its size and rate, the file frame under the playhead, the frames in play and those between the marks, and when given file frames play |
| `PinToPlane` | A picture pinned to a tracked plane: the item's `corners` keyframes set to the plane's corners on every frame the plane is tracked that the item plays, one undo step; the picture named, or the one on the track above the record monitor's shot |
| `AddObject`, `RemoveObject`, `GetObjects` | Bins, folders and any other project object |
| `SetView`, `GetView` | How a bin, timeline or panel was left: kept, streamed, not undone |

### Media and ingest

Bring files in through the engine, so their progress shows on the stream (`Status.ingest`) and every client sees them; make clips of them; cut clips, not files.

| Message | Use |
| --- | --- |
| `Ingest` | Files or folders into a library, in the engine's background workers; with no library, the open project's own. A file there already comes back done, or with `again` is ingested again, replacing the media under its id; one whose last ingest failed is tried again. `there` says what is done with files already there in place of `again`: "use", "again", or "ask", which ingests nothing while some are there and answers with them, for the client to ask and send again. With `resume`, ingest paused is resumed. With `waiting`, the jobs an ingest stopped part way left waiting are carried on in every library; with `retry`, failed or canceled jobs' files are ingested again, each into its library. With `copy`, a file the engine plays as it is (DNx, ProRes 422, house-format sound) is copied into the library unchanged instead of being used where it is: for footage on a card or a drive that will go away. With `bin_id`, each file becomes a clip in that bin once it is in, one undo step each; while someone else holds the bin, in a new bin of this engine's own, named after it and the time, and the job's note says so |
| `PlanIngest` | What ingesting some files would do, before it is asked: how many there are and, from a few looked at, how many the engine plays as they are, what they are, whether they are inside a media location, and, with cut at once on, how many long-GOP files are copied before they can be cut and why |
| `GetOutside` | What a library uses where it is, outside its own folders: how many files, the folders they are in (and the media location of each), and their paths. `Ingest` with `again` and `copy` on those paths brings them into the library as they are. |
| `IngestIntoBin` | An ingest already queued left to the engine to finish: its clip made and put in a bin, by the bin's id, once the file is in (one undo step). `Ingest` with `bin_id` asks it from the start |
| (the Python client) `wait_ingest`, `wait_render`, `wait_transcribe` | A job waited for by one call, read from `Status` (`ingest`, `renders`, `transcribing`) until it ends: its row as it is then. The other jobs have their own (`wait_faces`, `wait_generate`, `wait_roll`, `wait_particles`, `wait_dialogue`, `wait_line_up`) |
| `StopEngine` | The engine stops: unfinished ingest, proxies and renders canceled, the project closed (every change saved already), then it exits |
| `RemoveLibrary` | An empty library's folder into the Trash, no longer listed; refused while it holds files or is being ingested into |
| `AdoptLibrary` | Make a library (every part) the open project's own, what it ingests into from now on; refused while another project found has it as its own, or a part is not there |
| `DeleteLibrary` | A library no project uses, every part's folder with its media copies, into the Trash (dry_run: only say what would go); originals used in place stay; refused while a project listed uses it, while someone else holds its media lock, or for a stock library without its owner's name or the production's password |
| `RelinkMedia` | Move the open project from one media key to another: clips' tracks and items placed straight from it play the other, one undo step; `{"clips", "items"}` changed |
| `GatherMedia`, `GetGather` | The open project's media in other libraries played from its own library: a file it has already relinked to at once, one it lacks ingested into it and relinked by the engine once in, one whose source is gone left and named; each relink an undo step; said first with `dry_run`; with `resume`, ingest paused is resumed for what is to be ingested. What is still being brought in, and how each of the last gather's files ended |
| `MoveMedia` | Media into another library, all or nothing: files, proxies, waveforms, thumbnails and transcripts under new ids in this machine's part of it, every project found using them relinked (the open one as one undo step), a note left so a project not found is relinked as it opens; a dry run names the projects and why it would be refused |
| `TakeInMedia` | Files put in a library's media folder by hand: a dry run lists them (the library's folders looked through on a thread of the engine's, which answers other requests meanwhile), each with the library it came from if found (every other library this machine can read looked in read only: nothing is written to one to ask it); taken in, those come with their side files (projects relinked if moved, not copied), the rest are ingested where they are |
| `RenameLibraryFolders` | A library's part folders renamed to match how parts are named now, skipping parts offline or written on another machine; refused while playing or ingesting into it; a dry run says what each would be called |
| `SetDriveAccess` | Which drives this connection's jobs may use: each location Write, Look or Off; ingesting, moving, taking in, renaming and deleting are refused on a drive not allowed, naming it; `clear` forgets every choice |
| `MoveLibraryPart` | A library part copied to another location as a background job, every file read back and checked, resumable after a stop; at the end the part is found there with no relinking and the old folder is left behind until deleted; a dry run says what would go and whether it fits. With `parts`, several to the one location: a dry run answers for them together (whether they all fit), and none is moved when one is refused |
| `GetMoves` | The part moves: running, stopped or done, how far each is, and the folders moves left behind. Its `home` is the moves home `BringProjectBack` started with `move_to`: where to, how far, whether one waits for its travel drive (it carries on by itself when the drive is back) or failed, and why |
| `CheckFiles`, `GetFileCheck` | Look whether a library's media is where the library keeps it, in the background, a folder at a time with a pause after each and none while the picture moves, or stop the check going; what the last check of a library found on this machine, the check going and the last that ended. Status `file_check` says how far one has got |
| `StopMove` | Stop a part move where it is; started again, it carries on from the last checked file |
| `CopyProjectOut` | The open project copied to a folder on another drive as a background job, with its media (every library part, and media kept outside the library brought into the copy) or without; a travel copy or a replacement; with its media, all of it or only what its sequences use (a piece of each clip with handles, a clip nothing plays left out); a travel copy's timeline renders only if asked; every file read back and checked, resumable after a stop; a dry run says what would go and whether it fits (for only what is used, once every bin is read: asked sooner it says they are being read) |
| `GetProjectCopies` | The project copies: running, stopped or done, and how far each is |
| `StopProjectCopy` | Stop a project copy where it is; started again to the same folder, it carries on |
| `SetVersionUp` | Whether the open project versions up a sequence when it is first changed (a travel copy does), keeping the sequence as it came |
| `GetVersionUp` | That setting, and the sequences that were there when it was turned on |
| `ReadProjectBack` | A travel copy of the open project read on a thread of its own: the copy as it is and the project as it left, kept beside it. Nothing in the copy is written |
| `GetProjectBack` | How that read stands, and what bringing it back would do: the sequences that come as versions, what was made away, what was changed, and the library parts made away |
| `BringProjectBack` | What was made and changed in the travel copy brought into the open project, one undo step: a sequence changed away a new version beside the one here, new sequences, bins and clips as they are, changes to clips set; nothing here removed; the bins something came into marked; brought again, only what is new comes. With `move_to`, the parts of the library ingested away are moved home to a media location once the work is brought, each a part move the engine follows |
| `KeepFootage` | Media kept into a stock library: whole clips, or the stretches used plus handles cut as new pieces (intra-only codecs, timecode moved on), every project using them relinked to the same frames and transcripts cut to match; a dry run says what each would keep |
| `MakeLibrary` | A new stock library (not any project's own) at a location, for the projects named |
| `SetLibraryProjects` | The projects a stock library is for |
| `SetProjectOwner` | Hand a project to another person; only its owner, or the production's password, may |
| `DeleteLeftBehind` | The folder a part move left behind, into the Trash, once every moved file is checked in its new place; needs its project owner's name or the production's password; dry_run says what would go |
| `PauseIngest` | Pause ingest (the files ingesting finish, no other starts) or resume it; `ingest_paused` in status. Proxy making goes on |
| `CancelIngest` | Stop ingest jobs: queued ones leave the queue, running ones stop part way, nothing kept; one ingesting again keeps what was there; one whose file is in the library already says so, as which clip ("canceled: already in the library as 36B-2"). With `of`, jobs of several libraries by library and id |
| `FastTrackIngest` | Fast-track ingest, "I'm not editing": camera files decoded on the graphics card (FFmpeg's CUDA hwaccel, done again on the processor if that fails), the transcodes at normal priority and more at once while cores are idle, transcription, proxy making and new thumbnails waiting until they are done; the shell holds playback and the timeline meanwhile. Off when asked, or by itself once the ingest is done; `ingest_fast_track` in status. Ingest otherwise stays gentle |
| `GetLibraries` | Every library part this machine knows: where, whether it is there, its media location, files, size, the project it was made for, and the library it is part of, the machine writing it and its number; with uses, the projects found using it |
| `GetProjectMedia` | The open project's files: its own library's, then those it uses of other libraries or where they lie, each with its kind, length, when added, where this project uses it, its transcript and faces; and a summary of its library, its parts, the places it uses files where they lie and the last file check. With others, the other projects using each file |
| `GetProjectsAndLibraries` | The projects by project folder, each with its own library's parts, what it uses where it lies, the other libraries it uses and the projects it shares media with; and the libraries no project uses |
| `GetBinView` | Which of the open project's bins you see: your view (hide bins you didn't make, Show all, the bins and folders you hid), and for every bin and folder who made it, whether it's hidden from others, and why it's hidden from you |
| `SetBinView` | Your view of the open project's bins, kept in the project under your name (it follows you to every machine), never an undo step |
| `HideFromOthers` | Bins you made hidden from everyone else (not private: Show all shows them), or shown again; one undo step |
| `GetPeople` | Who has worked on a project and when, and who holds its lock now (stale or not) |
| `GetStorage` | The storage table as ingest uses it: each destination in order with its drive's free and total space and whether it has room |
| `ListMedia` | A library's files: size, format, rate, length, and each one's media `key`. A whole library is listed on a thread of its own, so other calls are answered meanwhile (as `GetProjects` and `GetLibraries` are) |
| `AddClip` | A clip of one or more files, their picture and sound channels its tracks |

### Transport

Open a session for what a monitor plays, and drive it. The picture follows the sound's clock, so the position is the engine's, never the interface's: read it from the stream (`Transport`, with `positions_hz` for a moving playhead). There are two monitors, source and record, each with its own session and position; transport commands drive the active one.

| Message | Use |
| --- | --- |
| `OpenSession` | Play a sequence (record), a clip (source), or layers of media |
| `SetMonitor` | Make the source or record monitor active; the other stops where it is (ganged, it plays on, unheard) |
| `SetGang` | Gang the monitors: every move of the active one's playhead moves the other's by the same time, playing in step; let go when either opens another session |
| `CloseSession` | The active monitor emptied: its session closed, nothing loaded (the source monitor given back after a trim showed both sides, when it held nothing before) |
| `Play`, `Pause`, `SetRate`, `Shuttle`, `Step` | Playing, JKL, frame steps (`docs/transport.md`) |
| `Seek`, `SeekFrame`, `ScrubTo` | Jumping and scrubbing |
| `PlayLoop` | Loop a range, as a trim does round its edit point; with `once`, play it one time and hold at its end |

### A picture path

Show each monitor's picture in a window. The way that copies nothing and keeps the engine out of the window: run a viewer (crates/viewer, `libeditbrain_viewer.so`, a C interface: `eb_viewer_open(socket, role, window)`; `editbrain.qt.Monitor` uses it) on `Status.viewer.viewer_socket`, which draws the engine's shared images into the window with GL at its screen's refresh (crate `frameshare` has the protocol). Or give the engine the window by its X11 id as below, and a viewer of the engine's own draws it the same way (the engine presenting into it itself only with `EDITBRAIN_DISPLAY=window`). Either give it a window the client owns (`SetViewer {window, monitor}` with its X11 id, answered at once: the viewer status on the stream says when the picture is in it, or `window_lost` why it could not be), or have it open its own (record monitor only). Never paint a window the engine draws into. Before destroying one, let the engine go (`SetViewer {window: 0, monitor}`, answered once it has; with `window_stays`, for a window only hidden, answered at once); a window destroyed under the engine can cost it its GPU device, which it makes again, with that monitor stalled meanwhile. Anything drawn on the picture is the engine's to draw.

| Message | Use |
| --- | --- |
| `SetViewer` | A client window for a monitor, by X11 id, or the engine's own window (size, full screen on a screen by name), or none |

## Optional connections

An edit system works without these; each adds something.

### Output

| Message | Use |
| --- | --- |
| `Render` | A sequence (or its marks) to a file through a preset, queued; the sequence as it is when queued. Picture from the originals at a size given, the preset's or the sequence's, a frame of another shape reframed by crop (with an offset), fit or blur. Every track as cut, or with `as_heard` leaving out the muted tracks and those a solo leaves out. Caption tracks left out unless `captions` burns one in or embeds it (an SCC beside the file). Progress in `Status.renders` |
| `RenderTimeline` | A sequence's stretches in a range rendered into the render cache (timeline renders: each stretch from edit point to edit point flattened, DNxHR HQX 10-bit, named by everything that makes its pixels), jobs in the render queue; they play in place of what they cover. `needing`: only those the render bar marks yellow or red |
| `RenderItems` | Picture items rendered with their effects, Transform, correction, mask and keyframes, kept with their alpha (DNxHR and an FFV1 alpha element), in chunks along their clips' frames so trims and moves keep them; played in their place, landing by their blend mode |
| `DeleteUnusedRenders` | The render cache cleaned up by its rules (unclaimed renders, then recent ones while over the cap; claimed never), everything unclaimed and recent, or one claim's renders; a big one waits for confirm |
| `GetRenderCache` | The render cache as its page shows it: its size, the cap, the drive, each sequence's claim (claimed and recent bytes, who opened it when, kept), what nothing claims, the rules |
| `BeginDrag` | A drag on a timeline taking hold: the sequence's pieces (moved, or copied) or clips from outside, end to end |
| `UpdateDrag` | Where the drag lands as the pointer and keys say (mode, hold time, snapping): the Proposal (targets, valid or why not, what moves along, new tracks, the snap, sync breaks), made in the preview |
| `CommitDrag` | Let go: the drag's edit kept as one undo step, or nothing if it was refused. Clips dropped into an empty sequence of another format: the sequence matched to the first clip or kept, as `match_first` or the preference says, the drop made again where it was let go; told to ask, it answers what to ask and the drag stays under way |
| `CancelDrag` | The drag dropped: nothing changes |
| `IntoSync` | Pieces out of sync with their linked ones put back, one undo step: moved by their offset into line, or their content slipped where they are (refused where the slip would run outside the piece's media) |
| `MeasureMachine` | System analytics: this machine's limits measured on the open project's footage (each kind of picture decoded on every thread, the GPU compositing plain and with a blur, media locations' read speeds) in a thread of its own; stop it, or forget the results |
| `GetAnalytics` | What System analytics measured, in plain words at the open sequence's rate too, and any measurement under way |
| `DeleteRenders` | The renders of a sequence's stretches in a range deleted from the render cache, its items' renders there too |
| `GetRenderBar` | A sequence's render bar: its stretches rendered, rendering, queued, or that may or will drop frames live, each with why; `Status.renders_version` says when to ask again |
| `ExportFrames` | Frames of a sequence or a clip saved as pictures (PNG, TIFF or JPEG), each as a render makes it: the frames given, every marker's, the marked in and out; named by timecode in the output folder or one given, a size to fit them in. A PNG is 8-bit R'G'B' rounded from the picture (within half a code of the monitor's, colors outside 0 to 1 clipped, as a file must); a TIFF 16-bit; a caption track shows unless muted. A job in the render queue, in `Status.renders` |
| `ExportInterchange` | A sequence written for another edit system: OTIO (every track, transitions, markers, each clip's file and timecode, editbrain's own settings under metadata.editbrain), CMX 3600 EDLs (one per picture track, four sound tracks with V1's), Final Cut Pro 7 XML (tracks, transitions, links, levels and pan) or AAF (for Pro Tools: the cut with its sound carried as media with handles, inside it or as WAVs beside it, each clip's level and pan with its track's mixed in); the files and a report of what the format couldn't carry |
| `ImportInterchange` | An OTIO, FCP 7 XML, AAF or EDL (its rate given) made into a new sequence of the project's clips, one undo step: clips found by editbrain's note, file path, file name, clip name or reel, picture and sound linked; one found nowhere a red Missing marker; the report |
| `CancelRender`, `ClearRendered` | Stop a render, its unfinished file removed; forget finished ones |
| `SetOutput` | Where renders go on this machine, and whether they run in the background (held still while playing) or take over |
| `GetRenderPresets`, `SetRenderPreset` | The presets, masters and uploads by platform, and presets of one's own |

### Titles, generated clips and guides

| Message | Use |
| --- | --- |
| `AddTitle` | A title clip for a bin: text the engine draws over the tracks below, cut in, trimmed, moved and dissolved like any clip; each use cut in keeps its own copy. With a matte, a delivery matte instead: bars outside another aspect's frame, rendered. With a fill, a generated picture: the whole frame one color or a gradient (linear at an angle or radial, color stops, dithered), changed with SetTitle like any title. With `cut_in`, also cut in at the record playhead as `CutTitleIn` does, the one undo step or part of the preview it is sent in (a title preset tried over the cut) |
| `DeliveryMatte` | A delivery matte on a sequence: black bars outside a frame of an aspect, a title cut in over the whole sequence on a new picture track above the rest, its clip in a bin; one there already changes its aspect; an empty aspect takes it off. One undo step |
| `NewTitle` | A new text title, named by the engine ("Title 3"), listed in a bin and cut in at the record playhead for 5 seconds on the picture track above the highest with picture there, a track added if there is none; one undo step |
| `AddGenerated` | A generated clip for a bin, no media file: SMPTE bars with 1 kHz tone at -20 dBFS, a countdown leader from 8 (the 2 for one frame with its 2-pop, then black), silence, or an adjustment layer (a picture track only: its item's correction, effects, mask, opacity and blend done to what is below it); a stereo pair of sound tracks unless asked otherwise; cut in like any clip |
| `NewGenerated` | A new color clip (named after its color when no name is given, numbered past the names clips have), bars and tone, countdown leader, silence or adjustment layer, listed in a bin and, with `cut_in`, cut in at the record playhead: a color for 5 seconds on the track the source's V1 is patched to, the others whole with each track where the patch says (a track added where the sequence has none of its name), an adjustment layer on the first free picture track above; one undo step |
| `SetTitle` | Change titles (clips or uses cut in): text, font, size, color, opacity, alignment, line spacing, transform, outline, drop shadow, box; one undo step, refused while playing |
| `GetTitle` | A title whole and where its block, box, anchor and each character's cursor place land on a canvas (and, asked, the title as drawn), for handles and a text cursor |
| `GetFonts` | The font families on this machine, and the one a missing font is drawn in |
| `SetMonitorGuides` | Safe areas, a center cross, an aspect's frame and a dim or solid mask outside it, over a monitor's picture only: never in the canvas or a render; kept on this machine for that monitor |
| `SetMonitorWaveform` | The sound's waveforms over the bottom of a monitor's picture (its clip's sound tracks, a lane each, scrolling past a playhead at the middle), its time across and height; in its window only, kept on this machine for that monitor |
| `SetMonitorMarks` | The shell's own marks (lines, squares, fills) over a monitor's picture while it is still: the Titler's handles and text cursor |
| `SetTitleEditing` | A title's frame, corner handles, anchor, text cursor and selection over a monitor's picture while it is still, for editing it there |
| `SetTransformEditing` | A picture item's cropped outline, corner handles, crop marks and anchor over a monitor's picture while it is still, for changing its Transform there (`GetCompositing` says where they are) |

### Color

| Message | Use |
| --- | --- |
| `GetClipColour` | What a clip's picture was recorded as: as set, what its file says (its camera's log, else its tags), what it plays as, the camera, the LUTs in its library, every space it can be set to |
| `SetClipColour` | Say what clips' pictures were recorded as (a color space, a LUT in the library, or automatic): converted to the sequence's Rec. 709 wherever cut in, monitors and renders alike; one undo step. With `lut_file`, a LUT file is copied into each clip's library first and made the clips' input, the clips set together as one undo step; what picture the LUT gives kept with it, with the clip's camera's log as what it takes. With `also`, more clips set to other inputs in the same undo step |
| `GetColorManagement` | How the open project's color is managed: off (each sequence in its own color) or ACES, and every mode it can be set to |
| `SetColorManagement` | Turn ACES on or off for the open project, the same for everyone in it: every sequence composited in ACEScct, shown and rendered through the ACES output transform; nothing in a sequence rewritten; one undo step |
| `ImportLut` | Copy a .cube or .3dl LUT file into the library of a clip's picture, for SetClipColour or a correction's look; with no clip, into the project's own library (an adjustment layer's look); can say what it is for; with `viewing`, made the project's viewing LUT too; with `look_of`, made the look of those items' or tracks' corrections, one undo step |
| `SetViewingLut` | The open project's viewing LUT: a LUT in the project's own library the monitors show every sequence through, and nothing else does; after an ACES project's output transform, or in its place when made for ACEScct. One undo step. The preference `color.viewing_lut_off` turns it off on this machine. `GetColorManagement` says it as `viewing_lut` |
| `SetLutPurpose` | What a LUT file is for, kept beside it: the picture it takes and gives. A look is applied through the picture it takes (one made for Rec. 709, in an ACES project, by way of the output transform and back; one made for ACEScct is refused outside ACES); an input LUT that gives ACEScct is an ACES project's picture as it is. `GetClipColour` and `GetCorrection` list them as `lut_purposes` |
| `SetClipAlpha` | Say how clips' alpha elements (a shot's own transparency, kept beside its picture at ingest) are read: straight, premultiplied or ignored, and inverted or not; refused for a clip with none or a generated one; one undo step |
| `GetCorrection` | A picture item's or track's color correction: every control, whether any is set, an item's track and whether it has one, the LUTs in its media's libraries for a look |
| `GetKeyValues` | What settings are at times, many settings and times in one query: where their keyframes put them (one with none: as it is set), each key with its own time, the sequence time it plays at and the slopes it moves with. What a line and its handles are drawn from |
| `GetItemTimes` | Which clip time plays at moments of a sequence item, and when clip times and file frames play, through its speed (a ramp, a freeze, backwards), many in one query; with the item as drawn somewhere else (`start`, `source_in`). GetTimeline's items say their speed themselves (`retime`: the label, the rate, the clip used) |
| `GetAutomation` | The automation pass being recorded: what is held, what is writing, what waits for the In |
| `GetCompositing` | A picture item's Transform and compositing (every setting, whether any is set, the canvas, its sequence's blending), a clip's own Transform (in its own frame), or a sequence's blending |
| `SetCompositing` | A clip as a target takes its own Transform (position, scale, rotation, anchor, flip, crop), which every item cut from it plays under its own. Where picture items go and how they land on what is below: position, scale, rotation about an anchor, flip, crop, opacity, one of 27 blend modes, alpha use/ignore/invert; rounded corners, a border and a drop shadow; effects (blur, sharpen, vignette, mosaic) and a mask; a track matte (another picture track's alpha or luma, that track then not shown); a sequence's linear-light blending; the rest kept or reset; live while playing; one undo step, a preview's run one; with `key_at` (a sequence time) each setting named that has keyframes on an item playing then gets a key there at its new value, in the same undo step. In the same step too: `also` (other targets given other settings, as a pair set by one half on several items), `flip` (each item turned over from how it is), `add_effect` (an effect at the end of each item's effects, refused whole when one has no room) and `no_mask` (each item's whole mask off: its matte stack and its one mask) |
| `GetItemSettings`, `PasteSettings` | A sequence item's settings in groups (a picture's Transform and crop, mask, border and shadow, effects, opacity and blend, color correction; a sound's level and pan), and those groups, or the ones named, put onto other items: the picture's onto picture items, the sound's onto sound items, one undo step. A look LUT not in an item's library is left off, and said |
| `SetMatteStack`, `AddMatteSource`, `RemoveMatteSource`, `MoveMatteSource`, `SetMatteSource` | A picture item's matte stack: up to 8 sources (rectangle, ellipse, spline, polygon, track matte, automatic mask, rendered matte, key: chroma, luma or difference, with its refinement; a chroma key brings a despill effect) combined in order (intersect, union, subtract, replace), each inverted, feathered inside and out, at an opacity; shapes turned, rectangles rounded, splines and polygons of up to 256 points with their own feathers; keyframes "matte.<id>.centre/size/rotation/roundness/feather_inner/feather_outer/opacity", and "points" the whole shape a key; an item's one mask taken in as its first source; an automatic mask's grow, soften, gamma and steady; each one undo step |
| `SetMatteView` | A monitor shows an item's matte in black and white, or over its picture tinted red; never a render or a still |
| `BeginMaskEdit`, `UpdateMaskEdit`, `CommitMaskEdit`, `CancelMaskEdit` | A mask drawn or changed on a monitor as a session: the pointer's place each gesture (add, move and remove points, pull handles, drag an edge, move, turn or scale the shape, feathers, smooth or corner), the engine working out the shape, playing it as it goes and drawing its points over the monitor; keyed at the playhead with auto-key, else a keyed setting's curve moved whole; one undo step |
| `SetMaskEditing` | A mask's outline, feather, points and handles shown over a monitor without a session |
| `SegmentAt` | An automatic mask's clicks on one of its clip's frames (on the object, or not on it), one undo step, and the model (SAM 2.1, on this machine) asked for that frame's matte at once; `StartPass` with kind `segment` then follows the object from them through the shot, both ways as far as the clicks either side; refused when the production's AI policy is none. With no source named the item is given an automatic mask first, the clicks its first: the one undo step |
| `PickKeyColour` | The eyedropper: the average color of a box of a picture item's picture before its key (after its correction and effects, before a despill) on the active monitor; given a chroma key, its color set to it, one undo step |
| `AddKey`, `SetDespill` | A key added to a picture item, a chroma key's screen color found from the picture the active monitor shows (the strongest green or blue of eight boxes round the canvas's edges), set as an undo step of its own; a keyed item's despill turned on or off (one added for the key's color when it has none) and its settings changed, one undo step |
| `SetReferenceFrame` | A difference key's clean plate: the item's picture as the active monitor shows it now, before the key, kept in its media's library (mattes/plates); one undo step |
| `BeginStroke`, `UpdateStroke`, `CommitStroke`, `CancelStroke` | A stroke painted on a monitor's picture as a session (colour, clone, blur, smear, heal, matte, erase), played as it goes, one undo step: on its frame, or the whole item; carried on from an earlier one |
| `SetStroke`, `RemoveStroke`, `MoveStroke`, `SetPaint` | An item's strokes changed: a stroke's brush, frames (extended to reach a frame), tool, tracker it follows, group, hidden; taken away, reordered, or the whole list set; each one undo step. `SetStroke` and `RemoveStroke` take `also`: more strokes, of the same item or others, in the same step |
| `SetStrokeGroup`, `RemoveStrokeGroup` | Strokes grouped (a name, hidden, a tracker the group follows: each of its strokes moves with it from the frame it was painted on), or ungrouped; one undo step |
| `SetStabilize` | A picture item steadied from a `stabilize` pass's track on its clip: smoothed (the shake taken out, the move kept) or locked still, by translation or with rotation and scale too, its smoothness and strength (keyframeable), the edges cropped by a zoom up to a limit or left showing; "null" takes it off; one undo step (docs/compositing-audio-spec.md) |
| `FreezeMatteSource` | An automatic mask's mattes, refined as they play, written to one matte file (FFV1 gray) in the background, and the source made a media source reading it, one undo step: it plays without the model, and under the AI policy none |
| `SetCorrection` | Correct picture items (that use only) or tracks (everything on them, after each item's own): lift, gamma, gain and offset per channel, contrast about a pivot, saturation, temperature and tint, a look LUT, bypass; curves, the three ranges' own controls and secondaries ([color-curves-secondaries.md](color-curves-secondaries.md)); an item's kept inside one of its mask shapes (a power window) with other controls outside it; the rest kept or reset; live while playing; one undo step, a preview's run one |
| `SetSpeakerTest` | Bursts of noise on one speaker of the active monitor's sound output (a surround output's by its channel's name), over whatever plays, until turned off: to find which speaker is which |
| `SendShot`, `GetShots`, `TakeShot`, `SetShotVersion`, `WriteShotScript`, `KeepShotScript` | A picture item's media out to a compositing app as a shot (a plate with handles, a sidecar, a Nuke or Fusion script), its result brought back as a version with the script that made it kept in the project, which version the item plays, and a version's script written out again ([shots.md](shots.md)) |
| `Isolate` | A second window to correct: an adjustment layer named Window cut in over a picture item for the whole of it, on the first free picture track above (one added if none is), an ellipse in the middle as its mask; its correction is done to what is below it inside the ellipse; one undo step |
| `SetCorrectionSolo` | Show, in place of the picture an item or a track is on, how much of each pixel one range (shadows, midtones, highlights) or one secondary of its correction takes: white all, black none. A way of looking: not an undo step, not saved, not in renders |

### Sound

| Message | Use |
| --- | --- |
| `SetChannels` | Sound channels' roles by hand, on clips (their A1, A2... in order) or sequence items (by track, then start): mono, stereo (L, R), 5.1, or auto for the file's; a role pans and levels a channel as the mixer plays it; one undo step. GetClips says each clip's "roles" and "channels" ("Stereo"), GetTimeline each sound item's "role" and "pan" |
| `GetMeters` | The active monitor's sound as it plays: each track's and the mix's highest level since the last ask, after level and pan, and the mix's EBU R128 loudness (momentary, short-term, integrated) and true peak; ask about 30 times a second while meters show |
| `GetInserts`, `GetEffectKinds`, `GetLatency`, `GetBuses` | A chain's inserts, the effects an insert can be (with their settings), the latency inserts make up, a sequence's buses and what feeds them (docs/compositing-audio-spec.md) |
| `GetEqResponse`, `GetSpectrum`, `GetChainPresets` | An EQ's response curve at its settings, the spectrum of what a chain takes in and gives out at the playhead, the chain presets shipped and the user's |
| `ScanPlugins`, `SetPluginFolders`, `GetPlugins` | Third-party audio plugins (CLAP, LV2, VST3): the standard folders and the user's own looked through in the background, each file probed in a process of its own (one that crashes is listed as failed, with why); the user's folders for a format; the catalog (`brief`: without each plugin's settings, which make it many megabytes), the last scan, and the plugin inserts that stopped. Not undo steps (docs/compositing-audio-spec.md) |
| `ScanOfx`, `GetOfx`, `SetOfx` | OpenFX picture effects ([ofx.md](ofx.md)): the standard folders and the user's own looked through in the background, each plugin file probed in a process of its own; the plugins found, with their settings; a picture item's effects, applied to its finished picture in every render and shown in playback from its render |
| `ReloadInsert`, `GetInsertState`, `SetInsertState` | A plugin insert that stopped started again in a new process from its settings and kept state; what it holds beyond its settings, read and put in (one undo step) |
| `OpenPluginEditor`, `ClosePluginEditor` | A plugin insert's own window, floating over editbrain's: settings changed in it come back as undo steps (a drag as one); refused for a plugin without one, missing or stopped. Not undo steps |
| `GetCaptions`, `GetCaptionStyles` | A caption track's cues with their reading speed and what each breaks of the track's broadcast standard; the standards; the project's caption styles |

### Scopes

| Message | Use |
| --- | --- |
| `SetScopes` | Present the record monitor's scopes (waveform, RGB parade, vectorscope, histogram) into the client's windows, one scope a window, as the monitors are presented; empty lets go of them; `values` "working" measures an ACES project's picture as it is worked on (ACEScct), not as shown; status `scopes` says what is shown |

### Proxies and advice

| Message | Use |
| --- | --- |
| `SetProxy` | When to play from proxies: auto (the default), proxies, originals, a kind forced (where it isn't made, the original, and `Status.layers` say which); show originals while parked |
| `GetProxyAdvice` | Which proxies this machine needs for the session, measured |
| `SetLocationProxy` | For one media location: what plays from it in place of `SetProxy`'s choice, and a proxy kind made of what is ingested into it |
| `MeasureLocation` | How fast a media location reads here: measured again in the background, or set (`Status.location_read_mb_s`) |
| `GetRenderReads` | What rendering a sequence reads from each media location, and how long at its speed |
| `MakeWaveforms` | Make the waveforms files are missing, in the background, one file at a time, held while the picture moves: the media named, or the open project's files with sound; or drop what is queued. Status says how far |
| `MakeProxies`, `CancelProxies`, `SetProxyMaking` | Make proxies in the background (of media, a sequence's or a bin's; only those missing, if asked), stop, and how |

### Plugins and the engine's open data

Plugins register commands, annotation types, lanes and panels in the client (`editbrain.registry` in Python) and keep what they make in the project as annotations and properties, which the engine stores, streams and saves without knowing what they mean.

Titler scripts: `RunTitleScripts` runs a title document's text scripts (`animate(unit, t)`) and title script (`frame(t, title)`) over its length, in a process of their own, and keeps their values in the document where they changed, answering the document and any errors (each naming its line). Playback and renders only read the values, so a scripted title plays and renders with no Python running.

| Message | Use |
| --- | --- |
| `AddAnnotation`, `RemoveAnnotation` | A point or range of any kind on any object: markers, transcript words, beats, sync points. `AddAnnotation` with `replaces` takes another off in the same undo step (a note's text changed); `RemoveAnnotation` with `ids` takes several off as one |
| `AddMarker`, `SetMarker`, `GetMarkers` | Markers on clips (shown wherever that part plays) and sequences (keeping sync); `RemoveAnnotation` removes one |
| `SetRelativeSync` | The Boss and Worker pair: a Worker's tracks slide whole to keep a point on them by a point on an item |
| `ApplyChanges` | Literal timeline changes as JSON, all or nothing: what a sync model or script sends |
| `PutFile`, `GetFile` | Files copied into the project (a clip's images) |

### More editing

| Message | Use |
| --- | --- |
| `AddMulticam`, `SwitchAngle` | Multicam clips and angle cuts (a multicam is a group of devices on the event clock: the sync map below) |
| `IngestCheck` | The sync report before anything is synced: each clip's timecode, identity (serial, make and model, reel, folder), its sound's own sample rate and each channel's level, LTC heard on a channel; suggested devices and sync roles; and what needs a person's eye (no device identity, drop-frame mixed, a record-run camera, rates or sample rates that differ, silent or clipped channels, no timecode), each with a severity and what to do. Nothing changes; `ApplySyncReport` applies what is accepted as one undo step |
| `CutAndSwitch`, `SwitchRange`, `CutMulticam`, `StepAngle` | Multicam cuts: cut at a time and switch, switch every multicam piece in a range (other pieces skipped), cut keeping each side's angle, and a preview of the next angle with something under a piece (Commit keeps it, Abort goes back) |
| `MakeSyncedClip`, `SetClipAudio` | A synced clip made by hand from a picture clip and a sound clip (by an offset or their mark ins), the camera's sound kept as scratch starting off; which sound tracks a clip's cuts, or pieces, play, sync untouched |
| `SyncByHand` | Sync mode, a step at a time, in a sequence of the engine's own at the picture's rate: a picture clip in whole with its own sound as scratch, the sound clip below with its mark in at the sequence's, the sound slipped by frames and quarter frames, a synced clip made of the two as they are lined up and the sequence cleared, and the sequence removed at the end |
| `SyncPairs`, `MakeMulticam` | On chosen clips: each clip with picture paired with the clip of sound alone that runs with it for longest and made a synced clip, by their sound, by timecode (as the sync report reads it) or, for two clips, by their marks, all one undo step; a multicam of chosen clips, the angles ordered (picture first) and named for their clips, the multicam named for what the cameras' names share, lined up by sound, timecode or marks. By sound and by timecode the clips are looked at on the solve's thread and the command answered when it is done; `check` only says whether what is chosen can be made. `AddMulticam` with `line_up` matches its angles' sound itself |
| `OpenMulticamGrid`, `MulticamGridQuery` | The multicam grid (with `clip`: a group the source monitor holds, shown there in tiles by itself, its default angle's tile outlined): every angle of a cut's groups in tiles on the source monitor (1, 4, 9 or 16 a page), ganged to the cut, the tile in the cut outlined as it plays; what it shows, each angle's coverage and the cut's runs |
| `BeginLivePass`, `RecordSwitch`, `EndLivePass`, `ApplyTake`, `TakesQuery` | Live passes: switches shown as they are pressed (latency-corrected by `multicam.latency_frames`; a switch that names its sequence begins the pass when none is under way), kept as a take laid down exactly as one undo step, or dropped; a punch-in limits a pass to a range; takes laid down again on any cut of the group, listed, and compared |
| `TrackQuery` | A track annotation's samples (a point or plane track on a clip, in the file's frames), with what a pass writing it has found so far |
| `SolveSync`, `BuildGroups` | Every source placed on the event clock by its sound (around trusted timecode, drift fitted along the overlap, the master recorder the reference, every overlapping pair solved together; ambiguous matches flagged, never written), one undo step; then the sources clustered into multicam groups, one an event, gaps kept |
| `ApplySyncReport`, `SyncAndGroup` | What a sync report suggests, done as one undo step: a device made for each of its devices whose clips have none yet, those clips given it, each clip's sync role (the report as it came or edited). `SyncAndGroup`: the Sync panel's four steps in one, the clips looked at, given devices and roles, placed by their sound and made multicam groups, one undo step, on the solve's thread and answered when it is done |
| `AddDevice`, `SetDevice`, `SetSyncRole`, `SlipSource`, `LockSource`, `GetSyncMap` | Sync as data: devices (one clock each), clips' devices and sync roles, each clip's place on the event clock moved or locked by hand, and the whole sync map read back; each clip with its place in take order (scene, setup and take as its name's slate reads), and with `sources` the clips not placed yet |
| `AddAngle`, `RemoveAngle`, `SetEventRange`, `SplitGroup`, `SetAngleOrder`, `SetAudioPolicy` | Multicam groups changed at any time without moving a cut: angles added or taken out (their cuts flagged, left in place), the event range trimmed or split, the tiles' order, the audio policy |
| `InsertFiller` | Push a track on from a point |
| `Slip`, `GetSlips` | Sound against its picture by under a frame |
| `MarkVersion`, `GoToVersion` | Named points in the history |
| `GetSubMasters` | Sub-masters, made by `Render` with `sub_master`: a stretch of some of a sequence's tracks rendered to one clip in the library, in the bin Sub-masters, and cut in on a new picture track above (one undo step); made again of the same stretch as it is now; listed with whether what each was made of has changed since |
| `GetSteps` | Your own undo steps, oldest first: each one's label, when it was made, the bins and sequences it wrote, whether it is undone, and who else holds what it wrote now |
| `GoToStep` | Undo or redo until the project is as it was after one of your steps (`GetSteps`): the steps after it stay for Redo until a new edit |
| `GetWaveform` | Peaks per pixel of a sequence's sound track (at each item's level as the mixer plays it) or a clip's, for drawing waveforms |
| `ClearIngested` | Forget finished ingest jobs |

### Transcripts and editing by them

| Message | Use |
| --- | --- |
| `Transcribe`, `CancelTranscribe` | Transcribe files' speech in the background with whisper, who speaks each word with it (status `transcribing`), or stop it; only when asked. With `speakers`, a file transcribed already has only its speakers found, its words and fixes kept |
| `DeleteTranscript` | Delete files' transcripts, fixes and all; refused for one being transcribed |
| `SearchWords`, `IndexWords` | Where words are said in every clip of the open project, from this machine's word index, with each run's in and out (or only the runs one speaker says); a transcript whose file was changed by hand, indexed again (the engine's own fixes are indexed as they are made), the scenes it is a take of lined up again. The index forgets now and then what no library has any more |
| `FindFootage` | One search over the footage: the words said, clips' names, people and shots (a character's name, a shot's size or count), and the markers and notes of a sequence and of the clips cut into it; groups of rows, each a stretch of a clip. Answered from a thread of its own |
| `GetLongGopHelper` | The long-GOP helper: whether the preference `media.long_gop_helper` turns it on, where its program is, whether it runs and its version, or why it cannot run |
| `GetTranscriber` | Where the transcriber is on this machine, as `Transcribe` finds it (the preference, `$EDITBRAIN_TOOLS`, an install in editbrain's data folder, the test-media location's tools), or why it cannot run |
| `GetWords` | The words said in a clip or a sequence in its own time, and the in and out round some of them as Mark in/out puts them (padded, no word clipped) |
| `GetTranscript` | Media files' transcripts as their libraries keep them: every word with when it is said, who says it, whether it was taken out, typed over or pointed out as suspect, the sentences and the speakers; read on a thread of the engine's own. Sent the `stamp` an earlier answer gave, it answers "same" while the transcript has not changed, so a client keeps what it has |
| `FixWords` | Words of transcripts taken out, typed over, brought back, said to be suspect or not, or given to a speaker: kept in the take's transcript, one step of the fixes' own undo, answered when the files are written |
| `MarkSuspectWords` | The words likely not speech (heard unsure, quieter than the take's speech, said over and over) in some media's transcripts or among the words a clip or a sequence shows, pointed out; with `dry_run` only found |
| `SetWordSpeaker`, `RenameSpeaker` | Who speaks words, by the speaker's name (one added when the transcript has none of that name); a transcript's speaker named |
| `NameSpeakersFromScript` | The speakers of takes lined up with the script named as the script has them: a line's words its character's, a voice not named yet given the character most of its lines belong to, what was said by hand left. The engine does it by itself as takes are lined up (preference `transcript.speakers_from_script`) |
| `UndoWordFix`, `GetWordFixes` | The last transcript fix undone, or the one last undone redone; the steps that can be |
| `GetPauses`, `RemovePauses` | The pauses between a clip's or a sequence's words, each with what taking it out removes (the padding round the words kept); pauses lifted or cut out of a sequence's selected tracks, one undo step |
| `TitlerQuery` | A Titler document (given, or a title clip's) drawn at a size (premultiplied RGBA), laid out (each layer's ink, anchor and characters in pixels), as it is at a frame, its text layers' characters, words and lines (for a script), how its rolls move, checked, a layer's anchor set without moving it, its preset fields filled, what scripts it has and how many wait for the person, its scripts held as from elsewhere, the script examples, or the fonts titles can use |
| `MakeTitle`, `CutTitleIn` | A new Titler title: a clip with its document (given, a preset's with its fields filled, or one line of text), its own file in the project's library, put in a bin and cut in at the record playhead on a free picture track, one undo step; a title clip cut in by itself |
| `KeepTitle`, `SyncTitleFiles` | A title's document kept as it is edited, its file following; title clips and their files brought together: written, taken in when the file changed elsewhere, both kept when both changed. After an undo, a redo or a move through the history the engine brings the titles it changed together with their files by itself |
| `ImportTitleFile`, `GetTitleFiles`, `RemoveTitleFile` | A title file brought in as a clip pointing at it (its scripts held), a library's title files listed with the clips kept in each, one taken out to the trash |
| `GetTitlePresets`, `SaveTitlePreset`, `RemoveTitlePreset` | The Titler's presets, built-in then saved, and one's document with its fields filled; a title saved as a preset; a saved one removed |
| `RunTitleScripts`, `GetCredits` | A title's Python scripts run where they changed, what they worked out kept in the document; credits lines read from a text or CSV file |
| `RenderRoll`, `CancelRenderRoll`, `GetRollJobs` | A title written to a ProRes 4444 movie with its alpha (a roll until its last has gone), to a path or brought into a bin and cut in; answered at once, followed in status (`rolls`) |
| `MakeParticles`, `SetParticlesLook`, `SetParticlesSprite` | A new particle clip from a look, in a bin and cut in at the record playhead, one undo step; a particle clip given another look, where its particles come from kept; what its particles are drawn as (soft dots, a built-in picture, a PNG, a clip's frames made into pictures once) |
| `GetParticlesLooks`, `SaveParticlesLook`, `RemoveParticlesLook` | The looks a particle clip can start from, built-in then the person's own, and one's document; a clip's settings saved as a look; a saved one removed |
| `GetParticlesHere`, `ChangeParticles` | The particle clip to change (the topmost under the record playhead, else the source monitor's) with its document, the frame of it shown, and the shot under it with its tracked points; its settings changed as its controls set them, by the engine's rules: a range keeps its width, a simulated clip starts with a floor, an emitter bound to a tracked point gets the map from the clip's frames to the shot's file frames, a burst goes on the frame shown, a performed take replaces each control's keys over the frames it covered, a lane's keys drawn or cleared. One undo step |
| `ListenParticles`, `BakeParticles`, `CancelParticlesJob`, `GetParticlesJobs` | The sound under a particle clip worked out frame by frame and kept on it; a particle clip written to media (ProRes 4444 with its alpha into the library, or DNxHR with a matte and its recipe left in a folder), brought into the Baked bin with its recipe and cut in in the particle clip's place; each answered at once, followed in status (`particles`) |
| `EditList`, `GetEditList` | The edit list: lines gathered by their words or marks, moved, pasted, trimmed or split by cutting words, with its own undo apart from the project's |
| `GetFollowOn` | Where a clip or a sequence says the lines after the edit list's last row: the six words said right after it, looked for as a take may say them a little differently; the first word found, by its number among `GetWords`' words |
| `MakeSequenceFromEditList` | A new sequence of the edit list's rows end to end, one undo step, a sequence's pieces brought (never nested) |

### The script, its takes and selections

| Message | Use |
| --- | --- |
| `LoadScript`, `GetScript` | The project's script read from a file (PDF, Final Draft, Fountain, text) or from pasted text into scenes of lines and kept in the project with the file, one undo step: a new draft, or more of the script when the file has other scenes; answered when it is in. The script and its scenes read back, a scene's lines and takes with it |
| `AddSceneTakes`, `RemoveSceneTakes` | Clips made a scene's takes, or taken off it (the clips stay in their bins), each one undo step |
| `LineUpTakes`, `CancelLineUp`, `GetSceneTakes` | A scene's takes lined up with its lines in the background (status `line_up`): by the engine itself whenever takes are added or their transcripts or the scene's lines change, or afresh when asked; stopped, what is left not taken up again until the scene changes; each take's passes read back: every line as written, nearly, different, skipped or stopped, what was said and where, the ad libs, the pass that says each line best, and the pages the take says a speech on |
| `ShowTakePlace` | A take loaded in the source monitor at about the place in it that a place on the scene's page comes to (a line's number and how far down it, action and headings too), worked out from the lines a pass says either side; with `find_only`, answered and nothing loaded |
| `SetPassNote` | A note on a pass of a take, one undo step |
| `SuggestTakes` | The clips whose transcripts say a scene's lines and are not its takes yet |
| `AddSelection`, `ChangeSelection`, `GetSelections` | Lines of a take's pass made a selection, trimmed to other words or taken off the list; the list with each one's in and out |
| `SpliceSelections` | Every selection of a scene spliced into a sequence end to end, one undo step. With `index`, one selection alone, at the sequence's mark in when it has one, and with `show` its take loaded in the source monitor first, marked round it; with `kind`, overwritten instead of spliced in |

### Scenes in a cut

| Message | Use |
| --- | --- |
| `GetScenes` | How a sequence's pieces group into scenes (from the takes' slates and what was grouped by hand), the cut laid out as units, scenes named alike that might be joined, and the cut planned as it is or with a scene moved: where every item goes and how each overlapping sound or picture lands |
| `NameScene`, `JoinScenes`, `SplitScene`, `KeepSceneShots` | Grouping by hand, each one undo step: pieces given a scene (or back to their slates), scenes made one, a scene split at a piece, the shots a scene took in kept as their own |
| `MoveScene` | A scene moved to another place in the cut with everything under it, one undo step; an overlap with no room where it lands is asked about first (nothing changes), then goes onto a track with room, over what is there, ends at the scene's edge or gets a new track. With `cut_through`, the scene cut out whole at its first and last picture cut on every track and moved to a time in the cut, the sound that ran over those cuts said |
| `RunSoundsOver` | The sounds a scene's move cut at its edges let run over again, where their tracks have room, one undo step |
| `GetScriptSaid` | The cut beside the script: for each scene of the cut the script has, which of its lines the cut says and where; answered from a thread of its own |

### Super tracks

| Message | Use |
| --- | --- |
| `GetSuperTracks` | A sequence's super tracks and how its tracks fold into lanes for the asker: each one's tracks, name, cuts and the cuts only some of its tracks have; each collapsed lane's top track, its pieces as drawn, what is beside each piece on its other tracks and the cuts at one place |
| `MakeSuperTrack`, `NameSuperTrack`, `DissolveSuperTrack` | Tracks kept together as a super track (those named, those whose selectors are on, or Picture, Dialogue and Music made of the tracks there are); one named; one dissolved. Each one undo step |
| `CollapseSuperTrack` | A super track collapsed into one lane or expanded, in the asker's view |
| `SetTrackSelector` | A track's selector on or off, the selectors of its collapsed super track with it |
| `SetTrackColor` | A track's color set or taken off, the tracks of its collapsed super track with it, one undo step |

A lane's cut is trimmed as one by `Trim` with its `lanes` field set: past a cut only some of the lane's tracks have, the stretch is taken out of them all, or the trim stops at it, as `timeline.super_partial_cut` says.

### Faces and people

| Message | Use |
| --- | --- |
| `FindFaces`, `CancelFaces` | Find who is in picture files in the background (named files, a library's files not read yet, or the open project's libraries), each face given one of the open project's people; or stop it. Status `faces` says how far (waiting, being read, done, failed, held while the picture moves); `Ingest`'s `faces` asks for it as each file comes in |
| `GetFaces` | Which files are waiting, being read, being given people, and which failed and why |
| `SetPerson`, `MergePeople` | Name one of the open project's people; make two of them one, in the people and in the files |
| `GetCharacters`, `SetCharacter` | The project's characters (its people seen three times or more), with the scenes its takes are slated with and the names its script gives; a character's actor, or marked Not a character (one, several, everyone in few takes, or all but the main cast), and with `name` one person's name in the same change. With `people`, everyone found by their faces, however few times seen, as they were found |
| `GetPersonPicture`, `MakePersonPicture` | A person's picture: the small one kept with a take, or the bigger one cut from a frame of a take, the best lit of up to six, kept in this machine's cache |
| `GetInView`, `GetTakeShots`, `FixShot` | Who is seen between two moments of a file or of a sequence item, on camera or off; a take's shots (size, how many, who) from its faces; a stretch said by hand to be another shot |
| `FindShots`, `KeepShotsAsBin`, `LayOutShots` | Footage by character, scene and kind of shot, together or any, reframes, speaking or off camera; what was found kept as a bin with marks and a marker at every match, or cut end to end into a new sequence, each take from its match's start to its end, each one undo step |
| `GetClipCharacters`, `GetOnScreen`, `GetScreenTime` | Who is in a clip and its kinds of shot, in words; who is on screen at a moment of a sequence; how long each character is seen and speaks in it |
| `NameVoice` | A character's voice named: the unnamed speaker who talks mostly while they alone are in the shot, in each take's transcript |
| `FindReadings`, `CutReadings` | Performance search: every reading of the words between a sequence's marks in the takes of the setup, the scene or the project, as written or close, kept by on camera or off, shot and character; chosen readings cut in stacked on tracks of their own (an empty track above the cut before a new one), each lined up with the cut's by its sound, one undo step |
| `TryReading` | A reading put in the cut in place of the cut's own as a preview, lined up by its sound, the cut rippling by the change; sent again to move its start or its end; `CommitTransaction` keeps it as one undo step, `AbortTransaction` drops it |

Those that read the takes' faces, words or sound (all but `GetCharacters`, `SetCharacter`, `FixShot`, `KeepShotsAsBin` and `LayOutShots`) are answered from a thread of their own: the engine goes on serving meanwhile, and status `looking` says how far a search over many takes has got.

### Dialogue

| Message | Use |
| --- | --- |
| `GetDialogueLine` | The line said at a moment of a sequence, from its transcript; with a new wording, what would change; the line as it is, cut out to hear |
| `FixLine`, `JoinTakes`, `PutTakeIn` | Takes of a line said anew in a voice (on this machine, by a service, or a read turned into the voice), each joined into the line; joined again with other choices; one put in the cut on the Synth track, the original keyed silent under it, one undo step |
| `MakeVoiceOver`, `PutVoiceOverIn`, `SayAgain` | A script spoken in a voice onto the VO track, a clip a paragraph and a marker a sentence, one undo step; a sentence said again |
| `GetScriptParts`, `GetVoiceOverSentence` | How a voice-over script splits into paragraphs and sentences, and about how long it takes; the sentence of a voice-over clip a marker is on |
| `GetVoices` | The project's voices, the built-in ones, the services a key is kept for, whether the speech tools are set up, what the AI policy allows |
| `CheckVoice`, `KeepVoice`, `DesignVoice` | A stretch of sound looked at as a voice (a file, or between the marks of a clip, a sequence or the monitor in use); a voice kept with the project in the Voices bin; a new voice made from a description |
| `SetVoiceConsent`, `RemoveVoice` | Whether a voice's speaker agreed to its use; a voice taken off the project's voices |
| `GetSyntheticSpeech`, `WriteSyntheticSpeech` | The synthetic speech cut into a sequence, and what of it is in a voice whose speaker is not marked as agreeing; the list written as a CSV file. `Render` and `ExportInterchange` of such a sequence answer what to ask until `unagreed_voices` is "go" |
| `QuoteVoice` | What takes made by a service would cost |
| `GetDialogueJobs`, `CancelDialogue` | The dialogue jobs and what each made (status `dialogue` says those waiting or running); one stopped |

Each command that makes speech answers at once with its job's id and runs on the dialogue thread; `GetDialogueLine`, `GetVoices` and `QuoteVoice` are answered from threads of their own. The AI policy holds every one ([ai-policy.md](ai-policy.md)); the design is in [dialogue-synth-spec.md](dialogue-synth-spec.md).

### Generated shots and stills

| Message | Use |
| --- | --- |
| `GetGenerators` | What can make shots and stills: this machine's models (or why it makes none), the services' with a key kept, the month's limit and spending |
| `QuoteGenerate`, `GetGeneratePlan` | What a service's model would cost now; what a make would do: the sequence it is for, the shot's name, what the model is asked, the frame or piece of video it starts from, what is asked before footage goes |
| `Generate` | A shot or a still made by a model here or by a service, from words, a frame, a piece of video or inside a tracked plane; brought into the Generated bin with what made it, cut in when asked, one undo step |
| `GetGenerateJobs`, `CancelGenerate` | This session's makes and what each made (status `generating` says those being made); one stopped |
| `GetGenerated` | What made a clip, as `Generate` takes it |
| `RefreshGenerateModels` | Higgsfield's model list read again from its documentation by the worker, for models added since; answered when it has |

`Generate` answers at once with its job's id and runs on a thread of its own; `GetGenerators`, `QuoteGenerate`, `GetGeneratePlan` and `GetGenerated` are answered from threads of their own. The AI policy holds every one ([ai-policy.md](ai-policy.md)); the design is in [generative-ai.md](generative-ai.md), How it is built.

### Keys

The engine's own window has a key map; an interface with its own windows has its own key map, and sends its transport keys with `KeyInput` so they play the same way.

| Message | Use |
| --- | --- |
| `SetKeyBindings`, `GetKeyBindings` | Any key with modifiers to any transport action |
| `KeyInput` | A key of the client's own window, pressed or let go, for a transport action: played as the engine's own keys are, hold K and tap or hold J or L included |

### Pixel reads

| Message | Use |
| --- | --- |
| `ReadPixels` | A rectangle of the active monitor's canvas as 32-bit floats (or, with `matte_item`, that item's matte; `originals` makes either from the originals, whatever proxy the layer shows): tests and analysis |
| `GetMatte` | A picture item's matte stack as JSON (its one mask shown as a stack of one) |
| `GetPaint` | A picture item's strokes and groups as JSON (their points if asked), and the stroke being painted on it |
| `GetStabilize` | A picture item's stabilizing: its settings, the motion its pass found frame by frame with the smoothed path and what is applied, the zoom that hides every edge and the one used, and whether some edges show (on how many frames) |

### Settings

The engine keeps them, so every interface and script shares them. Those with `save_as_default` write it to `$XDG_CONFIG_HOME/editbrain/engine.conf` (`~/.config` by default) for its next start; media locations and project folders are always saved. `SetPlacement` and `SetMix` are a session of layers' own, kept while it is open.

| Message | Use |
| --- | --- |
| `SetSyncRules` | The sync rules on or off for every client (also per sequence or per edit) |
| `SetMediaLocation` | A named folder media lives in on this machine (an empty path removes it); always saved, listed in `Status.media_locations`. `read_only`: only read from, nothing written inside it (`Status.read_only_locations`). `Status.unknown_locations` names those a library keeps media in that this machine has not and could not find |
| `SetStorage` | The storage table: where ingest puts media on this machine, media locations in the order they fill, each with the gigabytes to keep free; listed in `Status.storage` |
| `SetMachineName` | This machine's name, as library parts it makes from now on are named; `Status.machine` |
| `SetUserName` | Who you are, as projects' people lists and locks say it; `Status.user` |
| `FreeProjectLock` | Take away the locks an engine left in a project once it has stopped (its heartbeat still for 2 minutes): every bin and sequence it held is free again |
| `Hold` | Hold a bin or sequence of the open project, as opening a bin or a sequence in the timeline does; refused naming whoever holds it (`take_over` takes it from a stopped engine). `Status.holds` says who holds what |
| `LetGo` | Let go of a bin or sequence this engine holds |
| `AskFor` | Ask whoever holds a bin or sequence to give it up; `Status.asks` says how it went |
| `AnswerAsk` | Give up what someone asked for, or keep it |
| `GetSlateDifferences`, `SetSlateFrom` | Clips whose name says one slate and whose sound file another (the scene and take the recorder was told), and which of the two each take's slate is read from: `sound` puts the take in the setup and gives it the take the recorder was told; `name` keeps its name's; empty takes the choice off. One undo step. |
| `SetSlates` | How the open project's clip names are read as slates (scene, setup, take), the same for everyone in it: `us` (36A-2), `uk` (2A_4_1: scene, slate number, take) or `pattern` with the production's own (`{scene}_{slate}_{take}`); empty takes the project's own off, and the machine's default (the preference `slates.default`) holds again. |
| `SetIdleRelease` | The open project's idle release, the same for everyone in it: on or off, and after how many minutes with no command locks are given up |
| `RemovePerson` | Take someone off a project's people list; refused while they hold it |
| `SetProjectFolder` | A named folder projects are kept in on this machine (an empty path removes it); always saved, listed by `GetProjects` |
| `SetWorkingSpace` | Half or full float |
| `SetPlacement` | A layer's fit, fill or 1:1, for a session of layers |
| `SetMix` | A session track's gain and pan, for a session of layers |
| `SetDisplayLatency`, `SetSyncOffset` | The picture against the sound, for this display and for gear downstream |
| `SetSoundJoins` | The crossfade at every join |
| `SetShuttle` | Fast shuttle's picture rate caps and proxies |

### Preferences

Named values kept on this machine for an interface or plugin: the default interface keeps its layouts here (`shell.layout`, the one in use, and `shell.layouts`, the named ones), so a script can read a layout, build one, or switch to one, and the interface follows. Any JSON, under a key named like a property; kept in `$XDG_CONFIG_HOME/editbrain/preferences.json` across runs and projects, sent to subscribers (`PreferenceUpdate`, topic `preferences`), never undone.

| Message | Use |
| --- | --- |
| `SetPreference` | Set or remove one |
| `GetPreferences` | Those whose keys start with a prefix |
| `GetFolders` | The folders this machine keeps editbrain's things in (settings, data, what can be made again) and the Trash the engine uses, as the engine has them: what an interface or a worker working them out itself is held to |
| `GetSettingsTable` | The settings a settings file carries: each engine setting and each preference the engine reads, the section of an import it is in, whether it is this machine's own (never in a file), and its value now |
| `ExportSettings`, `ImportSettings` | The engine's settings into a settings file (.ebsettings), and taken from one: the sections named replace this machine's, the settings as they were kept in a backup file first; a dry run says what a file holds. An interface adds its own parts to the same file; the engine leaves what it does not know as it is |

### Measuring

| Message | Use |
| --- | --- |
| `Ping` | Round-trip timing, and this connection's number |
| `ResetStats` | Zero the counters |
| `EvictCaches` | Drop the session's media from memory, for cold-cache tests |
