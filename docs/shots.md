# Shots out and back

A shot that needs work editbrain does not do (a composite, a cleanup, a set extension) is sent out to a compositing app and its result is cut back in. editbrain has no compositor of its own and does none of the work: it packs the shot, says where the result is expected, and takes it back as a version of the shot. Nuke and Fusion are the two apps it writes a script for; any app that reads a QuickTime movie and writes one can do the work from the plate and its sidecar alone.

## What goes out

`SendShot` takes a picture item that plays a clip's media and writes a folder for it, `<folder>/<name>`:

| | |
|---|---|
| `plate/<name>_plate.mov` | The item's own media from `handles` frames before its first frame to as many after its last (8 unless said; fewer where the media ends). Picture only. |
| `matte/<name>_matte.1001.png` and on | The item's matte, if it has one: a gray picture for each of the plate's frames, numbered as the shot is (see The matte). |
| `shot.json` | The shot's facts: its frame count, handles, the frame numbers of the cut within the plate, rate, size, the timecode of its first frame, pixel format and color tags, and where the plate and the result are. |
| `<name>.nk` or `<name>.comp` | For a target: a Nuke script (a Read of the plate into a Write of the result; for a movie plate a FrameRange named ShotRange between them, since a movie's Read gives its range as 1 on and Nuke's render box would offer frames outside the Write's limit) or a Fusion composition (a Loader into a Saver). |
| `result/` | Where the result is expected, as `<name>_v001.mov` and on. |

## As an image sequence

A shot can go out as an OpenEXR image sequence instead (`SendShot`'s `plate`, else the preference `shots.plate`: Settings ▸ Output ▸ Send shots as). Then:

| | |
|---|---|
| `plate/<name>_plate.1001.exr` and on | A file a frame, numbered as the shot is. |
| `result/<name>_v001/<name>_v001.1001.exr` and on | Where the result is expected: a folder of its own for each version, as many files, numbered the same. |

- **The files hold the picture's own coded values**, unpacked: 16-bit half floats of R'G'B', the file's code 16 as 0 and 235 as 1, by the file's own Y'CbCr matrix. Nothing is made linear and no primaries change, so log stays log, and the round trip has no conversion of color to get wrong. A result that is the plate untouched comes back the original's picture exactly. The artist makes it linear in the comp if the work wants that.
- **It is decoded and written, not copied**, so a sequence takes as long as its frames take to decode; a movie plate is there as fast as the drive copies. That is why a movie is the default.
- **The scripts read and write sequences**: Nuke's Read and Write by the files' pattern, the Write as half floats, each line zipped alone; Fusion's Loader by the first file and its Saver as OpenEXR.
- **A result's frames are read into a movie aside** when it is taken (DNxHR 444 of 10 bits, the values packed as the plate's are, its tags the plate's), the library takes that, and the movie is removed. The artist's frames are left as they are. Until it is in, the shot is `taking`; frames that cannot be read make it `failed`, with why. Frames whose alpha is not opaque throughout (looked at in every frame; a channel of all ones, as many apps write, is picture alone) are read into a lossless movie of 16 bits that keeps it (FFV1), and ingest makes the picture and its alpha element from that, as for any source with alpha: the alpha is the frames' own to within their half floats (the converter packs the alpha into the picture's range with the picture, so it is spread back over the whole range after).

The plate is the media's own frames, copied out of its file and not decoded: nothing of the picture changes on the way out, there is no color conversion to get wrong, and a shot of any length is cut out as fast as the drive copies. The engine proves the copy: as many frames as asked, the first and the last the original's own bytes. The copy runs aside, so a long shot is not waited for.

The plate is the camera's picture as editbrain keeps it, before the item's correction, mattes, effects, Transform and speed change. A shot's first plate frame is numbered 1001 in the scripts.

## The matte

A matte made in the cut is made for the work: a shape drawn round something and tracked, a key, an automatic mask. It goes out with the shot so that the work starts from it.

- **What goes.** The item's matte stack as it plays (its drawn shapes with their keyframes and the tracks they follow, its keys, its automatic and rendered mattes, combined as the stack says), or its one mask. A track matte is another track's picture and is not sent. With none of these there is no `matte` folder.
- **How.** 16-bit gray PNG frames, the plate's size, one for each of the plate's frames, handles included, numbered from 1001: white where the item is kept, black where it is not, grays between. It is drawn on the plate's own picture, before the item's Transform, so it lies on the plate pixel for pixel whatever was done to the item in the cut. PNG, whatever the plate is, because both apps read it.
- **In the scripts.** Nuke has a Read named Matte beside the plate and Fusion a Loader named Matte, joined to nothing: joined for them, it would change a result nobody asked to change. `shot.json` names it (`matte`), and `GetShots` does.
- **Drawn aside**, as the plate is cut: a shot is "making" until both are there, and "failed", saying which, if either could not be written. Sent again, it is drawn again, from the original's matte whichever version plays.

## A finished shot

What comes back is the shot done. The matte went out to be used and the item's effects were a stand-in for the work, so neither is done again to a version:

- **Set aside while a version plays:** the item's matte stack, its mask, its track matte, its effects (OpenFX too), its paint, and their keyframes. They are kept in the item's shot (`look_original`), not deleted.
- **Kept on the item:** its correction (the work is done before the grade, and the grade goes over it; it can be taken off like any other), its Transform and how it lands (where the shot sits in the cut), and its speed change.
- **Back with the original.** `SetShotVersion` 0 puts them on again; a version sets them aside again. What is put on the item while a version plays is the versions' own (`look_version`), kept the same way, so a finished shot can still be given an effect without the original's coming back.
- Each switch is one undo step, the look with it.

The scripts read and write the picture as it is coded (Nuke's `raw`), so the result comes back in the plate's own color unless the artist chooses otherwise. The Nuke script names the result's codec, because a Write read from a script otherwise falls back to Nuke's oldest default (MPEG-4, 4:2:0): ProRes 422 HQ, or 4444 XQ for a plate of 12 bits or 4:4:4, its Y'CbCr the plate's.

A result's clip is read as its original is. Where the original's color is not what its file's tags say (its clip set by hand, or a camera's log found in its metadata), nothing in a result's file says so either, so the version's clip is given the same input color when it is taken.

## The script that made a version

A render does not save the script it renders, so the script on disk when a result is taken may hold none of the work. The Nuke script `SendShot` writes therefore copies itself beside its result as a render starts: the Write node's `beforeRender` (`nuke.scriptSaveToTemp`, which writes a copy without saving or renaming the open script). The copy is named for the result (`result/sh010_v001.nk`, for a movie or a sequence's folder). Fusion runs no script of a tool's at a render, so a composition's copy is made as its result is taken: Fusion Studio, if it is running, is asked through its own script runner (`fuscript`, beside the program `shots.fusion` names, else in the newest Fusion folder) to save a copy of the open composition whose Saver writes that result (`comp:SaveCopyAs`), as `result/sh010_v001.comp`. It is the composition as it stands open then, saved or not (`state`: `open`); Fusion is waited for 8 seconds at most. Fusion not running, or the composition closed: no copy, and the folder's composition is kept, `as_sent` if it was never saved. A composition's copy older than its result is of an earlier result of that name and is not used; the node reads its own result's path, so a script versioned up or saved under another name copies beside its own result, and a copy that cannot be written never stops a render.

When a result is taken, that copy, else the shot's script as it stands then (the one written for its target, else a Nuke script or Fusion composition of the shot's name saved in its folder since), is copied into the project's own files (`PutFile`) and the version's clip says so: `editbrain.shot_script` {`file`, `name`, `app`, `state`}. `state` says what it is: `rendered` (Nuke's copy beside the result), `open` (the composition open in Fusion at the take), `saved`, or `as_sent` (the script still as it was written here, by its mark: a result rendered by a node of the artist's own, from a script never saved). `TakeShot`'s reply says the same, and the shell says so when it is `as_sent`. `KeepShotScript` puts such a version right once the script is saved: it keeps the copy beside the result, else the folder's script as it stands, in its place, and removes the next version's script if `WriteShotScript` wrote it from the one kept before and nobody has changed it. Each version keeps the script that made it, in the project, whatever becomes of the shot's folder; an artist's later saves change no earlier version's. `WriteShotScript` writes one out versioned up, into the shot's folder as the next version's script (`<name>_v002.nk` when the shot has one version), every `<name>_vNNN` in its text naming that version, so the result it writes is a new one; a file of that name already there is that version's work begun and is left, the reply saying so (`begun`). The same holds for a Fusion composition. A script over 64 MB is not kept, and the engine's log says so.

In the shell a version with its script wears the app's name in its bin frame's corner and in the bin's Script column, and Open the version's script (`shot.open_script`) writes it out and starts its app on it where that is found: Nuke (the preference `shots.nuke`, else the newest `Nuke<version>` folder where its installer puts one) or Fusion Studio (`shots.fusion`, else the newest `Fusion<version>` folder its installer makes; on Linux started with the system's OpenSSL 3 loaded first, see In the apps).

What the script reads besides the plate (other pictures the artist brought in) is not copied.

**A multicam's item** goes out as the angle it plays: the plate is that angle's clip's frames, and its matte and input color are that clip's. The shot's original is the multicam itself, so Play the original gives it back at the same angle. A multicam's source time is its group's, not a file's, so the way back is kept as a time ("lead": how far the original's source time is ahead of a version's), not worked out from file frames.

Sent again, a shot's script is written only where there is none, or over the one written before that nobody has changed (the shot keeps a mark of each app's script as written, `script_mark`). One that has been worked in is left; if the plate is now of the other kind, which it could not read, it is set aside as `<name>_before.nk` and a script for this plate written.

## In the apps

- **Nuke** (14): the script opens and renders as written, with no frame range given, to the result's place; the result is taken as a version. The check does this with Nuke itself where it is installed (`EDITBRAIN_NUKE`, or a `Nuke<version>` folder where its installer puts one), and plays its part with FFmpeg where it is not.
- **Fusion inside Resolve** (the Fusion page): a timeline clip's Import Fusion Composition takes the `.comp`; Resolve turns its Loader and Saver into the page's MediaIn and MediaOut, joined as written, and the result is rendered from Deliver (40 frames for a plate of 40, the picture the plate's). Resolve writes only inside its own media storage, so the render is pointed at the shot's `result` folder when that is in it, or moved there.
- **Send to Resolve** (`shot.send_resolve`, the shell's) does that setting up through Resolve's scripting, from a program of its own (`editbrain_shell/resolve_send.py`), so Resolve's library is never loaded into editbrain: in the project open in Resolve, the plate's frames into a bin named editbrain shots, a timeline of them named for the version (a name no timeline has) at the plate's size, the composition on its clip, and a render job of OpenEXR half floats into the shot's result folder. Resolve stops on a message of its own, holding whatever asked, when asked for a timeline name that exists or for a render outside its media storage, so neither is ever asked: the name is chosen free first, and no job is added for a result folder outside its mounted volumes, which is said instead. With no project open in its window Resolve takes nothing, and that is said too. Deliver names its frames `<name>_<eight digits>.exr`, counting from the timeline's first frame; they are a result like any other.
- **Fusion Studio by itself**: Fusion reads and writes still-picture formats only (EXR, PNG, Targa, JPEG, BMP), no QuickTime, so a shot for Fusion always goes as an OpenEXR sequence, whatever the preference says (`SendShot` with `plate` "movie" and the target "fusion" is refused). Fusion Studio renders the composition as written from its command line (`Fusion <the .comp> -render`): the Loader has the plate (its size, its frames, from 1001), the Saver writes OpenEXR frames numbered as the plate's into the result's folder, and taken back the cut shows the plate's picture unchanged. Fusion Studio stays open after such a render. `python/shots_check.py` does this where Fusion Studio is installed. Fusion 21 falls over at its start on a system whose OpenSSL is version 3 unless the system's `libcrypto.so.3` and `libssl.so.3` are loaded first (`LD_PRELOAD`).
- **Nuke with a sequence**: the script renders as written, to the result's folder, and the result is taken; the check does this too.

The shell's Send to Nuke and Send to Fusion start the app on the script once the shot's row is no longer being made (the plate and the matte are written by then), unless the preference `shots.open_after` is false; the engine starts no app.

Shots' folders go in `Shots` in the output folder unless a folder is given. They are work sent out, like a render: the result, once taken, is in the library, and the folder can be deleted.

## What comes back

A result is a movie of the plate's length, handles and all. `GetShots` says a shot is "back" once a movie is in its result folder and has not been written to for two seconds. `TakeShot` then:

1. ingests it into the project's library (copied in, as any media is);
2. puts its clip in a bin, saying which shot and version it is;
3. has the shot's item play it, frame for frame where the original was.

The item keeps its place, its length, its correction, its Transform and its speed change; what it plays changes, and its mattes and effects are set aside (A finished shot). Because the result has the plate's handles, the item trims out into them as it did into the original's, and stops where they end. Clip and item change in one undo step.

A version keeps the stamp of the result it was taken from (a movie's time written and length; a sequence's newest frame's time and its count). A result in the folder counts as taken only while it is still as a version took it: a script goes on naming the result it was written with, so the next render lands on the same file, and that is a new result. Its version is named for its number where a version already has the file's name. The script kept with a version is the shot's own, or a version's script written back out (`<name>_v001.nk` and on) if one was saved since.

## Where a version's clip goes

A shot's versions stay together, where the work is, and a bin shows one thing a shot:

- A first version goes in the bin `TakeShot` names (the shell gives the bin that is open), else the bin its original clip is in, else a bin named Shots.
- Every later version goes where the newest version still in a bin is, whatever bin is named.
- From the second on, the versions in that bin are one stack, named for the shot, the newest on top, in the place the stack had. One version alone is a clip. A stack is the bin's view, so it is kept with the project and is not an undo step: an undone version leaves a stack the bin shows without it.

## Versions

The item's `editbrain.shot` keeps the original clip and every version taken. `SetShotVersion` has the item play any of them, mapping the frame it shows now to the same frame of the other, so a trim or a slip made while one version played holds for the others. A shot sent again is cut from its original, with its handles as asked now, into the same folder; the next result is the next version.

## Not built

- DPX sequences.
- The item's sound, its speed change's frames, and its alpha element are not sent.
- A track matte is not sent, and a matte goes as PNG only (no OpenEXR, no matte inside the plate's alpha).
- The matte is not joined to anything in the scripts, and Send to Resolve does nothing more with it than the composition does.
- Starting the app, following its render, and taking the result without being asked.
- In the shell the commands are in Clip ▸ Shot ([the help](help/tasks/shots.md)); a shot's clip in the timeline wears a tag saying how it stands (out, result back, the version it plays), looked at again every few seconds while a shot is out.
- Other targets of a VFX portal ([future.md](future.md)): Blender, generative services, jobs on other machines.
