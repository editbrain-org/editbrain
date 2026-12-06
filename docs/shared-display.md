# The shared display

How the engine's pictures reach a monitor in the interface. The engine composites, paces
and plays; the interface only shows the frame it is handed. What is built is described
call by call in [engine.md](engine.md), "Shared display"; this page says why it is built
this way, and how each system does it.

## The decision

The engine hands finished frames to the interface through shared GPU textures. One design,
a backend for each system: exported Vulkan memory on Linux, D3D11 shared textures on
Windows, IOSurfaces on macOS.

Before it, the interface passed a monitor's window id to the engine, and the engine
presented into that window with a swapchain of its own. That was fast, but every fault it
had came from presenting into a window it did not own:

| Problem | Measured (NVIDIA, X11) |
| --- | --- |
| Resizing a monitor | The shell held up 50 to 370 ms while the swapchain was rebuilt |
| Opening a menu or a tip | About 80 ms, 160 to 250 ms for a tip |
| The shell's window destroyed under the swapchain | The GPU device lost about 2 times in 5 |
| The shell crashing while playing | A driver lock held for over two minutes |
| Wayland, macOS | Not possible: one process cannot present into another's window |

Shared textures keep the engine headless, a crash on one side from reaching the other, and
clients in any language. The engine now makes no swapchain at all. `EDITBRAIN_DISPLAY=window`
goes back to the old way.

## How it works

```
 Engine process                          Interface process (shell)
 +-----------------------------+         +------------------------------------+
 | Decode, cache, timeline     |         | Panels, timeline, controls         |
 |            |                |         |                                    |
 | Compositor and pacer        |         | Viewer (a native library,          |
 |            |                |  shared |  a thread for each monitor)        |
 | Pool of 3 textures      ----+-------->|            |                       |
 |                             |  GPU    | Screen, at its own refresh         |
 +-----------------------------+  memory +------------------------------------+
     | Ready: "frame N is in texture k"                               ^
     +----------------------------------------------------------------+
     ^ Free: "texture k can be drawn over"                            |
     +----------------------------------------------------------------+
```

- **The pool.** For each viewer the engine makes three shared textures and composites into
  them (`crates/compositor/src/shared.rs`, `shared_win.rs`). A new window size is a new pool.
- **The messages.** A few words on a socket beside the engine's for each frame: `Ready` when
  a frame is in a texture, `Free` when the viewer has finished with it (crate `frameshare`).
- **The viewer.** A native library the shell loads (`crates/viewer`, loaded by
  `editbrain/qt.py`): it imports the textures and draws them into the monitor's window on a
  thread of its own for each monitor, never waiting on the Python thread.
- **Sync.** The GPU itself says when a frame is finished, so a texture is never read half
  drawn. The engine sends `Ready` only once its GPU work is done (a handoff thread).
- **Pacing.** The viewer shows frames in order, one a refresh, and gives each back. The
  engine is paced by textures coming back, as a swapchain paced it, and measures the screen's
  refresh from them.
- **One GPU.** Engine and viewer must be on the same GPU, and the viewer checks. A viewer
  that cannot draw hands the window back, and the engine presents into it the old way.
- **The engine's own window, and old clients.** The engine's window, and any window a client
  gives by id (`SetViewer {window}`), are drawn by the same viewer running inside the engine.

### Viewers come and go

A panel can be closed, rebuilt or reopened, and the whole shell restarted or killed, without
touching the engine. A new viewer is given the current frame at once. One that closes, or
stops answering, has its pool freed. One viewer's failure never touches another monitor.
`shared_display_check` kills clients while both monitors play: no device has been lost.

## Linux

- **Textures:** Vulkan images made with exportable memory (OPAQUE_FD) and wrapped as wgpu
  textures, so the drawing needs no raw Vulkan.
- **Handing over:** file descriptors passed over the Unix socket.
- **Sync:** where the GPU can export semaphores, each frame is handed over as the Vulkan
  standard asks: the image released to the external queue family and a semaphore signaled,
  which the viewer waits on. Elsewhere, the handoff thread's wait alone.
- **The viewer draws with** OpenGL (EGL on XCB). GL needs no new surface when a window
  resizes, and swapchains were where the driver failed.
- **Not built:** native Wayland (the shell runs under XWayland).

## Windows

There were two routes. **A** was Linux's design with Windows handle types: Vulkan exports,
an OpenGL viewer. **B**, the one built, has the textures made by D3D11 and the viewer draw
with D3D11.

Why B:

1. **Which GPU.** On a laptop with two GPUs, an OpenGL context in the shell's process lands
   on whichever GPU drives the screen, which changes with the laptop's display mode. D3D11
   opens the adapter the engine names, so the choice is the engine's.
2. **Drivers.** Shared D3D11 textures are what every Windows driver supports for sharing
   between processes. OpenGL's import of Vulkan memory is least certain on AMD and Intel.
3. **Presenting.** A flip-model swapchain with its waitable object is Windows' own way to
   show one frame a refresh. It works on a child window, which a monitor widget is.

How B works:

- **Textures:** a small D3D11 device in the engine, on the same adapter as its Vulkan, makes
  the textures; Vulkan imports them and draws into them.
- **Sync:** one D3D11 fence for each pool, imported into Vulkan as a timeline semaphore. The
  engine signals each frame's number with its GPU work; the viewer waits for that number.
- **The viewer draws with** D3D11 into a flip-model swapchain on the monitor's window
  (`crates/viewer/src/d3d.rs`). A new size is `ResizeBuffers`, no new swapchain.

### Handing handles over

Windows cannot pass a handle along a pipe as Unix passes a descriptor. So:

1. The viewer connects to a named pipe beside the engine's, open only to the same user and
   the system, and to local clients.
2. The engine asks the pipe which process is at the other end. The viewer's hello carries
   its process id too, and a mismatch is refused.
3. The engine duplicates each handle into that process (`DuplicateHandle`, closing its own
   copy in the same call) and sends the handle's value (`platform::duplex`).
4. The viewer owns each handle it is given and closes it once imported. Only handles that
   keep their object alive are used (NT handles), never global names any process could open.

The pipe's reads and writes are each overlapped: on a pipe opened for ordinary I/O, Windows
makes a write wait behind a waiting read. The protocol's messages are the same on both
systems; the extra words Windows needs are ones Linux sends as zero.

### Found while building it

- D3D11 destroys released objects only when its context is flushed. The engine's D3D11
  device never draws, so it flushes after letting a pool go, or handles pile up.
- The spikes are kept: `spikes/display-share` (Linux) and `spikes/display-share-win`.

## macOS

macOS 14 or later (the viewer's display link is the view's own, `NSView.displayLink`).

- **Textures:** IOSurfaces, BGRA with 8 bits a channel, each with a Metal texture made on
  it on wgpu's own Metal device and handed to wgpu as a texture to draw into
  (`crates/compositor/src/shared_mac.rs`). The compositor's last pass writes the target's
  own order.
- **Handing over:** a Mach port of each surface. A Mach port can't go along a Unix socket,
  so beside the viewer socket the engine has a Mach service of its own, named for that
  socket in the user's bootstrap namespace (`crates/frameshare/src/mach.rs`). A viewer
  sends the service a port of its own, with the window id its hello names, and the engine
  sends each image's surface port to it; the messages on the socket are the ones Linux
  and Windows send, the pool's `kind` saying IOSurface. Who sent each Mach message is the
  kernel's word, its audit token: the engine takes a viewer's port only from the process at
  the other end of the socket (`LOCAL_PEERPID`, which the hello's pid must match too) and
  of the same user, and a viewer takes surfaces only from the engine's process. Global
  IOSurface ids, which any process could open, are not used. The service's name is held
  while its receive right lives, so an engine lets go of it as it stops, before it says
  so and before StopEngine is answered: an engine started at once on the same socket
  finds the name free. While another live process still holds it, bootstrap answers
  1100 (`BOOTSTRAP_NOT_PRIVILEGED`), and a starting engine asks again every 100 ms for up
  to 5 s before saying another engine on the socket is still running.
- **Sync:** none of the images' own. The engine says a frame is ready once its GPU work has
  finished, and on Apple silicon the surface holds it for every reader then.
- **The viewer shows** each surface as the contents of a layer of its own in the monitor's
  view (a Qt widget's NSView, given by `eb_viewer_open_view`): nothing is drawn in the
  shell, and the window server reads the surface. The view's display link wakes the
  viewer each refresh, and a frame is shown for one refresh, as on Linux. The link calls
  on a thread of the viewer's own, not the main thread's run loop: there, every moment
  the shell's Python holds the main thread would be a refresh not shown (150 ms held each
  second showed 51 frames a second), and the engine, paced by the viewer, would wait with it.
- **Giving images back:** an image goes back to the engine the refresh after it was
  replaced, 8.5 ms into it. The window server lets a replaced surface go either before
  that refresh's display-link call or about 7.7 ms after it (`IOSurfaceIsInUse`); given
  back as let go, the engine, paced by them, would have its images now at the start of a
  refresh and now 7.7 ms in, two in one refresh and none in the next, and count the long
  gaps as refreshes missed. At one point past both, its pace is even. The cost is where in
  the refresh the engine starts: it has about 8 ms to have the next frame ready for the
  next refresh, where Linux has the whole of one. So a pool has four images on macOS, not
  three: with three, the engine had nothing to draw into from the moment it submitted a
  frame until the next image came back, and a frame the GPU took more than about 6 ms
  over was ready after the refresh it was for. The pace then locked at two refreshes in
  three (shown, shown, missed), whatever the GPU time between 6 and 16 ms. With the
  fourth it draws the next frame at once. At 60 frames a second on a 60 Hz screen, a
  minute each: one HD layer (GPU 2.3 ms a frame) 3,601 frames with three images and
  3,601 with four; two layers on a 2560 by 1440 canvas (4.8 ms) 3,564 and 3,602; two on
  a 3840 by 2160 canvas (6.9 ms, 95% under 10.6) 2,429 and 3,602. A surface
  still in use 12 ms in is given back anyway and counted in the viewer's `held_long`:
  the frame that replaced it is on the screen by then, and the engine draws the whole of
  the next frame over it. A capture of the window (`screencapture` of it,
  `CGWindowListCreateImage`) can keep the surface shown at that moment in use for as long
  as its pool lasts; a surface in use when its turn to be shown comes is known to be
  kept so, and goes back with the rest. Captures of the playing window taken while one
  is kept each hold one whole frame.
- **Not seen:** a view covered by another window, or moved off the screen's edge, gets
  its display-link calls as before and plays as before. With the display asleep there
  are none: the engine paces by its own timer (as when a viewer stops giving images
  back) and counts no refresh missed. A window minimized has its monitors let go, as a
  hidden panel does.
- **Scale:** the image's size is the view's in pixels, at the window's backing scale,
  read each refresh: a window moved to a screen of another scale gets a pool of its new
  size.
- **Color:** the surfaces are untagged, and the window server puts an untagged surface's
  values into the display's color space unchanged: the engine's display transform is what
  is seen, as on Linux and Windows. A gray ramp and full primaries read back from a capture
  of the window, in the display's own profile, are the values written.
- **Scopes:** shown through a viewer too, since the engine can't put pixels into another
  process's view. A viewer says hello with a third role, a scope's, and the engine keeps
  it for `SetScopes`: the window a scope is asked into is the id that viewer said hello
  with (`eb_viewer_window`; `editbrain.qt.Monitor.window_id()` opens the viewer and
  answers with it). Each scope has a pool of four IOSurfaces with no texture
  (`PlainSurface`): the engine paints the scope on the processor, as on Linux and
  Windows, writes it into a free surface and says it is ready; the viewer shows it and
  gives the one before back, as a monitor's. A sample that finds every surface with the
  viewer is not painted. A scope viewer's new size makes a new pool and the scope is
  painted again from the last sample. Hidden, the panel asks for no scopes and its
  viewers stay, showing the last picture to nobody.
- **Priority:** the threads a frame waits on take the user-interactive
  quality-of-service class themselves: the engine's render thread and the two that pass
  the viewer's messages to it and say a frame is ready, and the viewer's two threads (the
  upload threads take user-initiated). Without it they share the default class with
  every other program, one run with `nice` among them: with every core busy encoding at
  nice 19, a monitor showed 55.6 frames a second, 142 refreshes missed in 30 s, the
  engine waiting each time for an image given back; with it, 60.0 and none or one.
- **GPU time:** the render statistics' `max_gpu_us` is the longest a frame took from
  its submission to the GPU finishing it (the engine waits for that before saying the
  frame is ready); the other times there are the processor's part.
- **Read back:** `eb_viewer_read` copies out the picture a viewer's layer shows, from its
  surface, as the engine wrote it. The checks read a monitor's or a scope's picture that
  way, in their own process (`check_media.MacWindows`), where Linux reads the window from
  X: nothing is asked of the window server, so no permission to record the screen is
  needed, and what the window server does with the surface afterwards is not seen.
- **Refused:** a window given by id (`SetViewer {window}`, `EDITBRAIN_DISPLAY=window`) and
  the engine's own window. One process can't present into another's window here, so a
  viewer that can't show a monitor says why and nothing presents in its place.

## Measured

| Measure | Linux (NVIDIA, 60 Hz) | Windows (NVIDIA laptop GPU, 144 Hz) | macOS (Apple M4, 60 Hz) |
| --- | --- | --- | --- |
| Rate | 60.0 frames a second, no refresh missed | The panel's rate | 60.0 frames a second, 3,600 in a minute; the engine missed 0 to 2 refreshes a minute |
| Handoff for each frame | | Median 0.40 ms, worst 0.95 to 3.3 ms | |
| Cold scrub, command to screen | | 26.8 ms (five HD layers), against 48.6 ms the old way | |
| Clients killed while both monitors play | 200: no device lost, the engine answering within 5 ms | 30: no device lost, answering within 2 ms | 30: no device lost, answering within 1 ms, its Mach ports 505 before and 506 after |
| Resize | | The next frame about 7 ms after | Followed, with a pool at the new size |
| Four scopes shown while the record monitor plays, a minute | | | The monitor's 3,600 frames with them and without; the engine missed 0 with them, 1 or 2 without; each scope 24 pictures a second (the sequence's rate) |

On Windows it was also run with the engine on the laptop's integrated Intel GPU: every
frame right, the device kept.

## Known gaps

- Linux's semaphore hand-over has been run on NVIDIA only.
- No Windows machine with only an AMD or Intel GPU has been tried. Where it fails, the
  viewer never draws and the window falls back to the old way.
- macOS: the window server lets a replaced surface go either about a refresh later or
  within 3 ms, staying with one for many minutes at a time; what moves it from one to the
  other is not known (not load, input, the pointer, the window's place or a window over
  it). The viewer gives images back the same way under both.
- macOS: a window moved between screens of different backing scales has not been tried
  (the machine it was built on has one screen).
- The added delay between picture and sound (the copy, and at most one refresh) has not
  been measured with a camera; `SetDisplayLatency` cancels it.

## Not built

- **Native Wayland.**
- **Idle when nobody is watching.** With no viewer and nothing else using the picture
  (scopes, a frame grab, a render), the engine would stop compositing and decoding ahead,
  the transport and sound running on.
- **Outputs to other programs** (Syphon on macOS, Spout2 on Windows, NDI or a virtual camera
  on Linux): an output would attach as a viewer with no window and take the same textures.
  See [future.md](future.md), Display outputs and routing.

## Alternatives rejected

| Option | Why not |
| --- | --- |
| The compositor, or the whole engine, inside the interface's process | The engine no longer outlives the interface; a GPU or decode crash takes the interface down; another interface would have to rebuild playback |
| The engine opening its own monitor windows | Least code, but no docked monitors |
| Passing a window handle on Windows as the id was passed on X11 | The same class of fault, the engine presenting into a window it doesn't own, and nothing for macOS |
| Route A on Windows (Vulkan exports, an OpenGL viewer) | The viewer's GPU would follow the laptop's display mode; see Windows above |
| A keyed mutex for sync on Windows | It goes in a part of the GPU submission wgpu does not let a caller add to |
