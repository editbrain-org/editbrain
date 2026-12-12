"""All the test media the check suite needs, made in one go, on Linux or Windows: the same
files, by the same FFmpeg arguments, in the same folders as scripts/test_media.sh and the
scripts/*_media.sh it runs (which stay, for now, beside this). Everything is synthetic
(FFmpeg's test sources); what is there already is kept, so it can be run again after a
stop, or to add a part.

    .venv/bin/python scripts/test_media.py [--low] [folder] [part ...]

--low runs every part at the lowest CPU and disk priority (nice and ionice, or Windows'
idle class), as the proxies always are, so the machine stays usable while it works.

The folder is the engine's "test-media" location; without one, the running engine's
(editbrain.client.test_media()). The checks' settings (EDITBRAIN_CONFIG, else Linux's
~/.local/share/editbrain-checks, macOS's ~/Library/Application Support/editbrain-checks/config
or Windows' %LOCALAPPDATA%\\editbrain-checks\\config, as
the check runners use) are made to name it, as test_media.sh does. Without parts named,
every part the suite needs is made:
  m3        m3/hour24.mov: an hour of 24 sound tracks (12.5 GB)
  m5        m5/lib: the five-layer and mixed runs' clips, five minutes each (the library
            every shell check cuts from), with the multicam angles and the sync clip
  m7        m7i, m7s and m7r: ingest, sound-only and channel-role sources
  proxies   m5/lib's seven more UHD layers, the 48-track sound file and the proxies
            (m7_proxies, the largest timeline; hours, at the lowest priority)
  speech    m5/lib's spoken clip and its transcript, for cutting by text: only with the
            tools venv (piper and whisper), else skipped
  greenscreen  greenscreen/key.mov and disc.mov, and greenscreen/shaky.mov with the
            faces venv's OpenCV (else skipped)
Named only when asked, for the engine's own acceptance checks by hand (README):
  m1 m2 m4  (m4 is 130 GB)

Nothing is downloaded. Frame numbers are drawn with DejaVu Sans Bold where fontconfig
has it (as the .sh scripts do); elsewhere (Windows) with the titler's Barlow Condensed
Bold from crates/titler/fonts, a picture of the same numbers in another face.
"""

import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "python"), os.path.join(ROOT, "python", "editbrain_api")]
WINDOWS = os.name == "nt"
EXE = ".exe" if WINDOWS else ""
INGEST = os.path.join(ROOT, "target", "release", "editbrain-ingest" + EXE)
RATE = "24000/1001"
# On Windows FFmpeg's programs are put beside the engine by crates/decode's build: used
# from there when they aren't on the PATH.
if not shutil.which("ffmpeg") and os.path.exists(os.path.join(ROOT, "target", "release", "ffmpeg" + EXE)):
    os.environ["PATH"] = os.path.join(ROOT, "target", "release") + os.pathsep + os.environ.get("PATH", "")
LOW = False  # --low: every part at the lowest priority, not only the proxies
ALL = ["m3", "m5", "m7", "proxies", "speech", "greenscreen"]
BY_HAND = ["m1", "m2", "m4"]


def say(*a):
    print(*a, flush=True)


# ---- Running things ----

def low(argv):
    """`argv` at the lowest CPU and disk priority: nice and ionice on Linux; nice on macOS,
    which has no ionice; on Windows the process started in the idle priority class
    (popen_low)."""
    if sys.platform == "darwin":
        return ["nice", "-n", "19", *argv]
    return argv if WINDOWS else ["nice", "-n", "19", "ionice", "-c", "3", *argv]


def run(argv, lowest=False, **kw):
    lowest = lowest or LOW
    flags = subprocess.IDLE_PRIORITY_CLASS if (WINDOWS and lowest) else 0
    return subprocess.run(low(argv) if lowest else argv, check=True, creationflags=flags, **kw)


def ff(*args, lowest=False):
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], lowest=lowest)


def ff_all(jobs):
    """FFmpeg runs side by side (as the .sh scripts' `&` and `wait`): [args]."""
    flags = subprocess.IDLE_PRIORITY_CLASS if (WINDOWS and LOW) else 0
    wrap = low if LOW else (lambda argv: argv)
    procs = [subprocess.Popen(wrap(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *a]), creationflags=flags) for a in jobs]
    bad = [p.args for p in procs if p.wait() != 0]
    if bad:
        raise RuntimeError(f"FFmpeg failed: {bad}")


def probe(*args):
    return subprocess.run(["ffprobe", "-v", "error", *args], check=True, capture_output=True, text=True).stdout


def ingest(lib, *args, lowest=False):
    return run([INGEST, "--library", lib, *args], lowest=lowest)


def ingest_all(lib, paths, status_tail=None, lowest=False):
    ingest(lib, "add", *paths)
    ingest(lib, "run", "--workers", "2", lowest=lowest)
    out = subprocess.run([INGEST, "--library", lib, "status"], check=True, capture_output=True, text=True).stdout
    lines = out.splitlines()
    say("\n".join(lines[-status_tail:] if status_tail else lines))


def media_id(lib, name):
    """A clip's media id by its source's file name (not its job number: a rejected file
    takes a job but no media id), the source's folder split either way."""
    db = sqlite3.connect(f"file:{os.path.join(lib, 'catalog.db')}?mode=ro", uri=True)
    try:
        row = db.execute("select media_id from jobs where source like ? or source like ?", (f"%/{name}", f"%\\{name}")).fetchone()
        return str(row[0]) if row and row[0] is not None else ""
    finally:
        db.close()


def finish(part, final):
    os.replace(part, final)


def font():
    """The frame numbers' font, as FFmpeg's drawtext takes a file name in a filter."""
    if shutil.which("fc-match"):
        f = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:bold"], capture_output=True, text=True).stdout.strip()
        if f:
            return f
    f = os.path.join(ROOT, "crates", "titler", "fonts", "BarlowCondensed-Bold.ttf")
    # In a filter graph the path is quoted, a drive's colon escaped inside the quotes, and
    # the separators are /.
    return "'" + f.replace("\\", "/").replace(":", "\\:") + "'"


def venv_python(venv):
    return os.path.join(venv, "Scripts", "python.exe") if WINDOWS else os.path.join(venv, "bin", "python")


def venv_program(venv, name):
    return os.path.join(venv, "Scripts", name + ".exe") if WINDOWS else os.path.join(venv, "bin", name)


def data_home():
    from editbrain import runtime
    return runtime.data_home()


def config_home():
    from editbrain import runtime
    return runtime.config_home()


def add_ixml(path, xml):
    """An iXML chunk added to a WAV file, its RIFF size put right."""
    if len(xml) % 2:
        xml += b" "
    with open(path, "rb") as f:
        d = bytearray(f.read())
    d += b"iXML" + struct.pack("<I", len(xml)) + xml
    d[4:8] = struct.pack("<I", len(d) - 8)
    with open(path, "wb") as f:
        f.write(d)


# ---- The parts (each as its scripts/*_media.sh) ----

def m3_media(out, secs=3600, tracks=24, lowest=False):
    """A QuickTime file of mono 24-bit PCM tracks: track 1 a ramp encoding the sample
    index, the rest sines and noise (m3_media.sh)."""
    args = ["-f", "lavfi", "-i", r"aevalsrc=(mod(n\,8388608)-4194304)/8388608:s=48000:c=mono"]
    for i in range(2, tracks + 1):
        if i % 4 == 0:
            args += ["-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.1:seed={i}:r=48000"]
        else:
            args += ["-f", "lavfi", "-i", f"sine=frequency={55 * i}:sample_rate=48000"]
    maps = [x for i in range(tracks) for x in ("-map", f"{i}:a")]
    ff(*args, "-t", str(secs), *maps, "-c:a", "pcm_s24le", "-timecode", "01:00:00:00", "-f", "mov", out, lowest=lowest)
    say(probe("-show_entries", "format=duration:stream=codec_name,channels", "-of", "csv=p=0", out).strip().splitlines()[:3], "...")


def layer_args(out, w, h, pix_fmt, profile, hue, secs, c=None):
    """One M5 layer: test picture of hue `hue` with its frame number as a 16-bit code in
    the top-left corner (cell k white when bit k is set), a sine (m5_media.sh)."""
    c = c or w // 60
    return ["-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate={RATE},hue=h={hue},noise=alls=20:allf=t",
            "-f", "lavfi", "-i", f"color=black:s={c * 16}x{c}:r={RATE},format=gray,geq=lum='if(mod(floor(N/pow(2\\,floor(X/{c})))\\,2)\\,235\\,16)'",
            "-f", "lavfi", "-i", f"sine=frequency={100 + hue}:sample_rate=48000",
            "-filter_complex", f"[0:v][1:v]overlay=0:0:shortest=1,format={pix_fmt}[v]",
            "-map", "[v]", "-map", "2:a", "-t", str(secs), "-c:v", "dnxhd", "-profile:v", profile, "-c:a", "pcm_s24le",
            "-timecode", "01:00:00:00", out]


def m5_media(d, secs=300):
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    src = lambda n: os.path.join(d, "src", n + ".mov")  # noqa: E731
    batch = [(f"hd8_{i}", 1920, 1080, "yuv422p", "dnxhr_hq", i * 70) for i in (1, 2, 3, 4, 5)]
    batch2 = [(f"hd10_{i}", 1920, 1080, "yuv422p10le", "dnxhr_hqx", i * 70 + 35) for i in (1, 2)] + [("uhd10", 3840, 2160, "yuv422p10le", "dnxhr_hqx", 200)]
    for b in (batch, batch2):
        todo = [x for x in b if not os.path.exists(src(x[0]))]
        ff_all([layer_args(src(n), w, h, p, prof, hue, secs) for n, w, h, p, prof, hue in todo])
        for x in todo:
            say(f"made {src(x[0])}")
    ingest_all(os.path.join(d, "lib"), [os.path.join(d, "src")])


def m7_multicam_media(d):
    for i, tc in enumerate(["01:00:00:00", "01:00:01:00", "01:00:02:00", "01:00:04:04"], 1):
        out = os.path.join(d, "src", f"angle_{i}.mov")
        if not os.path.exists(out):
            ff("-i", os.path.join(d, "src", f"hd8_{i}.mov"), "-map", "0:v", "-map", "0:a", "-c", "copy", "-t", "120", "-timecode", tc, out + ".part.mov")
            finish(out + ".part.mov", out)
            say(f"made {out} ({tc})")
    lib = os.path.join(d, "lib")
    for i in (1, 2, 3, 4):
        ingest(lib, "add", os.path.join(d, "src", f"angle_{i}.mov"))
    ingest(lib, "run", "--workers", "2")
    out = subprocess.run([INGEST, "--library", lib, "status"], check=True, capture_output=True, text=True).stdout
    say("\n".join(l for l in out.splitlines() if "angle_" in l))


def sync_media(d, secs=300):
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    out = os.path.join(d, "src", "sync.mov")
    if not os.path.exists(out):
        fc = (f"[0:v][1:v]overlay=x='W/2-20+(mod(n+12\\,24)-12)/24*W':y=0:shortest=1,\n"
              "      drawbox=x=iw/2-3:y=0:w=6:h=ih:color=red:t=fill,\n"
              "      drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(mod(n\\,24)\\,0)',\n"
              f"      drawtext=fontfile={font()}:text='%{{frame_num}}':fontsize=160:fontcolor=yellow:borderw=6:bordercolor=black:x=(w-tw)/2:y=h*0.72,\n"
              "      format=yuv422p[v]")
        ff("-f", "lavfi", "-i", f"color=c=0x202020:s=1920x1080:r={RATE}",
           "-f", "lavfi", "-i", f"color=c=white:s=40x1080:r={RATE}",
           "-f", "lavfi", "-i", r"aevalsrc='0.5*sin(2*PI*1000*t)*lt(mod(t*24000/1001\,24)\,1)':s=48000",
           "-filter_complex", fc,
           "-map", "[v]", "-map", "2:a", "-t", str(secs), "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-c:a", "pcm_s24le",
           "-timecode", "01:00:00:00", out)
        say(f"made {out}")
    ingest_all(os.path.join(d, "lib"), [out], status_tail=3)


def m7_ingest_media(m5, d):
    src = os.path.join(d, "src")
    os.makedirs(src, exist_ok=True)
    for source, name, secs in (("sync", "claps", 60), ("hd10_1", "tone", 30)):
        out = os.path.join(src, name + ".mov")
        if not os.path.exists(out):
            ff("-i", os.path.join(m5, "src", source + ".mov"), "-map", "0:v", "-map", "0:a", "-c", "copy", "-t", str(secs), os.path.join(src, name + ".part.mov"))
            finish(os.path.join(src, name + ".part.mov"), out)
    phone = os.path.join(src, "phone.mp4")
    if not os.path.exists(phone):
        ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30000/1001", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000,volume=0.5",
           "-t", "10", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", os.path.join(src, "phone.part.mp4"))
        finish(os.path.join(src, "phone.part.mp4"), phone)
    with open(os.path.join(src, "notes.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("not media\n")
    say(sorted(os.listdir(src)))


def m7_sound_media(m5, d):
    src = os.path.join(d, "src")
    os.makedirs(src, exist_ok=True)
    lead = 72037                 # samples the recorder starts before the camera
    frames = 2877                # angle 2's length: 120 s at 23.976
    cam_samples = frames * 2002  # 2002 samples a frame at 23.976
    noise = os.path.join(d, "noise.wav")
    if not os.path.exists(noise):
        ff("-f", "lavfi", "-i", "anoisesrc=color=pink:seed=6:sample_rate=48000:amplitude=0.4",
           "-f", "lavfi", "-i", "anoisesrc=color=brown:seed=7:sample_rate=48000:amplitude=0.4",
           "-filter_complex", "[0][1]join=inputs=2:channel_layout=stereo", "-t", "130", "-c:a", "pcm_s24le", noise)
    cam = os.path.join(src, "cam.mov")
    if not os.path.exists(cam):
        ff("-i", os.path.join(m5, "src", "angle_2.mov"), "-i", noise, "-map", "0:v",
           "-filter_complex", f"[1:a]pan=mono|c0=c0,atrim=start_sample={lead}:end_sample={lead + cam_samples},asetpts=N/SR/TB[a]", "-map", "[a]",
           "-c:v", "copy", "-c:a", "pcm_s24le", "-timecode", "01:00:01:00", os.path.join(src, "cam.part.mov"))
        finish(os.path.join(src, "cam.part.mov"), cam)
    rec = os.path.join(src, "recorder.wav")
    if not os.path.exists(rec):
        # 01:00:01:00 at 23.976 is 86,424 frames, 173,020,848 samples after midnight.
        part = os.path.join(src, "recorder.part.wav")
        ff("-i", noise, "-t", "125", "-c:a", "pcm_s24le", "-write_bext", "1", "-metadata", f"time_reference={173020848 - lead}",
           "-metadata", "originator=test recorder", part)
        add_ixml(part, b"<BWFXML><IXML_VERSION>1.5</IXML_VERSION><SPEED><TIMECODE_RATE>24000/1001</TIMECODE_RATE><TIMECODE_FLAG>NDF</TIMECODE_FLAG></SPEED></BWFXML>")
        finish(part, rec)
    out = os.path.join(src, "hires.wav")
    if not os.path.exists(out):
        ff("-i", noise, "-t", "20", "-af", "pan=mono|c0=c0,aresample=96000", "-c:a", "pcm_s24le", out)
    out = os.path.join(src, "phone.mp3")
    if not os.path.exists(out):
        ff("-i", noise, "-t", "20", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "192k", out)
    out = os.path.join(src, "inspec.mov")
    if not os.path.exists(out):
        ff("-i", noise, "-t", "20", "-filter_complex", "[0:a]channelsplit=channel_layout=stereo[l][r]", "-map", "[l]", "-map", "[r]",
           "-c:a", "pcm_s24le", "-f", "mov", out)
    say(sorted(os.listdir(src)))


def m7_roles_media(d):
    src = os.path.join(d, "src")
    os.makedirs(src, exist_ok=True)
    tone = lambda f: f"sine=frequency={f}:sample_rate=48000,volume=0.5"  # noqa: E731
    at = lambda n: os.path.join(src, n)  # noqa: E731
    if not os.path.exists(at("music.wav")):
        ff("-f", "lavfi", "-i", tone(220), "-f", "lavfi", "-i", tone(330), "-t", "30",
           "-filter_complex", "[0][1]join=inputs=2:channel_layout=stereo", "-c:a", "pcm_s24le", at("music.wav"))
    if not os.path.exists(at("mix51.wav")):
        ins = [x for f in (250, 350, 450, 60, 550, 650) for x in ("-f", "lavfi", "-i", tone(f))]
        ff(*ins, "-t", "30", "-filter_complex", "join=inputs=6:channel_layout=5.1(side)", "-c:a", "pcm_s24le", at("mix51.wav"))
    if not os.path.exists(at("phone.mp4")):
        ff("-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate={RATE}", "-f", "lavfi", "-i", tone(500), "-f", "lavfi", "-i", tone(700), "-t", "10",
           "-filter_complex", "[1][2]join=inputs=2:channel_layout=stereo[a]", "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", "-c:a", "aac", at("phone.mp4"))
    if not os.path.exists(at("dialogue.wav")):
        ff("-f", "lavfi", "-i", "anoisesrc=color=pink:seed=3:sample_rate=48000:amplitude=0.3", "-t", "30", "-c:a", "pcm_s24le", at("dialogue.wav"))
    if not os.path.exists(at("recorder.wav")):
        part = at("recorder.part.wav")
        ff("-f", "lavfi", "-i", "anoisesrc=color=pink:seed=4:sample_rate=48000:amplitude=0.3", "-f", "lavfi", "-i", "anoisesrc=color=brown:seed=5:sample_rate=48000:amplitude=0.3",
           "-t", "30", "-filter_complex", "[0][1]join=inputs=2:channel_layout=stereo", "-c:a", "pcm_s24le", "-write_bext", "1",
           "-metadata", "time_reference=172800000", part)
        add_ixml(part, b"<BWFXML><IXML_VERSION>1.5</IXML_VERSION><SPEED><TIMECODE_RATE>24000/1001</TIMECODE_RATE><TIMECODE_FLAG>NDF</TIMECODE_FLAG></SPEED>"
                       b"<TRACK_LIST><TRACK_COUNT>2</TRACK_COUNT><TRACK><CHANNEL_INDEX>1</CHANNEL_INDEX><INTERLEAVE_INDEX>1</INTERLEAVE_INDEX><NAME>Boom</NAME></TRACK>"
                       b"<TRACK><CHANNEL_INDEX>2</CHANNEL_INDEX><INTERLEAVE_INDEX>2</INTERLEAVE_INDEX><NAME>Lav 1</NAME></TRACK></TRACK_LIST></BWFXML>")
        finish(part, at("recorder.wav"))
    for n in sorted(os.listdir(src)):
        layouts = probe("-select_streams", "a", "-show_entries", "stream=channel_layout", "-of", "csv=p=0", at(n)).split()
        say(f"{n:<14} {' '.join(layouts)}")


def m7_proxy_media(d, secs=300):
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    # One at a time: each encode already uses every core.
    for i, hue in enumerate([20, 65, 110, 155, 245, 290, 335], 2):
        out = os.path.join(d, "src", f"uhd10_{i}.mov")
        if os.path.exists(out):
            continue
        ff(*layer_args(out + ".part.mov", 3840, 2160, "yuv422p10le", "dnxhr_hqx", hue, secs, c=64), lowest=True)
        finish(out + ".part.mov", out)
        say(f"made {out}")
    sound = os.path.join(d, "sound48.mov")
    if not os.path.exists(sound):
        m3_media(sound, secs, 48, lowest=True)
    lib = os.path.join(d, "lib")
    ingest(lib, "add", os.path.join(d, "src"))
    ingest(lib, "run", "--workers", "2", lowest=True)
    ingest(lib, "status")
    uhd = [media_id(lib, "uhd10.mov")] + [media_id(lib, f"uhd10_{i}.mov") for i in range(2, 9)]
    hd = [media_id(lib, f"{n}.mov") for n in ("sync", "hd8_1", "hd8_2", "hd8_3", "hd8_4", "hd8_5", "hd10_1", "hd10_2")]
    ingest(lib, "proxy", "make", *uhd, "--spec", "half", "--spec", "quarter", "--threads", "8", lowest=True)
    ingest(lib, "proxy", "make", *hd, "--spec", "half", "--threads", "8", lowest=True)
    ingest(lib, "proxy", "list", *uhd, *hd)


SPEECH = """This is a test of cutting by text.
The quick brown fox jumps over the lazy dog.
Nobody should hear this sentence in the final cut.
Every word has a time, so every word can be cut.
A cut by text is still a cut on the timeline.
Sync locks keep the other tracks in step.
That is the end of the test.
"""


def speech_media(d, tools):
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    out = os.path.join(d, "src", "speech.mov")
    text = os.path.join(d, "src", "speech.txt")
    with open(text, "w", encoding="utf-8", newline="\n") as f:
        f.write(SPEECH)
    if not os.path.exists(out):
        with tempfile.TemporaryDirectory() as tmp:
            voice = os.path.join(tmp, "voice.wav")
            with open(text, "rb") as f:
                run([venv_program(os.path.join(tools, "venv"), "piper"), "-m", os.path.join(tools, "en_US-lessac-medium.onnx"),
                     "--sentence-silence", "0.7", "-f", voice], stdin=f)
            secs = float(probe("-show_entries", "format=duration", "-of", "csv=p=0", voice))
            ff("-f", "lavfi", "-i", f"color=c=0x203040:s=1920x1080:r={RATE}", "-i", voice,
               "-filter_complex", f"[0:v]drawtext=fontfile={font()}:text='%{{frame_num}}':fontsize=160:fontcolor=yellow:borderw=6:bordercolor=black:x=(w-tw)/2:y=h*0.72,format=yuv422p[v];\n"
                                  "      [1:a]aresample=48000,apad[a]",
               "-map", "[v]", "-map", "[a]", "-t", f"{secs + 1:g}", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-c:a", "pcm_s24le",
               "-timecode", "01:00:00:00", out)
        say(f"made {out}")
    ingest_all(os.path.join(d, "lib"), [out], status_tail=3)


def greenscreen_media(d):
    os.makedirs(d, exist_ok=True)
    key = os.path.join(d, "key.mov")
    if os.path.exists(key):
        say(f"{key} is there")
    else:
        K = "clip(0.5-(sqrt(pow((X+0.5-(500+8*N))/300,2)+pow((Y+0.5-(540+100*sin(N/15)))/220,2))-1)*110,0,1)"
        ff("-f", "lavfi", "-i", "color=c=black:s=1920x1080:r=24:d=4",
           "-vf", f"format=gbrp10le,geq=r='{K}*217*1023/255':g='{K}*115*1023/255+(1-{K})*177*1023/255':b='{K}*77*1023/255+(1-{K})*64*1023/255'",
           "-frames:v", "96", "-c:v", "dnxhd", "-profile:v", "dnxhr_444", "-pix_fmt", "gbrp10le", key + ".part.mov")
        finish(key + ".part.mov", key)
        say(f"made {key}")
    out = os.path.join(d, "disc.mov")
    if os.path.exists(out):
        say(f"{out} is there")
        return
    A = "clip((1-sqrt(pow((X+0.5-(120+1.6*N))/70,2)+pow((Y+0.5-(180+60*sin(N/30)))/50,2)))*50+0.5,0,1)"
    ff("-f", "lavfi", "-i", "color=c=black:s=640x360:r=24:d=10",
       "-vf", f"format=gbrp,geq=r='(1-{A})*(60+12*(random(1)-0.5))+{A}*200':g='(1-{A})*(170+12*(random(2)-0.5))+{A}*(80+60*sin(X/9))':b='(1-{A})*(40+12*(random(3)-0.5))+{A}*90',format=yuv422p",
       "-frames:v", "240", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", out + ".part.mov")
    finish(out + ".part.mov", out)
    say(f"made {out}")


def m1_fixtures(out):
    os.makedirs(out, exist_ok=True)
    src = lambda size, rate: f"testsrc2=size={size}:rate={rate},noise=alls=12:allf=t"  # noqa: E731
    tone = lambda f: f"sine=frequency={f}:sample_rate=48000"  # noqa: E731
    at = lambda n: os.path.join(out, n)  # noqa: E731
    ff("-f", "lavfi", "-i", src("1920x1080", RATE), "-f", "lavfi", "-i", tone(440), "-t", "8",
       "-map", "0:v", "-map", "1:a", "-ac", "2", "-c:v", "libx264", "-preset", "veryfast", "-g", "48", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-timecode", "01:00:00:00", "-metadata:s:v", "reel_name=A001", at("a001_h264_1080p2398.mov"))
    ff("-f", "lavfi", "-i", src("3840x2160", "25"), "-f", "lavfi", "-i", tone(220), "-t", "4",
       "-map", "0:v", "-map", "1:a", "-ac", "4", "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error",
       "-pix_fmt", "yuv420p10le", "-c:a", "pcm_s16le", "-tag:v", "hvc1", at("b002_hevc10_uhd25.mov"))
    ff("-f", "lavfi", "-i", src("1920x1080", "30000/1001"), "-f", "lavfi", "-i", tone(660), "-t", "5",
       "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-flags", "+ildct+ilme", "-x264opts", "tff=1",
       "-field_order", "tt", "-pix_fmt", "yuv420p", "-c:a", "aac", "-timecode", "10:00:00;00", at("c003_h264_1080i.mov"))
    ff("-f", "lavfi", "-i", src("720x1280", "30"), "-f", "lavfi", "-i", tone(880), "-t", "6",
       "-map", "0:v", "-map", "1:a", "-vf", "settb=1/90000,setpts='N/(30*TB)+if(eq(mod(N,5),0),0.012/TB,0)'", "-fps_mode", "vfr",
       "-enc_time_base", "1/90000", "-video_track_timescale", "90000",
       "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", at("d004_phone_vfr.mp4"))
    ff("-f", "lavfi", "-i", src("1920x1080", RATE), "-f", "lavfi", "-i", tone(300), "-f", "lavfi", "-i", tone(500), "-t", "4",
       "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p",
       "-c:a", "pcm_s24le", "-timecode", "02:00:00:00", at("e005_dnxhr_ready.mov"))
    ff("-f", "lavfi", "-i", src("1920x1080", "24"), "-t", "2", "-c:v", "libx265", "-preset", "ultrafast",
       "-x265-params", "log-level=error", "-pix_fmt", "yuv422p12le", at("f006_hevc12.mov"))
    with open(at("notes.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("camera notes\n")
    say(sorted(os.listdir(out)))


def m2_media(d):
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    for i in range(1, 6):
        out = os.path.join(d, "src", f"m2_layer{i}.mov")
        if os.path.exists(out):
            continue
        ff("-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate={RATE},hue=h={i * 70},noise=alls=20:allf=t",
           "-f", "lavfi", "-i", f"sine=frequency={200 * i}:sample_rate=48000", "-t", "60",
           "-map", "0:v", "-map", "1:a", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p", "-c:a", "pcm_s24le",
           "-timecode", "01:00:00:00", out)
    lib = os.path.join(d, "lib")
    ingest(lib, "add", os.path.join(d, "src"))
    ingest(lib, "run", "--workers", "2")


def m4_media(d, rates=("23.976", "29.97", "59.94")):
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    table = {"23.976": (24000, 1001, 24, "M4_SECS_23976", 3600), "29.97": (30000, 1001, 30, "M4_SECS_2997", 600),
             "59.94": (60000, 1001, 60, "M4_SECS_5994", 600)}
    # Without fontconfig's default font (Windows), drawtext is given the same font file as
    # the frame numbers elsewhere.
    face = "" if shutil.which("fc-match") else f"fontfile={font()}:"
    made = []
    for rate in rates:
        num, den, base, var, default = table[rate]
        secs = os.environ.get(var, str(default))
        out = os.path.join(d, "src", f"sync_{rate}.mov")
        made.append(out)
        if os.path.exists(out):
            continue
        ff("-f", "lavfi", "-i", f"color=c=black:s=1920x1080:r={num}/{den},drawbox=w=iw:h=ih:c=white:t=fill:enable='eq(mod(n,{base}),0)',"
                               f"drawtext={face}text='%{{n}}':fontsize=160:fontcolor=0x808080:x=120:y=120",
           "-f", "lavfi", "-i", f"aevalsrc=0.5*sin(2*PI*1000*t)*eq(mod(floor(n*{num}/(48000*{den}))\\,{base})\\,0):s=48000:c=mono",
           "-t", secs, "-map", "0:v", "-map", "1:a", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p", "-c:a", "pcm_s24le",
           "-timecode", "01:00:00:00", out)
        say(f"made {out}")
    lib = os.path.join(d, "lib")
    ingest(lib, "add", *made)
    ingest(lib, "run", "--workers", "2")
    ingest(lib, "status")


# ---- The whole ----

def checks_settings(T):
    """The checks' settings naming T as the test-media location (test_media.sh's way)."""
    if os.environ.get("EDITBRAIN_CONFIG"):
        conf_dir = os.environ["EDITBRAIN_CONFIG"]
    elif WINDOWS:
        conf_dir = os.path.join(data_home(), "editbrain-checks", "config")
    elif sys.platform == "darwin":
        conf_dir = os.path.expanduser("~/Library/Application Support/editbrain-checks/config")  # windows_checks.py's
    else:
        conf_dir = os.path.join(os.path.expanduser("~"), ".local", "share", "editbrain-checks")
    os.environ["EDITBRAIN_CONFIG"] = conf_dir
    os.makedirs(conf_dir, exist_ok=True)
    conf = os.path.join(conf_dir, "engine.conf")
    line = f"location test-media = {T}"
    if not os.path.exists(conf):
        lines = ["# editbrain engine defaults (the checks')"]
        try:
            with open(os.path.join(config_home(), "editbrain", "engine.conf"), encoding="utf-8") as f:
                lines += [l.rstrip("\n") for l in f if l.split(" ", 1)[0] in ("working_space", "copy_mb_s", "decode_busy_us")]
        except OSError:
            pass
        with open(conf, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines + [line]) + "\n")
        return
    with open(conf, encoding="utf-8") as f:
        have = [l.rstrip("\n") for l in f if l.startswith("location test-media = ")]
    if not have:
        with open(conf, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
    elif line not in have:
        sys.exit(f"test_media: {conf} names another test-media folder: {have[0]}")


def main(argv):
    global LOW
    LOW = "--low" in argv
    argv = [a for a in argv if a != "--low"]
    folder = argv[0] if argv and argv[0] not in ALL + BY_HAND else None
    parts = argv[1:] if folder else argv
    parts = parts or ALL
    bad = [p for p in parts if p not in ALL + BY_HAND]
    if bad:
        sys.exit(f"test_media: no part {bad[0]} ({' '.join(ALL + BY_HAND)})")
    if folder is None:
        from editbrain.client import test_media
        try:
            folder = test_media()
        except Exception as e:  # noqa: BLE001
            sys.exit(f"usage: test_media.py <folder> [part ...] (no running engine names its test-media location: {e})")
    os.makedirs(folder, exist_ok=True)
    T = os.path.abspath(folder)
    for t in ("ffmpeg", "ffprobe"):
        if not shutil.which(t):
            sys.exit(f"test_media: {t} is needed")
    checks_settings(T)
    run(["cargo", "build", "--release", "-q", "-p", "ingest"], cwd=ROOT)
    at = lambda *p: os.path.join(T, *p)  # noqa: E731
    for p in parts:
        say(f"\n== {p} ({time.strftime('%H:%M')})")
        if p == "m3":
            os.makedirs(at("m3"), exist_ok=True)
            if os.path.exists(at("m3", "hour24.mov")):
                say("m3/hour24.mov is there")
            else:
                m3_media(at("m3", "hour24.mov"))
        elif p == "m5":
            m5_media(at("m5"))
            m7_multicam_media(at("m5"))
            sync_media(at("m5"))
        elif p == "m7":
            m7_ingest_media(at("m5"), at("m7i"))
            m7_sound_media(at("m5"), at("m7s"))
            m7_roles_media(at("m7r"))
        elif p == "proxies":
            m7_proxy_media(at("m5"))
        elif p == "greenscreen":
            greenscreen_media(at("greenscreen"))
            faces = os.environ.get("EDITBRAIN_FACES") or os.path.join(data_home(), "editbrain", "faces")
            shaky = at("greenscreen", "shaky.mov")
            if os.path.exists(shaky):
                say(f"{shaky} is there")
            elif os.path.exists(venv_python(os.path.join(faces, "venv"))):
                run([venv_python(os.path.join(faces, "venv")), os.path.join(ROOT, "python", "shaky_media.py"), shaky + ".part.mov"])
                finish(shaky + ".part.mov", shaky)
                say(f"made {shaky}")
            else:
                say("shaky.mov skipped: no faces venv (scripts/faces_setup.sh)")
        elif p == "speech":
            tools = os.environ.get("EDITBRAIN_TOOLS") or at("tools")
            if os.path.exists(venv_program(os.path.join(tools, "venv"), "piper")):
                os.environ["EDITBRAIN_TOOLS"] = tools
                speech_media(at("m5"), tools)
                mid = media_id(at("m5", "lib"), "speech.mov")
                os.makedirs(at("m5", "lib", "transcripts"), exist_ok=True)
                out = at("m5", "lib", "transcripts", f"{mid}.json")
                if os.path.exists(out):
                    say("speech.mov is transcribed")
                else:
                    run([venv_python(os.path.join(tools, "venv")), os.path.join(ROOT, "python", "transcribe.py"), at("m5", "src", "speech.mov"), out])
            else:
                say(f"no tools venv at {os.path.join(tools, 'venv')} (piper, whisper): speech skipped; the transcript checks need it")
        elif p == "m1":
            m1_fixtures(at("m1"))
        elif p == "m2":
            m2_media(at("m2"))
        elif p == "m4":
            m4_media(at("m4"))
    total = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(T) for f in fs)
    say(f"\n== test media in {T}: done ({time.strftime('%H:%M')}); {total / 1e9:.1f} GB")


if __name__ == "__main__":
    main(sys.argv[1:])
