# Sync and multicam

Two different things, each with its own menu:

- **Sync** puts sound to picture: a clip of picture and the sound recorded apart from it become one synced clip (Clip ▸ Sync, or a bin's right-click ▸ Sync).
- **Multicam** ties clips of picture together in time: a take's cameras become one multicam clip, each camera an angle, to cut between (Clip ▸ Multicam, or a bin's right-click ▸ Multicam).

Nothing is written to any of your files: each is one undo step in the project.

## Making a multicam clip

Choose the clips of a take in a bin (two or more), then **Clip ▸ Multicam** (or right-click ▸ Multicam):

- **By waveform** lines them up by matching their sound. Each clip needs sound. Their sound is read and matched in the background (the activity indicator, at the right of the status bar, says so; the first time a clip's sound is read can take a minute on shared storage), and the multicam clip appears when that is done. If a clip's sound can't be placed for sure (a few seconds of sound, or a sound that repeats), nothing is made and a box names the clip and says why.
- **By timecode** lines them up by their timecode: the same timecode is the same moment in each.
- **By in marks** lines them up by each clip's mark in (a clap, a flash). **By out marks** uses each clip's mark out (a tail slate).

Each chosen clip with picture is an angle of its own, named after it, in the order chosen; a chosen clip of sound alone (the recorder) is an angle too, after them. The multicam clip appears in the bin right after the first clip, named for what the clips' names share with (mc) after it, and the bin says what it is (MC and how many angles: on its frame, and in the Tracks column), with its first angle's picture. It has every sound track any of its angles has. Its right-click is a clip's (color, notes, its bin frame, stacks, rename, delete), less what needs a file of its own. Double-click it to load it in the source monitor like any clip; cut it into a sequence, then **Sequence ▸ Multicam ▸ Multicam grid** to switch between its cameras. A switch changes the tracks whose selectors are on in the timeline: with all of them on, the sound follows the picture; turn a sound track's selector off and a switch leaves its sound alone. Every multicam piece has a band along its top in its angle's color, sound pieces too; where a sound piece plays another angle than the picture over it, a line in the picture's angle color runs under its own band for as long as it does, with a small square where that begins, so sound that does not match its picture is seen at once. With a multicam in the source monitor, each source track's button has a stripe in the color of the angle it cuts in, and the monitor's **Sound** list chooses the sound's angle apart from the picture's before cutting in (see [the monitors](help:panel/monitor)).

Making another multicam of the same clips, lined up another way, moves them in the first too: where a clip sits against the others is kept once, for every use of it.

## Syncing sound to picture

Choose the clips with picture and the clips of sound alone recorded with them (one take, or a day of them), then **Clip ▸ Sync** (or right-click ▸ Sync):

- **By waveform** matches each picture clip's own sound to the recorder's, and makes a synced clip of each picture and the sound that runs with it. It works in the background, as Multicam ▸ By waveform does.
- **By timecode** does the same by their timecode (a recorder's by the time its file says it started), in the background too.
- **By marks** and **Sync mode** are by hand: see Syncing by hand below.

Each synced clip appears beside its picture's in the bin. A picture clip with no sound running with it is named and left. Two cameras are not picture and sound: for those, Clip ▸ Multicam.

## The Sync panel

For a whole shoot at once: put its clips on one clock, so every camera and recorder lines up, then make multicam clips of them (Clip ▸ Sync ▸ Sync panel…, Window ▸ Other panels ▸ Sync, or a bin's right-click ▸ Sync ▸ Sync panel…). Each step is one undo step.

## What it works on

The clips you chose. From a bin: choose the clips of a take (or a day), right-click ▸ Sync ▸ **Sync panel…**. In the panel at any time: choose clips in a bin, or whole bins in the Bins panel, and press **Use the chosen clips**. With none chosen, a small project's every clip is listed (200 or fewer); a bigger one lists nothing and says how to choose, and a step asks before it takes them all.

## All in one: Sync by waveform and group

The panel's **Sync by waveform and group** button takes the clips chosen in its table (else all it lists) and does the four steps below in one: each clip is looked at, given its device and role, lined up by matching its waveform to the others', and those that overlap are made into multicam clips. One undo step takes it all back. The table then says how each was placed, and why any was left. Here an angle is a device: clips with nothing to tell their cameras apart but a shared folder are one angle (for a multicam of chosen clips, each its own angle, use Clip ▸ Multicam).

## The four steps

1. **Check the clips** reads each clip's timecode, camera identity (serial, reel, make and model, folder) and sound, and lists what needs your eye on the left: a camera whose timecode runs on while it was stopped (record-run), drop-frame mixed with non-drop, sound at 44.1 kHz, a silent or clipped channel, timecode heard on a sound channel (LTC), clips with nothing to say which camera they came from. Each says what will be done about it, or what to do. Nothing changes. It looks at a clip at a time (about half a second each on shared storage), says how far it is, and **Cancel** stops it; editbrain stays usable meanwhile.
2. **Apply devices and roles** makes a device for each camera and recorder the check found and gives each clip its device and a role: the recorder's sound as the reference, a camera's sound as scratch, a clip that already has its sound (an interview) left alone.
3. **Sync by sound** places every clip on the clock by matching its sound to the recorder's (or the loudest, longest source), around what trusted timecode says, and measures any drift over the clip. A match that fits two places equally (looping music) is flagged and left, never guessed. It takes a few seconds.
4. **Make the group** clusters the synced clips into multicam clips, one for each stretch of shooting, each listed in the bin right after its first camera's first clip. Cut one into a sequence, then **Sequence ▸ Multicam ▸ Multicam grid** to switch between its cameras.

## The table

In take order: scene, setup and take as a slate reads them, then the name, so a take's cameras and its sound sit one after another; click a column's header to sort by it instead. Each clip, where it starts on the clock (time of day when the clock is one), its drift in parts per million, how sure the match is, and how it was placed (by sound, by timecode, by hand), or why it was left. Choose one to:

- **Slip…** move it by hand, in frames; every use of it follows, and it is locked.
- **Lock** keep it where it is when you sync again; **Let go** frees it.
- **Undo the last step** takes back the last step, as Edit ▸ Undo does.

## Syncing by hand

**Sync by marks:** mark in at the sync point (the clapper closing, a word) on a picture clip and on its sound clip, choose both in a bin, then right-click ▸ Sync ▸ **By marks** (or Clip ▸ Sync ▸ By marks). A synced clip appears beside the picture's in its bin. Two clips with picture are refused: which would be the sound is not for guessing (for two cameras, Clip ▸ Multicam ▸ By in marks).

**Sync mode**, for one clip after another by eye and ear (**Sync mode…** here, Clip ▸ Sync ▸ Sync mode, or a bin's right-click). A bar across the timeline says the next step:

1. **Double-click a clip with picture** in a bin: all of it goes into the timeline, end to end, whatever its marks, with its own sound on the first sound tracks as scratch, to hear against the recorder's.
2. **Mark in** on the record monitor at the picture's sync point.
3. **Double-click the sound clip**: it opens in the source monitor. Mark in at its sync point and **double-click it again**: it drops into the timeline below the scratch, the two marks lined up, as much of it as fits under the picture.
4. **Slip** the sound until it is right: **,** and **.** move it a frame earlier or later, **Shift+,** and **Shift+.** a quarter of a frame.
5. **Enter** makes the synced clip, beside the picture's in its bin, and clears the timeline for the next. **Esc** clears it without making one.

Turn Sync mode off the same way, or with the bar's button: the record monitor gets its cut back.

A synced clip plays the camera's picture with the recorder's sound as A1 on, and the camera's own sound after them as scratch tracks, which come into a cut turned off (Turn on in the timeline, or choose which tracks play with a bin's right-click ▸ Clip ▸ **Sound tracks that play…**). Both clips are put on the clock by hand and locked, so syncing by sound later leaves them be.
