"""The folders editbrain keeps its things in, as the engine has them and as Python works
them out without an engine (editbrain.runtime): the same on every system.

    .venv/bin/python python/folders_check.py

The workers and the tools' setup run with no engine to ask, so editbrain.runtime has
each system's rules of its own; this is what keeps them from drifting apart from
crates/platform's paths (as they did on macOS, where runtime had Linux's folders).
Queries only: nothing is written.
- GetFolders' config, data and cache folders are runtime's config_home, data_home and
  cache_home, in the environment both were started in.
- The Trash the engine moves files on the home folder's drive to is in its data folder
  (null on Windows and macOS, where the system's own takes them).
- The Avid converter's own copy of the data and config rules (editbrain_avid.folders) the
  same as the engine's.
- With $XDG_CONFIG_HOME, $XDG_DATA_HOME and $XDG_CACHE_HOME set, runtime takes them, off
  Windows, as paths does on Linux and macOS.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine  # noqa: E402


def same(a, b):
    return a is not None and b is not None and os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def main():
    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    said = Engine().folders()
    ours = {"config": runtime.config_home(), "data": runtime.data_home(), "cache": runtime.cache_home()}
    for k, mine in ours.items():
        expect(same(said.get(k), mine), f"{k}: the engine's and runtime's the same ({said.get(k)!r}, {mine!r})")
    # The Avid converter's own copy (it runs in its own environment, without editbrain's API).
    from editbrain_avid import folders as avid
    expect(same(said.get("data"), avid.data_home()) and same(said.get("config"), avid.config_home()),
           f"the Avid converter's data and config folders the engine's ({avid.data_home()!r}, {avid.config_home()!r})")
    if os.name == "nt" or sys.platform == "darwin":
        expect(said.get("trash") is None, f"the Trash: the system's own (the Recycle Bin, Finder's), none of the engine's ({said.get('trash')!r})")
    else:
        expect(same(said.get("trash"), os.path.join(said.get("data") or "", "Trash")), f"the Trash in the data folder ({said.get('trash')!r})")

    if os.name != "nt":
        kept = {v: os.environ.get(v) for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")}
        try:
            for v, f in (("XDG_CONFIG_HOME", runtime.config_home), ("XDG_DATA_HOME", runtime.data_home), ("XDG_CACHE_HOME", runtime.cache_home)):
                os.environ[v] = f"/elsewhere/{v.lower()}"
                expect(f() == os.environ[v], f"${v} set, runtime takes it ({f()!r})")
        finally:
            for v, was in kept.items():
                if was is None:
                    os.environ.pop(v, None)
                else:
                    os.environ[v] = was

    for f in failures:
        print(f"FAIL: {f}")
    print(f"Folders check: {'FAIL' if failures else 'PASS'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
