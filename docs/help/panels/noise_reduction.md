# Noise Reduction

A noise reducer insert's settings (Edit on a DeNoise insert in the Mixer's strips or the Inspector). It shows the insert Edit last opened it on.

- **Reduction:** how far the noise is turned down, at most (0 to 40 dB; 12 to start).
- **Threshold:** how far above the noise a sound must be to be kept whole (0 to 20 dB): higher takes more noise and some quiet sound with it.
- **Smoothing:** how slowly the reduction lets go (0 to 100%): more is steadier, with less of the "musical" twitter noise reduction can leave.
- **Noise floor:** **Tracked** follows the noise as it goes, with nothing to set up; **Learned** uses a floor measured from room tone. To learn one, mark In and Out round a second or more of noise alone (a pause, room tone) in the sequence and press **Learn from the marks**: the floor is kept with the insert, and it switches to Learned. A learned floor works from the first moment and takes more of steady noise (hiss, a fan). A bus's noise reducer tracks only: a bus has no one sound to learn from.
- **Listen to:** **What's removed** plays what is being taken away, not what is kept: set the threshold so it is all noise and no voice, then go back to **Output**.
- **The spectrum:** what goes in (gray) and what comes out (green), as it plays.

The noise reducer has 2048 samples of latency, made up by reading ahead: it never puts the sound out of step with the picture. Best on a clip (each take has its own noise), put on in the Inspector.
