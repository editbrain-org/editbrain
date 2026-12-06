# Super tracks

Two or more of a sequence's tracks kept together and, collapsed, drawn as one lane in
the timeline whose edits are made to every one of them, so they keep their timing. What
is not built is listed at the end.

## What a super track is

- Its tracks stay real tracks: the engine plays, renders, exports and compares the
  sequence exactly as it would without super tracks. A super track is not a nested
  sequence, and nothing is rendered or mixed down to make one.
- Picture and sound tracks go together in one: a scene's picture with its dialogue, a
  group of effects tracks.
- A track is in one super track at most. Put in another, it leaves the first; a super
  track left with one track is dissolved.

## Where it is kept

- The sequence keeps its super tracks in its property `editbrain.super_tracks`:
  `[{"id", "name", "tracks": [track ids]}]`. Making, naming, changing or dissolving one
  is one undo step, and is the same for everyone in a shared project. Tracks are named
  by id, so renaming or reordering tracks changes nothing, and a deleted track drops
  out of its super track when the property is read.
- Which super tracks are collapsed is each person's view of the sequence (the view
  value `timeline.super_collapsed`): not an undo step, and one editor collapsing a
  super track does not collapse it for another.

The engine keeps both: `MakeSuperTrack`, `NameSuperTrack` and `DissolveSuperTrack` set
the property, `CollapseSuperTrack` the view value, and `GetSuperTracks` reads them back
made sound, with how the tracks fold into lanes for whoever asks. The panel's actions
`timeline.super_make`, `timeline.super_collapse`, `timeline.super_rename` and
`timeline.super_dissolve` send those commands, so a script with the engine alone does
what the menus do.

## Collapsed: one lane

The lane is drawn where the super track's top track was; its other tracks have no lane.
The header shows S and the super track's name, or its tracks' names when it has none.
The lane shows its top track's pieces; where the top track has filler, the piece of the
next track that plays there, dimmer. A cut every track has runs the lane's height; a cut
only some of them have is a short tick at the lane's foot.

What is done on the lane is done to all its tracks:

- The selector, lock, mute and solo.
- The color chosen in the header's menu: every track takes it, one undo step.
- Lift, extract, add edit, splice-in and overwrite, which go by the selectors.
- A piece picked or dragged takes what is beside it on the other tracks, linked or not.
- A cut trimmed takes the cut at that place on each track that has one, whatever the
  selectors and links say. Sound joined to the sample may be cut up to half a frame from
  its picture; that counts as the same place.

The rule that every edit goes to all its tracks holds only while the super track is
collapsed. An edit names its tracks, as any edit does, and what a lane is comes from
the engine: `GetSuperTracks` gives each collapsed lane's tracks, its cuts (and those only
some of its tracks have), its pieces as drawn, what is beside each piece on its other
tracks and the cuts at one place on them, and the timeline looks those up for what it
draws and for what a click takes. `SetTrackSelector` turns a lane's selectors together,
`SetTrackColor` colors its tracks together, and a trim sent with `lanes` is the lane's trim (below). Expanded, each track is edited
alone, as tracks are: that is how one of them is changed by itself.

## A cut only some of its tracks have

A lane's cut trimmed shorter can come to a cut that only some of its tracks have: the
piece being shortened is used up on those tracks while the others have more. A
preference (`timeline.super_partial_cut`, Settings ▸ Editing) says what happens:

- **Trim that clip too** (the default): the stretch is taken out of every track of the
  lane, so the clip beyond that cut is trimmed too and the tracks keep their timing. The
  cut that was in the way goes with the stretch. One undo step.
- **Stop at it**: the trim goes as far as it can on every track alike and stops, saying
  so.

A trim that starts on a cut only some of the tracks have trims those tracks; the others
keep in step by the sync rules every ripple trim follows.

The engine decides it: a `Trim` whose `lanes` is set, with every point on a collapsed
super track at one place and one side, shortening by as much as the piece beside the cut
has on one of the tracks or more, is made as a cut of that stretch on every track of the
lane (the preference at "trim"), and answers as a trim does. Any other trim is made as
it is asked.

## Not built

- A roll past a cut only some of the tracks have stops at it, whatever the preference.
- A lane shows one row of pieces. It has no thumbnails or waveforms of the tracks under
  its top track.
- A super track inside a super track.
