"""A stand-in for the face worker, for the checks (EDITBRAIN_FACES_WORKER names it to the
engine): the checks' camera files have no faces, so the answer is what a check put
beside where the faces go, `stand-in-answer.json` in the library's faces folder. A
`stand-in-wait` beside it holds the seconds each file takes (none: no time at all).

    faces_stand_in.py FILE --out FILE.json"""

import os
import shutil
import sys
import time

out = sys.argv[sys.argv.index("--out") + 1]
answer = os.path.join(os.path.dirname(out), "stand-in-answer.json")
if not os.path.exists(answer):
    sys.exit(f"no answer for the stand-in at {answer}")
try:
    with open(os.path.join(os.path.dirname(out), "stand-in-wait"), encoding="utf-8") as f:
        time.sleep(float(f.read()))
except (OSError, ValueError):
    pass
shutil.copy(answer, out + ".part")
os.replace(out + ".part", out)
