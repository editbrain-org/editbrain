# Sound levels

Every sound item and every sound track has a level and a pan of its own; what you hear is the clip's gain times the track's level times the item's.

## In the timeline

Make a sound track tall enough (drag the bottom of its header) and each item shows a line across it: its level, from +24 dB at the top to silence at the bottom, 0 dB about two sevenths of the way down. Drag the line up or down to change it (Shift: finely); double-click it for 0 dB. With several items chosen and the line dragged on one of them, they all move by the same amount, as one undo step; otherwise its linked sound pieces on the other selected tracks move with it (a stereo pair's other side). Alt-drag moves it alone. An item with a level or pan of its own has it written in its corner, and its waveform grows or shrinks with its level.

The short mark at an item's bottom right (in the pan color) is its pan: drag it left or right (Shift: finely; Alt: it alone), double-click it to take its own pan away. Its role (L, R, C), or its own pan (R50) when it has one, is written before it; its own level (-6 dB) is written at its top right. A bracket joins a stereo pair's pieces.

## Clip gain

For sound recorded too quietly (or too loud), give the clip a gain of its own: right-click clips in a bin or items in the timeline (or Clip ▸ Gain…) and type a gain from -60 to +24 dB. It lifts or lowers the clip everywhere it is used, before its levels in the timeline and the mixer, so those stay near 0 dB with room to move; the clip's waveforms, in the timeline and over the source monitor, show it. 0 takes it off. A subclip follows its clip, its own gain (if any) on top. One undo step.

## Seeing quiet sound

Alt+= draws every waveform taller (up to 16 times), the timeline's and the source monitor's alike, so a quiet recording shows its shape; Alt+- shorter, Alt+0 as loud as it is. In a timeline they act on the selected sound tracks (selectors on), each as its header's T or C says: T, everything on that track together; C, the clip under the playhead alone. Each is kept with the sequence. With no sound track selected they act on every waveform, and Alt+0 then puts every waveform back, the tracks' and clips' own too. It changes how they look only, never what you hear (also the Window menu, the source's right-click Waveform menu and Settings ▸ Timeline ▸ Waveforms' magnify).

## Channels

A clip's sound tracks are mono, each with a role: right-click clips in a bin, or sound items in the timeline, for Channels: Mono, Stereo pair (L, R), 5.1 by order, or what the file says. A role sets where a piece plays by default, its track's pan moves it from there, and its own pan, when it has one, is where it plays; a stereo pair's level and pan move together.

## Muting and soloing

Click a track header's M to mute it, S to solo it: muted tracks, and the others while one of a kind is soloed, are left out of playback (and of a render, if the Output panel is set to as muted and soloed).

## In the Audio Mixer

Ctrl+Shift+A opens the [Audio Mixer](help:panel/mixer): a fader, pan and meter for each sound track, and the mix's meters and loudness. With Tracks chosen it sets the tracks; with Clips, the clip under the record playhead on each track (or the one chosen in the timeline). A fader on a selected track moves every selected track's with it; Alt moves it alone.

## Effects and buses

Sound can go through effects (inserts) at four places: a clip (its own sound, in the Inspector's Inserts, **+ Add insert**), a track (its mix, **+ Insert** on its Mixer strip in Tracks), a bus, or the master. Each offers the chain presets (Dialogue clean-up: declick, dehum, denoise, EQ), editbrain's own effects, and [audio plugins](help:task/plugins). Click an insert for its settings: the [EQ](help:panel/eq), [Noise Reduction](help:panel/noise_reduction), or [Insert settings](help:panel/insert) for any other. A chain can be saved as a preset of your own.

**Add bus** in the Mixer adds a submix: the tracks fed to it (chosen with **→ Master** at the foot of each strip) are summed through its inserts and fader into the master. A track's level and pan can also be written while playing, with its automation mode (Off, Read, Touch, Latch, Write): see the [Audio Mixer](help:panel/mixer).

## While playing

Levels and pans change as you drag, without the sound stopping. Each drag is one undo step.

## Loudness

The mix's loudness in the mixer is EBU R128: aim the integrated value (I) at your delivery's target, such as -23 LUFS for broadcast in Europe or -24 for the US, keeping the true peak (TP) under -1 dBTP.

See also [Cutting](help:task/cutting), [Rendering](help:task/rendering).
