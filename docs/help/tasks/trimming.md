# Trimming

Trimming changes where a cut falls. Choosing edit points puts editbrain in **trim mode**, as Avid's: press U or the Trim mode button in a monitor's header (or click a cut, or lasso cuts) to go in. To leave: U or the button again, Escape, a click in the timeline's timecode bar, or a step with the arrow keys. The trim you left is remembered: Alt+U brings it back. While it is on, both monitors wear a band in the trim color and show the two sides of the cut, the left one the last frame before it and the right one the first frame after it; the band of the side that plays is solid. Everything else works as ever while you are in it.

To trim: Point at an edit point in the timeline: within 8 px of a cut the pointer shows which side you would take, `]` for the end of what plays before it, `[` for the start of what plays after, and `][` for the point itself (within 2 px).

## With the mouse

- **Click a cut:** it is chosen, with the cut at the same place on every other track whose selector is on, as in Avid: the track selectors say which tracks a trim takes. Turn a track's selector off to leave it out; click a cut on a track whose selector is off and you get that cut alone. **Shift-click** another cut adds it the same way; **Ctrl-click** adds one cut alone.
- **Drag a side:** a ripple trim. That piece gets longer or shorter and what follows moves to suit.
- **Drag the point itself:** a roll. One side gets longer as the other gets shorter, and nothing moves.
- **Shift-drag:** an overwrite trim. Only that piece changes, covering what is beside it or leaving filler.
- **Ctrl+Shift-drag an item:** slip it. It stays in place and shows an earlier or later part of its source.
- **Draw a box (the lasso):** drag from an empty spot, an empty part of a track or the space above or below the tracks, across the cuts. Every edit point inside it, on every track it crosses, is chosen as a roll, ready to drag or trim with the keys (Shift at the press adds them). Click the `]` or `[` side of any of them and every chosen point switches to that side.

While you drag, the record monitor shows the frame at the point, and Escape drops the trim.

## With the keys

Press U to go into trim mode at the cut nearest the playhead on the selected tracks, chosen as a roll (U again leaves it). In trim mode the trim keys and the side keys work wherever the focus is, so you can go in from a monitor's Trim mode button and trim straight away. Then:

| Key | |
| --- | --- |
| `,` and `.` | A frame earlier, later |
| M and / | 10 frames earlier, later |

The first trim from the keys loops the record monitor round the point, playing each trim as you make it. Each press is its own undo step. Escape lets go and stops the loop. A trim that is refused, or that stops short, is said in a notice at the foot of the tracks, which stays until the selection changes. A trim stops at the end of a clip's media. A piece that already runs past its media can still be trimmed: a trim that leaves that end alone or brings it in is made, and only one that would push it further out is refused.

With items chosen instead of points, the same keys slide the items; press `[` to have them slip the items instead (and again to go back). Bars outside a chosen item's ends mean a slide, inside a slip.

## By playing, by number

- **J and L** in trim mode play the watched point's side in its own monitor, as Avid's two pictures do: the end before the cut plays on past it in the left monitor, the start after it plays in the right monitor (a roll plays the side you are watching: the one whose picture the pointer was over last, the end before the cut until then; its monitor's band is the brighter). With **Trim plays both pictures** on (Settings ▸ Timeline, or a monitor's right-click ▸ Trim shows ▸ Play both pictures), a roll plays both sides at once, the left monitor the frame the cut would leave on and the right the frame it would arrive on, and you hear the watched side. The sequence comes back to the right monitor when it stops. **K** stops it, and letting go of K trims every chosen point by how far it played, as one undo step; Esc drops it. As an Avid editor expects, hold K and tap J or L to go a frame at a time, or hold K with J or L down to go slowly: the trim is made when you let go of K.
- **As it plays, the cuts move in the timeline**: the trim is made in a preview as the monitor plays, so you see each chosen cut where it would be; nothing in the sequence changes until K. A notice at the foot of the tracks says what is playing and how many frames it has gone. If the trim can't be made (a track would go out of sync, or the chosen sides can't be trimmed together), the notice says so in place, naming the track and what to do, and stays until you change the selection or close it. A track chosen on both sides of its cut (a roll) trims together with tracks chosen on one side, as in Avid: the rolled track keeps its length, and its pieces after the cut show how far out of sync they now are.
- **Space** with edit points chosen loops round the watched point (how long before and after: Settings ▸ Timeline); Space again stops it.
- On the keypad, **+ or −, a number, then Enter** trims by that many frames; a number over 99 is a timecode (+102 is 1 second and 2 frames).

## Slip and slide

In trim mode, **double-click a clip** to slip it: its two cuts are taken on their inner sides, and the trim keys, a number typed on the keypad or a drag on either cut change which part of its source shows, where it sits. Later (to the right) brings an earlier part into view. **Double-click it again** (or hold Ctrl) to slide it instead: its cuts are taken on their outer sides, and the clip moves between its neighbors, which get longer and shorter to suit.

A lasso drawn **right to left** round a whole clip slips it too (Ctrl held as you let go: a slide), and in trim mode a clip's right-click has Slip and Slide. The monitors show four frames, left to right: the frame before the clip, the clip's first frame, its last frame, and the frame after it. Two change as you trim and two hold, and the two that hold are dimmed: slipping, the clip's own first and last frames change; sliding, the frames either side of it do. Space loops from before the clip to after it. **J and L** slip or slide it by playing: the picture you are watching plays (the pointer over it chooses; the left one until then) and K makes the trim where it stopped. Several clips in a row, with nothing between them, slip or slide as one: lasso right to left round all of them. When a trim reaches its limit, each chosen cut wears a red bracket and a notice says why.

## Taking sides

After a lasso or U every point is a roll. To take sides without clicking each one:

| Key | |
| --- | --- |
| P | Every chosen point to the end before it (Avid's A side) |
| `]` | Every chosen point to the start after it (Avid's B side) |
| `[` | Every chosen point to both sides, a roll |

With nothing chosen, each takes the cut nearest the playhead on the selected tracks on that side, so one key gets you from the playhead to a ripple trim.

Ctrl-click a side of one chosen point to change only that point (and its linked pieces' points), leaving the others as they are: a picture end before a cut with its sound's start after it, for instance.

Trimmed together, points on different sides move opposite ways so every track keeps the same length (an asymmetric trim): with the picture's end before the cut and the sound's start after it, a frame later runs the picture a frame on and starts the sound a frame earlier. The watched point (or the one you drag) moves the way the key or the mouse says.

## The watched point

With several points chosen, one is watched: drawn brightest, it is the cut the loop plays round. It is the point you clicked last; click a chosen point to watch it. Double-click one to keep it alone.

Turn a track's selector on while points are chosen and that track's cut at the watched point joins them on the same side; turn it off and it leaves.

With points chosen, A and S take them to the previous or next cut on the same tracks and sides, the playhead with them.

## What the monitors show

In trim mode both monitors wear the trim band, and each monitor's header has **Trim shows** (Shift+U goes round it; also Settings ▸ Timeline):

- **Both sides:** the source monitor shows the last frame before the watched cut, the record monitor the first frame after it, as Avid's trim mode does. Each monitor's tab says Trim, which side it shows and how many frames that side has been trimmed (+12). Click the source picture to take the end before every chosen point, the record picture for the start after (Ctrl-click: the watched point only); double-click either for a roll. When you let go, the source monitor's clip comes back where it was.
- **This side:** the record monitor shows the frame being trimmed as you drag; the source monitor keeps its clip, ready to cut in.
- **Off:** neither monitor changes.

## Trim selections, remembered

The points you trim with are remembered with the sequence, by the clips either side of each, so they are found again even after cuts made earlier in the sequence.

- **Alt+U** chooses the last trim selection you let go, on its sides, and parks the playhead on it. Press it again for the one before, back through the last eight. (A single cut clicked and let go is not kept.)
- **Shift+Alt+1 to 9** keeps the chosen points as a numbered trim selection; **Alt+1 to 9** calls it up. If some of its cuts are gone, the rest are chosen and the status line says which.
- The right-click on a chosen point, and the timeline tab's Timeline commands ▸ Trim selections, list them by where they are and what they hold, and name or forget them.

See also [Cutting](help:task/cutting), [The timeline](help:panel/timeline).
