# Tracking

Tracking follows something in a shot from frame to frame: a **point** (a corner, a mark, an eye) or a **plane** (a screen, a sign, a wall, followed in perspective). A track belongs to the shot's clip and is kept on the file's own frames, so every cut of the shot has it on the right frames, and a mask, paint, particles or another picture can ride it.

## Tracking a point

1. Stop on the shot, in either monitor, on a frame where the thing to follow is clear. On the record monitor the shot is the clip on the highest picture track there that plays a file, so a title or particle clip over it doesn't get in the way.
2. Open the Tracking panel: **Window ▸ Tools ▸ Tracking**, or **Tracking** on the tool strip.
3. Press **Add a point**, then click the picture where the point goes. It shows its **pattern box** (solid: what is followed) and its **search box** (dashed: how far it may move from one frame to the next).
4. Set **Pattern** and **Search** if the defaults don't suit: a bigger pattern holds on to plain or blurred subjects, a bigger search keeps up with fast movement.
5. Press **Track forward** to follow it to the end of the shot on this monitor, and **Track back** to its start. **◀ 1 frame** and **1 frame ▶** track one frame and step there.

Tracking runs in the background and is held while a monitor plays; the line under the buttons says how far it has got. **Stop** keeps what it found so far. What it finds goes into the point as one undo step.

## Tracking a plane

1. Press **Add a plane**, then click its four corners on the picture, top left first, going round.
2. Press **Track forward** or **Track back**, from a frame the plane is on. Features inside the plane are followed frame by frame, and those that disagree (a hand passing over) are left out.

## Checking a track

- **The trail** on the picture shows where the chosen point was over the frames before.
- **The graph** in the panel is the tracker's confidence for the chosen point across the shot: green where the pattern matched well, amber where it barely did. Look at the amber frames first; a click on the graph goes to a frame.
- **The list** names the shot's points and planes and how much of each is tracked. Double-click one to name it; a name is what the other panels list it by.

## Correcting it

- **Where it slipped,** go to that frame and drag the point to where it should be: what was tracked after that frame is tracked again from there.
- **Where the subject turned or changed,** press **Pattern from this frame**: the next tracking follows the pattern as it looks there.
- **Where the point is hidden** (a hand passes over it), turn on **Track from elsewhere** and click a stand-in close by, on something that moves with it: tracking follows the stand-in and keeps the point at the same distance from it.
- **Where the pattern tracker stops** (motion blur, a change of light, something passing in front), turn on **Learned tracker** before tracking: a learned model, on this machine, looks at the whole range at once. It is set up once; until then it says so and tracks nothing. See [The Tracking panel](help:panel/tracking).

Delete takes the chosen point or plane off (not while tracking: press **Stop** first).

## Using a track

- **A mask shape.** In the Inspector's **Mask** section, choose the shape and set its **Follows** to the point or plane: from the frame it was chosen at, a point moves the shape and a plane corner-pins it. The shape's own keyframes ride on top. A garbage matte, a holdout and a Color panel **Window** are shapes too, so they follow the same way. See [Masks](help:task/masks).
- **Paint.** In the Inspector's **Paint** section, set a stroke's or a group's **Follows**: a clean-up stays on what it was painted over. See [Painting](help:task/paint).
- **Particles.** In the Particles panel, set **From** to **A tracked point** and choose the point: particles are born where the point was at each moment. See [Particles](help:task/particles).
- **A picture on a plane.** Cut the picture (a clip, a title, particles) onto a track above the shot, choose the plane in the Tracking panel and press **Pin a picture to it**. The picture's corners are keyframed to the plane's, frame by frame, as one undo step; they are ordinary keyframes on the item afterwards. The plane must be tracked over the frames the picture covers.
- **Steadying the shot.** Stabilizing makes its own analysis; there is no point to place. See [Stabilizing](help:task/stabilize). Its analysis is kept on the clip as a track, which the uses above can follow like any plane.

A mask or a stroke lists the tracks of its own item's clip; particles list the points of the shot under the particle clip.

## More in the panel

**Make inside the plane…** has a model repaint a tracked plane (a service, its price said first), and **Solve the camera** works out the shot's camera in 3D. Both are in [The Tracking panel](help:panel/tracking).
