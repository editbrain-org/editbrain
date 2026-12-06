# Speed changes

An item in the timeline can play faster, slower, backwards or held on one frame. The change is the item's own: the clip is untouched, and the same clip can play at another speed elsewhere.

## Speed…

Choose pieces in the timeline (or park the record monitor on a picture) and choose **Speed…** from the clip's right-click Speed submenu or Clip ▸ Speed:

- **Speed:** in percent, or 25%, 50%, 75% or 200% at a click. **Backwards** plays the same frames the other way round.
- **What stays the same:** **the item's length** (the usual: more or less of the clip plays, nothing else moves) or **what plays** (the same stretch of the clip, so the item grows or shrinks; **Move what follows** moves the rest of its track with its end, else it overwrites what follows as it grows and leaves filler as it shrinks).
- **Frames between the clip's:** at 50% every other frame falls between two of the clip's. **Nearest frame** shows each again; **Blended** mixes the two either side; **Optical flow** makes a new frame by following the motion (**Optical flow, large motion** for fast movement). Optical flow is rendered: made in the background as renders are (waiting while anything plays; with background rendering off, when you render over it), the render bar striped over the item meanwhile and green once it is made, the activity at the foot of the window saying how many are left. Until it is made the nearest frame plays. Forwards, backwards and under a transition alike, and the timeline played either way (J, L) plays the made frames. The made frames are kept with the renders, claimed by the sequence like them. It needs its tools set up once (scripts/flow_setup.sh, about 3 GB with PyTorch). Blended frames, under a transition, are the nearest frame.
- **Sound:** at a speed a sound item is **left out** (silent, drawn striped) unless set to **Varispeed** (as tape: slower is lower) or **Pitch kept** (time stretched; best between 75% and 150%).
- **Remove speed effect** takes the change off.

A speed that would run an item past the end (or start) of its media is refused, and nothing changes. Every change is one undo step.

## On the timeline

A retimed item says its speed beside its name: **50%**, **← 100%** backwards, **Freeze**. Its filmstrip shows the frames that really play, and its trims move through the clip at its speed.

## Slow motion from high-frame-rate footage

A file shot at a high rate for slow motion (48, 100, 119.88 or 120 fps) comes in at its own rate, every frame kept. In a sequence it plays at its real speed; **Play every frame** (the clip's right-click Speed submenu, Clip ▸ Speed, or the button in the Speed box) slows it so every frame plays once: a 119.88 fps clip in a 23.976 sequence at 20%. That is true slow motion, with no frames made.

## Variable speed (ramps)

**Add a speed keyframe** (the clip's right-click Speed submenu, or Clip ▸ Speed) puts a speed keyframe at the playhead, at the speed the item plays there. Open the keyframe drawer (Alt+K): its **Speed** line shapes the ramp like any other line. Drag a key up or down for its speed (1% to 10000%), Ctrl+click the line for another, and choose how it moves (linear, hold, smooth). The speed changes smoothly between keys, and the item keeps its length. The keys sit on the clip's pictures, so trimming or moving the item keeps the ramp on the same moment. The item is labeled with the ramp's range ("Ramp 100–40%"). A ramp goes forwards; backwards and freezes are constant speeds. Its sound is left out, follows it as varispeed (lower as it slows), or keeps its pitch along it (**Pitch kept**). Setting a constant speed (Speed…, Remove speed effect) takes the ramp off.

## Freeze frame

**Freeze frame…** holds the frame at the record playhead (the top picture track that is on, or the item chosen) for a length you type, 2 seconds the first time, cut in at the playhead over what follows or spliced in. A freeze is silent.

## Fit to fill

With an in and an out on both monitors and the two lengths different, **Fit to fill** (beside Splice-in and Overwrite) overwrites the source's marked stretch into the record's at the speed that fits: 3:00 of the source into 4:06 plays at 70.75%. Its sound is left out, as at any speed; set Varispeed on it after to hear it.

## The rate stretch tool

On the timeline's tools, **Rate stretch**: drag an item's end and its speed changes so the same stretch of the clip plays in the new length. What follows moves with the end. The tip says the speed and how much of the clip plays.

## The Inspector

The Inspector's **Speed** section shows the chosen item's speed, Backwards, Frames and Sound, set there as in the Speed box (keeping the item's length).

None of these has a key of its own; give them keys in the Keyboard panel.
