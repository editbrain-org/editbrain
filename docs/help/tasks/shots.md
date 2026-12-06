# Effects shots

A shot that needs work in a compositing app goes out as a plate and comes back as a version of itself. The clip in the cut stays where it is: only what it plays changes, and the original and every version are kept.

## Sending a shot out

Choose one picture clip in the timeline (or park the record monitor on it) and use **Clip ▸ Shot**:

- **Send to Nuke** or **Send to Fusion** writes the plate and a script for that app that already reads the plate and writes the result to the right place. In Resolve, bring the composition in on a clip in the Fusion page (Fusion ▸ Import Fusion Composition) and render from Deliver into the shot's `result` folder. Fusion reads no movies, so a shot sent to Fusion always goes as an OpenEXR sequence, whatever Send shots as says. In Fusion Studio, open the composition and render it: its Saver writes the result's frames where editbrain expects them.
- **The app opens by itself.** Once the shot is written, Send to Nuke and Send to Fusion open its script in the app, where the app is on this machine (found where its installer puts it, or where Settings ▸ Output ▸ **Nuke** and **Fusion** say). Where it is not, the shot is written and the status bar says where. Settings ▸ Output ▸ **Open a shot's app after sending** turns this off, for shots sent for someone on another machine.
- **A multicam's clip** goes out as the angle it plays: that camera's frames are the plate. Its result comes back onto the same piece, and Play the original gives the multicam back at the same angle.
- **On the clip's right-click.** Right-click the clip in the timeline ▸ **Shot** has the same commands for that clip: send it, take a result that is waiting, and what it plays, the original or any version taken, the one playing ticked. Going back to the original is **Play the original** there; its versions stay.
- **A version deleted.** Have the clip play the original or another version first (a version the cut is playing cannot be deleted), then delete the version's clip in the bin. Its entry on the clip's right-click stays, grayed, and the other versions keep their numbers. Its media stays in the library, and the shot's folder is not touched.
- **A result rendered again.** Render again over a result already taken (the script still names it) and it is a new result: the clip says **result back**, and Take the result brings it in as the next version, named for the version it is. The version taken before is in the library and is not changed. A version's script opened again and saved is the one kept with the next version.
- **A movie or an image sequence.** Settings ▸ Output ▸ **Send shots as** chooses how shots go out to Nuke, or as the plate alone, and how results are expected back. A movie is the clip's own frames copied, and is there at once. An OpenEXR sequence is one file a frame, holding the picture's own values with nothing converted; it takes longer to write, and the result comes back as a folder of frames numbered the same way. Taking a sequence's result takes a little longer too: its frames are read in first.
- **Send to Resolve** sends the shot as Send to Fusion does and then sets it up in DaVinci Resolve Studio for you. In the project open in Resolve it brings the plate into a bin named editbrain shots, makes a timeline of it named for the version, puts the composition on its clip, and adds a render job to Deliver that writes the result's frames into the shot's result folder. Resolve must be running with a project open, and its scripting open to other programs (Resolve's Preferences ▸ System ▸ General ▸ External scripting using: Local). Resolve writes only inside its own media storage: if the folder shots go in is outside it, everything but the render job is set up, and the status bar says where to render to. Add that folder to Resolve's media storage (Preferences ▸ System ▸ Media Storage) to have the render job too. Work on the composition in the Fusion page, render the job, and Take the result.
- **Send the plate alone** writes only the plate and a small file describing it, for any other app.

**The clip's matte goes too.** A matte you made on the clip in the cut (a shape drawn and tracked, a key, an automatic mask) is written beside the plate, in the shot's `matte` folder: a black-and-white picture for every frame of the plate, white where the clip is kept. In Nuke it is there as a Read named **Matte**, in Fusion as a Loader named **Matte**, ready to connect where the work needs it. A clip with no matte sends none.

The plate is the clip's own frames, copied without re-encoding, with 8 extra frames before and after (handles), so the shot can still be trimmed when it comes back. Each shot gets a folder of its own in **Shots** in the output folder. In the app, frame 1001 is the plate's first frame. In a Nuke script for a movie plate, the node named **ShotRange** over the Write says those frames, so Render offers the right range: keep your work above it.

Sending the same clip again cuts its plate again into the same folder. A script you have worked in is left as it is; one nobody has changed is written again.

In the timeline the clip wears a small tag saying how the shot stands: **shot out**, **result back** once a result is waiting in its folder, then the version it plays (**shot v1**), or **shot: original**.

## Taking the result

Save the result as a movie of the plate's whole length, handles included, in the shot's **result** folder (the script does this). Then choose the clip and use **Clip ▸ Shot ▸ Take the result**. The newest movie there comes into the project's library and the clip plays it, frame for frame where the original was. It is one undo step.

**A result is the finished shot.** While the clip plays a version, the matte and the effects you had on it are set aside, not deleted: the work has used them already, and they are not done a second time. The clip's color correction, its Transform and its speed change stay as they are; take the correction off if the shot came back graded. **Play the original** puts the matte and effects back; an effect you add while a version plays stays with the versions.

The result's clip goes in the bin you used last. A shot's later versions go where its first one is, and the bin shows them as one stack named for the shot, the newest on top.

## Names: what goes where

A shot named `sh010` has this folder. The names editbrain writes are fixed; the ones you write have a few rules.

```
Shots/sh010/
  plate/sh010_plate.mov              the plate (or sh010_plate.1001.exr and on)
  sh010.nk  or  sh010.comp           the script
  shot.json                          the shot's facts
  result/sh010_v001.mov              the first result (or a folder of frames, below)
```

- **The shot's name.** Unless one is given, it is the clip's name and a number. Spaces become underscores, and characters a file name can't hold on some system (`: ? * | < > " / \`) are refused.
- **A result that is a movie** goes in `result`. Any name is taken, as `.mov`, `.mxf` or `.mp4`; the script writes `sh010_v001.mov`, `sh010_v002.mov` and on, and that is the name to keep to. The version's clip in the bin is named after the file.
- **A result that is an image sequence** goes in a folder of its own inside `result`, one folder a version: `result/sh010_v001/sh010_v001.1001.exr` and on. The files are one name with a number before `.exr`, every number the same count of digits, counting up by one with none missing. Numbering from 1001, as the plate is, is what the script writes. Frames with transparency (an alpha channel that is not opaque throughout) come back as a clip with its own alpha, like any shot ingested with one.
- **The length.** A result has exactly as many frames as the plate, handles included. One shorter or longer is refused, saying both counts.
- **Which result is taken.** The newest in `result` that has not been taken yet, once it has stopped being written for two seconds. An older one is taken by naming it.
- **The Nuke script** that rendered a result is kept with its version whether you saved it or not: as a render starts, the script editbrain wrote copies itself beside the result (`result/sh010_v001.nk`), under whatever name you are working. That is the Result node's doing: render through it. A result written by a Write of your own has no copy, and the script kept is then the one in the shot's folder under the shot's name, `sh010.nk`, as last saved.
- **A Fusion composition** is kept as it stands open in Fusion Studio when you take the result, saved or not: editbrain asks Fusion for a copy of it (`result/sh010_v001.comp`). So take the result while the composition is still open. With Fusion closed, the one kept is the composition in the shot's folder under the shot's name, `sh010.comp`, as last saved; if that has none of your work, editbrain says so, and Keep the saved script with this version puts it right. Kept, it is named for its version: `sh010_v002.nk`.
- **Nothing of yours is written over.** A script you have saved stays as it is, whether the shot is sent again or a version's script is opened.

## Versions

**Play the original** and **Play the newest version** switch what the clip plays without moving or trimming it. A trim made while one version plays holds for the others.

**Say which shots are out** lists the sequence's shots: out, a result back and waiting, in (and which version plays), or failed and why.

## The script that made each version

When you take a result, the Nuke script or Fusion composition that rendered it is copied into the project and kept with that version's clip: the copy its render left beside it, else the script in the shot's folder as it stands at that moment. So version 2 always has the script that made version 2, even after the artist has gone on to version 5, and even after the shot's folder has been deleted.

- In the bin, a version with its script has **Nuke** or **Fusion** in its frame's corner, and in the Script column.
- **Open the version's script** (Clip ▸ Shot, the clip's right-click ▸ Shot in the timeline, or a version's right-click in the bin) versions the script up and opens it in its app, Nuke or Fusion Studio: it is written into the shot's folder as the next version's (`sh010_v002.nk` from version 1's), and the result it writes is named for that version, so what you render from it comes back as a new version and the one it came from stays as it is. A next version's script already begun there is opened as it is, never written over. Settings ▸ Output ▸ **Nuke** and **Fusion** say where each app is if it isn't found by itself; where the app is not found, you are told where the script was written.
- **Keep the saved script with this version** (the same menus) puts a version right whose script has none of your work in it: a Fusion composition never saved and closed before its result was taken, or a Nuke script never saved and rendered by a Write of your own. editbrain says so as the result is taken. Save the script in its app, then choose it: the saved script is kept with the version in place of the empty one.
- Save the script under the shot's name in the shot's folder (`sh010.nk`), where Send to Nuke puts it: see Names above. One saved there by hand under that name is kept too.
- Pictures the artist brought into the script from elsewhere are not copied: the script still points at wherever they are.
