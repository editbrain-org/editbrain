# EditBrain — Dialogue Synthesis Module (design brief)

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

Where the built thing differs from the design, the section says so ("As built"). What is not built is listed in §12.
Depends on: Phase 1 engine, command API, annotation tracks, gRPC daemon

## 1. Purpose

Add a local, open-source dialogue synthesis tool to EditBrain built on Resemble AI's **Chatterbox** (MIT). Given a clip of an actor's recorded dialogue, the module clones that voice and produces new audio in it so an editor can:

1. **Fix a flubbed line** — replace a single word, or a span of words, inside an existing take.
2. **Replace a whole sentence** — swap one recorded sentence for a rewritten one.
3. **Extend an existing line** — add words to the end (or start) of a recorded line.
4. **Create temp voice-over** — generate scratch narration from a script in any chosen voice.

Everything runs on the user's machine. No cloud calls. No model, weight, or dependency in this module may carry a non-commercial or use restriction on the user's output (EditBrain ships free and open with no restrictions on what users make with it).

Out of scope for v1: lip-sync video changes, real-time/streaming TTS, training a full custom model. Fine-tuning a per-actor checkpoint is a v2 item (§12).

## 2. Stack

| Component | Package | License | Role |
|---|---|---|---|
| TTS + voice cloning | `chatterbox-tts` (resemble-ai/chatterbox) | MIT | zero-shot cloning from a short reference clip; also ships `ChatterboxVC` (speech-to-speech voice conversion) |
| Transcription | `faster-whisper` | MIT (CTranslate2 MIT, Whisper weights MIT) | get the text of the original take; needed for in-context generation and alignment |
| Forced alignment | `torchaudio.functional.forced_align` with a permissively licensed wav2vec2 CTC checkpoint, or Montreal Forced Aligner (MIT) | BSD / MIT | word-level timestamps on both original and generated audio so splices land on word boundaries |
| Stem cleanup (optional) | `demucs` | MIT (code and weights) | strip music/FX from a reference clip pulled off a mixed track |
| Loudness | `pyloudnorm` | MIT | match synthetic audio to surrounding dialogue |
| Resampling | `soxr` (python-soxr) | LGPL | 24 kHz → project rate |
| Time-stretch (optional) | `audiotsm` (WSOLA, the method SoundTouch uses). SoundTouch (LGPL) was preferred but has no Python package that installs; Rubber Band (GPL) only if quality requires it and licensing is confirmed acceptable | MIT | fit a generated sentence into a fixed gap |

**Do not use** Meta's MMS forced-alignment checkpoint (`MMS_FA`) — its weights are CC-BY-NC. Before pinning any model checkpoint, record its license in `docs/licenses/dialogue-synth.md`; the checks fail if a non-permissive one appears (`python/speech_licences_check.py`).

Chatterbox variants to support, selectable in config:
- `chatterbox` — original 0.5B English model. Default, and the only one built (§12).
- `chatterbox-turbo` — 350M, ~6× real-time, supports paralinguistic tags (`[laugh]`, `[sigh]`). Preferred once validated; note the Hugging Face repo may be gated and need a token for first download.
- `chatterbox-multilingual` — 25 languages. Optional.

All output is **24 kHz mono**. Film dialogue is normally 48 kHz. Resample on output and treat the ~12 kHz bandwidth ceiling as a known limitation (see §6).

**Watermark:** every Chatterbox generation carries Resemble's PerTh neural watermark by default. It is applied in the inference code, not baked into the weights. It is stripped (§10.1).

## 2a. Engines

The voice is made by an **engine**; everything around it (the original's words from its transcript, aligning the new take's words ourselves, the splice, loudness, room tone, the sidecar) is the same whichever made it, so a fix sounds and behaves the same.

- **On this machine** (the default): Chatterbox in the speech worker (§3). Free, nothing leaves the machine.
- **Elsewhere**, through the generators' services (the key in the keyring, a price asked before making and said on the button, the month's spending limit): ElevenLabs (voice cloning, text to speech, speech to speech), and the voice models fal.ai hosts (Chatterbox there; F5-TTS is left out, its base weights being trained on CC-BY-NC data). Offered only once a key is kept for the service.

An engine elsewhere is sent the voice's reference sound (and, for Convert, the read): the actor's voice leaves the machine. So it is offered only for a voice whose consent box is ticked, and the panel says where it goes before Generate ("sends Jane's voice to ElevenLabs"). The sidecar's `model` names the engine and model. The no-cloud rule of §1 holds for the built-in engine; an engine elsewhere is the user's opt-in. The engine holds to it whoever asks: `FixLine` with a service refuses a voice whose speaker is not marked as agreeing, before anything is sent.

The services are asked by `python/voice_services.py`, a worker the engine runs for each call (`editbrain_gen/voice_engines.py` talks to them). The key is read from the keyring there and goes nowhere else: not to the engine, not into a log. The engine asks it the price first and holds that against the month's limit itself (the preferences `gen.spend_limit_usd` and `gen.spent`, as for generated shots: `generate.rs`), and adds what a call cost. For the checks the worker is pointed at a stand-in (`EDITBRAIN_VOICE_SERVICES_AT`, with `EDITBRAIN_VOICE_SERVICES_KEY`): every call then goes there and the keyring is never read.

## 3. Architecture

- New worker process: `editbrain-speech`. Python, PyTorch. Separate from the UI process and from the engine daemon so model loading and inference never contend with playback. Talks to the UI over the same gRPC mechanism the engine uses (or a local Unix socket if simpler).
- Loads the model once on first request; unloads after a configurable idle timeout (default 10 min) to free VRAM.
- GPU if available, CPU fallback. Short lines are tolerable on CPU; VO is not. Surface an estimate to the user before a long CPU job.
- **VRAM budget.** Model footprints: Turbo ≈ 2.5–4 GB, Original/Multilingual ≈ 4–6 GB in stock PyTorch; weights download ≈ 2 GB on first run. Before loading, the worker queries free VRAM. If free memory is below `speech.pause_render_below_free_gb` (default: model footprint + 1.5 GB headroom), it asks the engine to pause GPU imaging/rendering for the duration of the job and resumes it afterward. On an 11 GB card (an RTX 2080 Ti) this should never trigger; on smaller cards it does automatically. Do not disable editing wholesale, only the GPU render path, and only when needed. As built: the worker reports free and total VRAM (its `status` job); pausing the render path is not built (§12).
- **Turing notes** (the test machine's card is an RTX 2080 Ti, compute capability 7.5). No native bf16: run the model in fp16 or fp32 and make sure no code path defaults to bf16; some Chatterbox examples do. Pin the torch/torchaudio versions in the worker's requirements so a future bump that drops CC 7.5 doesn't break the install silently. As built: the worker runs fp32; fp16 is not built (§12).
- Output clips are written as 48 kHz (or project rate) 24-bit WAV into the project's media folder under `synth/dialogue/`, each with a JSON sidecar (§7). They are ordinary media to the engine — no special clip type.
- Non-destructive: results go on a dedicated **Synth** dialogue track. The original region is muted, never cut. The annotation track gets a `synthetic-speech` region spanning the replaced range.

### Worker API (sketch)

```
CreateVoiceProfile(clip_id, in, out, cleanup: bool) -> profile_id
    # extracts mono 24k reference, optional demucs, stores under project/synth/voices/
ListVoiceProfiles() -> [profile]
Transcribe(clip_id, in, out) -> {text, words[{text, start, end}]}
Align(audio_path, text) -> words[{text, start, end}]
Generate(profile_id, text, params) -> [candidate{audio_path, seed, words[]}]
    # params: n_candidates (default 3), seed, exaggeration, cfg_weight, temperature, model
Convert(audio_path, profile_id) -> audio_path
    # ChatterboxVC: speech-to-speech, keeps the performance, swaps the timbre
Splice(original_clip, in, out, candidate, mode, options) -> new_clip_id
    # does the boundary work in §5 and writes the final 48k file + sidecar
```

### The engine does it

Every job of this page is a command of the engine's (dialogue.rs, dialogue_glue.rs, speech.rs), so a script with only the engine does what the panel does, and the panel only asks and shows:

| Command or query | Does |
| --- | --- |
| `GetDialogueLine` | The line said at a moment of a sequence, from its transcript, on the sequence's frames; with a new wording, what would change (§5); the line as it is cut out to hear beside a take |
| `FixLine` | Takes of the line said anew in a voice (here, by a service, or a read turned into the voice), each heard back and joined into the line; more takes for the same line; with `put_in`, the best put in |
| `JoinTakes` | The takes joined in again with other choices (room tone, loudness, fit) |
| `PutTakeIn` | A take put in the cut: ingested into the Dialogue bin, laid on the Synth track, the original keyed silent under it, one undo step |
| `MakeVoiceOver`, `PutVoiceOverIn`, `SayAgain`, `GetScriptParts`, `GetVoiceOverSentence` | A script spoken onto the VO track (§5.4), at a pace, in one reading or several held for choosing and the chosen cut in, each clip laid for the whole frames its sound holds (never longer than the sound, and at least a frame); a sentence said again; how a script splits into clips and markers; the sentence a marker is on |
| `GetVoices` | The project's voices, the built-in ones, the services a key is kept for, whether the tools are set up, and what the AI policy allows |
| `CheckVoice`, `KeepVoice`, `DesignVoice`, `SetVoiceConsent`, `RemoveVoice` | A stretch of sound looked at as a voice (a file, or the marks of a clip, a sequence or the monitor in use); one kept with the project; one made from a description; its speaker's agreement; one taken off the voices |
| `GetSyntheticSpeech`, `WriteSyntheticSpeech` | The synthetic speech in a sequence and what of it is in a voice not agreed to (§7); the list written as a CSV file |
| `QuoteVoice` | What takes by a service would cost |
| `GetDialogueJobs`, `CancelDialogue` | The jobs and what each made; one stopped |

A command is taken on the engine's thread as far as the project says (the line, the voice, what the AI policy allows: `ai_policy::check`, the same words whoever asks), answered at once with its job's id, and run on the dialogue thread, one job after another: the files found where they are now, the speech made by the workers. Nothing of it reads a library on the engine's thread. What a job made comes back to the engine's loop, which ingests it into the project's library and, when its clip is in its bin, makes the edit as one undo step (the ingest is a step of its own before it). Status says each job waiting or running, with what it is doing and how far (`dialogue`); the last sixteen are kept for `GetDialogueJobs`. A take that could not be put in leaves its job's takes as they were.

The speech worker is started on the first job and kept (its models let go after 10 idle minutes, the process after 12); the voice designer and the services' worker are run for one job and let go. Their venvs are found as before: `$EDITBRAIN_SPEECH`, else the preference `speech.tools`, else `editbrain/speech` in the data folder (`$EDITBRAIN_VOICEDESIGN`, `speech.design_tools`, `editbrain/voicedesign`).

The worker (`python/speech.py`, run in its own venv) takes each job as a line of JSON on stdin and answers with `stage` and `progress` lines, then `result <JSON>` or `failed <why>`. Its jobs are `voice`, `generate`, `align`, `convert`, `splice`, `vo`, `resay`, `similar`, `hear`, `status` and `unload`; the file's own header is the reference. Each generated take is also heard back (whisper) and given the share of its words said as written, best first: Chatterbox now and then drops or repeats a word.

## 4. Voice profiles

A profile is a reference clip plus metadata. Sources:
- A range on any dialogue clip in the project (the normal case). 5–15 s of clean, normally delivered speech. Reject references under 3 s; warn above 30 s (no benefit, slower).
- A file the user drops in (for VO voices that aren't in the project).
- Bundled stock voices for temp VO: made wholly by machine, no real person's voice behind them (§10.3).
- A voice designed from a written description (Design a voice): no one's recording behind it. Qwen3-TTS VoiceDesign (Apache 2.0), in a venv of its own (`python/voice_design.py`). The built-in voices were made this way.
- The user's own microphone (Record my voice: a short passage read aloud).

Profile record stores: source clip and range, whether demucs was run, duration, a `consent` flag the user must tick for cloned real voices (plain checkbox, stored in the sidecar, not enforced beyond that), and a user label.

Reference quality rules that the UI should enforce or warn about: mono, no music, no overlapping speakers, no clipping, delivery matching the target (don't clone a whisper to generate a shout).

## 5. Modes

Core rule for all editing modes: **never generate a word in isolation.** Chatterbox output sounds right only when the target words sit inside a natural phrase. Generate the phrase, align it, keep only the part you need.

### 5.1 Replace a word or span

Input: original clip range, the transcript (auto, user-corrected), the word(s) to replace, new text.

1. Transcribe the original line → words with timestamps.
2. Build the generation text = the full original sentence with the replacement applied.
3. Generate N candidates with the profile taken from that same take (best timbre match) — or a longer profile from the same actor if the take is short.
4. Align each candidate → word timestamps.
5. Cut the replacement span out of the candidate with a margin of one word on each side where possible; cut the matching span out of the original.
6. Splice: boundaries at zero crossings, 5–15 ms equal-power crossfades. If the replacement is a different duration from the original, the clip after the splice ripples by the difference on the Synth track; offer a toggle to time-stretch the replacement to the original duration instead (WSOLA, ±15% max before quality drops).
7. Post-process (§6).

Single-word insert is the same flow with an empty "old" span and the insert point taken from the gap between two aligned words.

Alternative path for performance-critical fixes: **Convert.** The editor (or anyone) records the line with the right read, and `ChatterboxVC` converts it to the actor's voice. Timing and intonation come from the new performance, timbre from the profile. Offer this as a button on the same panel: "Record a read instead."

### 5.2 Replace a whole sentence

Same as 5.1 with the span = the whole sentence. Additional option: **fit to gap** — if the user locks the out point, stretch/compress the generated sentence to fit (WSOLA), warning past ±15%. Default is ripple.

### 5.3 Extend a line

Input: original clip, extension text, position (end or start).

1. Transcribe the original.
2. Generation text = original text + extension (or extension + original). Generating the original words too makes the model carry the same cadence into the new words.
3. Generate, align, keep **only** the extension words plus a short lead-in, splice onto the original at the last/first original word boundary.
4. Post-process.

Rejected alternative: F5-TTS does true continuation natively (reference audio + reference text + new text), and would be the model to evaluate for this mode if Chatterbox's extensions sound disjoint. It is not used: its base weights are trained on CC-BY-NC data.

### 5.4 Temp voice-over

Input: script text (multi-paragraph), profile, target track, optional in point.

1. Split at sentence boundaries; group into chunks of ≤ ~300 characters (Chatterbox degrades on long inputs).
2. Fixed seed for the whole job so the voice stays consistent across chunks.
3. Generate chunks sequentially (or in parallel on GPU), align each, concatenate with configurable pauses: 350 ms between sentences, 700 ms between paragraphs.
4. Write one clip per paragraph (easier to re-time) plus a marker per sentence on the Synth track.
5. Post-process. Loudness target for VO: −23 LUFS integrated by default, configurable.
6. Regenerate-sentence: right-click any sentence marker → regenerate just that chunk with a new seed and replace it in place.
7. Pace (`MakeVoiceOver.pace`, 0.5 to 2): each sentence is time-stretched after it is trimmed (WSOLA, the pitch kept), so the pauses stay as set. It is kept in the clip's recipe, and `SayAgain` says a sentence at it.
8. Versions (`MakeVoiceOver.versions`, up to 6): the script said that many times, each with a seed 1000 on from the last (a version's own tries for a dropped word stay inside its thousand). Nothing is cut in: each version's clips come into the Dialogue bin named for their version, with one file of the whole version to hear it by, and `PutVoiceOverIn` cuts the chosen ones in from the same place, the first on VO and sounding, each other on a VO track of its own (VO 2, VO 3) turned off. A reading is chosen by ear, and the others are kept beside it without sounding over it.

Turbo's paralinguistic tags can be exposed as inline markup in the script box.

## 6. Post-processing chain (all modes)

Applied in order, each step toggleable:
1. Resample 24 kHz → project rate (soxr, high quality).
2. Loudness match: measure the surrounding original dialogue (±2 s), match integrated loudness of the synthetic segment to it (pyloudnorm). For VO, match to the fixed target instead.
3. Room tone bed: take 1–2 s of tone from the original clip (quietest region found automatically, user can override) and lay it under the synthetic segment at unity. The synthetic output is unnaturally dry and has nothing above ~12 kHz; the bed hides both.
4. Optional spectral match: simple 1/3-octave EQ match of the synthetic segment to the original line. Off by default; useful on close-mic'd dialogue.
5. Crossfades at every splice boundary (§5.1 step 6).

Users audition N candidates with A/B against the original before committing. Committing writes the final clip and sidecar; candidates are kept in `synth/dialogue/.candidates/` until the project is cleaned.

## 7. Metadata / provenance

Sidecar JSON per output clip:

```json
{
  "tool": "editbrain-speech",
  "model": "chatterbox-turbo",
  "model_revision": "<hf commit>",
  "mode": "replace_span",
  "profile_id": "...",
  "source_clip": "...", "source_range": [in, out],
  "original_text": "...", "generated_text": "...",
  "replaced_words": [..], "seed": 1234,
  "params": {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.8},
  "watermark": "none",            # stripped (§10.1)
  "post": {"loudness_match": true, "room_tone": true, "eq_match": false, "stretch": 1.0},
  "created": "..."
}
```

Export: synthetic regions are written into OTIO/AAF metadata so a dialogue editor in Pro Tools or Fairlight can see what's real and what isn't. Also a report: every piece of synthetic speech in a sequence with its voice, whether its speaker agreed, and its text (`GetSyntheticSpeech`; the panel's Synthetic speech in this sequence…, whose Save as CSV… is `WriteSyntheticSpeech`).

## 8. UI

One panel, "Dialogue", with four tabs matching §5 plus a Voices tab for profiles. Workflow in every tab: select range on the timeline → transcript appears with words clickable → edit text → Generate → audition candidates → Commit. The panel asks the engine for each step (§3, The engine does it) and shows its jobs as they go, so all of this is done the same way by a script.

As built the panel has three tabs: **Fix** (§5.1 to §5.3 in one: type the line as it should be, and the panel says what it sees, a word changed, put in or taken out, or the line run on at either end), **Voice-over** (§5.4) and **Voices**.

Keyboard: Generate = Enter in the text box; cycle candidates = `[` `]`; A/B = `\`.

## 9. Config (project-level, with app defaults)

As built these are not project settings: the values below are the defaults of the worker's jobs (`python/speech.py`), with fp32 for precision.

```
speech.model = chatterbox            # chatterbox | chatterbox-turbo | chatterbox-multilingual
speech.device = auto                 # auto | cuda | cpu
speech.idle_unload_minutes = 10
speech.precision = fp16              # fp16 | fp32 (no bf16 on Turing)
speech.pause_render_below_free_gb = auto   # auto = model footprint + 1.5
speech.candidates = 3
speech.watermark = false             # stripped (§10.1)
speech.max_stretch = 0.15
speech.vo.sentence_pause_ms = 350
speech.vo.paragraph_pause_ms = 700
speech.vo.target_lufs = -23
speech.crossfade_ms = 10
```

## 10. Decisions

1. **Watermark: stripped.** No PerTh watermark on generations (the provenance stays in the sidecar, the annotation track and the OTIO/AAF metadata). MIT allows removing it. The alternative considered and not taken: on by default and exposed in config as `speech.watermark = false`, so the provenance survives into the mix.
2. **Time-stretch library: WSOLA.** SoundTouch (LGPL) is good enough for ±10% and was chosen over Rubber Band, which is better past that but GPL. SoundTouch has no Python package that installs, so `audiotsm` (MIT) is used: its WSOLA is the method SoundTouch uses.
3. **Stock VO voices: a couple of voices that are completely synthetic (no real person's voice behind them), and people make their own.** Each is designed from a written description by Qwen3-TTS VoiceDesign (Apache 2.0) with `scripts/make_stock_voices.py`. How they are made, and that every source in their making is permissively licensed, is recorded in docs/licenses/dialogue-synth.md. The alternative not taken: ship none.
4. **Where consent lives: a tick box on each voice profile, and a warning (not a block) at export when a sequence holds synthetic speech from a profile not ticked.** A checkbox on the profile is the minimum; requiring it before export was the alternative not taken. The warning is the engine's: `Render` and `ExportInterchange` of such a sequence do nothing and answer what to ask (`{"ask": "unagreed_voices", ...}`) until the choice is stated (`unagreed_voices: "go"`), so a script is asked as a person is.

## 11. Verification

- Unit: alignment returns timestamps within 30 ms of hand-marked words on a 20-line test set.
- Splice: no clicks (check for discontinuities > −40 dBFS at boundaries), crossfades present.
- Loudness: synthetic segment within ±1 LU of the surrounding original.
- Round trip: replace a word, export OTIO, re-import, synthetic region metadata intact.
- Listening test: 10 flub fixes and 10 extensions on real dialogue from a real project; each is graded as usable / needs VC / unusable. That number decides whether v1 ships with Convert as the primary path or the secondary one.
- Performance: worker loading and generation must not drop frames in playback on the test machine (measure with the engine's existing frame-timing counters).

## 12. Not built

- `chatterbox-turbo` (and its paralinguistic tags in the script box) and `chatterbox-multilingual` on this machine (§2). Only the original model is built.
- Stem cleanup of a reference with `demucs` (§2, §4).
- Pausing GPU rendering when the card is short of memory (§3).
- fp16: the worker runs fp32 (§3).
- The optional spectral (1/3-octave EQ) match (§6).
- The `speech.*` settings as project-level config (§9).
- Fine-tuning a per-actor checkpoint: a v2 item (§1).
- A permissively licensed word aligner for languages other than English: they keep whisper's word times.
- Out of scope for v1 (§1): lip-sync video changes, real-time/streaming TTS, training a full custom model.
