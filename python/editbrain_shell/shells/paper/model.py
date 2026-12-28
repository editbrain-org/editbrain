"""Paper's model of the cut (docs/second-shells.md, Paper), with no Qt in it.

The cut as said: the record sequence cut into stretches at every cut of its lowest
picture track and of the sound track its words come from (words.of_sequence's), in cut
order. Each stretch has its picture take and its sound take apart (an overcut shows as
the two differing), the words said in it, and, with none said, is a look (picture with
no words) or a gap. Against the script: each scene of the cut set beside its lines in
the project's script, the lines not said in the cut yet listed in their places, as the
engine answers (GetScriptSaid).

What a Take out did to the picture: the timeline before it and with its preview
compared at the join (a jump cut, a picture cut that moved)."""

from editbrain import text as TX
from ... import transcripts as TS

from ... import words as W

F = 705_600_000


def clip_of(item):
    src = item.get("source") if item else None
    return src["Clip"]["clip"] if isinstance(src, dict) and "Clip" in src else None


def picture_track(timeline):
    """The lowest picture track of a timeline (engine.timeline's), or None."""
    pics = sorted((t for t in timeline.get("tracks") or [] if t.get("kind") == "Video"), key=lambda t: t.get("number", 0))
    return pics[0] if pics else None


def item_at(track, t):
    """The item of a track playing at t (flicks), or None."""
    for it in (track or {}).get("items") or []:
        if it["start"] <= t < it["start"] + it["dur"]:
            return it
    return None


def words_in(engine, tl, track_id, trs):
    """The words said on track `track_id` of timeline `tl` (any timeline, a preview's
    too: GetWords has none), as words.of_sequence gives them: each piece says its file's
    words from where the file's time 0 falls (words.item_base), a word its piece's if its
    middle is inside it. `trs` ({media: transcript}) is filled as files are met."""
    track = next((t for t in tl.get("tracks") or [] if t["id"] == track_id), None)
    rows = []
    for it in sorted((track or {}).get("items") or [], key=lambda it: it["start"]):
        media = (it.get("plays") or {}).get("media")
        if not media:
            continue
        if media not in trs:
            try:
                trs[media] = TS.of(engine, media)
            except Exception:  # noqa: BLE001
                trs[media] = None
        tr = trs[media]
        if not tr:
            continue
        base = W.item_base(it)
        a, b = it["start"], it["start"] + it["dur"]
        for k, w in enumerate(tr.get("words") or []):
            ws, we = base + round(w["start"] * F), base + round(w["end"] * F)
            if a <= (ws + we) // 2 < b:
                rows.append({"media": media, "index": k, "start": ws, "end": we, "item": it["id"], "offset": 0})
    rows.sort(key=lambda r: r["start"])
    return rows


def cut(engine, seq, preview=False):
    """{"timeline", "track" (the sound track the words are from, or None), "rows" (the
    words in cut order, words.of_sequence's), "trs" ({media: transcript}), "names" ({clip:
    name}), "stretches": [{"a", "b", "picture", "sound" (items or None), "rows" (indices
    into rows), "kind" ("said", "look", "gap", "pause": with_pauses), "overcut"}]}."""
    tl = engine.timeline(seq, preview=preview)
    v1 = picture_track(tl)
    trs = {}
    if preview:  # the words worked out from the preview's timeline, on the track they are from now
        track = engine.words(sequence=seq).get("track")
        rows = words_in(engine, tl, track, trs) if track else []
    else:
        track, rows = W.of_sequence(engine, tl)
        track = track["id"] if isinstance(track, dict) else track
    snd = next((t for t in tl.get("tracks") or [] if t["id"] == track), None)
    trs.update(TS.many(engine, {r["media"] for r in rows} - set(trs)))
    clips = {clip_of(it) for t in (v1, snd) if t for it in t.get("items") or []} - {None}
    names = {}
    if clips:
        for o in engine.objects(ids=sorted(clips)):
            names[o["id"]] = (o.get("props") or {}).get("editbrain.name") or ""
    edges = {0}
    for t in (v1, snd):
        for it in (t or {}).get("items") or []:
            edges |= {it["start"], it["start"] + it["dur"]}
    edges = sorted(edges)
    stretches, k = [], 0
    for a, b in zip(edges, edges[1:]):
        if b <= a:
            continue
        pic, sound = item_at(v1, a), item_at(snd, a)
        if pic is None and sound is None:
            continue
        mine = []
        while k < len(rows) and rows[k]["start"] < b:
            if rows[k]["start"] >= a:
                mine.append(k)
            k += 1
        pc, sc = clip_of(pic), clip_of(sound)
        stretches.append({"a": a, "b": b, "picture": pic, "sound": sound, "rows": mine,
                          "kind": "said" if mine else "look" if pic else "gap",
                          "overcut": bool(pic and sound and pc != sc)})
    # Stretches side by side with the same picture and sound, and nothing said between, are one.
    out = []
    for s in stretches:
        p = out[-1] if out else None
        if (p and p["picture"] is s["picture"] and p["sound"] is s["sound"]) and p["b"] == s["a"]:
            p["b"], p["rows"] = s["b"], p["rows"] + s["rows"]
            p["kind"] = "said" if p["rows"] else p["kind"]
            continue
        out.append(dict(s))
    return {"timeline": tl, "track": track, "rows": rows, "trs": trs, "names": names, "stretches": with_pauses(out, rows)}


PAUSE = 2 * F  # a silence this long in a stretch is a stretch of its own


def with_pauses(stretches, rows, pause=PAUSE):
    """`stretches` with every silence of `pause` or longer inside a said one (before its
    first word, between two, after its last) made a stretch of its own, kind "pause",
    under the same picture and sound: a stretch's length is then the time its words
    take, and a long quiet in a take reads as one, where a minute and a half holding two
    short lines said nothing of it."""
    out = []
    for s in stretches:
        if s["kind"] != "said" or pause <= 0:
            out.append(s)
            continue
        at, run, run_a = s["a"], [], s["a"]
        for n in s["rows"]:
            start = min(max(rows[n]["start"], at), s["b"])
            if start - at >= pause:
                if run:
                    out.append({**s, "a": run_a, "b": at, "rows": run})
                out.append({**s, "a": at, "b": start, "rows": [], "kind": "pause", "overcut": False})
                run, run_a = [], start
            run.append(n)
            at = min(max(rows[n]["end"], start), s["b"])
        if s["b"] - at >= pause:
            if run:
                out.append({**s, "a": run_a, "b": at, "rows": run})
            out.append({**s, "a": at, "b": s["b"], "rows": [], "kind": "pause", "overcut": False})
        else:
            out.append({**s, "a": run_a, "b": s["b"], "rows": run})
    return out


def text_of(c, n):
    r = c["rows"][n]
    return c["trs"][r["media"]]["words"][r["index"]]["text"]


# Against the script.

def against_script(engine, c):
    """The cut's scenes beside the script (GetScriptSaid): [{"scene" (name), "start",
    "end", "lines": [{"text", "who", "said" (True when the cut says it), "first" (row
    where it starts in the cut, or None)}]}] for each scene the script has; None when
    there is no script."""
    got = engine.script_said(c["timeline"]["id"])
    if not got["script"]:
        return None
    row_of = {(r.get("item"), r["media"], r["index"]): n for n, r in enumerate(c["rows"])}
    for sc in got["scenes"]:
        for ln in sc["lines"]:
            w = ln.pop("first_word", None)
            ln["first"] = row_of.get((w["item"], w["media"], w["index"])) if w else None
    return got["scenes"]


# What a Take out did to the picture.

def join_report(before, after, at, removed, names, frame):
    """What taking [at, at + removed) out did at the join on each picture track: a list
    of sentences (none: the picture cuts with the words)."""
    out = []
    pics = [t for t in after.get("tracks") or [] if t.get("kind") == "Video"]
    was = {t["id"]: t for t in before.get("tracks") or []}
    for t in pics:
        left = next((it for it in t.get("items") or [] if it["start"] < at <= it["start"] + it["dur"] and it["start"] + it["dur"] == at), None)
        right = item_at(t, at)
        if left is None or right is None:
            continue
        lc, rc = clip_of(left), clip_of(right)
        label = t.get("label") or ""
        if lc is not None and lc == rc:
            out.append(TX.tr("A jump cut on {track} in {shot}: it runs on both sides of the join.", track=label, shot=names.get(lc) or TX.tr("the same shot")))
            continue
        old = was.get(t["id"]) or {}
        lo = next((it for it in old.get("items") or [] if it["id"] == left["id"]), None)
        ro = next((it for it in old.get("items") or [] if it["id"] == right["id"]), None)
        moves = []
        if lo is not None and lo["start"] + lo["dur"] > at:
            moves.append(TX.tr("{shot} ends {frames} frames sooner", shot=names.get(lc) or TX.tr("the shot before"), frames=(lo['start'] + lo['dur'] - at) // frame))
        if ro is not None and ro["start"] < at + removed:
            moves.append(TX.tr("{shot} starts {frames} frames later in its take", shot=names.get(rc) or TX.tr("the shot after"), frames=(at + removed - ro['start']) // frame))
        if len(moves) == 2:
            out.append(TX.tr("The picture cut on {track} moved: {first} and {second}.", track=label, first=moves[0], second=moves[1]))
        elif moves:
            out.append(TX.tr("The picture cut on {track} moved: {move}.", track=label, move=moves[0]))
    return out
