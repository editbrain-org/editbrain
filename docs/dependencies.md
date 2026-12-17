# Dependencies and Licenses

editbrain itself is GPL-3.0-or-later with additional terms (LICENSE, ADDITIONAL-TERMS). Every dependency is recorded here when it's added; each must be compatible with the GPLv3. All are permissive except PySide6 (LGPL-3.0, for the shell), audio_thread_priority (MPL-2.0, file-level), the system FFmpeg libraries (see the flag below) and some test-media tools that are never shipped (see below).

| Dependency | Version | License | Used by | Why |
| --- | --- | --- | --- | --- |
| rustybuzz | 0.20.1 | MIT | `titler` | Text shaping (HarfBuzz's, in Rust) |
| unicode-bidi, unicode-linebreak, unicode-script | 0.3.18, 0.1.5, 0.5.9 | MIT OR Apache-2.0; Apache-2.0; MIT OR Apache-2.0 | `titler` | Right-to-left text, line breaking, scripts |
| tiny-skia | 0.11.4 | BSD-3-Clause | `titler` | Drawing titles (anti-aliased paths, gradients); decodes PNG |
| resvg, usvg | 0.45.1 | Apache-2.0 OR MIT | `titler` | SVG pictures in titles (0.45: the release on tiny-skia 0.11) |
| tapnet (BootsTAPIR, PyTorch) and its weights | commit ceedd60 | Apache-2.0 (code and weights) | the learned point tracker (its own venv, scripts/tracker_setup.sh) | Point tracking through occlusion; installed at setup, not shipped |
| SAM 2 (sam2, PyTorch) and SAM 2.1 small and base-plus weights | commit 2b90b9f | Apache-2.0 (code and weights) | automatic masking (its own venv, scripts/segment_setup.sh) | Segments an object from clicks and follows it through a shot; installed at setup, not shipped; its optional CUDA extension not built |
| pycolmap (COLMAP, with GLOMAP's global mapper) | 4.2.1 | BSD-3-Clause | the camera solve (its own venv, scripts/solve_setup.sh) | Structure from motion: a shot's 3D camera; installed at setup, not shipped |
| rmp-serde | 1.3.1 | MIT | `engine` | Paint strokes kept beside the project as MessagePack (the spec's choice) |
| clap-sys | 0.5.0 | MIT OR Apache-2.0 | `plughost`, `test-plugins` | The CLAP plugin interface (its C headers as Rust), to host CLAP plugins in editbrain-plughost |
| cc | 1.9.0 | MIT OR Apache-2.0 | `ofxhost` (to build), `decode` | Compiles the C part of the OpenFX host: the calls the standard declares with a variable number of arguments |
| libloading | 0.8.9 | ISC | `plughost` | Opening a plugin's library (dlopen) in editbrain-plughost, never in the engine |
| livi, lilv, lilv-sys | 0.9.0, 0.3.1, 0.3.0 | MIT | `plughost` | Hosting LV2 plugins in editbrain-plughost: a bundle's Turtle read, its ports run, its state kept |
| lv2-sys, lv2_raw, ringbuf | 2.0.0, 0.3.2, 0.5.3 | MIT OR Apache-2.0; ISC OR MIT OR Apache-2.0; MIT OR Apache-2.0 | `plughost` (through livi; lv2_raw also directly, for the LV2 features livi gives an editor) | The LV2 headers as Rust; livi's worker queue |
| liblilv-0 (the system's) | 0.28 | ISC | `plughost` (linked by lilv-sys) | LV2's reference host library; not in the engine |
| x11rb | 0.14.0 | MIT OR Apache-2.0 | `plughost` | The window a plugin's own editor goes in (X11, as the shell's windows are on XWayland), in editbrain-plughost |
| vst3, com-scrape-types | 0.3.0, 0.1.1 | MIT OR Apache-2.0 | `plughost`, `test-vst3` | The VST 3 interfaces as Rust (generated from the SDK's headers, MIT since VST 3.8), and implementing COM objects, to host VST3 plugins in editbrain-plughost |
| rmp | 0.8.15 | MIT | `engine` (through rmp-serde) | MessagePack itself |
| png | 0.17.16 | MIT OR Apache-2.0 | `particles`, `engine` | Sprite pictures (PNG) for particles; automatic masks' mattes, a gray PNG a frame |
| zune-jpeg, zune-core | 0.4.21, 0.4.12 | MIT OR Apache-2.0 OR Zlib | `titler` | JPEG pictures in titles |
| opencv-python-headless | 4.10 or later | Apache-2.0 | face worker (its own venv, scripts/faces_setup.sh) | Finding faces; downloaded at setup, not shipped |
| YuNet, SFace face models | 2023mar, 2021dec | MIT; Apache-2.0 | face worker | Face detection and recognition (OpenCV Zoo); downloaded at setup, checked by SHA-256 |
| audiotsm | — | MIT | dialogue synthesis | Fitting a line to a length (WSOLA) |
| prost | 0.14.4 | Apache-2.0 | `api`, `engine` | Protobuf messages in Rust |
| prost-build | 0.14.4 | Apache-2.0 | `api` (build) | Generates Rust from `proto/` |
| protox | 0.10.0 | MIT OR Apache-2.0 | `api` (build) | Pure-Rust protobuf compiler, so no system `protoc` |
| thiserror | 2.0.21 | MIT OR Apache-2.0 | `media`, `timeline`, `project` | Error types |
| ash | 0.38.0 | MIT OR Apache-2.0 | `spikes/gpu-share` | Raw Vulkan |
| nix | 0.31.3 | MIT | `spikes/gpu-share` | Passing file descriptors over Unix sockets |
| rusqlite | 0.40.2 | MIT | `ingest`, `project` | Catalog and job queue; the project file |
| libsqlite3-sys (bundled SQLite) | 0.38.2 | MIT; SQLite itself is public domain | `ingest`, `project` | Builds SQLite in, so no system library |
| serde, serde_json | 1.0.229, 1.0.154 | MIT OR Apache-2.0 | `ingest`, `timeline`, `project`, `sync`, `title`, `engine`, `color`, `scopes` | ffprobe JSON, stored plans, timeline and title JSON, settings types |
| clap | 4.6.7 | MIT OR Apache-2.0 | `ingest`, `engine`, and the `cache`, `audio`, `transport` checks | Command line |
| blake3 | 1.8.7 | CC0-1.0 OR Apache-2.0 | `ingest` | Content hash of camera originals |
| anyhow | 1.0.104 | MIT OR Apache-2.0 | `ingest`, `cache`, `audio`, `transport`, `compositor`, `engine` | Error context |
| libc | 0.2.191 | MIT OR Apache-2.0 | `ingest`, `cache`, `audio`, `engine` | Thread priorities, page-cache hints, the real-time CPU limit signal, FFmpeg's pipes and its clean-up |
| memmap2 | 0.9.11 | MIT OR Apache-2.0 | `ingest` | Reads waveform peak files mapped into memory |
| cc | 1.9.0 | MIT OR Apache-2.0 | `decode` (build) | Compiles the C shim over libavcodec |
| pkg-config | 0.3.34 | MIT OR Apache-2.0 | `decode` (build) | Finds the FFmpeg libraries |
| libavcodec, libavutil (system) | 63.1 / 61.1 (FFmpeg 9.0.2) | LGPL-2.1+, built by the distribution with `--enable-gpl --enable-version3`, which makes them GPL-3.0: compatible with editbrain's GPL-3.0-or-later | `decode` (dynamically linked) | DNxHR decode |
| cpal | 0.18.2 | Apache-2.0 | `audio` | Audio output stream (ALSA host) |
| alsa, alsa-sys | 0.11.0, 0.4.0 | MIT OR Apache-2.0; MIT | `audio` (via cpal) | ALSA bindings; need `libasound2-dev` to build |
| rtrb | 0.4.0 | MIT OR Apache-2.0 | `audio` | Lock-free ring buffers between threads |
| audio_thread_priority | 0.35.1 | MPL-2.0 (file-level copyleft: linking is fine, changes to its files must be shared) | `audio` | Real-time priority through RtKit; needs `libdbus-1-dev` to build |
| dbus, libdbus-sys | 0.6.5, 0.2.7 | MIT OR Apache-2.0 | `audio` (via audio_thread_priority), `engine` | Talks to RtKit: real-time audio, and raised priority for the render and upload threads; need `libdbus-1-dev` to build |
| wgpu | 30.0.1 | MIT OR Apache-2.0 | `compositor`, `engine` | The GPU: compositing, presenting into windows (Vulkan here), the render readout, scopes |
| winit | 0.30.13 | Apache-2.0 | `engine` | The engine's own viewer window and its event loop |
| x11rb | 0.13.2 | MIT OR Apache-2.0 | `engine` | Asks X about client windows the engine presents into: their size, and whether they are gone |
| pollster | 1.0.1 | Apache-2.0 OR MIT | `compositor`, `engine` | Waits on wgpu's futures |
| bytemuck | 1.25.2 | Zlib OR Apache-2.0 OR MIT | `compositor` | Shader parameters and textures as bytes |
| signalsmith-stretch | 0.1.3 | MIT | `audio` | Speed changes with the pitch kept (time-stretching) |
| pbkdf2, sha2, getrandom | 0.12.2, 0.10.9, 0.3.4 | MIT OR Apache-2.0 | `engine` | The production AI level's password, kept hashed with a random salt |
| grpcio-tools | 1.85.1 | Apache-2.0 | Python dev tool | Generates Python from `proto/` |
| protobuf (Python) | 7.36.2 | BSD-3-Clause | Python API | Protobuf runtime |
| PySide6 (PySide6_Essentials, shiboken6) | 6.12.0 | LGPL-3.0 (or GPL-2.0/3.0) | Python shell | Qt for the interface; LGPL: used as a library, unchanged, it can be replaced by the user |
| numpy | 2.5.4 | BSD-3-Clause | Python shell, checks | The timeline's waveforms, drawn a tile at a time as arrays; the checks' pixel and sample comparisons |
| ComfyUI (not bundled) | the user's | GPL-3.0 | Generators (`python/editbrain_gen`) | Runs image, video and sound models; a separate program editbrain starts and talks to over HTTP, never linked or shipped. Set up ComfyUI fetches its tested release (v0.43.2) from GitHub, with PyTorch (BSD-3-Clause) for the NVIDIA driver, into an environment of its own. Its workflow templates (MIT) are the source of the shipped workflows |
| mcp (with mcp-types) | 2.3.0 | MIT | AI connector (`python/editbrain_ai`) | The Model Context Protocol server Claude Code and other AI clients plug into |
| anthropic | 2.3.0 | Apache-2.0 | The Assistant (`python/editbrain_ai/assistant.py`) | Talks to Claude |
| keyring, cryptography | 25.7.0, 50.0.2 | MIT; Apache-2.0 OR BSD-3-Clause | The Assistant, services elsewhere | Keeps the person's API keys in the desktop's key store |
| pyavb, pyaaf2 | 1.4.0, 1.7.1 | MIT | The Avid converter (`python/editbrain_avid`, its own venv by scripts/avid_setup.sh) | Reads Avid bins, and MXF media's headers |
| mypy | 2.4.1 | MIT | The Avid converter's venv | Holds the converter to strict types (python/avid_check.py) |
| pydantic, anyio, jsonschema, pyjwt, typing-inspection; starlette, uvicorn, sse-starlette, httpx2; python-multipart, opentelemetry-api; typing-extensions | 2.14.2, 4.15.1, 4.26.0, 2.15.1, 0.4.4; 1.10.0, 0.54.0, 3.6.0, 2.16.0; 0.0.32, 1.45.2; 4.16.0 | MIT; BSD-3-Clause; Apache-2.0; PSF-2.0 | AI connector (via mcp) | What the MCP library needs; the web parts are unused (the connector talks over stdio) |
| proptest | 1.12.0 | MIT OR Apache-2.0 | `color` (tests only) | Property tests |
| fontdb | 0.24.0 | MIT | `title`, `titler` | Finds the machine's fonts (fontconfig's folders) and picks a face by family, weight and style |
| fontconfig-parser, roxmltree | 0.5.8, 0.20.0 | MIT; MIT OR Apache-2.0 | `title` (via fontdb); roxmltree also `interchange` | Reads fontconfig's settings for where fonts are; reads Final Cut Pro 7 XML |
| slotmap, tinyvec | 1.1.1, 1.13.3 | Zlib; Zlib OR Apache-2.0 OR MIT | `title` (via fontdb) | fontdb's storage |
| ttf-parser | 0.25.1 | MIT OR Apache-2.0 | `title`, `titler` | Glyph outlines, advances, kerning and metrics from font files |
| ab_glyph_rasterizer | 0.1.10 | Apache-2.0 | `title` | Fills glyph outlines (lines, quadratic and cubic curves) as coverage, antialiased |
| cfb | 0.15.0 | MIT | `interchange` | Reads and writes Microsoft compound files (structured storage), which AAF files are |
| uuid, fnv, web-time | 1.27.0, 1.0.7, 1.1.0 | Apache-2.0 OR MIT; Apache-2.0 OR MIT; MIT OR Apache-2.0 | `interchange` (uuid; fnv and web-time via cfb) | A compound file's class ids; cfb's maps and times |

## Code copied in

Crates copied whole from another project into `crates/`, kept as our own from then on. Each keeps
the project's license files and a NOTICE saying where it came from and what we changed.

| Crate | From | License | Why |
| --- | --- | --- | --- |
| `color` | FilmCraft's `filmcraft-color` (github.com/storytold/filmcraft, commit bfc2384, Oct 24, 2026) | MIT OR Apache-2.0 | Color spaces, transfer functions, camera log curves, `.cube` LUTs, tone mapping: the input LUTs of color management, and the camera spaces ingest records |
| `scopes` | FilmCraft's `filmcraft-scopes`, the same commit | MIT OR Apache-2.0 | Waveform, parade, vectorscope and histogram math and drawing: the engine's scopes |
| `audio-dsp` | FilmCraft's `filmcraft-audio-dsp`, the same commit | MIT OR Apache-2.0 | EBU R128 loudness and true peak: the meters' loudness (`GetMeters`). Its limiter, EQ, dynamics and repair effects are not used yet |
| `test-vst3` | vst3 0.3.0's examples/gain.rs (the vst3-rs authors) | MIT OR Apache-2.0 (LICENSE-MIT kept) | A VST3 plugin for the plugin checks only, never shipped |
| `ofxhost` (`openfx/include`) | The OpenFX standard's C headers (the OpenFX project and its contributors), copied as they are | BSD 3-Clause (`openfx/LICENSE.md` kept) | The names, structures and calls a host and a plugin share, to host OpenFX plugins in editbrain-ofxhost; the host's test plugin is built against them too |

## Data copied in

| File | From | License | Why |
| --- | --- | --- | --- |
| `crates/titler/fonts/Inter.ttf`, `Inter-Italic.ttf` | Inter 4.001 (git-66647c0bb), as Google Fonts has it: `ofl/inter/Inter[opsz,wght].ttf` and `Inter-Italic[opsz,wght].ttf` in github.com/google/fonts (the italic added in commit e1d6480102fe); variable, weight and optical size | SIL OFL 1.1, The Inter Project Authors (`Inter-OFL.txt`, the same text as Google Fonts' `ofl/inter/OFL.txt`) | The default face for titles and the interface, upright and italic, the same on every system |
| `crates/interchange/src/aaf/metadict.bin` | pyaaf2 1.7.1 (github.com/markreidvfx/pyaaf2, Copyright (c) 2017 Mark Reid): the MetaDictionary of an empty file it writes, by scripts/gen_aaf_metadict.py; the notice in crates/interchange/src/aaf/NOTICE | MIT | The AAF object model's description every AAF carries; editbrain's AAF files lay out their objects as pyaaf2's do |
| `python/editbrain_shell/words/en_US.txt` | SCOWL (Spell Checker Oriented Word Lists, Kevin Atkinson, wordlist.aspell.net): its American English list at size 60, as Debian's `wamerican` 2020.12.07 has it (`/usr/share/dict/american-english`), unchanged; the notice in packaging/licenses/SCOWL.txt | SCOWL's own (use, copy, change and sell allowed for any purpose with its notice kept; its parts public domain or as permissive) | The dictionary spelling in a text box is checked against (`editbrain_shell/spelling.py`) |

pyaaf2 1.7.1 and OpenTimelineIO 0.18.1 with otio-aaf-adapter 2.0.0, otio-cmx3600-adapter and otio-fcp-adapter (all MIT or Apache-2.0) check what editbrain writes and make files for it to read, in a scratch venv outside the repo; never shipped or linked (the Avid converter's own pyaaf2, above, is another venv). The adapter's sample AAFs from Media Composer (Apache-2.0) were read the same way.

Transitive Rust licenses as of Oct 25, 2026 (every platform's dependencies counted): MIT, Apache-2.0, ISC, Zlib, BSD-2-Clause, BSD-3-Clause, Unicode-3.0, Unlicense OR MIT, CC0-1.0 or MIT-0 alternatives, and MPL-2.0 for audio_thread_priority alone. Check again with `cargo metadata` before any release.

External tools: FFmpeg 9.0.2 runs as a separate command-line program at ingest, for proxies and for renders, and isn't linked.

The transcriber for users (Oct 31, 2026): installed by editbrain when transcription is first wanted, or by the user's own command it shows (python/editbrain_shell/transcribe_setup.py, which only installs: the engine finds what is installed by itself, and `GetTranscriber` says where it is or why it cannot run; scripts/requirements-transcribe.txt: faster-whisper, CTranslate2, torch and torchaudio, onnxruntime, the CUDA wheels except on macOS; no piper-tts), in editbrain's data folder `~/.local/share/editbrain/transcription` (macOS: `~/Library/Application Support/editbrain/transcription`), its models in `models` beside it (decided with the user: the add-ons beside editbrain's data, never inside the app's folder, which a re-clone or a package replaces; ComfyUI stays at `~/ComfyUI` or where it is found). About 6 GB, then whisper's model (about 3 GB) on first use.

Test-media tools, in a venv of their own outside the repo (`scripts/speech_media.sh`, `python/transcribe.py`), never shipped or linked: faster-whisper 1.2.1 and CTranslate2 4.8.3 (MIT), torch and torchaudio 2.10.0 (BSD-3-Clause), onnxruntime 1.31.0 (MIT), and piper-tts 1.8.0 (GPL-3.0-or-later), run as a program to make a synthetic voice. The forced aligner is torchaudio's WAV2VEC2_ASR_BASE_960H (wav2vec 2.0 base, English), whose weights torchaudio downloads (360 MB); its authors released them under the MIT license. It replaced MMS_FA (Nov 1, 2026), whose weights are CC-BY-NC 4.0, non-commercial only, which editors cutting paid work could not use.

Speakers in transcripts (Nov 1, 2026), in both the transcriber's venv and the test-media tools': SpeechBrain 1.1.2 (Apache-2.0), with what it brings in: SciPy 1.18 (BSD-3-Clause, also the clustering), HyperPyYAML 1.2 (Apache-2.0), ruamel.yaml 0.18 (MIT), sentencepiece 0.2 (Apache-2.0), joblib 1.6 and cloudpickle 3.1 (BSD-3-Clause), requests 2 (Apache-2.0). Its voice model, speechbrain/spkrec-ecapa-voxceleb (Apache-2.0), is downloaded once from Hugging Face into `~/.local/share/editbrain/models/speechbrain` (about 90 MB) and loaded from there with no account or token; nothing is sent anywhere. The checks' second and third test voices, piper's en_US-ryan-medium and en_US-joe-medium, sit beside en_US-lessac-medium in the tools folder (test media only; their licenses, on piper's model cards, not yet checked).

**FFmpeg's license:** the system's libavcodec is built as GPL-3.0 (`--enable-gpl --enable-version3`). editbrain is GPL-3.0-or-later, so a distributed build may link it, with FFmpeg's source offered as the GPL asks.

## What a release carries

A release to install ([releases.md](releases.md)) carries these as files beside editbrain's own, none of them changed. `scripts/make_release.py` pins each download by its SHA-256.

| What | Version | License | How it is used |
|---|---|---|---|
| FFmpeg (libavcodec, libavutil and the libraries they ask for; `ffmpeg`, `ffprobe`) | n9.0.2 at commit 7adfbe40dc, BtbN's GPL shared build for Linux and for Windows (github.com/BtbN/FFmpeg-Builds), with its codec libraries built into FFmpeg's own | GPL-3.0-or-later as built; its `LICENSE.txt` is the release's `licenses/FFmpeg.txt` | Linked by `decode` in place of the system's; the programs run by name |
| CPython | 3.12.16, python-build-standalone's build (github.com/astral-sh/python-build-standalone) | PSF-2.0, with the licenses of what it is built with (OpenSSL: Apache-2.0; SQLite: public domain; zlib, bzip2, xz, libffi: permissive) | The shell's Python (`runtime/`) |
| The shell's Python packages | as `scripts/requirements-shell.txt` pins them | PySide6 and Qt: LGPL-3.0; the others permissive: those listed above, and what they bring in (attrs, cffi, pycparser, h11, httpcore2, idna, jiter, jeepney, SecretStorage, jaraco's, more-itertools, referencing, rpds-py, sniffio, truststore, annotated-types, docstring_parser and the like), under MIT, MIT-0, BSD-3-Clause or Apache-2.0 | Installed into the carried Python; Qt's modules the shell does not load are left out |
| uv | 0.13.7 | MIT OR Apache-2.0 | Run as a program to make the tools' Python environments |
| lilv, serd, sord, sratom (Linux) | Ubuntu 22.04's | ISC | The plugin host's LV2 libraries (`lib/`) |
| xcb-util's libraries (Linux) | Ubuntu 22.04's | MIT | Needed by Qt's X11 plugin; beside Qt's own libraries |
| The AppImage runtime | type2-runtime 20251108 | MIT | The start of the AppImage file: it mounts the image and runs it |
| Inno Setup's installer program (Windows) | 6 | Inno Setup's license (free to use and to distribute what it makes) | The installer itself |

FFmpeg's source is offered as the GPL asks: a release's page links FFmpeg's source at that commit and the scripts it was built with. The programs editbrain builds itself link the C library and, on Linux, the system's ALSA and D-Bus libraries, which are not carried.
