# The Scopes panel

The record monitor's picture measured, as it plays and as you correct it: one, two or four scopes. Right-click a scope to choose which it is, or how many show.

- **Waveform:** the picture's brightness, left to right as in the picture, from black (0) to white (100); below 0 and above 100 are shown to -10 and 110, where they are clipped on output.
- **RGB parade:** the waveform of red, green and blue side by side, for balance: a neutral gray lines all three up.
- **Vectorscope:** the picture's color, by hue round the circle and saturation out from the center; the boxes are the 75% and 100% color bar targets, and the line up and to the left is where skin tones fall.
- **Histogram:** how much of the picture is at each level, in red, green and blue.

In an HDR sequence the scopes measure the picture as it is, not as an ordinary screen shows it tone mapped, and the levels down the left are the light each stands for, in cd/m² (203 is the white of ordinary footage and titles).

In an ACES project the scopes measure the picture as the monitors show it, through the output transform. Right-click a scope ▸ **Measure** ▸ **The working values (ACEScct)** measures what corrections act on instead: an 18% gray then sits near 41, and white near 56.

Hidden behind another tab, or while a divider is dragged, the scopes stop. They follow the picture's own rate while playing.

See [The Color panel](help:panel/colour).
