# Stabilizing

Stabilizing steadies a handheld shot in the cut. It is quick and stays live: nothing is rendered or replaced, and the shot can be turned back to as it was at any time.

## Analyzing

Choose the picture item (in the timeline, or park the record monitor on it). In the Inspector's **Stabilize** section, pick the **Motion** (**Move, turn and scale** suits most handheld shots; **Move** is for a camera that only slid) and press **Analyze** (also Effects ▸ Stabilize, or Picture ▸ Stabilize in the item's right-click). The analysis runs in the background over the item's frames and a few either side, waiting while you play; a banner shows how far it has got, with **Stop**. When it finishes the shot plays steadied.

The analysis is kept on the clip as a track, so it survives trims and reopening, and the Tracking panel can use it like any plane track: to pin something to the shot or make a mask follow the camera. If a trim later wants frames that weren't analyzed, press **Analyze again**.

## The settings

- **Stabilize On**: off shows the shot as it was, for before and after. The analysis is kept.
- **Mode**: **Smooth** keeps the camera's own move (a pan, a walk) and takes out the shake; **Lock** holds the shot still, as if on a tripod (it needs more zoom).
- **Smoothness**: how many frames the camera's path is smoothed over (30 to start). More is steadier and needs more zoom.
- **Strength**: how much of the correction is used. It has keyframe buttons, so a shot can be steadied only where it shakes.
- **Framing**: **Crop** zooms in just enough to hide the edges the correction leaves (the zoom it uses is shown); **None** shows them.
- **Most zoom**: the most Crop may zoom in (110% to start). When the steadiest framing needs more, a banner says how much and on how many frames edges show: raise Most zoom, lower Strength or Smoothness, or choose None.

Your own Position, Scale and Rotation still work on top of stabilizing. Masks and paint stay on the picture as it is shown.

## In the timeline

A stabilized item's name says **Stabilized**, and a thin strip along its foot shows how sure the analysis was: red where it dropped (a hand across the lens, a whip pan). Look at those frames; lowering Strength there, with keyframes, often helps.
