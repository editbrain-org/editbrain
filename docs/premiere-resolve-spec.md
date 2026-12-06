# Premiere and Resolve projects converted: spec

Converters that bring a Premiere Pro or DaVinci Resolve project, or part of one, into an
editbrain project: its bins as bins, every clip with its media, and each sequence cut as it
was. Like the Avid converter ([avid-conversion.md](avid-conversion.md)), each needs no copy of
the other editor, only ever reads the original, and lists in a report and marks on the
timeline what it could not bring.

**This spec builds on [media-resolution-spec.md](media-resolution-spec.md).** Premiere and
Resolve projects mostly point at H.264, HEVC and camera files, which must be copied to the
house format; the Avid converter escaped that because Avid's own media is cut where it is. A
conversion is when the long wait arrives, so the Convert window offers what that spec gives:

- **Offline media,** at a size and profile chosen there (1080p DNxHR LB by default), each
  clip linked to its original for finishing. It is the quickest copy to make, and the
  project's media resolution is set to it.
- **Cut at once,** so the converted sequences play while their copies are made, the clips in
  them first.

Without either, a converted project waits hours before anything plays, and a quick try-out is
not quick. These converters are built after offline media and cut at once.

## What they are for

- **Some or all of a project:** chosen bins or sequences, or the whole project.
- **A quick try-out,** to test editbrain and compare it on real work without a big
  commitment.
- **editbrain beside the other editor,** not only in place of it: a later conversion of the
  same project adds only what is new, and a cut made in editbrain goes back to the other
  editor linked to its own media.
- **The original only read.**
- **An honest report** of what came across and what did not.

## What carries over from the Avid converter

The Avid converter is one reader in front of a pipeline that does not depend on where its
records come from. Unchanged for both new converters:

- The three steps: a read-only survey with a count of every kind of effect, a plan file to
  review, then the conversion through the engine's ordinary commands.
- The scope rule: a chosen bin brings itself, the bins its cuts depend on whole, and the
  single clips its cuts need from elsewhere.
- Running again adds only what is new: each object keeps its source id, and each converter has
  its own writer tag and counter on the project.
- The read-only rules, the progress reports, the Convert window, the report, and the red
  (missing, offline) and magenta (an effect not carried) markers.

**What each new reader supplies:**

- **A neutral source model,** shared by all three readers. The Avid converter's records name
  Avid's own kinds of object and are generalized first.
- **Media found by path,** file name, timecode and reel, in place of Avid's MXF ids, with the
  other machine's mount points mapped to this one's.
- **A version check** that refuses a project file from a version the reader has not been
  tested on, and says which export to use instead.
- **A map from its effects** onto editbrain's (below).
- **A corpus of saved test projects** for each version it accepts. The formats are
  undocumented and change with releases, so the corpus is as much a part of the converter as
  the reader.

## Premiere: the project file itself

A `.prproj` is gzip-compressed XML. Adobe does not document it, but it holds in readable text
nearly everything a converter needs: the bin tree, media paths, every sequence, speed,
transitions, and keyframed Motion, Opacity and Volume. Objects refer to each other by id.
Premiere counts 254,016,000,000 ticks a second; one flick is exactly 360 ticks, so every
Premiere time converts with no rounding.

- **The reader** is a Python module, the only one that touches the file. It reads the XML as a
  stream, indexes the objects and follows references as they are needed. It is written from
  projects saved by Premiere, never from inside the application. Open readers that exist
  (filmcraft, prproj-parser) are references for the structure only.
- **The version check** reads the inner Project Version and refuses an untested one, asking
  for a whole-project Final Cut Pro 7 XML export instead (with nothing selected in the Project
  panel, it carries the bins). Premiere writes a conversion log beside that XML, which goes
  into the report. For this fallback the FCP 7 XML reader learns what it lacks: bin trees, more
  than one sequence in a file, and media to ingest in place of clips already in the project.
- **The map:**

| Premiere | editbrain |
| --- | --- |
| Motion | Transform |
| Opacity | Opacity |
| Volume and Channel Volume keyframes | Level keyframes, in dB |
| Speed, reverse, frame hold | Their own ([speed-spec.md](speed-spec.md)) |
| Time-remap ramps | Speed keyframes; a reverse ramp is marked |
| Nested sequences | Flattened to their pieces and noted, as Avid's are |
| Multicam source sequences | Multicam groups if the file's layout for them is worked out; until then the cut of the angles, noted |
| Lumetri, masks, plug-ins | Magenta marker, "Premiere: <effect>" |
| Essential Graphics text | Magenta marker, the text in its note, as Avid titles are |

**Rejected: a plugin inside Premiere.** Premiere's UXP scripting can walk a project, but it
needs a licensed Premiere every time, which many people leaving Premiere are ending, and it
shows no transitions and no multicam angles.

## Resolve: the project export and the timelines' exports

A Resolve project lives in a database (SQLite on one machine, PostgreSQL on a project
server). Exported as a `.drp`, from any edition, it is a ZIP of XML: the project, a file per
bin and a file per timeline, objects referring to each other by id. What is readable: bins,
clips, media paths, every timeline's cut, transitions, markers and clip volume. What nobody has
decoded with confidence: transforms, opacity, retimes, grades, Fusion and general keyframes.
These are stored as binary blobs, though a reader can tell that a clip has one.

So the Resolve converter is the first to read **two sources and join them**:

- **The `.drp`** (or a copy of the disk database, read with Resolve quit, never the live file)
  gives the shape: bins, clips, media, ids, cuts, transitions, markers, volume. It accepts
  only the project schema versions it has been tested on.
- **An FCPXML export of each timeline** whose picture settings matter gives the transforms,
  opacity and retimes, matched to the `.drp`'s items by timeline, track, record time and media
  path. OTIO serves for retimes. For this the FCPXML reader learns what it skips today: speed
  changes, levels and compound clips.
- **Where the two disagree,** the report says so, clip by clip.
- **For a try-out,** the `.drp` alone is enough, and the report says what it left out.
- **Grades** have nothing to map to. They are noted once per timeline, not with a marker on
  every clip.
- **Compound clips** are flattened and noted, as nests are.

The join is new design work: it is mocked up before it is built.

**Rejected: Resolve's scripting.** Since Resolve 21.1 its Python scripting needs the Studio
edition, and it reads less than the exports carry (no keyframes, levels or multicam).

## Going back to the other editor

editbrain already writes FCP 7 XML, OTIO, AAF and EDL, and Premiere and Resolve read them
([engine.md](engine.md), ExportInterchange). For a returned cut to arrive linked:

- **Each converted clip keeps its original file path and its source id** in editbrain's own
  note.
- **Export can write the original path** in place of editbrain's copy, so the cut links to
  the camera files the other editor knows. In an offline project this is the link each clip
  already keeps to its original.
- **Import matches by that note first,** as interchange import already does, so a cut that
  went out and comes back finds its clips.

OTIO carries cuts, speed and markers most cleanly. FCP 7 XML reaches every version of both
editors.

## Questions to answer first

- **Do the ids last?** Running again to add only what is new rests on Premiere's object ids
  and Resolve's ids surviving a save, a re-export and Save As. This is tested on real projects
  before any reader is written. If they do not last, matching falls back to path and source
  range, which is weaker, and the design is told so.
- **Does Premiere's whole-project FCP 7 XML export carry the bin tree** in every recent
  version? It rests on one user's report.
- **How each file stores multicam clips.** No public map exists for either.

## Build order

1. The id-stability test on real projects of each editor.
2. The neutral source model, and the media resolver by path, timecode and reel.
3. The Premiere reader with its version check and corpus; then its FCP 7 XML fallback.
4. The Resolve `.drp` reader; then the FCPXML join, after its mock-up.
5. Original paths kept and written on export.

## Not built

All of it.

## Sources

- filmcraft, a .prproj reader: https://github.com/SirCrest/filmcraft/pull/2
- prproj-parser: https://github.com/catastrofia/prproj-parser
- Montage's Premiere and Resolve importers: https://github.com/AtelierSuite/Montage/issues/34 and https://github.com/AtelierSuite/Montage/issues/36
- drpkit, the .drp format: https://github.com/higuchiki/drpkit/blob/main/FORMAT.md
- davinci-resolve-mcp: https://github.com/samuelgursky/davinci-resolve-mcp
- Premiere's UXP API: https://developer.adobe.com/premiere-pro/uxp/
- Resolve 21.1 scripting moved to Studio: https://www.pugetsystems.com/blog/2026/09/10/how-davinci-resolve-free-v21-1-scripting-changes-affect-puget-bench/
