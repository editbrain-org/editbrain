# The Avid round trip: spec

Work goes from Avid Media Composer to editbrain and back again, repeatedly, on the same
media. A project converted from Avid ([avid-conversion.md](avid-conversion.md)) cuts Avid's
own DNx MXF files where they are, and every clip keeps its Avid id. So editbrain and Avid are
cutting the very same files. A sequence sent back to Avid can point at Avid's own master clips
by their ids, and Avid relinks it at once, with no media to manage. An assistant can go on
working in Avid while an editor tries a scene in editbrain, and each side picks up the other's
work.

This spec stands alone. It needs neither project media resolution nor the Premiere and Resolve
converters: there is no transcode in it.

## The loop

1. **Avid to editbrain: built.** The Avid converter, whole project or chosen bins; run again,
   it adds only what is new.
2. **editbrain to Avid: this spec.** A sequence made or changed in editbrain goes to Avid,
   linked to Avid's master clips.
3. **Round and round.** A sequence that has been both ways is recognized on each side as the
   same sequence.

## What goes back

A sequence, or several, chosen in editbrain. Each clip in it is one of three kinds:

- **A clip converted from Avid.** It refers to its Avid master clip by the Avid id the
  converter kept. Nothing is copied; Avid already has the media.
- **A clip ingested in editbrain** (footage Avid never had). Its media must reach Avid. Either
  Avid links to editbrain's DNxHR file where it is, or the file is written for Avid as MXF.
  Which of these Avid takes cleanly is the first thing tested.
- **Something editbrain made:** a title, a generated shot, a render. It goes as media,
  rendered, or as a marker naming what it was.

What the cut carries, by the means each route has: cuts and transitions, picture and sound
tracks, levels and pan with their keyframes, speed, and markers as locators with their colors.
What editbrain has and Avid's interchange cannot carry (transforms, masks, paint, editbrain's
effects) is listed in the report and marked with a locator in the returned sequence. It is
never silently dropped. Rendering such a clip to media, so that it looks right in Avid, is a
choice per sequence.

## Three ways back, to be tested

editbrain already writes all three in part.

- **AAF, linked to Avid's master clips.** The AAF writer ([engine.md](engine.md),
  ExportInterchange) writes a sequence with master and source clips of its own, built for Pro
  Tools. For Avid, each clip converted from Avid refers instead to its Avid master clip's id,
  with no media carried (the writer's "link"). Media Composer imports AAF natively.
- **OTIO.** Media Composer reads OpenTimelineIO in its recent versions. It is to be found out
  whether it links to existing master clips or only to files.
- **An Avid bin.** pyavb, which the converter reads bins with, also writes them; the
  converter's own check already makes Avid bins. A new bin holding the sequence, its clips
  referring to Avid's master clips, is the most native route. It is written to a folder of its
  own for the user to open in Avid, never into Avid's project folder, so Avid's project is
  still only read.

The route that relinks at once and carries the most is the default; the others stay as
choices if they carry something it does not.

## Round and round

- **A sequence's identity.** A sequence sent to Avid carries editbrain's id, in the route's
  own place for it (the composition's id in AAF, an attribute in a bin). When the converter
  meets it again in Avid, it knows the sequence.
- **Changed on one side:** the converter brings the changed version.
- **Changed on both sides:** the converter does what Bring project back does
  ([engine.md](engine.md), A project brought back). The version from Avid becomes a new
  version beside editbrain's, both kept and said, and nothing is overwritten.
- **Bins.** A sequence sent back goes to Avid in the bin it is in in editbrain, by name, so
  work lands where people look for it.

## Read only, still

editbrain never writes into Avid's project folder or its MediaFiles. Everything for Avid is
written to a folder of its own (an AAF, an OTIO, a new bin, MXF media for clips Avid lacks),
and the user brings it into Avid. Avid's project changes only by Avid's own hand.

## Questions to answer first

These are answered by tests in Media Composer, not by reading:

- Does an AAF whose clips refer only to existing master clip ids relink at once in Avid,
  with no media in it? Does a bin written by pyavb?
- Does Media Composer's OTIO import link to master clips, or only to files?
- For media editbrain ingested: does Avid link to a DNxHR QuickTime where it is, or must it be
  MXF in Avid's own folders?
- Which of speed, level and pan keyframes, and locator colors survive each route?
- Which Media Composer versions are tested, and on which machine.

## Build order

1. The tests above, each with a small sequence of converted clips.
2. The chosen route: a sequence of converted clips back to Avid, linked.
3. Media editbrain ingested, sent with it.
4. A sequence's identity both ways, and versions side by side when both sides changed it.
5. Rendering effects Avid cannot carry, as a choice.

## Not built

All of it.
