"""Whether this machine may make shots itself (ComfyUI here), and which.

Local generation isn't offered at all on a card with
less than 16 GB of memory (Settings ▸ Generative AI can lower it to 12 GB, for someone
who accepts the tighter fit); below it, only services elsewhere are. editbrain's own
playback uses the card too, so the floor leaves it room. And a local make always has the
machine to itself: playback is held until the shot is in the Generated bin and ComfyUI
has stopped (the engine's Generate; the shell's generating.py shows it).

What runs from the floor up, from tests (a TITAN RTX, 24 GB) and each model's
own needs; ComfyUI moves parts of a large model into the machine's memory, so that counts
too (LTX-2.3 used 52 GB of it):
- Wan 2.2 (video) and SDXL (stills): the floor (16 GB, or 12 if chosen) and 32 GB of memory;
- LTX-2.3 (video with sound): 24 GB of card memory and 64 GB of memory.
All on a Turing card or newer (compute capability 7.5)."""

from editbrain import text as TX
from editbrain_gen import local as L

DEFAULT_FLOOR, LOWEST_FLOOR = 16, 12
FLOOR_PREF = "gen.local_min_gb"  # 16 (the default) or 12
# (least card GB, least memory GB, the workflows it adds), smallest first; the first
# row's card GB is the floor's.
TIERS = [
    (None, 32, ("wan22_5b", "sdxl_still")),
    (24, 64, ("ltx23_t2v", "ltx23_i2v")),
]
LEAST_COMPUTE = 7.5


def memory_gb():
    """The machine's memory, GB (whole), or None if it can't be read (runtime.memory_bytes)."""
    from editbrain import runtime
    b = runtime.memory_bytes()
    return round(b / (1 << 30)) if b else None


def floor_of(value=None):
    """The card memory, GB, below which nothing is made here: 12 if the setting
    ("gen.local_min_gb") says so, else 16."""
    return LOWEST_FLOOR if value == LOWEST_FLOOR else DEFAULT_FLOOR


def allowed(floor=None, card=None, memory=None):
    """{"ok", "workflows" (best first), "why", "card",
    "memory", "floor"}: what this machine may make itself. `floor`: the setting's value
    (floor_of). `card` and `memory` stand in for the real ones (a check)."""
    card = L.card() if card is None else card
    memory = memory_gb() if memory is None else memory
    floor = floor_of(floor)
    out = {"ok": False, "workflows": [], "why": "", "card": card, "memory": memory, "floor": floor}
    if not card:
        out["why"] = TX.tr("there's no NVIDIA card (or its driver isn't installed): shots can be made by a service elsewhere")
        return out
    name, gb = card.get("name", "the card"), card.get("gb", 0)
    if card.get("compute", 0) < LEAST_COMPUTE:
        out["why"] = TX.tr("the {name} is older than local generation needs (a Turing card or newer): shots can be made by a service elsewhere", name=name)
        return out
    if gb < floor:
        if floor > LOWEST_FLOOR and gb >= LOWEST_FLOOR:
            out["why"] = TX.tr("the {name} has {gb} GB, under the {floor} GB local generation needs (Settings ▸ Generative AI can lower it to 12 GB): shots can be made by a service elsewhere", name=name, gb=gb, floor=floor)
        else:
            out["why"] = TX.tr("the {name} has {gb} GB, under the {floor} GB local generation needs: shots can be made by a service elsewhere", name=name, gb=gb, floor=floor)
        return out
    names = []
    short = []
    for least_gb, least_mem, adds in TIERS:
        if gb >= (least_gb or floor) and (memory is None or memory >= least_mem):
            names += adds
        elif gb >= (least_gb or floor):
            short.append(TX.tr("{names} need {least} GB of memory ({memory} here)", names=", ".join(adds), least=least_mem, memory=memory))
    if not names:
        out["why"] = "; ".join(short) or TX.tr("nothing fits this machine")
        return out
    from editbrain_gen import workflows as W
    best = list(W.CARDS[0][2])  # the card table lists them best first
    out.update(ok=True, workflows=sorted(names, key=lambda n: best.index(n) if n in best else len(best)), why="; ".join(short))
    return out
