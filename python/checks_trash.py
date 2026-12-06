"""What a check run's engine put in the Trash, taken out again, so a run leaves nothing of
its own in the user's Trash (docs/testing.md).

    .venv/bin/python python/checks_trash.py "$EDITBRAIN_CONFIG"

The checks' engine (EDITBRAIN_CHECKS set) writes each path it put in the Trash to
<EDITBRAIN_CONFIG>/trashed.txt, a line each (crates/engine/src/trash.rs); a user's engine
never does. Both runners (scripts/all_checks.sh, scripts/windows_checks.py) call `empty`
after every check and at the end of the run.

A listed path is removed only if it is one item inside a Trash: macOS's ~/.Trash or a
volume's .Trashes/<uid>; the freedesktop home Trash's files folder, a drive's
.Trash-<uid>/files (Windows': .Trash-<user>/files) or .Trash/<uid>/files; or a Windows
Recycle Bin's $R item (with its $I record). Anything else in the list is refused and said,
never removed: a check writes the list only through the engine, but the runner must not be
made to delete an arbitrary path. Standard library only: no Qt, no engine.
"""

import os
import shutil
import sys

LIST = "trashed.txt"


def _uid():
    return str(os.getuid()) if hasattr(os, "getuid") else None


def in_a_trash(path):
    """Whether `path` is one item directly inside a Trash (see the module's description)."""
    if not path or not os.path.isabs(path) or ".." in path.replace("\\", "/").split("/"):
        return False
    p = os.path.normpath(path)
    parts = p.replace("\\", "/").split("/")
    name = parts[-1]
    if not name or len(parts) < 3:
        return False
    up = parts[-2]
    uid = _uid()
    home = os.path.normpath(os.path.expanduser("~"))
    # macOS: ~/.Trash/<item>, and <volume>/.Trashes/<uid>/<item>.
    if up == ".Trash" and os.path.normpath(os.path.dirname(os.path.dirname(p))) == home:
        return True
    if len(parts) >= 4 and parts[-3] == ".Trashes" and uid is not None and up == uid:
        return True
    # freedesktop: <data home>/Trash/files/<item>, <top>/.Trash-<uid or user>/files/<item>,
    # <top>/.Trash/<uid>/files/<item>.
    if up == "files" and len(parts) >= 4:
        trash = parts[-3]
        if trash.startswith(".Trash-") and len(trash) > len(".Trash-"):
            return True
        if trash == "Trash":
            data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
            if os.path.normpath(os.path.dirname(os.path.dirname(os.path.dirname(p)))) == os.path.normpath(data):
                return True
        if len(parts) >= 5 and parts[-4] == ".Trash" and uid is not None and trash == uid:
            return True
    # Windows: <drive>\$Recycle.Bin\<SID>\$R<...>.
    if len(parts) >= 4 and parts[-3].lower() == "$recycle.bin" and up.upper().startswith("S-") and name.upper().startswith("$R"):
        return True
    return False


def _remove(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)
    # Its record: a Recycle Bin item's $I beside it; a freedesktop Trash item's
    # ../info/<name>.trashinfo (without it the file manager still lists the item, gone).
    d, n = os.path.split(path)
    if n.upper().startswith("$R"):
        record = os.path.join(d, "$I" + n[2:])
        if os.path.isfile(record):
            os.remove(record)
    elif os.path.basename(d) == "files":
        record = os.path.join(os.path.dirname(d), "info", n + ".trashinfo")
        if os.path.isfile(record):
            os.remove(record)


def empty(config, say=print):
    """Take out of the Trash what the checks' engine listed in `config`'s trashed.txt, and
    empty the list. Returns (removed, refused, gone): the paths taken out, those refused for
    not lying inside a Trash, and those no longer there."""
    removed, refused, gone = [], [], []
    path = os.path.join(config or "", LIST)
    if not config or not os.path.isfile(path):
        return removed, refused, gone
    with open(path, encoding="utf-8", errors="replace") as f:
        listed = [line.rstrip("\n") for line in f if line.strip()]
    os.remove(path)
    for p in listed:
        if not in_a_trash(p):
            refused.append(p)
            say(f"checks_trash: REFUSED, not inside a Trash, not removed: {p}")
            continue
        if not os.path.lexists(p):
            gone.append(p)
            continue
        try:
            _remove(p)
            removed.append(p)
        except OSError as e:
            refused.append(p)
            say(f"checks_trash: could not take {p} out of the Trash: {e}")
    return removed, refused, gone


def main():
    """Each folder named (the checks' settings folders: the run's own and each lane's) has
    its list emptied; what was taken out is named."""
    configs = sys.argv[1:] or [os.environ.get("EDITBRAIN_CONFIG", "")]
    refused_any = False
    for config in configs:
        removed, refused, gone = empty(config)
        refused_any = refused_any or bool(refused)
        if removed or refused:
            print(f"checks_trash: {len(removed)} taken out of the Trash, {len(refused)} refused, {len(gone)} gone already"
                  f" ({os.path.basename(config.rstrip(os.sep))}: {', '.join(os.path.basename(p) for p in removed)})")
    sys.exit(1 if refused_any else 0)


if __name__ == "__main__":
    main()
