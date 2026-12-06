# Particles

Snow, rain, sparks, embers, lights, dust and muzzle flashes over a shot, and looks that move with the music. A particle clip plays no file: the engine works its particles out at every frame from the clip's settings, so playing, scrubbing and rendering always show the same picture.

## Adding particles to a shot

1. Park the record monitor on the shot, where the particles should start.
2. Choose **Bin ▸ New ▸ Particles…** and pick a look: **Snow**, **Rain**, **Sparks**, **Embers**, **Lights**, **Dust**, **Muzzle flash**, or one of the music looks (below).

A particle clip of 10 seconds is made in the bin used last and cut in at the playhead above the cut, like a title, as one undo step. The Particles panel opens on it (also **Window ▸ Tools ▸ Particles**, or **Particles** on the tool strip). The panel edits the particle clip under the record monitor's playhead; each change is one undo step on the clip, and every place the clip is cut in shows it.

## Changing the look

- **Look** starts it again as another look, keeping where the particles come from.
- **From** says where they are born: the whole frame, above the frame (falling in), below it (rising), a point (**At**, across and down as parts of the frame), a line, or a tracked point (below).
- **Amount** (particles a second), **Life** (seconds), **Speed** and **Size**, **Direction** (degrees: 0 right, 90 up) and **Spread**, **Gravity** (less than 0 floats up), **Wind** and **Opacity** set how many there are and how they move.
- **Colors** run from a particle's birth to its death. **Dots** or **Streaks** (drawn along the way they move: rain, sparks). **Glowing** adds them to the picture like light; off, they are laid over it (snow, dust).
- **Sprite** draws each particle as a picture: built-in ones, a PNG of your own or a short clip's frames.
- **Change seed** throws them again: the same look, other particles.
- **Fire on this frame** gives a burst on the frame shown (a muzzle flash, a hit).

To keep a look for other particle clips, right-click **Look** ▸ **Save as a look…**: it is listed after the built-in ones with ★. The full list of settings, **Simulated** particles (a floor they bounce on, pushing each other apart) and **Performing** (recording your moves of the controls as the clip plays) are in [The Particles panel](help:panel/particles).

## Following the sound

1. Cut the music or sound in under the particle clip. The particle clip must be in the record monitor's sequence.
2. In the panel's Sound part, choose what to listen to: **The mix as heard** (mutes and solos counting) or **Every track**.
3. Press **Listen**. The sound under the clip is worked out frame by frame (its loudness, bass, mids, highs, beats and bands) and kept on the clip; the panel then says how many frames and beats it found.
4. Set how the look follows it: **Loudness** (how much the particles' opacity follows it), **Bass** (how much their size swells with it), **On each beat** (particles thrown at once on every beat).

The music looks are drawn from the sound outright: **Burst** (thrown out from the middle on each beat), **Ring** (the spectrum round a circle), **Flow** (glowing ribbons swaying with the mids) and **Drift** (a deep field flying past, the loudness its speed). Choose one as the **Look**, then **Listen**.

What was heard is kept on the clip, so a render matches the monitor. Listen again after changing the sound.

## Attaching particles to something that moves

1. Track a point in the shot under the particle clip: see [Tracking](help:task/tracking). Name it there, so it is easy to find.
2. Back in the Particles panel, set **From** to **A tracked point** and choose it in **Point**.

Particles are then born where that point was at each moment, so sparks fly off a grinder's wheel as it moves. With no point tracked in the shot under it, the list says so.

To put the whole particle picture on a tracked plane instead (a screen, a wall), choose the plane in the Tracking panel and press **Pin a picture to it**.

## Rendering

A particle clip needs nothing done before a render: it renders as it plays. See [Rendering](help:task/rendering) for the Output panel, and for rendering a stretch of the timeline where the render bar says it may drop frames (**Sequence ▸ Render**).

**Bake to media…** in the panel writes the particle clip out as media at the sequence's size and rate (the clip must be cut into the record monitor's sequence):

- **ProRes 4444 with its alpha:** one file, brought straight into the project's library, which then takes the particle clip's place in the cut (a glowing look keeps the Add blend), as one undo step.
- **DNxHR with a DNxHR matte:** two files in the output folder, for another editor: the picture over black, and its matte, with the recipe beside them as `<name>.recipe.json`.

The baked clip goes in the bin **Baked**, and its recipe (every setting, its seed and performance) is kept on the clip, so it can be baked again the same.
