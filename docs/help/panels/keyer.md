# The Keyer panel

A tool shown over the bins (Window ▸ Other panels ▸ Keyer, Effects ▸ Keyer, or **Open in the Keyer** on a key's row in the Inspector): the key of the picture under the record monitor's playhead, or of the item chosen in the timeline. A key takes part of the picture away by its color, its brightness, or how it differs from a clean plate. It is a source of the item's mask, so it combines with shapes and automatic masks: see [Masks](help:task/masks).

With no key yet, add one: **Add a chroma key** (a green or blue screen: its color is picked from the picture's edges by itself, and a despill comes with it), **Add a luma key** or **Add a difference key**.

Across the top, **Chroma**, **Luma** or **Difference**, and **On** (off, the key takes no part). In the header, the matte view: **Picture** as it lands, **Matte** the item's matte in black and white, **Over** what the key takes away tinted red. The monitor's only: renders and stills are as they land.

- **Key color** (chroma): **Pick**, then click the screen on the record monitor or drag a box over it: its average becomes the key color. It reads the picture before the key and the despill, so picking again later still sees the screen. Esc stops.
- **Tolerance:** how far from the key color a pixel can be and still go, as a share of the key color's own strength. **Softness:** how wide the edge between gone and kept is. A pixel that is half subject and half screen keys to half: soft edges, hair and motion blur stay in between.
- **Saturation** and **Brightness** (paired sliders): only pixels inside both can go (a luma key keeps the brightness band). **Clip:** the matte's black and white points, tidying gray noise.
- **Clean plate** (difference): **Use this frame** takes the item's picture as the record monitor shows it now; the key keeps what has changed from it, compared in **Color** or **Brightness**. The camera must not move between them, and take it again if the item's correction changes. It is kept in the library beside the media.
- **Refine:** **Shrink/grow** the matte by pixels of the picture, **Blur** its edge, **Gamma** its grays.
- **Spill** (chroma): **Despill** takes the screen's color out of the edges and the spill on the subject, holding its channel to the **Average** of the other two, or (**Clamp**) the larger of them, by **Amount**. It is one of the item's effects, so it shows in the Inspector's Effects too.
- **Around the key:** **Add a garbage matte** puts a rectangle before the key that the key is kept inside (lights and stands outside it go); **Add a holdout** puts an ellipse after it that is kept whatever the key says. Both open the mask tools on the record monitor to place them.

Each setting has its keyframe buttons, as the Inspector's have.
