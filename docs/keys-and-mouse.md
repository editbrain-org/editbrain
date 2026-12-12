# Keys and the mouse

Every key and mouse gesture the shell has, in one place. Keys are the starting keymap (the keys film editors are used to); the Keyboard panel (Window → Keymap editor…) changes any of them, and so can a script (`docs/panels.md`, The keymap). Transport keys are bare: modifiers are for everything else. A key in a panel's own section works while that panel has the focus; "anywhere" keys work in every panel unless the focused one binds the same key itself.

**On a Mac** the keys are the same, lettered the Mac way: where this page says Ctrl, press ⌘ (Command); Alt is ⌥ (Option), Shift is ⇧, and Meta is ⌃ (Control). The shell shows them so wherever it shows a key (menus, tips, the palette, the Keyboard panel, Help): Ctrl+Shift+K reads ⇧⌘K. A keymap is written the same on every system (`ctrl+shift+k`), so one made on Linux or Windows works on a Mac as it is. Three starting keys differ on a Mac, where the system keeps the usual one for itself: the next and the previous panel are ⌃Tab and ⌃⇧Tab (⌘Tab is the Mac's app switcher), full-screen playback is ⌃⌘F (⌘` is its next-window key), and a marker with a note is ⌥F5 (⌘F5 is VoiceOver's). F1, F5, F6 and F12 are the top row's function keys: on a Mac keyboard hold Fn with them, or turn on "Use F1, F2, etc. keys as standard function keys" in System Settings ▸ Keyboard.

Every command runs by its name from the command palette (Ctrl+K, or Help ▸ Find a command…), and every command has a home. The menu bar holds what works on what is chosen, at the playhead or on the active monitor, each command in one place with its key beside it, grouped by what it acts on in the order of the work: File (the project; Copy project, Import, Export, Trash), Edit (undo, the edits, copying settings, Settings, Keymap, Buttons, Icons), Bin (New, New, cut in, View, Sort, Arrange, Stack, Find footage, Sharing), Clip (the chosen clip, in a bin or the timeline: Channels, Alpha, Speed, Sync, Transcript and faces, Media), Mark (marks, Go to, match frame, markers, Relative sync), Play (the transport, Proxies), Sequence (Titles, Captions, Multicam, Delivery matte, Render), Timeline (Tracks, Select, Trim, Keyframes, Zoom, Show), Effects (transitions, Picture effect, Mask, Keyer, Stabilize, Color, Sound), AI (the Assistant, generating, the production's AI policy), Window (the panels, in Tools and Other panels; Layouts, Toolbars, Interface, Go to, Waveforms) and Help. An item is named short where its menu already says what it acts on, its full name as its tooltip. A command that is not in the bar lives where it is used: on the right-click of the thing it acts on, with its tool or panel while that is up, in Settings, or on its keys; a panel's own commands are all in its tab's right-click menu, under its commands. A command's help page names its menu down its submenus (Menu: File ▸ Export), or says where it lives. A clip's right-click in a bin has Clip, Sequence, Sort and Arrange submenus; empty space in a bin, View, Sort and tidy and Arrange; a right-click menu holds only what is used most on what was clicked. Every right-click menu is built the same way: it chooses what was clicked first and focuses its panel, a heading names it, each entry shows its key as the keymap has it, an entry that can't be done now is grayed with the reason on hover, and *Help on …* is last. F1 on a lit entry opens that command's help (on an entry that is not a command of its own, the menu's help page). Panels and scripts can add their own commands to any of them (registry.menu_entry, in docs/panels.md). Window ▸ Tools and Window ▸ Other panels list every panel, opening one the layout has closed.

## Anywhere

| Key | |
| --- | --- |
| J, K, L | Shuttle back, stop, shuttle forward (press again for faster: 2x, 4x, 8x). Hold K and tap J or L for a frame; hold K with J or L down to play slowly |
| Space, 5 | Play or stop |
| ←, →; 3, 4 | A frame back, forward |
| Home, End | The start; the end, just past the last frame (the record monitor shows black there, and a splice or overwrite goes after everything). The playhead is always the left edge of the frame shown |
| U | Trim mode: go into it at the cut nearest the playhead on the selected tracks, chosen as a roll (both monitors wear the trim band and show the two sides of the cut); in it, leave it. Also the Trim mode button in each monitor's header and the side toolbar, lit while it is on |
| `,` `.` M `/` and P `[` `]` in trim mode | The timeline's trim keys and side keys, live whatever panel has the focus (a monitor, its Trim mode button), as Avid's are in its trim mode; out of trim mode they are the focused panel's keys |
| ←, → in trim mode | Leave trim mode, then step a frame (Avid's way; Alt+U brings the trim selection back) |
| Click the timeline's timecode bar in trim mode | Leave trim mode, the playhead to the click |
| Shift+U | Trim shows: the next choice (Both sides, This side, Off) |
| J, L with edit points chosen | Trim by playing: the watched point's side plays in its own monitor (the end before it on past the cut, in the left (source) monitor; the start after it in the right (record) monitor, the sequence back there when it stops; a roll plays the watched side, or both in step with Trim plays both pictures on, the watched side heard), at every shuttle speed; as it plays the cuts move in the timeline (the trim made in a preview, nothing changed until K), and a notice at the foot of the tracks says how far it has gone, or why it can't go. Hold K and tap J or L to go a frame at a time; hold K with J or L down to go slowly |
| The pointer onto a monitor's picture, a roll chosen and both sides shown | That side is the watched one: heard when trimming by playing, the one that plays when only one does; its monitor's band is the solid one |
| Double-click a clip in trim mode | Slip it: its two cuts taken on their inner sides, the trim keys, a typed number or a drag on either cut showing an earlier or later part of its source where it is. Again, or with Ctrl or Alt: slide it (the outer sides; it moves between its neighbors) |
| Drag a box right to left round a whole clip, or round several in a row | Slip it (them, as one), in trim mode (Ctrl or Alt held as it is let go: slide); left to right, the cuts as rolls |
| J, L with a clip chosen to slip or slide | Slip or slide it by playing: the watched picture's clip plays (slipping, the clip's first frame on the left or its last on the right; sliding, the frame before it or the frame after), K makes it where it stopped |
| K with edit points chosen, after J or L | Stop; letting go of K trims every chosen point by how far it played: one undo step, as far as it goes (Esc drops it) |
| Space with edit points chosen | The loop round the watched point in the record monitor (Settings ▸ Timeline: Trim loop before and after the cut, 2 s each); again, stopped. While trimming by playing, it stops and keeps the trim |
| Num + or −, a number, then Num Enter, with edit points chosen | Trim them by that many frames (up to 99), else by that timecode (+102 is 1 second 2 frames); the status line shows it as typed; Esc drops it |
| A, S | The previous edit, the next edit, on the tracks whose selectors are on (every track, with none on, or with Mark ▸ Go to ▸ Edits on every track ticked); with edit points chosen in the timeline (a trim selection), they go to the previous or next cut on their tracks, on their sides, the playhead with them |
| I or E, O or R | Mark in, mark out |
| D, F, G | Clear the in, the out, both |
| Q, W | Go to the in, the out |
| V, B | Splice in, overwrite: the source monitor's marked clip, each source track that is on onto the record track it is patched to, if that track is selected. Any three marks: the length is the record in to out when both are set (with all four, the source out is not used), else the source in to out; an in not marked is backtimed from its out (the source from its out when the record marks give the length), else it is that monitor's playhead |
| H | Add edit: split what plays at the record monitor's playhead on the selected tracks into two (a through edit, drawn dotted in the timeline; both halves play on as before) |
| Z, X | Lift, extract: the record marks' range out of the selected tracks, leaving a hole or closing up (the other locked tracks kept in step, or the edit refused). With no range marked and clips chosen in the focused timeline, those clips instead (a clip's right-click Lift or Extract the chosen always takes the clips) |
| \\ | Quick Transition: the default on the cut nearest the record monitor's playhead, on every selected track with a cut there, as one undo step: picture a dissolve of 1 s, centered, sound an equal-power dissolve of 6 frames (unless changed); shortened to the media past the cut if it must be, a tip saying so. Nearer an item's start or end with nothing against it (a title alone, the first or last shot), the item fades in or out there instead: over what is below, from or to black on the bottom track, from or to silence on sound, inside the item |
| Shift+\\ | The transition box at that cut, for the selected picture tracks (only sound tracks selected: for those): kind, length (picture 1, 1.5, 2, 3, 5 s; sound 6 frames, 1, 2, 3, 5 s; or frames), where it sits on the cut, and on sound the curve (equal power, linear); Apply (Enter), Remove, Make default; Esc or a click elsewhere closes it |
| Ctrl+T | A new title: made in the bin used last and cut in at the record monitor's playhead for 5 s, on the track above the highest with picture there (one added if need be), as one undo step; then edited on the record monitor with its text chosen, ready to type over. With no sequence in the record monitor, made in the bin and edited on the source monitor |
| Ctrl+Shift+G | The active monitor's guides off, or back on as its Guides menu last set them (at first, the safe areas and the center cross) |
| Ctrl+Shift+W | Show or hide the waveform over the bottom of the source monitor's picture: its clip's sound tracks, a lane each, scrolling past a playhead at the middle (also the source's right-click Waveform menu, the Window menu, a button and Settings) |
| Drag the source monitor's waveform | Slides it under the playhead at its middle, as tape under a head: left goes on through the clip, right goes back, heard as it goes. A click alone brings that moment to the playhead. Above the waveform the picture is still dragged as the clip |
| Alt+] / Alt+[ | The source monitor's waveform closer (less time across it) or wider, showing it: 0.5 s to 10 minutes |
| Alt+= / Alt+- / Alt+0 | In a timeline, on each selected sound track (selector on): if its header shows T, everything on the track together; if C, the clip under the playhead alone. With no sound track selected, every waveform (the timeline's sound tracks and the source monitor's lanes) taller or shorter, a step from 1 to 16 times, or as loud as it is: how they look only, never what you hear (also the Window menu, the source's right-click Waveform menu and Settings) |
| Ctrl+Shift+C | Into the Color layout (the Color panel, the record monitor and the scopes over the timeline), or back to the layout you were in |
| Ctrl+Shift+L | The project's viewing LUT on this machine's monitors, on or off |
| Ctrl+Shift+I | Show the Inspector tab: the Transform, opacity and blend mode of the chosen picture items, or of the one under the record monitor's playhead |
| Ctrl+Alt+C | Copy settings: the chosen item's Transform and crop, opacity and blend, color correction, or sound level and pan |
| Ctrl+Alt+V | Paste settings onto the chosen items, the groups chosen last in Paste settings… (one undo step) |
| Ctrl+Shift+A | The Audio Mixer: a fader, pan and meter for each sound track, and the mix's meters and loudness |
| Ctrl+Alt+G | AI ▸ Generate a shot…: the Make box, to make a shot from words on this machine (a card of 16 GB or more, 12 if Settings ▸ Generative AI says so); editing waits while it's made, until the shot is in the Generated bin and ComfyUI has stopped |
| Ctrl+Alt+A | The Assistant: Claude inside editbrain, docked down the window's right (Ctrl+Shift+A was the Audio Mixer's) |
| Ctrl+Alt+M | The Project media tab: the open project's files, beside the bins (Bin ▸ Project media) |
| Ctrl+Z | Undo |
| Ctrl+R, Ctrl+Shift+Z | Redo |
| Ctrl+K | The command palette: every action by name |
| Ctrl+, | The Settings window: every setting, by area, with Find (also Edit ▸ Settings…) |
| Ctrl+Shift+F | Full screen, or back |
| Ctrl+` | Full-screen playback: the active monitor's picture alone on the whole screen, black around it, every key still working; Esc or Ctrl+` again comes back. Right-click there: play / stop, go to the in or out, match frame; Play on (which screen, remembered); Show timecode, Show how it plays (▶ 1×), each remembered; leave it |
| Ctrl+G | Gang the monitors, or let them go (the gang button; Play menu): either playhead moves both. In a bin, Ctrl+G stacks frames instead |
| Ctrl+Q | Quit (File menu): editbrain and its engine stop; the layout is kept for next time. While a render or an ingest is going it asks first: stop once they finish, or cancel them and quit. Help ▸ Restart the shell closes the interface and starts it again, the engine and its work carrying on |
| F1 | Help on what you are at, in the Help panel (a tab beside Bins): the command of the button under the pointer if it has one, else the focused panel's page; in an open menu or the command palette, the command chosen there. The first time, Getting started. Works in text fields too |
| Shift+F1 | The Help panel on its contents, the search box ready |
| Shift+F | Match frame: the clip under the active monitor's playhead, on the topmost selected track (picture first, then sound from A1), loaded into the source monitor at the frame playing there, marked in at it (its out cleared); from the source monitor on a subclip, the clip it was made from, at the same frame |
| Ctrl+Alt+F | Find the clip's bin (also a button in each monitor's header): the bin holding the clip under the active monitor's playhead (the topmost selected track; the source monitor's loaded clip) opened, the clip chosen there and scrolled into view. Also in the Mark menu, and the right-click of a clip (Find its bin: that clip) and of either monitor's picture |
| Alt+Shift+F | Reverse match frame: the source monitor's frame found in the record monitor's sequence on the selected tracks, the record playhead put there (the next place it plays after the playhead, round to the first: again goes on to the next) |
| F12 | Help ▸ Note a bug…: write down something that went wrong, kept with a picture of the window, the last commands and edits, and the ends of the logs (in bugs/ beside the logs). It stays on the machine: Save and send… there, or Help ▸ Send a bug note…, shows it cleaned and sends it only when told to |
| F5 | Add a marker at the active monitor's playhead: on the source monitor's clip, or on the clip under the record playhead on the topmost selected track (every use of that part of the clip shows it); a sequence marker where no clip is under it. One undo step |
| Shift+F5 | Add a sequence marker at the record playhead: in the timeline's Markers lane, keeping sync as the sequence is cut (gone if the stretch under it is cut out) |
| Ctrl+F5 | Add a marker as F5 does, and type its note in the Markers panel (opened if the layout has none): Enter keeps it |
| F6, Shift+F6 | The next marker, the one before (on the active monitor's clip, or the record sequence's and its clips'; the relative sync Boss too) |
| Shift+D | Turn the clips chosen in the timeline off (kept in place, dimmed and striped, neither seen nor heard), or on again if they are all off |
| Ctrl+Shift+D | Only this one: the clips chosen on, and what overlaps them on the other selected tracks of the same kind off (to hear one line reading of a stack) |
| Ctrl+O | The Projects and libraries window: every project, its library and what it shares, and the libraries no project uses |
| Ctrl+N | A new project (in the Bins panel, Ctrl+N is a new bin) |
| Ctrl+S | Save now: the project's file folded and synced to the drive (every edit is in it as made anyway) |
| Ctrl+Shift+S | Save the project as a copy under a new name, and carry on in the copy |
| Ctrl+M | The Output panel (a tab beside Bins): render the record monitor's sequence |
| Ctrl+Shift+M | Render the record monitor's sequence again as last time (preset, size, reframing, range), without opening the Output panel; the clip goes in the Renders bin |
| Ctrl+E | Export frame: the frame the active monitor shows, saved as a picture (PNG, TIFF or JPEG; a box asks first). In the Transcript panel, Ctrl+E is Fixing instead |
| Ctrl+Shift+E | Export marked frames: every marker's frame and the marked in and out of what the active monitor plays, one picture each |
| Ctrl+Tab, Ctrl+Shift+Tab | The next, the previous panel showing (by window, then top to bottom, left to right) |
| Ctrl+Alt+B | The bin used last (else the Bins panel) |
| Ctrl+Alt+T | The timeline (the record monitor becomes active) |
| Ctrl+Alt+S, Ctrl+Alt+R | The source monitor, the record monitor |

The number pad's keys are keys of their own (Num 1, Num Enter), not the same as the main keyboard's; Enter on the number pad does what Enter does in the bins; its digits, + and − open the active monitor's timecode to type in (see Monitors).

## Premiere-style and Resolve-style keys

This page gives the keys editbrain starts with, Avid's. Edit ▸ Keymap (and Settings ▸ Keyboard ▸ Starting keys) starts from another program's instead: **Premiere-style keys** or **Resolve-style keys**, each as near to that program's own as editbrain's commands allow, or **Avid-style keys** to come back. A key of the program's for a command editbrain does not have is left free. Keys you had changed by hand are kept first as a named keymap (Saved keymaps), and the keymap editor changes any key of a preset as it does Avid's. Every key not listed below is the same as on the rest of this page.

**Export keys…** and **Import keys…** (the same menu and Settings row) write and read the keys alone as a small file (`.editbrain-keys`): the preset, your changes over it and your saved keymaps. Importing keeps the keys you had as the saved keymap "Before import".

### Premiere-style keys

<!-- keys:premiere -->
Anywhere:

| Key | |
| --- | --- |
| Ctrl+K | Add edit |
| M | Add marker |
| V | Arrow tool |
| Shift+6 | Audio Mixer |
| C | Blade tool |
| Ctrl+Shift+I | Clear in |
| Ctrl+Shift+X | Clear in and out |
| Ctrl+Shift+O | Clear out |
| Ctrl+Shift+P | Command palette |
| Ctrl+Shift+E | Export frame… |
| ' | Extract |
| Ctrl+F | Find |
| Shift+1 | Focus the bin used last |
| Shift+4 | Focus the record monitor |
| Shift+2 | Focus the source monitor |
| Shift+3 | Focus the timeline |
| Shift+I | Go to in |
| ↓ | Go to next edit |
| Shift+M | Go to next marker |
| Shift+O | Go to out |
| ↑ | Go to previous edit |
| Ctrl+Shift+M | Go to previous marker |
| H | Hand tool |
| Ctrl+I | Ingest media… |
| Shift+5 | Inspector tab |
| Ctrl+Alt+K | Keymap editor… |
| ; | Lift |
| Ctrl+U | Make a subclip of the marked part of a clip |
| F | Match frame |
| Ctrl+B, Ctrl+/ | New bin |
| Ctrl+Alt+N | New project… |
| Ctrl+N | New sequence… |
| . | Overwrite |
| Ctrl+D, Ctrl+Shift+D, Shift+D | Quick transition: the default at the nearest cut |
| R | Rate stretch tool |
| Shift+R | Reverse match frame |
| B | Ripple tool |
| N | Roll tool |
| U | Slide tool |
| Y | Slip tool |
| S | Snapping on or off (held while moving: the other way) |
| Ctrl+R | Speed… |
| , | Splice-in (insert) |
| Shift+A | Track select back tool |
| A | Track select forward tool |
| Shift+T | Trim mode |
| Shift+E | Turn the chosen clips off, or on again |
| Z | Zoom tool |

In the timeline:

| Key | |
| --- | --- |
| Ctrl+Shift+A | Drop the edit being dragged, or let go of what is chosen |
| ↓ | Go to next edit |
| ↑ | Go to previous edit |
| Alt+↓ | Lower the chosen keyframes' values a step |
| Shift+- | Make every track shorter |
| Shift+= | Make every track taller |
| Alt+↑ | Raise the chosen keyframes' values a step |
| Enter | Render in to out |
| Ctrl+Shift+← | Trim the chosen edit points 10 frames earlier (or slide or slip the chosen items) |
| Ctrl+Shift+→ | Trim the chosen edit points 10 frames later (or slide or slip the chosen items) |
| Ctrl+← | Trim the chosen edit points a frame earlier (or slide or slip the chosen items) |
| Ctrl+→ | Trim the chosen edit points a frame later (or slide or slip the chosen items) |
| = | Zoom in |
| - | Zoom out |
| \ | Zoom to the whole sequence |

In a bin:

| Key | |
| --- | --- |
| Ctrl+Shift+/ | Duplicate the chosen sequences as new versions |
| Ctrl+Alt+B | Make or change the chosen stack's billboard… |

Without a key in this preset (each is in a menu and the palette, and can be given one): Adjust the source clip's keyframes; Export marked frames…; New sound track; Only this one: the chosen clip on, what overlaps it on the other selected tracks off; Render again as last time; Select everything after the playhead, on the selected tracks; Select everything before the playhead, on the selected tracks; Trim the chosen edit points by the number typed on the keypad.
<!-- /keys:premiere -->

### Resolve-style keys

<!-- keys:resolve -->
Anywhere:

| Key | |
| --- | --- |
| Ctrl+B, Ctrl+\ | Add edit |
| M | Add marker |
| Ctrl+M | Add marker and type its note |
| A | Arrow tool |
| B | Blade tool |
| Alt+I | Clear in |
| Alt+X | Clear in and out |
| Alt+O | Clear out |
| Alt+F | Find the clip's bin |
| Shift+F11 | Fit to fill |
| Ctrl+1 | Focus the bin used last |
| Ctrl+5 | Focus the record monitor |
| Ctrl+3 | Focus the source monitor |
| Ctrl+4 | Focus the timeline |
| Shift+R | Freeze frame… |
| Ctrl+F, P | Full-screen playback |
| Shift+I | Go to in |
| ↓ | Go to next edit |
| Shift+↓ | Go to next marker |
| Shift+O | Go to out |
| ↑ | Go to previous edit |
| Shift+↑ | Go to previous marker |
| Ctrl+I | Ingest media… |
| Ctrl+9 | Inspector tab |
| Alt+\ | Join the through edit at the playhead |
| Ctrl+Alt+K | Keymap editor… |
| Ctrl+Shift+L | Linked selection on or off |
| F | Match frame |
| Shift+F | Maximize a panel, or put it back |
| Ctrl+Shift+N | New bin |
| Ctrl+Alt+N | New project… |
| Ctrl+N | New sequence… |
| Shift+8 | Output… |
| F10 | Overwrite |
| Ctrl+T, Alt+T, Shift+T | Quick transition: the default at the nearest cut |
| N | Snapping on or off (held while moving: the other way) |
| R, Ctrl+R | Speed… |
| F9 | Splice-in (insert) |
| T | Trim mode |
| D | Turn the chosen clips off, or on again |
| Ctrl+Alt+L | Viewing LUT on or off |

In the timeline:

| Key | |
| --- | --- |
| V | Choose the edit point nearest the playhead on the selected tracks, to roll or trim from the keys |
| Ctrl+Shift+A | Drop the edit being dragged, or let go of what is chosen |
| ↓ | Go to next edit |
| ↑ | Go to previous edit |
| Alt+↓ | Lower the chosen keyframes' values a step |
| Alt+↑ | Raise the chosen keyframes' values a step |
| Y, Alt+Y | Select everything after the playhead, on the selected tracks |
| Ctrl+Y | Select everything before the playhead, on the selected tracks |
| Shift+, | Trim the chosen edit points 10 frames earlier (or slide or slip the chosen items) |
| Shift+. | Trim the chosen edit points 10 frames later (or slide or slip the chosen items) |
| Ctrl+= | Zoom in |
| Ctrl+- | Zoom out |
| Shift+Z | Zoom to the whole sequence |

Without a key in this preset (each is in a menu and the palette, and can be given one): Adjust the source clip's keyframes; New picture track; New picture track numbered…; New title; Render again as last time; Take the end before every chosen edit point (with none chosen, the nearest cut's); Zoom to the medium zoom.
<!-- /keys:resolve -->

## The timeline

| Key | |
| --- | --- |
| Ctrl+/ | Zoom to the whole sequence |
| Ctrl+1, Ctrl+2 | The medium and close zooms |
| Shift+Ctrl+1, Shift+Ctrl+2 | Keep the span shown now as the medium or close zoom |
| Ctrl+], Ctrl+[ | Zoom in, out |
| Ctrl+↑, Ctrl+↓ | Every track taller, shorter |
| Ctrl+A | Select every track |
| Ctrl+Y | A new picture track, above the top one |
| Enter, Esc | While an AI's change shows as a preview (a bar over the timeline): keep it, drop it. The bar's Keep and Drop buttons do the same |
| Ctrl+U | A new sound track, below the bottom one |
| Ctrl+Alt+Y, Ctrl+Alt+U | A new picture or sound track with the number you pick (any not taken; with Track numbers set to close the gap, a taken one makes room) |
| Ctrl+Alt+1 to 9 | Call up a saved track selection, with its patch |
| Shift+Ctrl+Alt+1 to 9 | Keep the selected tracks, the patch and the source tracks off as that track selection |
| Ctrl+Shift+→, Ctrl+Shift+← | Select everything after (before) the playhead on the selected tracks |
| P | Every chosen edit point to the end before it (Avid's A side); with none chosen, the nearest cut's on the selected tracks |
| `]` | Every chosen edit point to the start after it (Avid's B side); with none chosen, the nearest cut's |
| `[` | Every chosen edit point to both sides, a roll; with none chosen, the nearest cut's (as U); with items chosen instead, the trim keys switch between sliding and slipping them (bars outside a chosen item's ends: a slide; inside: a slip) |
| Alt+U | The last trim selection let go in this sequence again, its points on their sides, the playhead parked on its watched point; pressed again, the one before it, back through the last eight |
| Alt+1 to 9 | Call up that kept trim selection, found where its cuts are now |
| Shift+Alt+1 to 9 | Keep the chosen edit points, their sides and the watched one as that trim selection (with the sequence) |
| N | Snapping on or off; held while dragging, the other way until let go |
| `,` and `.` | Trim the chosen edit points a frame earlier, later; with items chosen instead, slide them (or slip them, after `[`) |
| M and / | The same by 10 frames |
| Esc | Drop the edit being dragged (a move, a trim, keyframes or a Bezier handle); else let go of what is chosen (and stop the trim loop) |
| Delete, Backspace | What is chosen, one undo step: the chosen clips lifted, each leaving its hole (nothing closes up; the clips stay in their bins); the transition chosen on its band taken off; with a through edit's points chosen (dotted, left by Add edit), joined back into one item; keyframes or strokes chosen in a drawer, those first |

Each trim or slide from the keys is its own undo step. The first trim from the keys loops the record monitor 2 s either side of the point (unless it is playing already); the loop plays each trim as it is made.

| Mouse | |
| --- | --- |
| Click the ruler, drag along it | Move the playhead; dragged past either edge of the tracks, the timeline scrolls to keep up with it |
| Click the timecode bar along the foot (Timeline ▸ Show), drag along it | Move the playhead |
| Click the Record or Source tab above the timeline | Show the record monitor's sequence, or the source monitor's (there while it holds a sequence: looked through, marked and cut from, never changed; also Timeline ▸ Show ▸ The source sequence), making that monitor active |
| Click a flag in the Markers lane (under the ruler) | The playhead to that sequence marker |
| Drag a flag in the Markers lane | Move that sequence marker (snapping as the playhead does), one undo step |
| Hover a marker (a flag in the Markers lane, a dot on an item's top edge, the Boss ◆B or Worker ◆W) | Its name, timecode and note |
| Hover a clip that has a transcript | What is said there: the sentence, the word under the mouse marked, the clip, track and the word's timecode; it follows the mouse from word to word (Settings ▸ Timeline ▸ Word tips) |
| Right-click a word in a transcribed clip | Its menu's Word submenu: take it out, correct it, bring it back as whisper heard it, the Transcript panel |
| Double-click a marker | Edit its name, color and note |
| Right-click a marker | Edit it, its color, go to it, remove it (a clip marker from its clip, every use). On the Boss or the Worker: the pair's color (both ends), or break the pair |
| Right-click the Markers lane | Add a sequence marker there; next and previous marker |
| Hover a mark's arrow (the ruler, a monitor's bar) | Its timecode (the out as the last frame in) |
| Click Org, Auto, Prx, 1/2, 1/4 or 1/8 (right of the record monitor's timecode) | Play from that: originals, Auto, proxies where made, or that size always; lit while in use (also Play ▸ Proxies) |
| Click a track's header | Its selector on or off: its box (V1, A3) filled while on, as the source tracks' are |
| Click a header's M | Mute the track, or unmute it: neither seen nor heard in playback and renders, dimmed in the timeline; kept with the sequence, not an undo step |
| Click a header's S | Solo the track, or unsolo it: while any track of a kind is soloed, the others of that kind are left out |
| Double-click a track's header | Rename it, typed in the header: Enter or clicking away keeps it, Esc does not |
| Click a source track (the column at the headers' left) | That source track on or off for splice-in and overwrite |
| Drag a source track up or down | Patch it to the record track it is dropped on (same kind; one there already changes places); below the tracks, to none |
| Drag a header's bottom edge | That track taller or shorter |
| Drag the line between the source and record columns, or the headers' right edge | That column wider or narrower, for every timeline, kept between sessions (also in Settings, Timeline); double-click the edge: back to its usual width |
| With the Rate stretch tool, drag a clip's end | Its speed changes so the same stretch of its clip plays in the new length; what follows moves (its linked pieces too); one undo step |
| Drag the time bar's bottom edge (the line over the Markers lane) | The time bar taller or shorter, for every timeline, kept between sessions (also in Settings, Timeline); double-click the edge: back to its usual height. Not while the height is locked (the ruler's right-click) |
| Right-click a track's header | The track's commands (rename, mute, solo, delete; new tracks; delete the chosen tracks; select every track, or invert the selection; Height ▸ this track or every track taller or shorter), Track selections (each saved one by name with its key to call it up; Save the selection as… a name, in the first free slot; Keep the selection in a slot; Delete one), Relative sync (Set Worker here, at the playhead, once a Boss is set: this track and the other selected tracks of its kind slide with it; or break the pair), then its color |
| Click an item | Choose it and its linked pieces on selected tracks |
| Shift-click an item | Add it, or let it go |
| Ctrl+click an item | Split it there, at the frame edge nearest the click, with its linked pieces on selected tracks (Add edit); a Ctrl-drag is still an insert move |
| Drag a sound item's level line (on a tall enough track) | Its level up or down (+24 dB at the top, silence at the bottom); on a chosen item, every chosen sound item by the same dB; otherwise its linked sound pieces on the other selected tracks with it (a stereo pair's other side), by the same dB; one undo step, heard as it goes |
| Shift-drag a level line | A tenth as far: fine |
| Alt-drag a level line | That item's alone |
| Double-click a level line | 0 dB (the chosen sound items with it, if it is one of them, else its linked sound pieces; Alt: it alone) |
| Alt-click an item | Choose that piece alone, not its linked pieces (where the window manager leaves Alt-click to the window: Cinnamon takes it unless its window-action modifier is changed to Super) |
| Right-click an item | Chosen with its linked pieces: Match frame, Turn it off or on, Only this one (Shift+D, Ctrl+Shift+D), Edit the title… (a title); Lift or Extract the chosen (Z, X), Add edit at the playhead (H), Join the through edit (grayed with none at the playhead); Transition ▸ (Quick transition, Transition…, each kind, at the nearest cut; remove), Copy settings, Paste settings, Paste settings… (Ctrl+Alt+C, Ctrl+Alt+V); Picture ▸ (show in the Inspector, lock the scale, flip, flop, reset the Transform, reset opacity and blend), Color ▸ (correct it in the Color tab, copy to its other uses, bypass, reset; Input color… for its clip), Sound ▸ (Channels for the chosen sound pieces: Mono, Stereo pair (L, R), 5.1 by order, From the file; the Audio Mixer, setting the clips), Markers ▸ (Add marker here, on its clip where clicked; Set Boss here, then Set Worker on the music's track header; or break the pair); then the track's color |
| Right-click a sub-master ▸ Sub-master | Make again; Show what it was made from; Play what is under it instead; Send out by itself…; Take away. Sequence ▸ Render ▸ Make sub-master… makes one of what is between the marks on the picture tracks turned on |
| Right-click the time ruler | Mark in here, Mark out here (the frame clicked), clear both marks, add a sequence marker here; go to the start or end; zoom to the whole sequence, in, out, medium, close |
| Right-click under the tracks | New picture track, New sound track, each also numbered; Zoom (with no sequence loaded: New sequence) |
| Right-click empty track space | Choose everything to the right or left of the playhead, let go of what is chosen; mark in or out at the playhead, clear both; new picture or sound track; Zoom ▸; snapping; the track's color |
| Right-click a transition's band | Chosen: Change it… (the transition box), Remove the transition |
| Drag a sound item's pan mark (the short line at its bottom right, on a tall enough track) | Where it plays, left or right (100 px from hard left to hard right), with what its level line moves with (the chosen sound items, or its linked pieces: a stereo pair's other side) by the same amount; one undo step, heard as it goes. Its role (L, R, C...) is written before the mark, and a bracket joins a stereo pair's pieces |
| Shift-drag, Alt-drag a pan mark | A tenth as far; that item's alone |
| Double-click a pan mark | Its own pan taken away (Alt: its alone): where its role or its track puts it again, the center for a mono piece |
| Click where there is nothing | Let go of everything |
| Drag a chosen item | A safe move: only into filler, stopping at the first thing in the way |
| Ctrl-drag | An insert move: taken out, closing up, and opened where it lands; the locked tracks keep in step |
| Shift-drag | An overwrite move: lifted, leaving filler, and replacing what is where it lands |
| Drag up or down | To other tracks of the same kind |
| Drag past the top picture track (or below the bottom sound track) | Onto a new track made for it (its linked sound, or picture, staying where it is), with the move, one undo step |
| Near an edit point (the cursor shows the side) | Within 8 px: the end of what plays before it (`]`), the start of what plays after (`[`), or within 2 px the point itself (`][`) |
| Click there | Choose that side of the point, and the same side of the cuts at the same place on every other track whose selector is on (Avid's way: the selectors say which tracks a trim takes). On a track whose selector is off: that cut alone, with its linked pieces' |
| Shift-click there | Add the point (with the same cuts on the tracks whose selectors are on), or let it go |
| Ctrl-click a cut not chosen | Add that one cut alone, whatever the selectors |
| Click another side of a chosen point | Every chosen point switches to that side |
| Ctrl-click a side of a chosen point | Only that point, and its linked pieces' points, switch to that side; the others stay (how an asymmetric selection is made) |
| Click a chosen point | It becomes the watched point (its bars drawn brightest: the cut the loop plays round), the others stay chosen |
| Double-click a chosen point | It alone stays chosen, with its linked pieces' points |
| Right-click a track's header | Its name, mute, solo, lock; Height ▸ taller and shorter for that track or every track; a sound track's Waveforms and Waveform scale ▸ (that track's taller, shorter, as loud as they are), a picture track's Video thumbnails; track selections and timeline views |
| Right-click empty track space, or a track's header ▸ Timeline views | Use a saved view by name (every track's height and color), Save the view as…, Delete |
| Click a track's header with edit points chosen | As ever its selector goes on or off; that track's cut at the watched point joins the chosen points on the watched point's side, or leaves them |
| Right-click a chosen edit point | Take the end before, the start after or both; trim a frame or ten either way; let go; Trim selections ▸ (the last one again, each kept one to call up, Keep as ▸ 1 to 9 with the next free one first, Rename, Forget) |
| Drag from an empty spot (empty track, or above or below the tracks) | A box (the lasso): every edit point inside it, on every track it crosses, is chosen as a roll; Shift held at the press adds them. A click there lets go of what is chosen |
| Drag it | A ripple trim: what follows moves to suit, the locked tracks keep in step; on the point itself, a roll |
| Shift-drag it | An overwrite trim: only that piece changes, covering what is beside it or leaving filler; nothing moves |
| Ctrl+Shift-drag an item | Slip it: the same place, a later or earlier part of its source (moving with the mouse) |
| Click a transition's band (at the foot of its lane, across the cut) | Choose it |
| Drag either end of a band | Its length, a frame at a time (centered, both ends move); held at the media there is, a tip saying so. A fade at an item's edge drags by its inner end only |
| Double-click a band | The transition box, showing it |
| Wheel | Through the tracks |
| Shift+wheel | Along the timeline |
| Ctrl+wheel | Zoom about the mouse |
| Fit, Med, Close (the bar under the tracks) | Zoom to the whole sequence, the medium zoom, the close zoom; Shift-click Med or Close keeps the span shown now as it |
| Snap (the bar under the tracks, with the tools strip hidden) | Snapping on or off, as N does |
| Click a tool on the tools strip (the column at the timeline's far left, left of the track selectors) | Choose it for the timeline's mouse, in every timeline, until another is chosen; Esc goes back to Arrow. The strip's foot: Snapping, and Linked selection on or off |
| Hold a tool's key (keys are given to tools in the keymap editor; none by default) | That tool while it is held, the one before it again when let go; tapped, the tool stays |
| Arrow tool | Everything in this table: moves, trims near an edit, the lasso |
| Track select forward tool: click a track | Choose everything from there to the end on it, with linked pieces; Shift: on every selected track. Drag then to move them (Ctrl insert, Shift overwrite, as a move) |
| Track select back tool: click a track | Choose everything from its start to there, the same way |
| Ripple tool: click or drag anywhere in a clip | Its nearer end, chosen with its linked pieces' and dragged as a ripple trim |
| Roll tool: click or drag anywhere in a clip | The cut at its nearer end, rolled |
| Overwrite trim tool: click or drag anywhere in a clip | Its nearer end only, covering what is beside it or leaving filler; nothing moves |
| Slip tool: drag anywhere in a clip | Slip it (with its linked pieces): the same place, a later or earlier part of its source |
| Slide tool: drag anywhere in a clip | Slide it (with its linked pieces): it moves, the clips either side growing and shrinking to suit |
| Blade tool: click a clip | A cut there, in it and its linked pieces, a dashed line showing where first; Shift: on every selected track; the playhead and marks snap within the snap distance. One undo step |
| Hand tool: drag | Along the timeline and through the tracks |
| Zoom tool: click; Alt-click; drag a box | Zoom in about the click; out; that span fills the timeline |
| The zoom slider, the scroll bar (the bar under the tracks) | Zoom; go along the timeline |

The modifier held at each moment decides what a drag does. Alt is left alone: the window manager takes Alt-drag. Dragging, the edit is made in the engine's preview, so the timeline and a playing record monitor show it as it will be; letting go keeps it as one undo step, Esc drops it. Moves snap the selection's ends, and trims the point, to edit points, marks and the playhead within 8 px (the snap distance, in Settings) (a trim, to where the playhead was as the drag began), a line flashing where a snap took hold; with snapping on, a press or drag on the ruler parks the playhead on a cut on the selected tracks (the first frame after it), a mark or the sequence's start or end within 8 px, N held for the other way. The Snap button in the timeline's bar shows whether snapping is on and turns it, as N and Timeline ▸ Snapping do; a trim stopped by the end of media, an item it would trim to nothing or a sync lock stops there, a tip saying why. While a trim is dragged, the record monitor (stopped) shows the last frame before the point when the end before it is trimmed, else the first frame after it.

In a piece too narrow for both ends and a middle, its middle third moves it.

## Bins

The Bins panel (the `bins` section of the keymap). A bin open as a tab shows in bold; the one used last (where clips made on the Project media tab go) in the marks color too.

| Key | |
| --- | --- |
| Ctrl+N | A new bin, in the chosen folder, its name open to type |
| Ctrl+Shift+N | A new folder |
| F2 | Rename the chosen bin or folder |
| Click a chosen bin's name again, slowly | Rename it, as in a file manager (a double-click still opens it) |
| Right-click a bin or folder | Chosen: Open, Rename, Ingest files into it…, New bin, New folder, Close all bins, Delete (into the Trash); on no row, New bin, New folder and Close all bins |
| Right-click an open bin's tab | Its panel's menu, and Close all bins: every open bin closed, each opening again as it was left; a bin closed takes what is loaded from it out of the monitors and the timeline |
| Delete | Move the chosen bins and folders into the Trash (asks first) |
| Enter | Open the chosen bins, each as a tab |

| Mouse | |
| --- | --- |
| Double-click a bin | Open it as a tab beside the Bins panel |
| Double-click a folder | Open or close it |
| Drop files, or files from the Project media tab, on a bin | Into that bin (opened if it isn't): files are ingested, each a clip there when ready, showing at the bin's foot as they come in; Project media files become clips at once |
| Drop them on a bin's tab | The same, the bin shown |
| Drag bins and folders onto a folder | Move them into it (into empty space: to the top) |

A bin (the `bin` section):

| Key | |
| --- | --- |
| Enter | Play the chosen clip in the source monitor, or the sequence in the record monitor. A clip loaded, the keys go to the timeline with the source monitor still active, so I, O and the arrows act on it (Ctrl+Alt+R or a click makes record active) |
| ←, →, ↑, ↓ | Choose the next thing that way: the nearest frame in the frame view (an open stack's frames among them), the next row in the list (↑ and ↓) |
| Shift+←, →, ↑, ↓ | Add the next thing that way to the choice |
| Delete | Delete the chosen clips and sequences from the bin (asks first; undo brings them back). One that is in another bin too is only taken out of this one; a clip a kept sequence uses is refused. The media and the library are never touched |
| Ctrl+A | Choose everything in the bin |
| Ctrl+V | Ingest into the bin the files or folders copied in the file manager, as a drop does |
| F2 | Type into the chosen cell (a name or a field) |
| Ctrl+Shift+T | Set the chosen clips' bin frames to their mark in (anywhere, on the bin used last; also in the Clip menu) |
| N, held while dragging frames | Place them freely, without snapping |
| Ctrl+G | Stack the chosen frames on the first of them in reading order (also in the Bin menu) |
| Ctrl+Shift+G | Unstack the chosen stacks, their frames taking free places beside them (also in the Bin menu) |
| Ctrl+↑ | Make the chosen frame its stack's top (also in the Bin menu) |
| Ctrl+B | Make or change the chosen stack's billboard: its text, and a color or a clip's frame (also in the Bin menu, under Stack) |
| Enter, on a closed stack (frames) | Open it; with a frame chosen from inside it, load that frame into the source monitor |
| Alt+→, Alt+← | Load the next or previous frame of the chosen stack into the source monitor without opening it, round from last to first (anywhere, on the bin used last; also in the Bin menu) |
| Ctrl+Alt+N | Note the chosen clip, typed in place: at its mark in, else for the whole clip (also in the Clip menu) |
| Alt+V, Alt+B | Splice or overwrite the chosen clips into the sequence in storyboard order, from the record in or the playhead (also in the Bin menu) |
| Ctrl+Shift+N | A new sequence in this bin: name and format chosen in a dialog (a preset, or a size of one's own; its frame rate; how other sizes are placed), with V1, A1 and A2, loaded in the record monitor (also in the Sequence menu) |
| Ctrl+D | Duplicate the chosen sequences as new versions: each a copy beside it, named with the next version number ("Reel 2 v3"), the name open to type with one; linked to it by id, so any name will do (also in the Sequence menu and a sequence's right-click) |
| Alt+S | Make a subclip of the source monitor's clip between its marks, into the bin used last (anywhere; with a bin focused, of its chosen clip; also in the Clip menu) |
| Escape | Close the open stack, or a frame's open notes, documents or images |
| F2, with a note chosen in a frame's open notes | Change the note |
| Delete, with things chosen in a frame's open contents | Remove them from the clip |
| Enter, with a thing chosen in a frame's open contents | Open it, as a double-click does |
| F2 (frames) | Name the chosen frame's clip, or a closed stack's own name (empty, its top frame's) |
| Alt+M | Show or hide the bin map, in every bin's frame view (also the Map button in a bin's bar, the Bin menu and Settings) |

| Mouse | |
| --- | --- |
| Double-click a clip or sequence | Play it in its monitor |
| Alt+double-click a sequence | Load it into the source monitor, to mark and cut from: its pieces go in, never nested (also its right-click, or drag it onto the source monitor) |
| Drag a clip or sequence from a bin onto a monitor | Load it there: a clip or sequence onto the source monitor (a sequence to cut from, the timeline's Source tab appearing), a sequence onto the record monitor |
| Click a chosen cell | Type into it (a name or a field) |
| Click a column's title | Sort by it; again, the other way |
| Drag a column's title, or its edge | Move the column, or make it wider |
| Right-click the titles | Columns to show, New field…, Unsorted |
| Right-click a clip (in the list or as a frame) | Chosen with the others chosen, if it is one: Load in its monitor, Rename, Add a note, Set thumbnail by in mark; Subclip from the marks, Choose the clip it came from (a subclip), Sync ▸ (sound to picture: By waveform, By timecode, By marks, Sync mode, Sync panel…), Multicam ▸ (a multicam clip of the chosen clips, each an angle: By waveform, By timecode, By in marks, By out marks; a multicam clip's own right-click is a clip's, less Subclip, Sync, Multicam and the settings of a file (input color, gain, channels, alpha)), Cut into the sequence ▸ (splice or overwrite in storyboard order), Stack ▸ (stack, unstack, put on top, Make billboard… or Change billboard…, Remove billboard, next and previous take), Channels (Mono, Stereo pair (L, R), 5.1 by order, From the file), Color ▸ (None, the rainbow, Other…, the color clips start with: round each frame, on the map and in the Color column; inside a stack too), Arrange ▸ (frames: In a row, In a column, As a grid, Sort by ▸ a column, Straighten, Put back as they were; each tidy one undo step), Alpha ▸ (a shot with its own transparency: Straight, Premultiplied or Ignore alpha, Invert alpha) and Input color… (for a color clip, Color…); Take out of the bin; then New ▸ Sequence…, Color…, Bars and tone, Countdown leader, Silence, Adjustment layer |
| Right-click a sequence | Load, Rename, Load in the source monitor (to cut from), Duplicate (a new version), Add a note; Sequence ▸ (Sequence settings…, Match it to a clip); Take out of the bin; New ▸ … |
| Right-click where there is no clip | Select everything, Ingest files into the bin…, Show as a list or as frames, the bin map, Sort and tidy ▸ (frames: the whole bin from its top-left with no gaps, as many across as it is now, in its present order or by a column), Straighten (every frame onto its nearest grid place), Put back as they were, New field…, then New ▸ Sequence… (an empty one, linked to no other), Color…, Bars and tone, Countdown leader, Silence, Adjustment layer: made in this bin (Bin ▸ New, cut in also cuts one in at the record playhead) |
| Double-click a color clip (or a timeline item cut in from one) | The Color box, to change it: tried on its monitor as it goes, OK one undo step, Cancel puts it back |
| Drag files or folders from the desktop onto the bin | Ingest them into it |
| Drag clips onto another bin | Add them to that bin too |

As frames:

| Mouse | |
| --- | --- |
| Click a frame | Choose it |
| Ctrl-click, Shift-click | Choose it or let it go; add it |
| Drag in the space between | Choose the frames the band touches (with Ctrl or Shift, added to those chosen) |
| Drag frames | Move them: near another frame they snap edge to edge, the snap gap apart, or in line with it |
| Click or drag in the bin map | Look at that part of the bin |
| Drag the bin map's free corner | Size it (for every bin) |
| Drag the bin map's edge to another corner | It sticks to that corner (for every bin) |
| Drag a chosen frame's corner | Give that frame its own size (near the bin's size, it goes back to it) |
| Ctrl+wheel | Every frame bigger or smaller (the slider on the toolbar) |
| Double-click a frame | Play it in its monitor (a closed stack: open it) |
| Drop a frame on another | Stack it under that one |
| Click a stack's count | Open the stack over its neighbors |
| Click a frame in an open stack | Choose it, and close the stack (Ctrl or Shift: choose more, the stack staying open); Enter then loads it |
| Double-click a frame in an open stack | Load it into the source monitor, closing the stack |
| Double-click an open stack's billboard | Open the Billboard window to change it |
| Drag a frame within an open stack | Move it in the stack's order |
| Drag a frame out of an open stack | Take it out, placed where dropped |
| Drag a row onto a stack's row, in the list | It joins that stack |
| Drag a frame of an open stack out of the bin | To a monitor, the timeline or another bin, as any frame; it stays in its stack |
| Click a stack's arrow (list) | Show its frames under it, or fold them away |
| Click an icon on a frame | Open the clip's notes, documents or images (that kind) over the neighbors |
| Click, Ctrl-click, Shift-click in them | Choose one; choose or let go; add |
| Double-click a document, image or note | Open the document in its application; the image full size; the note's clip in the source monitor at the note |
| Drop files or links on a clip's frame | The clip holds them: images copied in, others linked as documents (media still ingested as new clips) |
| Click a count in the list (Notes, Documents, Images) | List them, to open one |
| Alt-drag a frame | Leave a copy where dropped: a subclip of it, with its marks |
| Drag chosen frames (or list rows) onto the timeline | Splice them in where dropped, in storyboard order; Ctrl held at the drop: overwrite |

## The command palette

Ctrl+K: every command by name, with its key, and each saved layout and keymap. What was run last comes first.

| Key or mouse | |
| --- | --- |
| Type | Show only the commands holding every word (in the name, the help text, or a word other editors use: "razor" finds Add edit) |
| ↑, ↓ | Choose one |
| Enter, or click one | Run it |
| F1 | The chosen command's help |
| Esc | Close it |

## The Settings window

| Key | |
| --- | --- |
| Type, or Ctrl+F | Find a setting in every area by its name, what it does or its script name |
| ↑, ↓ in the areas | Show another area's settings |
| Esc | Back to where you were: the panel that had the keys, its page in front. The Settings page stays, at the same place, for next time; close its tab to close it. Works in Find a setting too |

| Mouse | |
| --- | --- |
| Click an area | Show its settings |
| Hover a setting | Its tooltip names the command or preference a script sets it with |

## The Projects and libraries window

The projects in this machine's project folders, and those opened lately from elsewhere; the open one in bold. The File menu has the same commands.

| Key | |
| --- | --- |
| Enter | Open the chosen project |
| F2 | Rename it |
| Ctrl+D | Duplicate it (a closed copy beside it) |
| Delete | Move it to the Trash (asks first; the open project is refused; its media stays) |
| Shift+Delete | Delete it with its media: a dialog shows what goes (the project file and the copies ingest made) and what stays (originals used in place, every copy's camera original, files other projects use unless ticked, rendered files unless unticked); type the project's name to delete. All to the Trash, the project file last, with a manifest |
| Esc | Close the window |

| Mouse | |
| --- | --- |
| Double-click a project | Open it |
| Right-click a project | Open, Duplicate…, Rename…, People…; Copy with media…, Copy without media…, Bring back…, Bring into its library the files it uses where they lie…; Move to Trash…, Delete with its media… |
| Right-click a library no project uses | Adopt into the open project, Rename its folders to match…, Delete… |
| Folders | Add a project folder to list, or stop listing one |

## The Project media tab

The open project's files, beside the bins (Bin ▸ Project media, Ctrl+Alt+M).

| Key | |
| --- | --- |
| Enter | Make clips of the chosen files in the bin used last |
| Delete | Move the chosen files to the Trash: only copies ingest made, after asking; refused for an original used in place and for a file cut into any project's sequence; a file in bins asks, naming the bins whose clips go offline |
| Shift+click, Ctrl+click | Choose several files |

| Mouse | |
| --- | --- |
| Drag the chosen files onto a bin's tab, an open bin or a bin in the Bins panel | A clip of each in that bin |
| Double-click a file | Make a clip of it in the bin used last |
| Right-click files | Make clips in the bin used last, Transcribe…, Cancel transcribing, Find speakers…, Find faces…, Delete transcript…, Move to library…, Move to Trash…; and for the library: Transcribe all not done, Find faces in all not done, Check files, Take in files put in its folder by hand…, Bring in the files it uses where they lie… |
| ⋯ | Show which other projects use each file, Read again, Gather this project's media into its library, Rename its folders to match… |
| Transcribe, Find faces in, Make | In the work band: the files not done yet, in the background |
| How many are left (work band) | Show just those files |
| Show | All, Not transcribed, No faces, No proxies, Missing, Not used |

## The jobs pop-up

A click on the activity indicator at the right of the status bar (Window ▸ Jobs): what is going on, by kind.

| Mouse | |
| --- | --- |
| Pause / Resume | Hold ingest once the files ingesting finish, or carry on |
| Cancel | Cancel every ingest job not finished |
| Carry on | Start the files an ingest left waiting when editbrain or its engine closed |
| Fast-track: I'm not editing | Ingest and transcribe at full speed, playback and the timeline waiting meanwhile |
| Show project media | The Project media tab |
| Click away | Close it |

## The Output panel

The record monitor's sequence through a preset, and the render queue. File ▸ Output… opens it, and File ▸ Render again as last time renders again. Above the presets, the range (the marks, else the whole) and the tracks: every track as cut, or as muted and soloed (leaving out what the timeline's M and S leave out of playback). Settings are the chosen preset's: size, reframing when the frame is another shape, the file name ("<sequence> <preset>", numbered, until another is typed over it) and the output folder. A finished render's clip goes into the project's Renders bin, made first if there is none.

| Key | |
| --- | --- |
| ↑, ↓ | Choose a preset |
| Enter | Render with the chosen preset and settings (also in the File box) |
| Delete | In the presets: delete the chosen preset of your own (asks first). In the queue: cancel the chosen render |

| Mouse | |
| --- | --- |
| Double-click a preset | Render with it |
| Double-click a render in the queue | Show its folder (also the Show button) |
| Right-click a render in the queue | Chosen: Show the file, Render again as last time, Cancel (grayed once finished); Clear the finished |
| Right-click a preset | Chosen: Render with it, Save as my preset…, Delete (one's own) |
| The range box | Marks, else whole (between the marks when both are set) or the whole sequence |
| Background, Take over | How renders run: lowest priority and held while the picture moves, or at full speed |
| The tracks box | Every track, or as muted and soloed |
| Save as my preset…, Delete | Keep the settings as a preset of your own; delete the chosen one of your own |
| … beside the folder | Choose the output folder |
| Cancel, Show, Clear finished | Cancel the chosen render; show its folder; take the finished renders out of the queue |

## The Keyboard panel

Window → Keyboard… (or "Keyboard" in the palette). It changes the keymap at once.

| Key or mouse | |
| --- | --- |
| The layer buttons (None, Shift, Ctrl, Alt, Ctrl+Shift, Ctrl+Alt, Alt+Shift, Ctrl+Alt+Shift), or click a modifier key on the picture | Show the keys with those modifiers |
| Hold Ctrl, Shift or Alt | Show their layer while held |
| Keyboard, List (the tabs at the top) | The picture of the keyboard, or every command in a list |
| Find a command (beside the picture) | Show only the commands whose names hold it, to drag onto a key |
| Click a key | Choose it: what it runs shows under the picture |
| Keys for | Anywhere, or one kind of panel's own keys (the Anywhere keys show faintly where it has none of its own; a corner mark: its key covers an Anywhere one) |
| Drag a command from the list onto a key | Put it on that key (a key already used in the same section asks first) |
| Drag a key onto another | Move its command there |
| Drag a key off the keyboard | Take its command off |
| Right-click a key | Take it off, or reset it to the default; undo or redo a keymap change, reset every key |
| Hover a key | What it runs, and whether it is changed from the default |
| Delete or Backspace | Take the chosen key off |
| Ctrl+Z; Ctrl+R or Ctrl+Shift+Z (or Undo, Redo) | Undo, redo a keymap change (not the project's) |
| Reset key, Reset all | The chosen key, or every key, as the default has it (Reset all asks) |
| Keymaps | Save the keymap as a name, use a named one, or the default |
| List | Every command with its keys in every section; type to find by name or key |
| ⌨ beside the list's search, then press keys | Find what is on those keys |
| Double-click a row (or right-click: Press a key…) | Press the keys for it: they go on that command in place of the row's key (Escape gives up; while waiting, no key runs anything else) |
| Right-click a row | Add another key, take the key off, reset it; undo, redo, reset every key; F1 is the command's help |
| Right-click a command in the list to drag from | Press a key for it…; F1 is its help |

## Help

The Help panel (the `help` section):

| Key | |
| --- | --- |
| Ctrl+F | The search box: the contents show only the pages holding every word typed |
| Enter, in the search box | Open the first page found |
| ↓, in the search box | Into the pages found |
| Escape, in the search box | Clear it; empty, back to where you were |
| Alt+←, Alt+→ | Back, forward through the pages seen |
| Ctrl++, Ctrl+-, Ctrl+0 | The Help panel's text larger, smaller, the usual size (Ctrl+= is Ctrl++ without Shift; the number pad's + and - too) |
| Right-click the page | Back, Forward, Find…, Contents, Copy (the text chosen), back to where you were |
| Escape | Back to where you were: the tab that was in front of Help, and the panel that had the keys |

| Mouse | |
| --- | --- |
| Click a page in the contents | Show it |
| Click a link | Show that page (a web link opens in the browser) |
| ◀, ▶ | Back, forward |

## Monitors

| Mouse | |
| --- | --- |
| ↑, ↓ with the keys in the source monitor and a multicam group loaded there | The group turned to its previous or next camera: what the monitor shows and what an edit cuts in (also its right-click ▸ Angle). With the multicam grid open they preview the piece under the record playhead instead |
| 1 to 9, or a click on a tile, with the source monitor showing every angle of its group at once (the first button in its header while a group is loaded, or its right-click ▸ Show every angle at once) | That tile's camera is the one shown outlined and the one an edit cuts in |
| Right-click a multicam piece in the timeline ▸ Angle | Switch that piece to another camera; the grid and Takes… are there too |
| Click a monitor | Make it the active monitor: the playing and marking keys act on it |
| Click or drag along the bar under the picture | Move the playhead |
| Hover, double-click or right-click a marker on the bar (sequence markers as flags along its top, clip markers as dots along its foot) | As in the timeline: its name and note; edit it; its color, go to it, remove it |
| Drag the source monitor's picture onto the timeline | Splice its marked clip in where it is dropped (Ctrl held at the drop: overwrite), by the three-point rules: the drop point is the record in, unless both record marks are set (then it fills them); its picture (or, dropped on a sound track, its first sound track) goes onto the track dropped on, whatever that track's selector, the rest through the patch; the point and the track are shown while dragging, snapping to cuts and the playhead; one undo step |
| Right-click the picture | Play / stop, mark in and out, clear both, go to the in or out, go to a timecode; the source's Splice-in, Overwrite, Subclip from the marks and Reverse match frame, the record's Match frame; add a marker or a note marker; New title (record); then the Guides menu: safe areas (93% and 90%, or 90% and 80%), a center cross, an aspect's frame (2.39, 1.85, 4:3, 9:16, 4:5, 1:1) and outside it nothing, a dim or solid black, drawn over the picture only, never in a render; Delivery matte (record), gang the monitors, full-screen playback, expand the panel. While a title is typed on it, Done comes first. While a mask is shown (record): the matte view, Close the shape being drawn, Put the mask tools away. While painting (record): Bigger brush, Smaller brush, Put the paint tools away |
| Right-click the position bar off a marker | Mark in and out, clear both, go to the in or out, go to a timecode; add a marker, next and previous marker |
| Click a monitor's picture while Trim shows both sides | The source monitor's: every chosen edit point to the end before it; the record monitor's: to the start after it (Ctrl-click: the watched point only); double-click either: both sides, a roll |
| Trim shows (in each monitor's header while edit points are chosen; also the ⋯ menu, Timeline ▸ Trim and Settings ▸ Timeline) | Both sides: the source monitor parks on the last frame before the watched cut and the record monitor on the first after it, each tab saying which side and the frames trimmed on it (+12); let go, the source monitor's clip comes back where it was. This side: the record monitor shows the frame being trimmed. Off: neither changes |
| Click the timecode under the bar | It opens as a field, the frame's timecode chosen: type one and Enter to go there; Esc or clicking away leaves it (see the keys below) |

| Key | |
| --- | --- |
| Num 0–9, Num +, Num − (a monitor active, the timeline or a bin focused) | Open the active monitor's timecode as a field with that typed, as Avid does |
| In the timecode field: a timecode | "01:00:10:00" or its digits "1001000" (paired from the right: frames, seconds, minutes, hours; : ; . or , between them as well); fewer keep the higher ones of where it is ("1000" is ten seconds into this minute, "12" frame 12 of this second) |
| In the timecode field: + or − first | That far on or back from here: "+1:00" or "+100" a second on, "-12" twelve frames back |
| In the timecode field: f last | Frames counted: "+48f" 48 frames on, "1200f" frame 1200 from the start |
| In the timecode field: Enter, Num Enter; Esc | Go there (kept within the clip or sequence); leave it |

While the Inspector shows one picture item, its outline is on the record monitor (stopped; hidden while playing, and a title being edited comes first):

| Mouse | |
| --- | --- |
| Drag inside the outline | Move the picture |
| Drag a corner's handle | Scale it about its anchor; with Shift, width and height each their own |
| Drag just outside a corner | Rotate it about its anchor; with Shift, by 15 degrees |
| Alt+drag an edge's amber mark | Crop that edge |
| Ctrl+drag the anchor (the cross) | Move the point it scales and turns about, the picture staying where it is |

While a title is edited on a monitor (stopped: playing ends it):

| Mouse | |
| --- | --- |
| Drag inside the title's frame | Move it |
| Drag a corner's handle | Scale it from its anchor; with Shift, one direction at a time |
| Drag just outside a corner | Rotate it about its anchor; with Shift, by 15 degrees |
| Ctrl+drag the anchor (the cross) | Move the point it scales and turns about, the title staying where it is; it snaps to the corners, the edges' middles and the center |
| Double-click inside the frame | Type there |
| While typing: click inside, Shift+click | Move the text cursor; choose from the cursor to there |
| While typing: click anywhere else | Typing ends, kept |

| Key | |
| --- | --- |
| Esc | Stop editing the title (also the Title tab's Done) |
| While typing: any key | Types, as in a text field (J, K, L and Space too) |
| While typing: Enter | Typing ends, kept as one undo step |
| While typing: Shift+Enter | A new line |
| While typing: Esc | Typing ends, the text put back as it was |
| While typing: ←, →, ↑, ↓, Home, End | Move the text cursor (with Shift, choosing) |
| While typing: Backspace, Delete | Take a character (or the chosen text) off |
| While typing: Ctrl+A, Ctrl+C, Ctrl+X, Ctrl+V | Choose all, copy, cut, paste |

## The Title panel

The title being edited: its text, and its look for the whole title. Each change is one undo step. With no title being edited and one color clip chosen (in the timeline, else the bin used last), the Color box's controls in place of the text ones, each change one undo step.

| Key | |
| --- | --- |
| In the text box: Enter | Typing ends, kept (Shift+Enter: a new line) |
| In the text box: Esc | The text put back as it was |
| Esc | Stop editing the title |

| Mouse | |
| --- | --- |
| Double-click a title in the timeline | Edit that use of it on the record monitor, parked on it |
| Double-click a title clip in a bin (or Enter) | Edit the clip on the source monitor; uses already cut in keep their own |
| Right-click the Title tab | Done (grayed with no title being edited), New title |
| Tick Drop shadow, Outline, Box behind | Turn that part on or off |
| Click a color swatch | Choose its color in the color dialog |
| Done | Stop editing |

## The Color box

Bin ▸ New ▸ Color… (or a bin's right-click) for a new color clip; double-click one to change it.

| Mouse | |
| --- | --- |
| Solid, Linear, Radial | One color, or a gradient across the frame at an angle, or out from a center |
| Click the stops bar | A stop there, its color what was there |
| Drag a stop | Along the gradient; dragged down off the bar, taken away (two at least are kept) |
| Double-click a stop (or the bar, for one color) | Its color, from the color dialog |
| Angle (linear); Center, Reach (radial) | Where the gradient runs, typed |
| Black, White, Gray, Slate | One color, that one |
| Make, Make + Cut In | The clip in the bin; or also cut in at the record monitor's playhead for 5 seconds, on the track the source's V1 is patched to |
| OK, Cancel (changing one) | Keep the change as one undo step; put it back as it was |

## The Color panel

The correction of the item chosen in the timeline (one alone), else the top picture under the record playhead on the selected tracks; This use or its whole Track. Each drag is one undo step, seen as it goes, playing or not.

| Mouse | |
| --- | --- |
| Drag a wheel's puck | Push that part of the picture towards the color dragged to (lift: shadows; gamma: the middle; gain: highlights; offset: all of it) |
| Drag a slider | Change it: a wheel's master (its brightness), contrast, pivot, saturation, temperature, tint |
| Shift-drag a wheel or slider | A tenth as far: fine |
| Double-click a wheel | Its color back to neutral, its master kept |
| Double-click a slider | Back to its default |
| Right-click the panel | Correct this use or the whole track; bypass, reset, copy to the clip's other uses, import a look LUT…; the Color layout |
| Type in a number | That value exactly (a wheel's red, green and blue below it), one undo step |
| This use, Track | Correct this one use of the clip, or everything on its track |
| Look | A LUT from the media's library, applied last; Import a LUT file… copies one in |
| Bypass | The picture without the correction, kept to turn back on |
| Copy to other uses | The same correction on every other use of the clip in the sequence |
| Reset all | No correction |

## The Inspector

The Transform and compositing of every picture item chosen in the timeline, else of the top picture under the record playhead. Each drag is one undo step, seen as it goes, playing or not.

| Mouse | |
| --- | --- |
| Click a section's header (Transform, Effects…; not its buttons) | Open or fold it; kept so for every item until changed. A dot after its title: something in it is set (hover for what) |
| Delete, Backspace | The paint strokes or the mask shape chosen there, whichever was clicked last, removed as one undo step; in a number field the key is the field's |
| Drag a setting's name, or its slider | Change its number: position, scale, rotation, anchor, crop, opacity |
| Shift-drag a name or slider | A tenth as far: fine |
| Turn the wheel over a name, slider or number | A step a notch (a pixel, 1%, 1 degree, half a percent of crop); Shift a tenth, Ctrl ten; a run of notches is one undo step |
| Double-click a name or slider | Back to its default |
| Right-click a name or slider | Reset for that one setting, first in the section's menu |
| The chain link beside Scale | Lock Scale X and Y together, so either sets both, or unlock them (lit when locked) |
| Border, Drop shadow boxes | Turn the border or the shadow on or off, keeping their settings |
| Click a color swatch | Choose the border's or the shadow's color (turning it on) |
| Type in a number | That value exactly, one undo step; blank where the chosen items differ, and setting it gives them all that value |
| Flip, Flop | Mirror left to right, upside down |
| Blend, Alpha | The blend mode onto what is below; use, ignore or invert the picture's own alpha |
| Reset Transform, Reset border and shadow, Reset opacity and blend | Those settings back to their defaults |
| + Add effect | A blur, sharpening, a vignette or a mosaic at the end of the item's effects (also the Effects submenus) |
| An effect's box | Turn that effect off or on, keeping its settings |
| ▲ ▼ beside an effect | Do it earlier or later in the list (effects are done top to bottom) |
| ✕ beside an effect | Take that effect off |
| Mask Shape, Invert | A rectangle or ellipse on the picture, keeping what is inside it (or, inverted, outside) |
| Track matte From, Read by | Another picture track whose alpha or brightness keeps this picture (that track then not shown) |
| Track matte Show it too | Show the matte track's own picture as well |
| Right-click the panel | Lock the scale, flip, flop; copy and paste settings; the resets; blend the sequence in linear light; correct it in the Color tab |

## The Scopes panel

| Mouse | |
| --- | --- |
| Right-click a scope | Choose which it is (waveform, RGB parade, vectorscope, histogram), or show 1, 2 or 4 |

## The Compare page

Two versions of a cut compared (a bin's right-click on two chosen versions, Compare…): A or B in the source monitor, the result in the record monitor, the Compare panel under them.

| Key or mouse | |
| --- | --- |
| Down, Up | The next or the previous change |
| Right, Left | Open or close the block chosen |
| Tab | A or B in the source monitor |
| Space | Play the change round in the active monitor: A's or B's with its handles, the result's with its pre-roll and post-roll |
| Enter | Take the change (or the block) into the result, one undo step; the first take makes the result |
| Backspace | Leave the change as A has it, and on to the next; on one left, to decide again |
| F5 | A yellow "follow-up" marker where the change is, on the result (on B before there is one) |
| Ctrl+F5 | The same, with a note typed first |
| Click a piece in the lanes | Choose its change |
| Wheel, drag on the lanes | Slide the lanes |
| Ctrl+wheel on the lanes | Zoom them, about the mouse |
| Click or drag in the strip over the lanes | Go to that part of the cut |
| Whole cut | All of A and B in the lanes; choosing a change slides back into its block |
| Esc, Done | Back to the layout you were in |

## The Markers panel

The markers of what the active monitor shows, by time (Window ▸ Tools ▸ Markers): the record monitor's sequence (its own markers and its clips'), or the source monitor's clip; the line at the top says which.

| Key or mouse | |
| --- | --- |
| Click a row | That monitor's playhead to it |
| Enter, F2, double-click the name or note | Type in it, in the row; Enter keeps it (one undo step), Esc does not |
| Click a row's color | Another color |
| Delete, Backspace | Remove the chosen marker (a clip marker from its clip, every use), one undo step |
| Right-click a row | Type its name, Edit marker…, its color, go to it; next and previous marker, add a marker; remove it |
| Show | All, the sequence's own markers, or its clips' |
| Find | Only rows whose name, note or clip hold every word typed |

## The Undo history panel

Your own steps in the open project, oldest first (Window ▸ Tools ▸ Undo history); the step the project is at is in bold, those undone are dimmed below it.

| Key or mouse | |
| --- | --- |
| Click a step, or Enter on the chosen one | The project as it was after that step: Undo or Redo that many times. The steps after it stay for Redo until a new edit is made |
| Click "Before the first step" | Every step undone |
| Right-click a step | Go to this step; Undo, Redo |
| Show (the panel's header) | Every step, or only those of the sequence in the record monitor |

## The Transcript panel

What is said in what the active monitor shows (Window ▸ Tools ▸ Transcript): the source monitor's clip, or the record monitor's sequence in cut order (from its first sound track with transcribed clips, each clip's words under its name). The word playing is underlined as it plays. Fixes are kept in the take's transcript, so every project using the take sees them, and have their own undo, apart from the project's.

| Key or mouse | |
| --- | --- |
| Click a word | Choose it (the playhead stays) |
| Double-click a word | That monitor's playhead to where its sound begins |
| Shift+click | Choose every word up to it |
| Drag across words, from a word or a space | Selected as text is, letter by letter and the spaces too: the words it touches chosen |
| Ctrl+click | Add a word to the chosen, or drop it |
| Left, Right (Shift: choosing) | The word before or after |
| Ctrl+A | Choose every word |
| Mark in/out (button or right-click) | Mark that monitor around the chosen words, padded (Settings ▸ Editing) |
| Add to edit list (button or right-click) | The chosen words as a row of the Edit list |
| Ctrl+F | The search box: type words to find (case and punctuation aside); every match marked |
| Enter, F3 (Shift: the one before) | The next match, chosen (the playhead stays); Esc in the box empties it |
| Cadence (button) | Pauses shown by the space between words and their lengths, or plain text |
| Auto mark (tick box) | Choosing words marks in and out round them at once |
| Insert, Overwrite, Lift, Delete, Clear marks (buttons) | Edit by the chosen words straight from the panel (they are marked first) |
| Select all pauses (button) | Every pause of 0.4 s or more in the record sequence chosen, for Lift or Delete |
| Click / Ctrl+click a pause's length | Choose that pause alone / add or drop it |
| Follow on (button) | A clip loaded: the first word after the Edit list's last line chosen in it |
| Fix words (button), Ctrl+E | Fixing the transcript on or off; the keys below work only while it is on |
| Delete, Backspace | Take the chosen words out (struck through): noise, or words never said |
| F2, Enter | Type over the word, in place; Enter keeps it, Esc does not |
| Bring back (button or right-click) | The chosen words as whisper heard them |
| Find suspect words (button or right-click) | Point out the words likely not speech, and choose them |
| Keep (right-click) | The chosen suspect words are speech after all |
| Ctrl+Z; Ctrl+Shift+Z, Ctrl+R | Undo, redo the last transcript fix |
| Hover a word | Its timecode; what whisper heard, if typed over; why it is suspect |
| Right-click | The commands above, on the chosen words |

## The Edit list panel

Lines gathered by their words (Add to edit list in the Transcript panel), in the order Make sequence puts them end to end in a new sequence. Kept with the project; its own undo, apart from the project's.

| Key or mouse | |
| --- | --- |
| Drag rows | Another order |
| Delete, Backspace | Remove the chosen rows; with words of a row chosen below, cut them out of it |
| Ctrl+X; Ctrl+V | Cut the chosen rows (or words of a row); paste rows after the row chosen |
| Enter, double-click a row | Load it into the source monitor, marked at its in and out |
| Click a row's words | Search for them in the Transcript panel |
| Double-click a word below | That row loaded, at the word |
| Right-click a row ▸ Tracks | The tracks it brings (all, unless chosen) |
| Add, Make sequence… (buttons) | Add the Transcript panel's chosen words; make the new sequence |
| Ctrl+Z; Ctrl+Shift+Z, Ctrl+R | Undo, redo the last change to the list |

## The Page

The script's pages for a scene with its takes (the tool strip's Page).

| Key or gesture | Does |
|---|---|
| Alt+↓, Alt+↑ | The next scene, the one before |
| Click a take's column, or its slate / Ctrl+click | That take open over the page / beside those open (open already: closed) |
| Click or drag in the mini map at the grid's right | The grid moved there: down the scene, and across to the setup under the pointer |
| Right-click a setup's strip in the mini map | That setup's menu, as its heading's |
| Drag a setup's heading left or right (where it sits: above the setup's first line, or at the top of the grid once scrolled past) | The setup moved among those showing, a line down the grid showing where it will land; the scene keeps the order |
| Double-click a narrow setup's heading / an expanded setup's name | The setup expanded to a column for each take / collapsed to one column |
| Move across a setup's columns, with Thumbnails on | The picture over the setup shows the take under the pointer |
| Point at an open take's lane | Its tip: its picture, name, setup and passes, what each pass covers and its note |
| Drag the scroll bar under the grid | The setups' columns across, when there are more than fit; the page stays put |
| Delete, Backspace | The takes open over the page off the scene. One undo step; the clips stay in their bins. In the list of selections, the chosen selection off the list |
| Right-click a setup's heading, or its one column | Expand to its takes or Collapse to one column, Hide, Move left, Move right, Order setups (by name, or by where they start), Thumbnail (its own picture), its takes off the scene (all, or one) |
| Right-click a take's column | Open it over the page or Close it, Close all, Note for the pass that says the line clicked (or another), Remove it from the scene (with several open, all of them); then its setup's entries |
| Right-click a take's lane over the page, or a pass's bar in it | Close, Close all, Note for that pass… (or another), Remove it from the scene |
| Enter / Esc in a pass's note field | Keep the note / leave it as it was |
| Click the hidden button over the grid ("3 hidden") | The hidden setups, under what hid each: one chosen is shown again; Show all |
| Right-click a page of the script | The Page's ⋯ menu for that page: Hide setups with no dialogue on this page, Only setups that cover the marked lines, Show all setups, Expand all, Collapse all, Find a setup…, then the Page's other commands |
| Drag down a take's column, or a pass's bar / with Ctrl | Those lines a selection / another |
| Shift+click lines on the page | Mark a stretch of lines |
| Double-click a take's cell, or a pass's bar | That take saying the line, marked in the source monitor and played |
| Double-click a take's column or lane where it says no line (action, a heading, between speeches) | The take loaded in the source monitor at about that place on the page, worked out from the lines it says before and after |

## The Captions and Tracking panels

| Key or gesture | Does |
|---|---|
| Enter, in the Captions panel | Type into the chosen cue |
| Delete, Backspace, in the Captions panel | Take the chosen cue off its track, leaving its time empty (one undo step) |
| Delete, Backspace, in the Tracking panel | Delete the point or plane chosen in the list (one undo step; refused while tracking) |

## The Characters panel and found takes

| Do this | And this happens |
| --- | --- |
| Click a character (Ctrl+click for several) | Chosen for the search under the list |
| Type in a character's name or actor | Named everywhere their face is found; a transcript's speaker with the same name is their voice |
| Enter | Find: the takes that match open as a panel of their own |
| Delete, Backspace | The chosen characters marked Not a character: out of the list and every search (Show occasional faces and those marked not a character brings them into view, to make one a character again) |
| Right-click a character | Find their takes, Name their voice, Same person as, Not a character |
| Click a found take | Loads in the source monitor, marked round its match |
| Double-click a found take, or Space | Plays it from the match |
| Alt+→, Alt+← on a found take | Its marks round its next match, or the one before |
| Drag found takes | Out to a bin or the timeline, as from a bin |
| Right-click a found take | Load, play, next and previous match, It is a… (correct its shot), Lay out in a sequence, Keep as a bin |

## The Audio Mixer

Tracks: the faders and pans set each track. Clips: the item on each track at the record playhead, or the one chosen there; a strip says its piece's role (A1 L), and a stereo pair's strips are joined by a bar across their tops, its level and pan moving together. Each drag is one undo step, heard as it goes.

| Mouse | |
| --- | --- |
| Drag a fader | The level up or down, the handle staying under the mouse; on a selected track, every selected track's fader moves with it by the same dB |
| Click a number on a fader's scale | The level there (+12, 0, −6…), one undo step; the selected tracks moved by the same dB (Alt: it alone) |
| Alt-drag a fader | That track's alone |
| Shift-drag a fader or pan | A tenth as far: fine |
| Double-click a fader | 0 dB (the selected tracks moved by the same dB; Alt: it alone) |
| Wheel over a fader | Half a dB a notch (the selected tracks with it; Alt: it alone) |
| Type in the level box | That level exactly; -60 is silence |
| Drag the pan bar | Left or right; the selected tracks', and in Clips a stereo pair's other side, by the same amount |
| Alt-drag the pan bar | That one alone |
| Double-click the pan bar | Where it plays by default (the center, or a clip's role: a pair's left hard left) |
| Drag the puck on a surround track's pad | Where its sound sits: across left to right, down front to back (a track feeding a 5.1 or 7.1 bus, Tracks) |
| Shift-drag the puck | A fifth as far, from where it is: fine |
| Double-click the pad | The front, in the middle |
| Click the letters over the pad | The surround panner: a larger pad, Center, LFE send, and the speakers lit by where the sound is |
| Right-click a strip | Mute or solo its track, Reset the level to 0 dB, Reset the pan, Surround panner… on a surround track (Alt on the double-clicks: it alone); the Mixer sets the tracks or the clips |
| Tracks, Clips | What the faders and pans set |
| M, S on a strip | Mute or solo that track, as the timeline's M and S do: heard at once, not an undo step |

## Toolbars and buttons

The top and side toolbars, the monitor buttons under source and record, and any panel's bar of buttons.

| Mouse | |
| --- | --- |
| Click a button | Runs its command, as its key does; the focus stays where it was |
| Hover a button | Its name and key |
| Drag a toolbar's grip | Dock it at another edge of the window, or float it; down a side, a bar wider than tall turns round. The monitors go blank while it is held, as for a divider. Above the timeline is not an edge: use Put it |
| Right-click a toolbar, Put it | Along the top, above the timeline (a band as wide as the timeline, below the monitor buttons; the toolbars there lie side by side), along the bottom, down the left or right |
| Right-click a bar | On a button: Run it, Change its key… (the Keyboard panel waiting for its key), F1 its help; then Customize buttons… (or Done customizing), its slots (across × down: one of them 1 or 2), button size, what shows under the buttons (nothing, keys, names), take off a button or empty a slot, put a divider or the monitor letter in a slot, put back its default buttons; hide a toolbar, close the monitor buttons |
| Click » at the end of a bar | The buttons there is no room for, as a menu |

While the Buttons panel shows (Edit ▸ Buttons and icons ▸ Buttons…, or Customize buttons… on a bar's right-click), the bars are being customized:

| Mouse | |
| --- | --- |
| Drag a tile from the Buttons panel onto a bar | Puts that button there: onto a slot (in its place), or between two (the ones after move along into the next empty slot) |
| Click a tile | Choose it: its name, key and what it does show below |
| Double-click a tile, or Add to the top toolbar | Adds it to the top toolbar's first empty slot (a slot is added if there is none) |
| Right-click a tile | Run it; add it to the top toolbar, the side toolbar or the monitor buttons; Change its key…; F1 its help |
| Add to the side toolbar, Add to the monitor buttons | The chosen tile into that bar's first empty slot |
| Drag a button on a bar | Moves it: to another slot or bar; onto another button, the two swap |
| Ctrl-drag a button | Copies it |
| Drag a button off every bar, or click its × | Takes it off |

Nothing that resizes a bar (its slots, size, labels, showing or hiding it) happens while playing.

## Panels and pages

| Mouse | |
| --- | --- |
| Drag a panel's tab | Move the panel: onto a tab group (as a tab, or beside it: left, right, top, bottom), onto a window's page tabs (a page of its own), or off every window (a window of its own) |
| Right-click a panel's tab | The panel's menu: expand it to fill the window (or put it back), its commands, each with its key, run on that panel, Text size ▸ (larger, smaller, the usual size), then moving it (the same ways as dragging) and closing it |
| ` (backtick) | Expand the panel under the mouse (else the focused one) to fill its window; again, put it back as it was (the layout kept is never changed by it). Playing, refused if it would hide or resize a monitor |
| Hold a dragged panel over a page's tab | That page opens, to drop the panel into it |
| Drag a page's tab along | Put the page in another place among them |
| Right-click a page's tab | Move it to a new window or another window; Rename…; Save layout as…, Default layout |
| Drag a divider | The two panels touching it change |
| Drag where dividers cross (the cursor shows four arrows) | Move them together, the panels each side of each sharing the change in proportion; bars of buttons keep their height |
| Shift-drag where dividers cross | Move them together, only the panels touching each divider changing |
| » at the end of a row of buttons | The buttons there is no room for, as a menu |
| Click a tool on the tool strip (down the window's left: Projects, Mixer, Inspector, Undo history, Color, Title, Titler, Markers, Output, Transcript, Edit list, Page, Performances, Characters, Tracking, Particles) | That tool over the bin area, in the same place (nothing else moves); clicked again, the bins come back |
| Click Bins at the top of the tool strip | The bins again, in place of the tool (also Window ▸ Show the bins) |
| Drag a tool's button off the tool strip | Docks that tool where it is dropped, as a panel's tab does (beside the bins, say, to see both); its button leaves the strip until it is back |
| Drag a panel onto the tool strip (or onto the Bins panel) | Puts it among the tools again, shown over the bins |
| Drag the Bins panel's tab | Moves the whole bin area where it is dropped: the folders, the open bins and the tools with them |
| Drag a panel (or the Bins panel's tab) to within a finger's width of the window's edge | Docks it beside everything on that page, along that edge: top to bottom down the left or right, or right across the top or bottom; the highlight shows the strip it will take |
| Right-click the tool strip | Close it to its chevron (or open it again); Show the bins |
| The chevron at the top of the tool strip («, ») | Close the strip to the chevron and TOOLS written down it, or open it again (also Window ▸ Toolbars ▸ Tool strip) |
| Click TOOLS on the closed tool strip | Opens it again |
| Esc in a tool over the bins | The bins again (not while typing in a field) |

A tab group needs only the room of the tab showing; a panel of controls (Output, Color, Title, Audio Mixer) made smaller than it needs scrolls.

While playing, dividers and tabs don't move and a tip says "Stop play to resize".

## The Modern shell

The same keys as anywhere; what the mouse does in Modern's own parts (Window ▸ Layouts ▸ Modern).

| Key or mouse | |
| --- | --- |
| Click a tool on the rail, or a tab down the other edge | Its drawer drawn out, over what is beside it; click it again to put it away. One drawer is out at a time |
| Drag a drawer's outer edge | Wider or narrower; it opens at that width next time |
| Pin, at the top of a drawer | The tool docked beside the monitors, staying while other drawers come and go |
| Right-click a tool on the rail, or its tab | Pin it beside the monitors, or Back into its drawer |
| Menus, in the top right corner | The menus along the top edge, gone again once a command is chosen (or Menus is clicked again) |
| Pin, beside Menus | The menus kept along the top; Unpin lets them go after a command again |

## Scene grouping in the timeline

With Scene grouping on (the timeline's header), what the mouse does on its tracks; a locked track's lane is as always.

| Key or mouse | |
| --- | --- |
| Drag a scene's block | The scenes move aside as it goes; let go, the whole scene moves there, its overlapping sound with it (one undo step), any sound with no room asked about first |
| Esc while dragging, or while asked | The drag dropped, or the scene put back |
| Click a block / Shift+click | That scene chosen / added to the chosen, or taken away |
| Right-click a block | Join, split, keep shots as their own scene, rename, back to the slates; Scene grouping's own entries |
| Double-click a scene's name | Rename it |
| Double-click a block elsewhere | Scene grouping off, the playhead on the scene's first frame |

## The Paper shell

The same keys as anywhere (marks, Insert and Overwrite, play); what the mouse does on Paper's pages.

| Key or mouse | |
| --- | --- |
| Click a word on the cut page / Shift+click | That word chosen / the words up to it chosen |
| Drag across words on the cut page, or in the source page's Take or Transcripts | Selected as text is, letter by letter and the spaces too: the words it touches chosen |
| Choose words on the cut page while the source page shows Readings | Every take saying them listed there |
| Double-click a word on the cut page | The record monitor on it |
| Z, X on the cut page | Take out, or Lift, the chosen words (a preview first: Keep or Drop); with none chosen, Extract and Lift of the marked stretch as everywhere |
| Double-click a line, Against the script | The record monitor where the cut says it |
| Choose words in the source page's Take | The source clip marked round them |
| Choose words in the source page's Transcripts / click a clip's name there | Their clip loaded, marked round them / the clip loaded |
| Up, Down in the source page's Readings | The previous or next reading, loaded marked round its words |
| Click the time strip / drag across it | The record monitor there / marked in and out |
| , and . (M and / ten frames) while a change is tried (Take out, Lift, a reading) | Its end a frame earlier or later; with Shift, its start |
| Enter, Esc in the source page while a reading is tried | Keep it / back to the cut's own |

## The Flow canvas

The same keys as anywhere (marks, splice and overwrite, lift and extract, trim mode, play); what the mouse does on the canvas.

| Key or mouse | |
| --- | --- |
| Drag a card | Placed there; nothing in the cut changes |
| Alt+drag a card (Option on a Mac) | Out of the flow, the place in the cut nearest it lit; let go, it moves there with its sound (one undo step) |
| Esc during an Alt+drag | Back as it was |
| Drag a card's knot (the ring under it) onto the thread between two others | It moves there in the cut, staying where it is on the canvas |
| Click a card | The record monitor on the piece's first frame; its source opens under it |
| Click the thread between two cards | That join chosen: the record monitor on the cut |
| Double-click the thread between two cards | Trim mode on that join |
| Click a card's sound badge | Its sound opened under it, or closed |
| Drag a clip from a bin, the source monitor's picture, or one of Find's results onto the canvas or the shelf | A loose card of that stretch |
| Drag a loose card onto the thread between two cards / onto a card / onto a gap's card | Inserted there / replaces that piece at its length / fills the gap |
| Enter in Find | The results, grouped by kind |
| Click a scene's ▾ (on its name) | The scene closed into one card; click its ▸, or double-click it, to open it |
| Shots \| Scenes in the header | Every scene closed, or every scene open |
| Alt+drag a closed scene | Out of the flow; let go, the whole scene moves to the place lit (one undo step) |
| Right-click a card | Match frame, Play from here, Find in bin, its scene's commands, Arrange |
| Right-click a scene (open or closed) | Close or open it, Match frame, Rename, Join with the next scene, Arrange |
| Right-click the canvas | Close or open every scene, Group as a scene, Arrange |
| Alt+double-click the thread / a joint | A joint put in the thread there / taken away |
| Drag a joint | The wire routed through it |
| Right-click the thread or a joint | Trim this join, Add a joint here, Remove this joint, Remove this join's joints, Tidy the wires |
| Hover over a dashed line | Which cards it joins, their clip and what each uses |
| Alt+M (or Map in the header) | The canvas map shown or hidden |
| Ctrl+Z / Ctrl+R (Ctrl+Shift+Z) on the canvas | Undo / redo the canvas's own changes and the project's edits, newest first |
