"""The folders editbrain keeps its things in, as the engine has them (crates/platform's
paths) and editbrain.runtime works them out: here again so the converter installs and runs
in its own environment without editbrain's API package. folders_check holds these to the
engine's answer too."""

from __future__ import annotations

import os
import sys

MAC = sys.platform == "darwin"


def _xdg(var: str) -> str | None:
    """$`var` where it names an absolute folder (a relative one is not used, as paths has it)."""
    v = os.environ.get(var, "")
    return v if os.path.isabs(v) else None


def data_home() -> str:
    """%LOCALAPPDATA% on Windows, else $XDG_DATA_HOME, else ~/Library/Application Support on
    macOS and ~/.local/share elsewhere. Callers add "editbrain"."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return os.environ["LOCALAPPDATA"]
    return _xdg("XDG_DATA_HOME") or os.path.expanduser("~/Library/Application Support" if MAC else "~/.local/share")  # not text


def config_home() -> str:
    """%APPDATA% on Windows, else $XDG_CONFIG_HOME, else ~/Library/Application Support on
    macOS and ~/.config elsewhere. Callers add "editbrain"."""
    if os.name == "nt" and os.environ.get("APPDATA"):
        return os.environ["APPDATA"]
    return _xdg("XDG_CONFIG_HOME") or os.path.expanduser("~/Library/Application Support" if MAC else "~/.config")  # not text
