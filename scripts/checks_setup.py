"""What every check run sets up, whichever runner starts it: scripts/all_checks.sh on Linux,
scripts/windows_checks.py on Windows and macOS. Kept here once, so the runners cannot come
to differ: something every check run needs is added here, never in a runner.

    python scripts/checks_setup.py --sh            # the stand-ins as `export` lines, for a shell to eval
    python scripts/checks_setup.py --preferences   # the preferences set on the checks' engine ($EDITBRAIN_SOCKET)

- `stand_ins()`: what the engine's workers and services are stood in by, through its
  environment. The face worker (python/faces_stand_in.py: the checks' camera files have
  no faces), the voice services (voice_engines_check answers there) and generation's
  services and ComfyUI (python/gen_stand_ins.py, which the checks that make shots start).
  The engine asks these addresses with the checks' keys and reads no key of its own.
  all_checks.sh gives each of its lanes generation addresses of its own after.
- `PREFERENCES`: what is set on every engine started for the checks. Background rendering
  off (it would take the GPU and the decoders from what is measured; the renders check
  turns it on for itself); files that can be cut as they are used where they are without
  the shell asking (the originals check asks for itself; asked in a check, nobody
  answers); transcribing and finding faces at ingest off (a check that wants them turns
  them on).
"""

import os
import shlex
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFERENCES = {"renders.background": False, "ingest.originals": "in_place", "ingest.transcribe": False, "faces.on_ingest": False}


def stand_ins(python):
    """The stand-ins' environment; `python` is the checkout's own interpreter."""
    return {
        "EDITBRAIN_FACES_WORKER": f"{python} {os.path.join(ROOT, 'python', 'faces_stand_in.py')}",
        "EDITBRAIN_VOICE_SERVICES_AT": "http://127.0.0.1:47417",
        "EDITBRAIN_VOICE_SERVICES_KEY": "check-key-0123456789abcdef",
        "EDITBRAIN_GEN_SERVICES_AT": "http://127.0.0.1:47418",
        "EDITBRAIN_GEN_SERVICES_KEY": "check-key:0123456789abcdef",
        "EDITBRAIN_GEN_COMFY_AT": "http://127.0.0.1:47419",
    }


def set_preferences(socket=None):
    """PREFERENCES set on the checks' engine."""
    sys.path.insert(0, os.path.join(ROOT, "python", "editbrain_api"))
    from editbrain.client import Engine

    e = Engine(socket)
    for k, v in PREFERENCES.items():
        e.set_preference(k, v)


if __name__ == "__main__":
    if sys.argv[1:] == ["--sh"]:
        for k, v in stand_ins(sys.executable).items():
            print(f"export {k}={shlex.quote(v)}")
    elif sys.argv[1:] == ["--preferences"]:
        set_preferences()
    else:
        sys.exit(__doc__)
