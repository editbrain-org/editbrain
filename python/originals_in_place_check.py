"""ProRes cut where it is: ingested with no copy made, played and seeked as DNx is.

    .venv/bin/python python/originals_in_place_check.py --dir /tmp/originals

Sources made here with FFmpeg into a fresh library.
- A ProRes 422 HQ file with mono 24-bit 48 kHz sound tracks is indexed in
  place: the job done, the catalog pointing at the file where it is with its profile
  saying ProRes, nothing written under the library's media folder.
- Each of the 422 family (Proxy, LT, 422, HQ) the same.
- It plays: a frame of it is, within a lossy codec's error, the same frame of the same
  pictures as DNxHR HQX; frames differ from one another; a frame asked for again after
  later ones is exactly what it was (every frame decodes on its own).
- Its bin picture is made, and a proxy of it.
- Its sound in the layouts cameras write (16 bits, several channels to a track,
  big-endian, floating) is read where it is, each channel a track of its own.
- Avid's media files (DNx picture and PCM sound in MXF, a track a file, and a file
  holding both) are used where they are, played, and given proxies; copied as it is,
  one stays MXF; one the reader cannot follow is made anew in the library; ProRes in
  MXF is made a QuickTime file with its timecode.
- ProRes 4444 and 4444 XQ are used where they are at 12 bits, show the picture a
  DNxHR 444 file of the same shot shows, and are given proxies.
- Other 12-bit footage is made CineForm in the library, 12-bit R'G'B', and shows the
  picture a DNxHR 444 file of the same shot shows; a CineForm file (12-bit R'G'B' or
  10-bit 4:2:2) is used where it is; each is given proxies.
- What is not cut in place: ProRes with sound that is not 48 kHz PCM (a copy in the
  library, its picture copied as it is and only the sound made anew).
"""

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import time

import struct
import zlib

import numpy as np

HERE =os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARY = fresh_library(test_media("originals"))
SIZE, RATE, SECS = "1280x720", "24000/1001", 5  # 120 frames: more than one proxy chunk (96)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def source(path, *video, sound=("-c:a", "pcm_s24le", "-ac", "1")):
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={SIZE}:rate={RATE}:duration={SECS}", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={SECS}",
           *video, *sound, "-timecode", "01:00:00:00", path)


def png(path, pic):
    """An RGB picture of values 0 to 1 written as an 8-bit PNG, with numpy and zlib alone."""
    rgb = (np.clip(pic, 0.0, 1.0) * 255 + 0.5).astype(np.uint8)
    h, w, _ = rgb.shape
    rows = np.concatenate([np.zeros((h, 1), np.uint8), rgb.reshape(h, w * 3)], axis=1)  # each row: filter 0, then its pixels

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)) + chunk(b"IEND", b""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)

    def ingest(paths, secs=180, copy=False, again=False):
        jobs = e.ingest(LIBRARY, paths, copy=copy, again=again)
        ids = [j["job"] for j in jobs]
        t0, done = time.time(), {}
        while time.time() - t0 < secs and len(done) < len(ids):
            for j in e.status().ingest:
                if j.job in ids and j.state not in ("queued", "running") and os.path.realpath(j.library) == os.path.realpath(LIBRARY):
                    done[j.job] = j
            time.sleep(0.1)
        return [done.get(i) for i in ids]

    def rows():
        db = sqlite3.connect(os.path.join(LIBRARY, "catalog.db"))
        try:
            return {os.path.basename(src): (path, in_place, profile, pix) for path, src, in_place, profile, pix in db.execute("SELECT path, source, in_place, profile, pix_fmt FROM media")}
        finally:
            db.close()

    def copies():
        d = os.path.join(LIBRARY, "media")
        return sorted(f for f in os.listdir(d) if f.lower().endswith((".mov", ".mxf"))) if os.path.isdir(d) else []

    print("== ProRes 422 HQ, used where it is")
    family = {"Proxy": "0", "LT": "1", "Standard": "2", "HQ": "3"}
    files = {}
    for name, n in family.items():
        files[name] = os.path.join(a.dir, f"prores_{name.lower()}.mov")
        source(files[name], "-c:v", "prores_ks", "-profile:v", n, "-pix_fmt", "yuv422p10le")
    hq = ingest([files["HQ"]])[0]
    r = rows().get("prores_hq.mov")
    c.expect(hq is not None and hq.state == "done", f"ingested ({hq and (hq.state, hq.note)})")
    # Kept by a media location's name and the rest, never this machine's whole path.
    places = dict(e.status().media_locations)
    at = os.path.join(places.get(r[0][1:].split("/", 1)[0], "?"), r[0].split("/", 1)[1]) if r is not None and r[0].startswith("@") else ""
    c.expect(r is not None and r[1] == 1 and os.path.realpath(at) == os.path.realpath(files["HQ"]) and r[2] == "ProRes HQ" and r[3] == "yuv422p10le",
             f"the catalog points at the file where it is, its profile ProRes HQ ({r})")
    c.expect(copies() == [], f"nothing copied into the library ({copies()})")
    rest = ingest([files[n] for n in ("Proxy", "LT", "Standard")])
    got = rows()
    c.expect(all(j is not None and j.state == "done" for j in rest) and all(got.get(f"prores_{n.lower()}.mov", (0, 0, ""))[1:3] == (1, f"ProRes {n}") for n in ("Proxy", "LT", "Standard")) and copies() == [],
             f"Proxy, LT and 422 the same ({[(j.state if j else None) for j in rest]}, {[got.get(f'prores_{n.lower()}.mov', ('', 0, ''))[2] for n in ('Proxy', 'LT', 'Standard')]})")

    print("== it plays")
    # The same pictures as DNxHR HQX (made from the ProRes file itself, so the only
    # difference is one more lossy generation).
    dnx = os.path.join(a.dir, "same_as_dnx.mov")
    ffmpeg("-i", files["HQ"], "-c:v", "dnxhd", "-profile:v", "dnxhr_hqx", "-pix_fmt", "yuv422p10le", "-c:a", "pcm_s24le", "-timecode", "01:00:00:00", dnx)
    dj = ingest([dnx])[0]
    c.expect(dj is not None and dj.state == "done", f"the DNx file to compare with ingested ({dj and (dj.state, dj.note)})")
    proj = os.path.join(a.dir, "originals.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(proj + ext):
            os.remove(proj + ext)
    e.open_project(proj)
    pclip = e.add_clip("prores", hq.key)
    dclip = e.add_clip("dnx", dj.key)

    shown_as = {}  # each picture frame() read (by its id): the clip, frame and size it was read as

    def frame(clip, n, originals=True):
        """Frame n of `clip` as the source monitor shows it. Waited for as that clip's: the
        monitor playing it, and a frame shown since it was opened that is n. shown_frame
        alone was the clip before's frame n while the new one's had yet to come. Frames shown
        are counted from 0 here (ResetStats, which reaches the render thread before the new
        session does): the count the status gives is the session's, 0 with none open (after
        OpenProject), while the render thread's own went on, so a count read before opening
        the clip was no mark to wait past."""
        e.set_monitor("source")
        e.reset_stats()
        e.play_clip(clip)
        e.pause()
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5:
            st = e.status()
            m = next(m for m in st.monitors if m.monitor == 2)
            if m.clip == clip and st.pacer.frames_shown >= 1 and st.pacer.shown_frame == n:
                break
            time.sleep(0.01)
        else:
            c.expect(False, f"frame {n} of clip {clip} shown within 5 s (the monitor's clip {m.clip}, frame {st.pacer.shown_frame}, frames shown since it was opened {st.pacer.frames_shown})")
        w, h = m.canvas_width, m.canvas_height
        if not originals:
            time.sleep(0.4)  # the proxy's frame shown
        pic = np.frombuffer(e.read_pixels(0, 0, w, h, originals=originals), np.float32).reshape(h, w, 4)[..., :3].astype(np.float64)
        shown_as[id(pic)] = (f"clip {clip} ({m.clip} on the monitor), frame {n} ({st.pacer.shown_frame} shown), {w}x{h}, {'originals' if originals else 'as played'}; "
                             f"{st.pacer.frames_shown} frames shown since it was opened, waited {time.time() - t0:.3f} s")
        return pic

    def keep(why, **pics):
        """Pictures that differ more than they may, kept in <dir>/kept to look at: each as a
        PNG and as its values (.npy), and what each was read as."""
        folder = os.path.join(a.dir, "kept")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "kept.txt"), "a", encoding="utf-8") as f:
            f.write(why + "\n")
            for name, pic in pics.items():
                np.save(os.path.join(folder, name + ".npy"), pic)
                png(os.path.join(folder, name + ".png"), pic)
                f.write(f"  {name}: {shown_as.get(id(pic), 'as given')}; mean {pic.mean():.4f}, min {pic.min():.3f}, max {pic.max():.3f}\n")
        print(f"  (kept in {folder}: {', '.join(pics)})")

    p10, d10 = frame(pclip, 10), frame(dclip, 10)
    diff = np.abs(p10 - d10)
    c.expect(p10.mean() > 0.05 and diff.mean() < 0.01 and np.percentile(diff, 99.9) < 0.08,
             f"frame 10 is the same picture as the DNx file's (mean difference {diff.mean():.4f}, the worst thousandth {np.percentile(diff, 99.9):.3f}; brightness {p10.mean():.2f})")
    if not (diff.mean() < 0.01 and np.percentile(diff, 99.9) < 0.08):
        time.sleep(1)
        p10b, d10b = frame(pclip, 10), frame(dclip, 10)
        print(f"  (read again: ProRes {np.abs(p10b - p10).mean():.4f} from the first, DNx {np.abs(d10b - d10).mean():.4f} from the first, the two {np.abs(p10b - d10b).mean():.4f} apart)")
        keep("ProRes HQ's frame 10 against the DNx file's, then each read again", prores_hq_10=p10, dnx_10=d10, prores_hq_10_again=p10b, dnx_10_again=d10b)
    p40 = frame(pclip, 40)
    c.expect(np.abs(p40 - p10).mean() > 0.002, f"frame 40 is another picture ({np.abs(p40 - p10).mean():.4f})")
    back = frame(pclip, 10)
    c.expect(np.array_equal(back, p10), f"frame 10 again, after frame 40, is exactly what it was (worst difference {np.abs(back - p10).max():.6f})")
    e.play()
    time.sleep(1.2)
    e.pause()
    st = e.status()
    c.expect(st.pacer.shown_frame > 15 and not st.problems, f"and it plays (to frame {st.pacer.shown_frame}; problems {list(st.problems)})")

    print("== its bin picture and a proxy")
    t0, thumb = time.time(), None
    while time.time() - t0 < 20 and thumb is None:
        row = e.thumbnails([pclip], width=160)[0]
        thumb = row if row.get("rgb") else None
        time.sleep(0.2)
    lit = float(np.frombuffer(thumb["rgb"], np.uint8).mean()) if thumb else 0.0
    c.expect(thumb is not None and lit > 10, f"its bin picture is made ({thumb and (thumb['width'], thumb['height'])}, mean {lit:.0f})")
    made0 = e.status().proxy_maker.chunks_made
    e.make_proxies([hq.key])
    t0 = time.time()
    while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made == made0:
        time.sleep(0.2)
    c.expect(e.status().proxy_maker.chunks_made > made0, "a proxy of it is made")
    # Its second chunk is cut from the file by time: its frames are the original's own,
    # not one early or late.
    t0 = time.time()
    while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made < made0 + 2:
        time.sleep(0.2)
    near = {n: frame(pclip, n) for n in (99, 100, 101)}
    e.set_proxy("proxies")
    try:
        prx = frame(pclip, 100, originals=False)
    finally:
        e.set_proxy("auto")
    off = {n: float(np.abs(prx - near[n]).mean()) for n in near}
    c.expect(e.status().proxy_maker.chunks_made >= made0 + 2 and off[100] < off[99] and off[100] < off[101] and off[100] < 0.02,
             f"a proxy's frame 100 (its second chunk) is the original's frame 100, not the one before or after (differences {({n: round(v, 4) for n, v in off.items()})})")
    if not (off[100] < off[99] and off[100] < off[101] and off[100] < 0.02):
        keep("the proxy's frame 100 against the original's 99, 100 and 101", proxy_100=prx, **{f"original_{n}": near[n] for n in near})
    e.close_project()

    print("== its sound in other layouts, read where it is")
    # What cameras and recorders write beside ProRes: 16 bits, several channels to a
    # track, big-endian, floating. Each channel plays as a track of its own. The tone is
    # in one channel only (peak 0.5), so a channel read as another, or at the wrong
    # width or byte order, shows.
    from editbrain.client import FLICKS_PER_SECOND as SEC
    tone = "0.5*sin(2*PI*440*t)"
    layouts = {  # name: (FFmpeg's codec, channels, the channel holding the tone)
        "s16_stereo": ("pcm_s16le", 2, 1),
        "s24_six": ("pcm_s24le", 6, 4),
        "s24be_mono": ("pcm_s24be", 1, 0),
        "s32be_stereo": ("pcm_s32be", 2, 0),
        "f32_stereo": ("pcm_f32le", 2, 1),
    }
    made = {}
    for name, (codec, chans, loud) in layouts.items():
        made[name] = os.path.join(a.dir, f"sound_{name}.mov")
        expr = "|".join(tone if k == loud else "0" for k in range(chans))
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={SIZE}:rate={RATE}:duration=2", "-f", "lavfi", "-i", f"aevalsrc={expr}:s=48000:d=2",
               "-c:v", "prores_ks", "-profile:v", "1", "-pix_fmt", "yuv422p10le", "-c:a", codec, "-timecode", "01:00:00:00", made[name])
    before = copies()
    jobs = ingest(list(made.values()))
    got = rows()
    e.open_project(proj)
    for (name, (codec, chans, loud)), j in zip(layouts.items(), jobs):
        r = got.get(f"sound_{name}.mov")
        info = e.media_info(j.key) if j is not None and j.state == "done" else None
        ok = j is not None and j.state == "done" and r is not None and r[1] == 1 and info is not None and info.audio_tracks == chans
        peaks, heard = [], []
        if ok:
            clip = e.add_clip(name, j.key)
            for k in range(chans):
                t0 = time.time()
                w = e.waveform(0, SEC, 200, clip=clip, clip_track=f"A{k + 1}")
                while w.pending and time.time() - t0 < 20:
                    time.sleep(0.1)
                    w = e.waveform(0, SEC, 200, clip=clip, clip_track=f"A{k + 1}")
                peaks.append(max(w.max))
                heard.append(max(e.waveform(0, SEC, 200, clip=clip, clip_track=f"A{k + 1}", exact=True).max))
            want = [0.5 if k == loud else 0.0 for k in range(chans)]
            ok = all(abs(x - y) < 0.01 for x, y in zip(peaks, want)) and all(abs(x - y) < 0.002 for x, y in zip(heard, want))
        c.expect(ok, f"{codec}, {chans} to a track: used where it is, {chans} sound tracks, the tone in track {loud + 1} alone "
                     f"({j and (j.state, j.note)}, in place {r and r[1]}, tracks {info and info.audio_tracks}; peaks {[round(x, 3) for x in peaks]}, samples {[round(x, 3) for x in heard]})")
    c.expect(copies() == before, f"and nothing copied into the library ({[f for f in copies() if f not in before]})")
    e.close_project()

    print("== copied as it is")
    # For footage on a card or a drive that will go away: into the library unchanged.
    card = os.path.join(a.dir, "from_a_card.mov")
    source(card, "-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le")
    before = copies()
    cj = ingest([card], copy=True)[0]
    r = rows().get("from_a_card.mov")
    new = [f for f in copies() if f not in before]
    same = False
    if len(new) == 1:
        import hashlib
        digest = lambda path: hashlib.sha256(open(path, "rb").read()).hexdigest()  # noqa: E731
        same = digest(os.path.join(LIBRARY, "media", new[0])) == digest(card)
    c.expect(cj is not None and cj.state == "done" and "copied into the library as it is" in cj.note and r is not None and r[1] == 0 and r[2] == "ProRes Standard" and same,
             f"with copy, the file goes into the library byte for byte, nothing encoded, and is indexed there ({cj and (cj.state, cj.note)}, {r and r[1:3]}, new {new}, the same bytes {same})")

    print("== Avid's media files: DNx and sound in MXF, used where they are")
    # A track a file (OP-Atom), as Avid writes its media: DNxHD 36 picture, 24-bit
    # sound; and one file with a frame of each track in turn (DNxHR with 16-bit sound).
    mxf = {n: os.path.join(a.dir, f"avid_{n}.mxf") for n in ("picture", "sound", "both")}
    pic = f"testsrc2=size=1920x1080:rate={RATE}:duration=2"
    ffmpeg("-f", "lavfi", "-i", pic, "-c:v", "dnxhd", "-b:v", "36M", "-pix_fmt", "yuv422p", "-timecode", "01:00:00:00", "-f", "mxf_opatom", mxf["picture"])
    ffmpeg("-f", "lavfi", "-i", f"aevalsrc={tone}:s=48000:d=2", "-c:a", "pcm_s24le", "-f", "mxf_opatom", mxf["sound"])
    ffmpeg("-f", "lavfi", "-i", pic, "-f", "lavfi", "-i", f"aevalsrc={tone}:s=48000:d=2", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p",
           "-c:a", "pcm_s16le", "-timecode", "01:00:00:00", "-f", "mxf", mxf["both"])
    before = copies()
    jobs = dict(zip(mxf, ingest(list(mxf.values()))))
    got = rows()
    c.expect(all(j is not None and j.state == "done" for j in jobs.values()) and all(got.get(f"avid_{n}.mxf", (0, 0))[1] == 1 for n in mxf) and copies() == before,
             f"each is used where it is, nothing copied ({[(n, j and (j.state, j.note)) for n, j in jobs.items()]}; new {[f for f in copies() if f not in before]})")
    if all(j is not None and j.state == "done" for j in jobs.values()):
        e.open_project(proj)
        clips = {n: e.add_clip(f"avid {n}", j.key) for n, j in jobs.items()}
        a10, a40 = frame(clips["picture"], 10), frame(clips["picture"], 40)
        b10 = frame(clips["both"], 10)
        again = frame(clips["picture"], 10)
        c.expect(a10.mean() > 0.05 and np.abs(a40 - a10).mean() > 0.002 and np.array_equal(again, a10) and np.abs(a10 - b10).mean() < 0.02,
                 f"the picture plays from the MXF: frames differ, one asked for again is exactly what it was, and both files show the same picture "
                 f"(brightness {a10.mean():.2f}; 10 to 40 {np.abs(a40 - a10).mean():.4f}; the two files apart {np.abs(a10 - b10).mean():.4f})")
        heard = {}
        for n in ("sound", "both"):
            t0 = time.time()
            w = e.waveform(0, SEC, 200, clip=clips[n], clip_track="A1")
            while w.pending and time.time() - t0 < 20:
                time.sleep(0.1)
                w = e.waveform(0, SEC, 200, clip=clips[n], clip_track="A1")
            heard[n] = (max(w.max), max(e.waveform(0, SEC, 200, clip=clips[n], clip_track="A1", exact=True).max))
        c.expect(all(abs(x - 0.5) < 0.01 and abs(y - 0.5) < 0.002 for x, y in heard.values()), f"and the sound: the tone at its level, by peaks and by samples ({heard})")
        # Copied as it is, an MXF stays an MXF, and plays from the copy.
        card = os.path.join(a.dir, "avid_copied.mxf")
        shutil.copy(mxf["picture"], card)
        cj = ingest([card], copy=True)[0]
        new = [f for f in copies() if f not in before]
        ok = cj is not None and cj.state == "done" and len(new) == 1 and new[0].endswith(".mxf") and rows().get("avid_copied.mxf", (0, 1))[1] == 0
        c10 = frame(e.add_clip("avid copied", cj.key), 10) if ok else None
        c.expect(ok and np.array_equal(c10, a10), f"copied as it is, it is an MXF file of the library's own and plays the same frame ({cj and (cj.state, cj.note)}, new {new})")
        # One the reader cannot follow (its index table under a key it does not know)
        # is made anew in the library, its picture copied as it is, and says why.
        odd = os.path.join(a.dir, "avid_no_index.mxf")
        raw = bytearray(open(mxf["picture"], "rb").read())
        at = raw.find(bytes.fromhex("060e2b34025301010d0102010110"))
        raw[at + 13] = 0x7F
        with open(odd, "wb") as f:
            f.write(raw)
        seen = copies()
        oj = ingest([odd])[0]
        new = [f for f in copies() if f not in seen]
        ok = at > 0 and oj is not None and oj.state == "done" and "not read where it is" in oj.note and "video copied" in oj.note and len(new) == 1 and new[0].endswith(".mov")
        o10 = frame(e.add_clip("avid no index", oj.key), 10) if ok else None
        c.expect(ok and np.array_equal(o10, a10), f"an MXF the reader cannot follow is made anew in the library, saying why, and plays the same frame ({oj and (oj.state, oj.note)}, new {new})")
        # ProRes in MXF (a graphic rendered into Avid's media): FFmpeg says no average
        # frame rate for it, and the QuickTime file made of it keeps its timecode.
        pm = os.path.join(a.dir, "prores_in.mxf")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=24", "-frames:v", "12", "-c:v", "prores_ks",
                        "-profile:v", "4444", "-pix_fmt", "yuv444p12le", "-timecode", "01:00:00:00", "-f", "mxf", pm], check=True)
        seen = copies()
        pj = ingest([pm])[0]
        new = [f for f in copies() if f not in seen]
        tc = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream_tags=timecode", "-of", "csv=p=0",
                             os.path.join(LIBRARY, "media", new[0])], capture_output=True, text=True).stdout.strip() if len(new) == 1 else ""
        c.expect(pj is not None and pj.state == "done" and "video copied" in pj.note and tc == "01:00:00:00",
                 f"ProRes in MXF is made a QuickTime file of the library's, its picture copied, its timecode kept ({pj and (pj.state, pj.note)}, {tc!r})")
        made0 = e.status().proxy_maker.chunks_made
        e.make_proxies([jobs["picture"].key])
        t0 = time.time()
        while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made == made0:
            time.sleep(0.2)
        c.expect(e.status().proxy_maker.chunks_made > made0, "a proxy of the picture is made")
        e.close_project()

    print("== what is outside the library, and bringing it in")
    out = e.outside(LIBRARY)
    here = os.path.realpath(a.dir)
    place = next((p for p in out["places"] if os.path.realpath(p["folder"]) == here), None)
    linked = [n for n, r in rows().items() if r[1] == 1]
    c.expect(out["files"] == len(linked) >= 12 and place is not None and place["files"] == out["files"] and sorted(os.path.basename(p) for p in out["paths"]) == sorted(linked),
             f"the library says what it uses where it is: {out['files']} files, all in the folder they were made in ({[(p['folder'], p['files']) for p in out['places']]})")
    mine = next((x for x in e.libraries() if os.path.realpath(x["path"]) == os.path.realpath(LIBRARY)), None)
    c.expect(mine is not None and mine["outside"] and sum(o["files"] for o in mine["outside"]) == out["files"],
             f"the list of libraries says the same by place ({mine and mine['outside']})")
    about = open(os.path.join(LIBRARY, "ABOUT THIS LIBRARY.txt"), encoding="utf-8").read() if os.path.exists(os.path.join(LIBRARY, "ABOUT THIS LIBRARY.txt")) else ""
    t0 = time.time()
    while "NOT IN THIS FOLDER" not in about and time.time() - t0 < 10:  # written when the ingest workers fall idle
        time.sleep(0.2)
        about = open(os.path.join(LIBRARY, "ABOUT THIS LIBRARY.txt"), encoding="utf-8").read() if os.path.exists(os.path.join(LIBRARY, "ABOUT THIS LIBRARY.txt")) else ""
    c.expect("NOT IN THIS FOLDER" in about and here in os.path.realpath(about[about.find("They are in:"):].split("\n")[1].strip().rsplit(" (", 1)[0]) + "/",
             f"and its ABOUT THIS LIBRARY.txt says so, naming the folder ({about[about.find('NOT IN'):][:200]!r})")
    # Bring into the library: the same files ingested again with copy. The media keeps its
    # id (so every clip of it goes on playing), and is now a file of the library's own.
    key_before = hq.key
    before = copies()
    ingest([files["HQ"]], copy=True, again=True)
    t0, bj = time.time(), None
    while time.time() - t0 < 120 and bj is None:  # the job as it ends this time, not as it stood from the first ingest
        bj = next((j for j in e.status().ingest if os.path.realpath(j.library) == os.path.realpath(LIBRARY) and j.key == key_before and j.state == "done" and "copied into the library" in (j.note or "")), None)
        time.sleep(0.1)
    r = rows().get("prores_hq.mov")
    new = [f for f in copies() if f not in before]
    now = e.outside(LIBRARY)
    c.expect(bj is not None and bj.state == "done" and bj.key == key_before and r is not None and r[1] == 0 and os.path.exists(os.path.join(LIBRARY, r[0])) and len(new) == 1
             and now["files"] == out["files"] - 1 and os.path.exists(files["HQ"]),
             f"brought in: copied as it is, the same media id, a file of the library's own, the original left alone ({bj and (bj.state, bj.key, bj.note)}, was {key_before}; {r and r[:2]}; new {new}; outside now {now['files']})")
    e.open_project(proj)
    again10 = frame(pclip, 10)
    c.expect(np.array_equal(again10, p10), f"and its clip plays the same frame from the copy (worst difference {np.abs(again10 - p10).max():.6f})")
    if not np.array_equal(again10, p10):
        keep("ProRes HQ's frame 10 from the copy, against the original's", prores_hq_10=p10, prores_hq_10_from_copy=again10)
    e.close_project()

    print("== 12 bits: ProRes 4444 and 4444 XQ, cut where they are")
    twelve = {n: os.path.join(a.dir, f"prores_{n}.mov") for n in ("4444", "xq")}
    source(twelve["4444"], "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuv444p10le")
    source(twelve["xq"], "-c:v", "prores_ks", "-profile:v", "5", "-pix_fmt", "yuv444p10le")
    # The same picture as DNxHR 444, to compare with: full color in both.
    full = os.path.join(a.dir, "dnxhr_444.mov")
    source(full, "-c:v", "dnxhd", "-profile:v", "dnxhr_444", "-pix_fmt", "yuv444p10le")
    before = copies()
    *made, fj = ingest([*twelve.values(), full])
    tj = dict(zip(twelve, made))
    got = rows()
    kept = {n: got.get(f"prores_{n}.mov") for n in twelve}
    ok = all(j is not None and j.state == "done" for j in (*tj.values(), fj)) and all(r is not None and r[1] == 1 for r in kept.values()) and copies() == before
    c.expect(ok and kept["4444"][2] == "ProRes 4444" and kept["xq"][2] == "ProRes XQ",
             f"each is used where it is, nothing copied ({[(n, j and (j.state, j.note)) for n, j in tj.items()]}; {kept})")
    if ok:
        e.open_project(proj)
        f10 = frame(e.add_clip("dnxhr 444", fj.key), 10)
        for n, j in tj.items():
            clip = e.add_clip(f"prores {n}", j.key)
            t10, t40 = frame(clip, 10), frame(clip, 40)
            diff = np.abs(t10 - f10)
            again = frame(clip, 10)
            same = diff.mean() < 0.01 and np.percentile(diff, 99.9) < 0.08 and np.abs(t40 - t10).mean() > 0.002 and np.array_equal(again, t10)
            c.expect(same, f"ProRes {n}: frame 10 is the same picture as the DNxHR 444 file's, frame 40 another, frame 10 again exactly what it was "
                           f"(mean difference {diff.mean():.4f}, the worst thousandth {np.percentile(diff, 99.9):.3f})")
            if not same:
                keep(f"ProRes {n} against the DNxHR 444 file", **{"dnxhr444_10": f10, f"prores_{n}_10": t10, f"prores_{n}_40": t40, f"prores_{n}_10_again": again})
        made0 = e.status().proxy_maker.chunks_made
        e.make_proxies([tj["4444"].key])
        t0 = time.time()
        while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made == made0:
            time.sleep(0.2)
        c.expect(e.status().proxy_maker.chunks_made > made0, "a proxy of the 12-bit picture is made")
        e.close_project()

    print("== 12 bits: other footage is made CineForm, and CineForm is cut where it is")
    deep = os.path.join(a.dir, "twelve_bit.mkv")
    source(deep, "-c:v", "ffv1", "-pix_fmt", "yuv444p12le")
    cine = {"RGB 12-bit": os.path.join(a.dir, "cineform_rgb.mov"), "422 10-bit": os.path.join(a.dir, "cineform_422.mov")}
    # Made R'G'B' by the matrix the engine reads the untagged Y'CbCr files with.
    source(cine["RGB 12-bit"], "-vf", "setparams=colorspace=bt709,format=gbrp12le", "-c:v", "cfhd", "-pix_fmt", "gbrp12le")
    source(cine["422 10-bit"], "-c:v", "cfhd", "-pix_fmt", "yuv422p10le")
    before = copies()
    dj, *made = ingest([deep, *cine.values()])
    cj = dict(zip(cine, made))
    got = rows()
    r = got.get("twelve_bit.mkv")
    new = [f for f in copies() if f not in before]
    made_ok = dj is not None and dj.state == "done" and r is not None and r[1] == 0 and r[2] == "CineForm RGB 12-bit" and r[3] == "gbrp12le" and len(new) == 1
    c.expect(made_ok, f"12-bit footage is made CineForm in the library, 12-bit R'G'B' ({dj and (dj.state, dj.note)}; {r}; made {new})")
    kept = {n: got.get(os.path.basename(f)) for n, f in cine.items()}
    kept_ok = all(j is not None and j.state == "done" for j in cj.values()) and all(k is not None and k[1] == 1 and k[2] == f"CineForm {n}" for n, k in kept.items())
    c.expect(kept_ok and len(new) == 1, f"a CineForm file is used where it is, nothing copied ({[(n, j and (j.state, j.note)) for n, j in cj.items()]}; {kept})")
    if made_ok and kept_ok and fj is not None:
        e.open_project(proj)
        # R'G'B' holds nothing past black and white: the test picture's colors that
        # Y'CbCr carries beyond them are compared as R'G'B' keeps them.
        f10 = np.clip(frame(e.add_clip("dnxhr 444 again", fj.key), 10), 0.0, 1.0)
        # At the edges of the colors R'G'B' stops short, the DNxHR file's ringing shows;
        # 4:2:2 holds half the color across, and its edges differ from the full-color file's.
        for n, key, worst in (("made from 12-bit footage", dj.key, 0.12), ("RGB 12-bit where it is", cj["RGB 12-bit"].key, 0.12), ("422 10-bit where it is", cj["422 10-bit"].key, 0.5)):
            clip = e.add_clip(f"cineform {n}", key)
            t10, t40 = frame(clip, 10), frame(clip, 40)
            diff = np.abs(np.clip(t10, 0.0, 1.0) - f10)
            again = frame(clip, 10)
            c.expect(diff.mean() < 0.01 and np.percentile(diff, 99.9) < worst and np.abs(t40 - t10).mean() > 0.002 and np.array_equal(again, t10),
                     f"CineForm {n}: frame 10 is the same picture as the DNxHR 444 file's, frame 40 another, frame 10 again exactly what it was "
                     f"(mean difference {diff.mean():.4f}, the worst thousandth {np.percentile(diff, 99.9):.3f})")
        made0 = e.status().proxy_maker.chunks_made
        e.make_proxies([dj.key])
        t0 = time.time()
        while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made == made0:
            time.sleep(0.2)
        c.expect(e.status().proxy_maker.chunks_made > made0, "a proxy of the CineForm picture is made")
        e.close_project()

    print("== what is not cut where it is")
    aac = os.path.join(a.dir, "prores_aac.mov")
    source(aac, "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", sound=("-c:a", "aac", "-ac", "2"))
    aj = ingest([aac])[0]
    r = rows().get("prores_aac.mov")
    c.expect(aj is not None and aj.state == "done" and r is not None and r[1] == 0 and r[2] == "ProRes HQ" and any("prores_aac" in f for f in copies()),
             f"ProRes whose sound is not PCM: a copy in the library with the house format's sound, its picture copied as it is, not encoded again ({aj and aj.state}, {r and r[1:3]}, {copies()})")

    e.set_monitor("record")  # as an engine starts: the next check on this engine finds it so
    print("Originals in place check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
