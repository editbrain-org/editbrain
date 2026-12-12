# Dialogue synthesis: licenses

What the speech worker (python/speech.py) installs and downloads, and the license of each. The rule (docs/dialogue-synth-spec.md §2): nothing here may put a non-commercial or any other restriction on what a user makes. `python/speech_licences_check.py` reads the installed venv and fails on a license not allowed below, and on a model the worker loads that isn't listed here.

## Models (downloaded on first use into ~/.local/share/editbrain/models)

| Model | Used for | License | Source |
|---|---|---|---|
| ResembleAI/chatterbox (t3_cfg, s3gen, ve, tokenizer, conds) | voices and speech | MIT | huggingface.co/ResembleAI/chatterbox |
| wav2vec2-base-960h (torchaudio WAV2VEC2_ASR_BASE_960H) | placing words | MIT (fairseq) | the transcriber's aligner |
| faster-whisper large-v3 | hearing a take back to check its words (the transcriber's own model) | MIT | Systran/faster-whisper-large-v3 |

Not used, and never to be: Meta's MMS_FA aligner (CC-BY-NC).

No watermark is added (Perth's watermarker is replaced by a pass-through before the model loads).

## Packages

Allowed: MIT (and MIT-0, MIT-CMU), BSD, Apache-2.0, ISC, PSF, MPL-2.0, LGPL (soxr), CNRI-Python, and the exceptions below.

| Exception | Why it's allowed |
|---|---|
| nvidia-* and cuda-bindings (NVIDIA proprietary CUDA runtime) | the CUDA libraries torch runs on and their Python bindings, which torch requires, as in the transcriber's venv; redistributable, no limit on what is made |
| pykakasi (GPL-3.0+) | pulled in by chatterbox-tts for Japanese text (the multilingual model) and run only inside the worker, a program of its own; the GPL puts no limit on what is made with it, and editbrain doesn't link or ship it |

## Stock voices

Made wholly by machine, no real person's voice behind them: each designed from a written description (age, sex, timbre, delivery, accent) by Qwen3-TTS VoiceDesign (`Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign`, Apache 2.0, the official weights; never a community fine-tune, some of which are trained on non-commercial data), with `scripts/make_stock_voices.py`, which records each voice's description, seed and text. The WAVs it writes ship as references Chatterbox speaks in; the design model itself is not shipped or needed. Six narrators (three women, three men) in English, American and Australian accents, and style voices: a 1950s newsreel narrator, a girl and a boy of about ten (each in the three accents), and a deep movie-trailer voice. Not used: OmniVoice, whose weights appear to be CC-BY-NC.

Time-stretching (fit to the original's length): **audiotsm** (MIT), whose WSOLA is the method SoundTouch uses. SoundTouch (LGPL) was chosen over Rubber Band (GPL) first; it has no Python package that installs, and audiotsm does the same under a more permissive license.
