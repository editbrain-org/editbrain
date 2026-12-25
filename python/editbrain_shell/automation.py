"""Mixer automation, as the shell names it: a sound track's level and pan keys (its own,
in the sequence's time) written by moving its fader and pan while the record monitor
plays, the way a mixing desk does. Recording a pass and reducing keyframes are the
engine's (RecordAutomation, ReduceKeys; docs/audio-engine.md, Automation): the mixer
(kinds/mixer.py) tells it which control is held and where it is.

The mode is each track's, a view value of the sequence as mute is (not an undo step),
{"<track id>": mode}, read when absent:

- Off: the track's keys are left out of what plays; its fader sets one level, as with
  no keys.
- Read: the keys play, and the fader and pan follow them.
- Touch: as Read until the fader (or pan) is held while playing; what is played over while
  it is held is replaced by its moves, and letting go glides back to the keys.
- Latch: as Touch, but after letting go it keeps writing where it was left until playback
  stops.
- Write: everything played over is replaced by the fader's level and pan, touched or not.

How hard what is recorded is reduced is the user's (REDUCE: Light, Medium, Heavy;
Settings ▸ Sound), and Reduce keyframes does the same to keys already there."""

from editbrain import text as TX

AUTOMATION = "editbrain.automation"  # the sequence's view value: {"<track id>": mode}
MODES = ("off", "read", "touch", "latch", "write")
TITLES = {"off": TX.tr_later("Off"), "read": TX.tr_later("Read"), "touch": TX.tr_later("Touch"), "latch": TX.tr_later("Latch"), "write": TX.tr_later("Write")}
LETTERS = {"off": "O", "read": "R", "touch": "T", "latch": "L", "write": "W"}
DEFAULT = "read"
REDUCE = "audio.automation_reduce"  # preference: how hard what is recorded is reduced
STRENGTHS = ("light", "medium", "heavy")
STRENGTH_TITLES = {"light": TX.tr_later("Light"), "medium": TX.tr_later("Medium"), "heavy": TX.tr_later("Heavy")}
REDUCE_DEFAULT = "medium"
SILENT_DB = -96.0  # the fader at the bottom: silence, as the engine plays it


def mode_of(view, track):
    """A track's automation mode from the sequence's view values."""
    m = (view.get(AUTOMATION) or {}).get(str(track))
    return m if m in MODES else DEFAULT
