# Color

Every clip's picture is converted from what it was recorded as to the sequence's color, the monitors and renders alike. That is Rec. 709 unless the sequence is set to HDR (see HDR sequences, below). A clip of ordinary video (Rec. 709) is shown just as it was recorded.

## What a clip was recorded as

Ingest reads it from the file: its color tags (Rec. 709, Rec. 2020, HLG, PQ), and the camera's own record of shooting in log, where there is one (a Sony clip's XML beside it, or a tag naming the curve). In a Rec. 709 sequence, HDR (HLG, PQ) and log pictures are tone mapped into Rec. 709, and wider colors brought inside it. A camera's log curve is only taken from what the file says, never from the camera's name alone: the same camera records Rec. 709 too.

The bin's **Recorded as** column says what each clip plays as; "(set)" marks one set by hand. Right-click the column titles to show it.

## Setting it

Choose clips in a bin and use **Clip ▸ Input color ▸ Input color…** (or right-click an item in the timeline: Input color… sets its clip, every use of it). The box says what the file says, and offers:

- **Automatic:** what the file says.
- **A color space:** Rec. 709, Rec. 2020, HLG, PQ and the cameras' log curves (Sony S-Log3, Panasonic V-Log, Canon Log 2 and 3, ARRI LogC3 and LogC4, Apple Log, DJI D-Log, Fujifilm F-Log and F-Log2, RED Log3G10, Blackmagic Design Film Gen 5). Also ACES's own, for files made in them: ACES2065-1 and ACEScg (linear), ACEScct and ACEScc.
- **A LUT file** (.cube or .3dl), taking the camera's code values to Rec. 709: Choose a LUT file… copies it into the clip's library, so the project keeps it wherever the media goes. A LUT copied in before is in the list. **The LUT gives** says what picture it makes: Rec. 709, as most camera LUTs do, or ACEScct, which an ACES project takes as it is. The answer is kept with the LUT.

It is one undo step, and a subclip follows its clip.

## Correcting

The Color panel (the tool strip's **Color**) corrects the picture under the record monitor's playhead: lift, gamma, gain and offset wheels, contrast, saturation, temperature and tint, a look LUT, bypass. A correction belongs to one use of a clip, or to a whole track for everything on it (after each item's own); Copy to other uses gives the clip's other uses the same. Every drag is one undo step, and works while playing. The Scopes panel measures the corrected picture: waveform, RGB parade, vectorscope and histogram. Ctrl+Shift+C puts both beside the record monitor in the Color layout, and takes you back.

Corrections come after the conversion from what the clip was recorded as, so they work on Rec. 709 pictures whatever the camera, and renders show them as the monitors do.

See also [The Color panel](help:panel/colour), [The Scopes panel](help:panel/scopes), [Bringing in media](help:task/ingesting), [A bin](help:panel/bin).

## HDR sequences

**Sequence ▸ Sequence settings…** has a Color choice: Rec. 709, or HDR as Rec. 2100 PQ or Rec. 2100 HLG. A new sequence asks the same. In an HDR sequence:

- HDR footage keeps its full range; nothing is tone mapped on the way in.
- Ordinary footage, titles and graphics sit at the standard white for HDR, 203 cd/m².
- On an ordinary screen the monitors show the picture tone mapped, and the record monitor says **Tone mapped** under its picture. The Scopes panel measures the real picture, its levels named in cd/m².
- A render through a 10-bit preset (ProRes, DNxHR HQX, H.265 10-bit) is an HDR file, tagged so players know. A render through an 8-bit preset, and an exported frame, is the tone-mapped picture as Rec. 709.

Blend in linear light does not apply in an HDR sequence. HDR is checked by measurement; to judge it by eye needs an HDR screen fed from a rendered file.

## Working in ACES

**Settings ▸ Project ▸ Color management** is Off, or ACES. It is the project's setting, the same for everyone working in it, and turning it on asks first. With ACES on, in every sequence of the project:

- Each picture is taken into ACES (ACEScct) from what it was recorded as: a camera's log by its own curve and primaries, linear and ACES files as they are. So what a clip was recorded as matters more: a log clip set right keeps the whole range its camera caught.
- What was made for a screen (Rec. 709 and sRGB footage, titles, colors, graphics) goes in so that it is shown again as it was. A screen's brightest saturated colors, a full green with no blue say, are outside what ACES shows and come back a little duller.
- The monitors, exported frames and renders show the picture through the ACES output transform, as Rec. 709.
- Dissolves, opacity and blend modes are worked out as scene light, always: half of a bright picture over a dark one is brighter than with ACES off. Blend in linear light is not offered.
- Corrections act on ACEScct's values, so a correction made with ACES off looks different with it on.
- Timeline renders made with ACES off are not used; they are made again.
- A sub-master is made as DNxHR 444 holding ACEScct, so it plays through the same output transform as what it was made from. Sub-masters made with ACES off say out of date.
- The Output panel's **DNxHR 444 ACEScct** preset writes the picture as it is worked on, with no output transform: plates for effects and color. It is refused with ACES off.
- The scopes measure the picture as the monitors show it; see [The Scopes panel](help:panel/scopes) for the working values.

Nothing in a sequence is rewritten. Turning it off, or Undo, gives back what was there.

## Many clips at once

- **Clip ▸ Input color ▸ Camera LUTs back to Automatic…** lists the clips set to a camera LUT: those chosen in the bin in front, else every clip in the project. The ones whose file names a log curve are ticked, and OK sets them back to Automatic. The rest name no curve, so Automatic would take them as Rec. 709: they are listed by camera, and **Set color space…** gives the ticked ones a space, that maker's log curves first. The LUT files stay in the library. The whole box is one undo step.
- **Clip ▸ Input color ▸ Clips with no named color…** lists the clips whose file names no log or HDR curve and that have nothing set, by camera, to be given a color space the same way. They play as Rec. 709 until told.

In an ACES project, a clip set to a camera LUT says **highlights clipped** in the bin's Recorded as column: its picture comes in as the LUT's Rec. 709, without what the LUT clipped. Automatic, or its camera's color space, keeps them.

## A viewing LUT, and a show's look

**Settings ▸ Project ▸ Viewing LUT** is a LUT the monitors show every sequence through, and nothing else does: renders, sub-masters, exported frames and the scopes never have it. Choose a LUT file… copies one into the project's own library and asks what picture it was made for. One made for Rec. 709 takes the picture as a screen shows it (after the output transform in an ACES project); one made for ACEScct takes an ACES project's picture in place of the output transform, and cannot be used with ACES off. It is the project's setting, the same for everyone in it.

**Effects ▸ Color ▸ Viewing LUT on or off** (Ctrl+Shift+L) turns it off and on for this machine's monitors without unsetting it.

A look that should be in what goes out is not a viewing LUT: put it on an adjustment layer over the cut, as that layer's **Look** in the Color panel. See [The Color panel](help:panel/colour).
