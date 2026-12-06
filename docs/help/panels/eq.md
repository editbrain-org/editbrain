# EQ

An EQ insert's settings (Edit on an EQ insert in the Mixer's strips or the Inspector). It shows the insert Edit last opened it on.

- **The curve:** the EQ's response, from 20 Hz to 20 kHz, ±24 dB, drawn from its settings as the engine works it out, over the spectrum of what goes into it as it plays (gray) and what comes out (green). Each band that is on has a handle: drag it across for its frequency, up and down for its gain (a pass, notch or band-pass band has no gain), and roll the wheel over it for its Q. A drag is one undo step, heard as you go.
- **The bands** (below the curve): each band's on switch, its type (click it: peaking, low shelf, high shelf, low pass, high pass, notch, band pass), frequency, gain and Q, typed in or dragged. The parametric EQ starts with a high pass at 30 Hz and a low pass at 18 kHz off, a low shelf at 100 Hz, four peaking bands (250 Hz, 700 Hz, 2 kHz, 5 kHz) and a high shelf at 10 kHz, all flat.
- **Output:** a trim after the bands, ±30 dB.
- **On** (the bar): bypass it to hear the sound without it.

An EQ has no latency. Its settings can have keyframes (an insert's settings on the keyframe drawer, "insert.<id>.b3.gain"), followed sample by sample with no zipper noise. Its ⋯ menu has On, Compare (A and B), Save the chain as a preset, and Remove insert.
