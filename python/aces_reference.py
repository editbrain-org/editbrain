#!/usr/bin/env python3
"""The numbers crates/color/tests/aces_reference.rs holds the color crate's ACES to, made
with OpenColorIO's own ACES 1.3 configuration:

    python -m venv v && v/bin/pip install opencolorio
    v/bin/python python/aces_reference.py > crates/color/tests/aces_reference.csv

Each line: what is converted, the three values in, the three out."""

import PyOpenColorIO as ocio

CONFIG = "studio-config-v1.0.0_aces-v1.3_ocio-v2.1"
REC709 = "Rec.1886 Rec.709 - Display"
SPACES = {  # the engine's id of each: OpenColorIO's name
    "slog3-sgamut3cine": "S-Log3 S-Gamut3.Cine", "slog3-sgamut3": "S-Log3 S-Gamut3", "vlog-vgamut": "V-Log V-Gamut",
    "logc3-awg3": "ARRI LogC3 (EI800)", "logc4-awg4": "ARRI LogC4", "log3g10-rwg": "Log3G10 REDWideGamutRGB",
    "bmdfilm5-widegamut": "BMDFilm WideGamut Gen5", "linear709": "Linear Rec.709 (sRGB)", "aces2065-1": "ACES2065-1",
    "acescg": "ACEScg", "acescc": "ACEScc",
}


def colors(lo, hi, n=7):
    steps = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
    out = [(v, v, v) for v in steps]
    for r in steps[::2]:
        for g in steps[::2]:
            for b in steps[::2]:
                out.append((r, g, b))
    return out


def main():
    c = ocio.Config.CreateFromBuiltinConfig(CONFIG)
    rows = []

    def put(what, proc, ins):
        cpu = proc.getOptimizedCPUProcessor(ocio.BIT_DEPTH_F32, ocio.BIT_DEPTH_F32, ocio.OPTIMIZATION_LOSSLESS)
        for v in ins:
            rows.append((what, v, cpu.applyRGB(list(v))))

    view = lambda d: c.getProcessor("ACEScct", REC709, "ACES 1.0 - SDR Video", d)  # noqa: E731
    put("acescct>rec709", view(ocio.TRANSFORM_DIR_FORWARD), colors(0.0, 1.0, 9))
    put("rec709>acescct", view(ocio.TRANSFORM_DIR_INVERSE), colors(0.02, 0.98))
    pq = lambda d: c.getProcessor("ACEScct", "Rec.2100-PQ - Display", "ACES 1.1 - HDR Video (1000 nits & Rec.2020 lim)", d)  # noqa: E731
    put("acescct>pq1000", pq(ocio.TRANSFORM_DIR_FORWARD), colors(0.0, 1.0, 9))
    put("rec2100-pq>acescct", pq(ocio.TRANSFORM_DIR_INVERSE), colors(0.05, 0.7))
    put("acescct>hlg1000", c.getProcessor("ACEScct", "Rec.2100-HLG - Display", "ACES 1.1 - HDR Video (1000 nits & Rec.2020 lim)", ocio.TRANSFORM_DIR_FORWARD), colors(0.0, 1.0))
    put("acescct>srgb", c.getProcessor("ACEScct", "sRGB - Display", "ACES 1.0 - SDR Video", ocio.TRANSFORM_DIR_FORWARD), colors(0.0, 1.0))
    for ours, theirs in SPACES.items():
        lin = "linear" in ours or ours in ("aces2065-1", "acescg")
        # OpenColorIO's ACEScc clips what falls outside AP0 on its way through
        # ACES2065-1, which a saturated AP1 color does: kept to milder ones.
        put(f"{ours}>acescct", c.getProcessor(theirs, "ACEScct"), colors(0.0, 4.0) if lin else colors(0.3, 0.6) if ours == "acescc" else colors(0.05, 0.95))
    for what, v, o in rows:
        print(what, *(f"{x:.7f}" for x in list(v) + list(o)), sep=",")


if __name__ == "__main__":
    main()
