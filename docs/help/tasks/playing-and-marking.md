# Playing and marking

The keys act on the active monitor, the one whose bar is lit: click a monitor to make it active, or use Ctrl+Alt+S (source) and Ctrl+Alt+R (record). The timeline makes the record monitor active.

## Playing

| Key | |
| --- | --- |
| L | Play forward; again for faster (2x, 4x, 8x) |
| J | Play backward; again for faster |
| K | Stop. Hold K and tap J or L for a frame; hold K with J or L down to play slowly |
| Space | Play, or stop |
| ←, → | A frame back, forward (held: keep stepping) |
| Home, End | The start; the end, just past the last frame |
| A, S | The edit before, the next edit, on the tracks whose selectors are on (every track if none is) |

Click or drag along the bar under the picture to move the playhead. The monitor buttons under the monitors play and mark too, acting on the active monitor (its letter, S or R, shows which).

## Marking

| Key | |
| --- | --- |
| I or E | Mark in at the frame shown |
| O or R | Mark out after the frame shown, so that frame is in |
| D, F, G | Clear the in, the out, both |
| Q, W | Go to the in, the out |

Marks belong to the clip or sequence, not to the monitor: load a clip again and its marks are where you left them. Marks are never undo steps of their own, so Ctrl+Z leaves marks you set alone. An edit that uses the marks and clears them (Lift, Extract, Splice-in, Overwrite) brings them back when you undo it.

## Match frame

| Key | |
| --- | --- |
| Shift+F | Match frame: the clip playing under the record playhead (the topmost selected track) into the source monitor, at that frame, marked in there. On a subclip in the source monitor: the clip it was made from |
| Alt+Shift+F | Reverse match frame: the record playhead to where the source monitor's frame plays in the sequence; again for the next place |
| Ctrl+Alt+F | Find the clip's bin (also the folder-and-looking-glass button in each monitor's header): the bin that holds the clip under the playhead (or the clip in the source monitor) opens, with the clip chosen and in view. Also in the clip's and the monitors' right-click menus |
| Match frame button | On the monitor buttons: Match frame with the record monitor active, Reverse match frame with the source monitor active (its tip says which) |

## Markers

| Key | |
| --- | --- |
| F5 | A marker at the playhead: on the source clip, or on the clip under the record playhead (every use of it shows it) |
| Shift+F5 | A sequence marker at the record playhead |
| Ctrl+F5 | A marker, its note typed in the Markers panel |
| F6, Shift+F6 | The next marker, the one before |

Unlike marks, markers are kept as undo steps. See [The Markers panel](help:panel/markers) for clip and sequence markers and the relative sync pair.

## Proxies

Play ▸ Proxies (or right-click a monitor ▸ Proxies, or Settings ▸ Playback) says what plays on this machine. Keys can be given to each choice in the Keyboard panel.

- **Auto**, to start with: the smallest proxy that covers each picture on screen, originals once you stop, and proxies wherever originals would take more than this machine has.
- **Proxies where made**: proxies wherever there are any, stopped too.
- **Always half, quarter or eighth size**: that size, stopped too. For a slow drive or shared storage: where a proxy isn't made, the original shows in its place and the monitor's tag says **No Proxy**; the status line names the file. **Make missing proxies** (in the same menu, or a bin's right-click for its clips) makes every one the sequence or bin lacks, in the background, the frames under the playhead first.
- **Originals**: originals always.

A media location can have a choice of its own: Settings ▸ Media and ingest ▸ Proxies by media location. Set a NAS or cloud folder to Always quarter while your own drives stay on Auto, and have it make quarter proxies of everything ingested into it, so the other machines that share it read only the small files. The same row shows how fast each location reads on this machine: Auto measures one the first time its clips play here (Measure does it again), and plays from proxies the originals a location can't read fast enough.

Rendering always reads originals.

Proxies are made in the background, and they wait while a monitor plays. A small dial at the foot of the tool strip, down the window's left, fills as they're made; its tip says how many chunks are made of how many and how many clips are still to go, and it grays with a pause mark while you play.

See also [Cutting](help:task/cutting), [The monitors](help:panel/monitor).
