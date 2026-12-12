"""What a person can do, done by the engine alone: every job here is asked of the engine
by its client (`editbrain.client`) with no shell running and nothing of the shell
imported, which the check's last line holds it to.

    .venv/bin/python python/engine_alone_check.py --dir /tmp/alone

- Faces: found in a file by name and in a library's files not read yet, each face given
  one of the project's people; a new face near a person's is theirs, one far is a new
  person; a person named, two made one (in the people and in the files); sound-only
  files left out; found at ingest when asked; faces found while no project was open
  given a project's people when it opens; a file being read stopped.
- Faces at ingest by the preference (faces.on_ingest) when Ingest says neither way.
- Faces: several files read at once as the preference says (faces.workers) and never
  more; none started while the picture moves, status saying it waits, and what is
  still to read kept (faces.waiting) until it is read.
- Editing by the marks: a new sequence with its tracks in a bin, named when no name is
  given; the first clip into an empty sequence of another format asked about (nothing
  changed), then matched; Overwrite and Splice-in placed by any three marks, the record
  marks cleared in the same undo step and back with it, the record playhead at the end;
  the tracks through the patch, the selectors and the locks, a source track with no
  record track asked about, added or left out; Lift and Extract of the marked range;
  clips cut in one after another; Fit to fill at the speed that fits.
- A transition at the nearest cut with the defaults (and those the preference gives),
  taken off again; a freeze frame; a speed keyframe.
- Keyframes: a key added at the value the setting has there (with no keys: as it is
  set), at a sequence time worked out into the item's clip (at its speed too); one at a
  key's time changes it; values asked at many times at once, with the keys and where
  they play; a way of moving, a handle, keys moved (one landing on another takes its
  place, values kept in range) and deleted (one, a setting's, everything); a track's
  keys in its sequence's time; each one undo step by its name; what is refused.
- Keyframes reduced: by the strength given, else the preference; a stretch alone;
  nothing to take away changes nothing.
- Mixer automation recorded with the times given: Touch writes while held and glides
  back, Latch writes on after it is let go, Write writes what is not held, Read and Off
  write nothing; between In and Out only; one undo step named after the track. Stopped,
  a move on a track with keys sets the key at the playhead. While the record monitor
  plays, the engine takes the control's value at its own playhead, the keys so far are
  in the sequence as it goes, and stopping makes the pass.
- Follow on: the words said after the edit list's last row, found in a clip and in a
  sequence at their first word; nothing looked for with an empty list.
- A transcript's words fixed: one taken out, typed over (twice: undone to the first
  typing), brought back; the words likely not speech found only, then pointed out, and
  one kept; a speaker named, words given to a speaker by name and to a new one; each a
  step of the fixes' own undo, listed, undone and redone; a word typed over found by
  the search at once; what is refused, nothing changed.
- Pauses: those between a sequence's words listed with what taking each out removes;
  all cut out as one undo step, the marks cleared, every word kept; one lifted, a hole
  left; refused when none is that long, when the padding fills them, with no track on.
- The script: read only (nothing kept), loaded from a Fountain file with its scenes,
  the file kept in the project, one undo step; a new draft over it, a scene's pages
  added to it (in the script's order), Final Draft and pasted text; what is refused.
- A scene's takes: clips added (a sequence refused, saying why) and taken off, each one
  undo step; clips whose transcripts say the scene's lines suggested.
- Takes lined up in the background by the engine, unasked, as they are added, and
  read back: as written after the slate, a restart (two passes), a line said
  differently, one skipped; kept, so asked nothing is lined up; the Nearly setting; a
  word fixed lines that take alone up again by itself. Lining up cancelled (while the
  picture moves, when nothing is lined up by itself): what was left stays so, read or
  said changed as it was, until the scene changes again; asked again and cancelled,
  what was left taken up when asked; a note on a pass.
- Selections: lines of a pass, the pass that says most of them when none is named,
  trimmed and taken off; all spliced into a sequence as one undo step, asked about a
  source track with no record track first (nothing changed).
- The Titler: the presets listed with their fields, one's document with fields filled,
  a field filled later, credits made into a roll's lines and read from a CSV file, a
  title saved as a preset and removed; a title made in a bin (no file before the project
  has media anywhere), named when no name is given, made from a preset and cut in at the
  record playhead on a free track, one undo step; its file in the library's titles
  folder, following an edit and an undo, taken in when changed elsewhere, both kept when
  changed in both places; title files listed, brought in (from the library and from
  elsewhere, scripts held) and removed; scripts run where they changed, a failure said
  with its line, held ones never run; Render roll to a path and into a bin, cut in, and
  canceled.
- What a person does in one go, one command: a color clip, bars and tone, an adjustment
  layer and silence made, named, listed in a bin and cut in at the record playhead
  (tracks added, an adjustment layer on a free track above), a second window over an
  item (Isolate), one half of a pair set on several items, a flip, an effect added and
  the whole mask taken off for several items, a look LUT copied in and chosen, a title
  made and cut in (and in a preview), several strokes made to reach a frame and taken
  away, a tracked point put right and tracked on: each one undo step, undone whole.
- Characters: the people seen often enough listed, an actor and Not a character kept
  with them; a take's shots from its faces (size, how many, who), who is in view between
  two moments of a file or of a sequence item, on camera or off; footage found by
  character, scene and shot, together or any, reframes, speaking and off camera; a
  stretch said by hand to be another shot; found takes kept as a bin with marks and
  markers, one undo step; a voice named from who is alone in the shot; who is in a
  clip in words, who is on screen at a moment of a sequence, screen time; a person's
  small picture, and the bigger one cut from a frame; what is refused. A new project
  made where another was has none of its people's bigger pictures.
- Performance search: the words between the marks, every reading of them in the
  scene's takes, the setup's and the project's, as written and close, on camera or off
  and by who is in the shot; a reading whose words' times are wrong cut in where its
  sound puts it, to the sample, on tracks of its own, one undo step; what is refused.
- Found takes laid out in a new sequence, each from its match's start to its end, one
  undo step. A reading tried in place of the cut's own as a preview: lined up by its
  sound, its start and end moved, kept as one undo step or dropped.
- Scenes in a cut: grouped from the takes' slates, a shot of another scene taken in
  (none with the preference at 0, nor when kept as its own), scenes named alike only
  suggested; joined, split, renamed, pieces grouped by hand and put back, each one undo
  step by its name; a scene moved as a block with the sound under it, its run-out with
  no room asked about (nothing changed), then onto the nearest track with room, ended
  at the scene's edge, or on a new track, each one undo step; a locked track stays.
  A scene cut out whole and moved, the sound it cut said, left cut or let run over.
- The cut beside the script: which of a scene's lines the cut says, and where.
- Super tracks: made of tracks (kept in the sequence, one undo step) and collapsed for
  the asker; read back with the lane's cuts, the cuts only some tracks have, its pieces
  as drawn, what is beside a piece and the cuts at one place; the selectors of a lane
  go together; a lane's cut trimmed past a cut only one track has takes the stretch
  out of them all, or stops at it as the preference says; expanded, named, dissolved;
  the tracks grouped as Picture, Dialogue and Music; what is refused.
- Sync and Multicam on chosen clips: each chosen picture clip and the chosen sound clip
  that runs with it made a synced clip, by their sound, by timecode and by marks, one
  undo step for them all; a multicam of chosen clips by their sound and by their marks,
  its angles ordered and named, the multicam named for what the cameras' names share;
  AddMulticam's angles matched by the engine; the sync map in take order with the
  clips not placed yet; what is refused. A sync report applied (devices made, roles
  set), and the Sync panel's four steps in one, each one undo step.
- What plays where: an item says its speed (at 100% nothing); which clip time plays at
  moments of it and when clip times and file frames play, through a speed, drawn
  somewhere else; the shot a monitor is on with its file and frames, the frames between
  the marks; a pass started by naming the item, over its frames and those between the
  marks; what plays at the playhead as a clip and its time, a subclip's clip, the bins
  it is in; Match frame and Reverse match frame, round; a picture pinned to a tracked
  plane, one undo step; a transition box's lengths counted in frames; what is refused.
  A setting with keyframes changed with a key set where it is changed, one undo step.
- Dialogue: the line said at a moment of a sequence found from its transcript, on
  frames, with what a new wording would change; a voice kept with the project from a
  file, its consent given and taken back, taken off the voices; the synthetic speech in
  a sequence listed with whether its voice was agreed to, and written as a CSV file; a
  render and an export of a sequence holding speech in a voice not agreed to asked about
  first (nothing queued or written), done with the choice stated, and not asked about
  once the voice is agreed; the jobs listed; what is refused. The speech itself (takes made, joined into the line
  and put in, a voice-over, a sentence said again) is dialogue_check's, which asks the
  engine alone too and holds itself to it the same way.
- Generated shots and stills, the services and ComfyUI stood in for (gen_stand_ins.py):
  what can make them; a service's price, and what a make would do; the month's limit and
  the price agreed, each refusing with nothing sent; a service's shot made, its clip in
  the Generated bin in the sequence's format with what made it, the month's spending up;
  footage asked about before it goes, the frame a shot started from kept with its clip,
  made again from it; a marked piece of the cut rendered and sent without its sound, the
  shot cut in as one undo step; a make stopped at the service and one it refuses; a
  shot made on this machine with editing waiting and playback held, stopped, and
  failing; the jobs; the AI policy holding each; what is refused.
- Particles: the looks listed and one's document; a new particle clip from a look in a
  bin, cut in at the record playhead, one undo step; another look, where the particles
  come from kept; a sprite (built in, a clip's frames made into pictures once, soft dots
  again); a look saved, listed as the person's own, chosen and removed; the sound under
  the clip listened to as a job and kept on the clip, the beats on their frames, found
  under the playhead or by its item; baked to media as a job: asked which form first
  (nothing done), DNxHR with its matte and recipe left in a folder, ProRes with its
  alpha brought into Baked from a working folder that is removed, its recipe on the clip
  and the clip in the particle clip's place in the cut with the Add blend, one undo
  step; a bake stopped, nothing of it left; what is refused. Its settings changed as
  its controls change them: what is under the playhead with the shot under it and its
  tracked points, a range keeping its width, a simulated clip's starting settings, a
  burst on the frame shown, an emitter bound to a tracked point, a take and a lane.
- Bins and jobs: an ingest and a render each waited for by one call; clips of a
  library's files made in a bin, clips and sequences put in (each once, after one
  named), taken out (still in the project), and deleted from the project: one in another
  bin too only taken out, a sequence with its items, said first without changing
  anything, one undo step; what is refused.
- Small jobs: an item's settings read in groups and pasted onto other items, the
  picture's onto pictures and the sound's onto sound, the groups named, one undo step;
  a delivery matte cut in over a whole sequence on a track of its own with its clip in a
  bin, its aspect changed, taken off; a chroma key added with the screen's color found
  from the picture's edges, its despill turned off, set and on again; clips' input color
  from a LUT file copied into their library, with what it gives; what is refused.
- More small jobs: a new text title named by the engine, listed in a bin and cut in at
  the record playhead on the track above the picture there, one undo step, or only made;
  a library's files checked in the background, a file taken away found missing, what was
  found kept and read back, a check stopped; footage found by a clip's name and by a
  marker's name and note; where the transcriber is, or why it cannot run.
- A project's media gathered into its own library: said first without changing
  anything; a file its library has already relinked to at once, one it lacks ingested
  into it and relinked by the engine once in, one whose source is gone left and named,
  each relink an undo step; refused for a project with no library.
"""

import argparse
import base64
import json
import os
import random
import shutil
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402

F = 705_600_000 * 1001 // 24000  # a frame of the camera file, in flicks
SOURCE = test_media("m7s/src/cam.mov")
SOUND = test_media("m7s/src/recorder.wav")
LIBRARIES = test_media("m7h")


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            self.failures.append(what)


def person(seed):
    """128 numbers of unit length, a made-up person's (as SFace's are)."""
    r = random.Random(seed)
    v = [r.gauss(0, 1) for _ in range(128)]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


def near(v, seed, by=0.045):
    r = random.Random(seed)
    e = [x + r.gauss(0, by) for x in v]
    n = sum(x * x for x in e) ** 0.5
    return [x / n for x in e]


def answer(times_people):
    """A face worker's answer: a face for each (t, person's numbers)."""
    faces = [[t, 0.4, 0.2, 0.2, 0.35, 0.95, k] for k, (t, _) in enumerate(times_people)]
    emb = b"".join(struct.pack("<128e", *near(v, 100 + k)) for k, (_, v) in enumerate(times_people))
    return {"version": 1, "fps": 2.0, "width": 640, "height": 360, "duration": 60.0, "frames": 120, "faces": faces,
            "embeddings": base64.b64encode(emb).decode(), "crops": {"0": base64.b64encode(b"a picture").decode()}, "seconds": 1.0, "read_s": 0.5, "find_s": 0.5}


def ingested(e, library, paths, **how):
    """Ingest and wait: the jobs as status has them at the end."""
    jobs = [j["job"] for j in e.ingest(library, paths, **how)]
    t0 = time.time()
    while time.time() - t0 < 300:
        mine = [j for j in e.status().ingest if j.library == library and j.job in jobs]
        if len(mine) == len(jobs) and all(j.state in ("done", "rejected", "failed") for j in mine):
            return mine
        time.sleep(0.2)
    raise TimeoutError("ingest")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine()
    try:
        faces(c, e, a.dir)
        e.cancel_faces()
        editing(c, e, a.dir)
        keyframes(c, e, a.dir)
        transcripts(c, e, a.dir)
        pages(c, e, a.dir)
        speakers_from_script(c, e, a.dir)
        characters(c, e, a.dir)
        scenes(c, e, a.dir)
        super_tracks(c, e, a.dir)
        chosen_clips(c, e, a.dir)
        what_plays(c, e, a.dir)
        dialogue(c, e, a.dir)
        generation(c, e, a.dir)
        titles(c, e, a.dir)
        particle_clips(c, e, a.dir)
        bins_and_jobs(c, e, a.dir)
        small_jobs(c, e, a.dir)
        more_small_jobs(c, e, a.dir)
        gathering(c, e, a.dir)
        settings_in_a_file(c, e, a.dir)
        several_at_once(c, e, a.dir)
        by_hand(c, e, a.dir)
        whole_jobs(c, e, a.dir)
        in_one_go(c, e, a.dir)
        moved_media(c, e, a.dir)
    finally:
        try:
            e.cancel_faces()
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
    shell = sorted(m for m in sys.modules if m.split(".")[0] in ("editbrain_shell", "PySide6"))
    c.expect(not shell, f"nothing of the shell was imported ({shell[:3]})")
    print(f"Engine alone check: {'PASS' if not c.failures else 'FAIL'} ({len(c.failures)} failed)")
    sys.exit(1 if c.failures else 0)


def faces(c, e, dirpath):
    print("== Faces")
    library = fresh_library(LIBRARIES)
    jobs = ingested(e, library, [SOURCE], transcribe=False, faces=False)
    key = f"{jobs[0].library_id if hasattr(jobs[0], 'library_id') else library}#{jobs[0].media}"
    key = e.list_media(library)[0].key
    where = os.path.join(library, "faces")
    os.makedirs(where, exist_ok=True)
    stand_in = os.path.join(where, "stand-in-answer.json")
    jane, tom, ann = person(1), person(2), person(3)

    def say(times_people):
        with open(stand_in, "w", encoding="utf-8") as f:
            json.dump(answer(times_people), f)

    path = os.path.join(dirpath, "alone.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    e.add_clip("cam", key)
    c.expect(e.faces_people() == [], "a new project has no people")

    say([(8.0, jane), (8.5, tom), (9.0, jane), (9.5, tom)])
    got = e.find_faces(media=[key])
    c.expect(got["queued"] == 1, f"a file named is queued ({got})")
    f = e.wait_faces(timeout=30)
    ps = e.faces_people()
    c.expect(f.done == 1 and f.failed == 0 and len(ps) == 2 and [p["n"] for p in ps] == [2, 2] and [p["name"] for p in ps] == ["Person 1", "Person 2"],
             f"its faces are found and given people: two people, two faces each ({f.done} done, {f.failed} failed, {[(p['name'], p['n']) for p in ps]}; {e.faces_jobs()['failed']})")
    kept = json.load(open(os.path.join(where, f"{key.rpartition('#')[2]}.json"), encoding="utf-8"))
    c.expect(kept.get("people") == [1, 2, 1, 2], f"the file's faces say whose each is ({kept.get('people')})")
    c.expect(ps[0]["face"] == {"media": key, "i": 0} and ps[0]["media"] == [key], f"a person has a face to show and the files they are in ({ps[0]['face']}, {ps[0]['media']})")
    c.expect(e.list_media(library)[0].faces_found, "listing the library says its faces are found")
    c.expect(e.find_faces(media=[key])["queued"] == 1 and e.wait_faces(timeout=30).done == 1 and [p["n"] for p in e.faces_people()] == [2, 2],
             "asked again without `again`, it is not read again and nobody is counted twice")

    e.set_person(1, "Jane")
    c.expect(e.faces_people()[0]["name"] == "Jane", "a person named")
    try:
        e.set_person(99, "Nobody")
        c.expect(False, "naming a person who is not there is refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("no person 99" in str(ex), f"naming a person who is not there is refused ({ex})")

    # A second file: Jane again (hers), and Ann (new). Sound only is left out.
    more = ingested(e, library, [SOUND], transcribe=False, faces=False)
    copy = os.path.join(dirpath, "cam2.mov")
    import shutil
    shutil.copy(SOURCE, copy)
    with open(copy, "ab") as fh:
        fh.write(b"\0")  # another file to the library: not the one it has
    say([(1.0, jane), (1.5, ann)])
    ingested(e, library, [copy], transcribe=False, faces=False)
    media = {m.key: m for m in e.list_media(library)}
    sound = next(k for k, m in media.items() if not m.width)
    second = next(k for k, m in media.items() if m.width and k != key)
    del more
    got = e.find_faces(libraries=[library])
    f = e.wait_faces(timeout=30)
    ps = {p["name"]: p for p in e.faces_people()}
    c.expect(got["queued"] == 0 and f.done == 1 and f.failed == 0, f"a library's files not read yet are found: one, the sound-only file and the one read left out ({f.done} done, {f.failed} failed, {e.faces_jobs()['failed']})")
    c.expect(sorted(ps) == ["Jane", "Person 2", "Person 3"] and ps["Jane"]["n"] == 3 and ps["Jane"]["media"] == [key, second] and ps["Person 3"]["n"] == 1,
             f"a face near a person's is theirs, one far is a new person ({[(n, p['n']) for n, p in ps.items()]})")
    c.expect(not media[sound].width and not e.list_media(library, ids=[int(sound.rpartition('#')[2])])[0].faces_found, "the sound-only file has no faces file")

    e.merge_people(1, 3)
    ps = {p["name"]: p for p in e.faces_people()}
    t0 = time.time()
    file2 = os.path.join(where, f"{second.rpartition('#')[2]}.json")
    while time.time() - t0 < 10 and json.load(open(file2, encoding="utf-8")).get("people") != [1, 1]:
        time.sleep(0.05)
    c.expect(sorted(ps) == ["Jane", "Person 2"] and ps["Jane"]["n"] == 4 and json.load(open(file2, encoding="utf-8")).get("people") == [1, 1],
             f"two people made one: in the people, and in the file the one gone was seen in ({[(n, p['n']) for n, p in ps.items()]}, {json.load(open(file2, encoding='utf-8')).get('people')})")

    # At ingest, when asked.
    copy3 = os.path.join(dirpath, "cam3.mov")
    shutil.copy(SOURCE, copy3)
    with open(copy3, "ab") as fh:
        fh.write(b"\0\0")
    say([(2.0, tom)])
    ingested(e, library, [copy3], transcribe=False, faces=True)
    t0 = time.time()
    while time.time() - t0 < 30 and sum(1 for m in e.list_media(library) if m.faces_found) < 3:
        time.sleep(0.1)
    f = e.wait_faces(timeout=30)
    ps = {p["name"]: p for p in e.faces_people()}
    c.expect(sum(1 for m in e.list_media(library) if m.faces_found) == 3 and ps["Person 2"]["n"] == 3, f"faces found at ingest when asked, and given their people (Person 2 seen {ps['Person 2']['n']} times)")

    # Found while no project was open: given a project's people when it opens.
    e.close_project()
    third = next(m.key for m in e.list_media(library) if m.width and m.key not in (key, second))
    say([(3.0, ann), (3.5, ann)])
    e.find_faces(media=[third], again=True)
    f = e.wait_faces(timeout=30)
    left = json.load(open(os.path.join(where, f"{third.rpartition('#')[2]}.json"), encoding="utf-8"))
    c.expect(f.done == 1 and "people" not in left, "with no project open a file's faces are found and wait in its library")
    path2 = os.path.join(dirpath, "alone2.ebp")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path2 + ext):
            os.remove(path2 + ext)
    e.open_project(path2)
    e.add_clip("cam3", third)
    e.close_project()
    c.expect(e.find_faces(media=[third], again=True)["queued"] == 1 and e.wait_faces(timeout=30).done == 1, "found again while the project that uses it is closed")
    e.open_project(path2)
    t0 = time.time()
    while time.time() - t0 < 20 and not e.faces_people():
        time.sleep(0.1)
    ps = e.faces_people()
    c.expect(len(ps) == 1 and ps[0]["n"] == 2 and ps[0]["media"] == [third], f"a project that uses the library gives them its people as it opens ({[(p['name'], p['n'], p['media']) for p in ps]})")

    # At ingest by the preference, Ingest saying neither way.
    on0 = e.preferences("faces.on_ingest").get("faces.on_ingest")
    more = []
    try:
        e.set_preference("faces.on_ingest", True)
        for n in (4, 5):
            more.append(os.path.join(dirpath, f"cam{n}.mov"))
            shutil.copy(SOURCE, more[-1])
            with open(more[-1], "ab") as fh:
                fh.write(b"\0" * (n - 1))
        say([(4.0, ann)])
        ingested(e, library, more[:1], transcribe=False)
        t0 = time.time()
        while time.time() - t0 < 30 and sum(1 for m in e.list_media(library) if m.faces_found) < 4:
            time.sleep(0.1)
        f = e.wait_faces(timeout=30)
        c.expect(sum(1 for m in e.list_media(library) if m.faces_found) == 4 and e.faces_people()[0]["n"] == 3,
                 f"the preference on and Ingest saying neither way: its faces found and given their people ({[(p['name'], p['n']) for p in e.faces_people()]})")
        e.set_preference("faces.on_ingest", False)
        ingested(e, library, more[1:], transcribe=False)
        time.sleep(1.0)
        f = e.wait_faces(timeout=30)
        c.expect(sum(1 for m in e.list_media(library) if m.faces_found) == 4, "the preference off: a file ingested is not read for faces")
    finally:
        e.set_preference("faces.on_ingest", on0) if on0 is not None else e.set_preference("faces.on_ingest", remove=True)

    # Several at once, as set; none while the picture moves.
    pictures = sorted(m.key for m in e.list_media(library) if m.width)
    files = {k: os.path.join(where, f"{k.rpartition('#')[2]}.json") for k in pictures}
    stamp = lambda: {k: os.stat(p).st_mtime_ns if os.path.exists(p) else None for k, p in files.items()}  # noqa: E731
    clip = e.add_clip("to play", key)
    seq = e.add_sequence("cut", (24000, 1001))
    e.add_track(seq, "video", "V1")
    e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], 100 * F, 2400 * F, 0)
    wait = os.path.join(where, "stand-in-wait")
    try:
        e.set_preference("faces.workers", 2)
        with open(wait, "w", encoding="utf-8") as fh:
            fh.write("0.6")
        say([(5.0, tom)])
        before = stamp()
        e.play_sequence(seq)
        e.play()
        time.sleep(0.5)
        got = e.find_faces(media=pictures, again=True)
        time.sleep(2.0)
        f = e.status().faces
        kept = e.preferences("faces.waiting").get("faces.waiting") or []
        c.expect(len(pictures) == 5 and got["queued"] == 5 and f.waiting and f.queued == 5 and not f.running and f.done == 0 and stamp() == before,
                 f"while the picture moves none is started, and status says it waits ({f.queued} waiting, {len(f.running)} being read, {f.done} done, waiting {f.waiting})")
        c.expect(sorted(kept) == pictures, f"what is still to read is kept for the next start ({len(kept)})")
        e.pause()
        most, t0 = 0, time.time()
        while time.time() - t0 < 60:
            f = e.status().faces
            most = max(most, len(f.running))
            if not (f.queued or f.running or f.listing) and not e.faces_jobs()["naming"]:
                break
            time.sleep(0.05)
        f = e.wait_faces(timeout=30)
        after = stamp()
        c.expect(f.done == 5 and f.failed == 0 and not f.waiting and all(after[k] != before[k] for k in pictures), f"stopped, they are all read ({f.done} done, {f.failed} failed)")
        c.expect(most == 2 and f.workers == 2, f"two at once as the preference says, never more ({most} at once, status says {f.workers})")
        t0 = time.time()
        while time.time() - t0 < 5 and e.preferences("faces.waiting").get("faces.waiting") is not None:
            time.sleep(0.1)
        c.expect(e.preferences("faces.waiting").get("faces.waiting") is None, "and once read, none is kept waiting")
    finally:
        e.pause()
        e.set_preference("faces.workers", remove=True)
        if os.path.exists(wait):
            os.remove(wait)

    # Stopped part way.
    got = e.find_faces(media=[key, second], again=True)
    n = e.cancel_faces()
    f = e.wait_faces(timeout=30)
    c.expect(got["queued"] == 2 and n["cancelled"] >= 1 and f.queued == 0 and not f.running, f"finding faces stopped: nothing left waiting ({n}, {f.queued} queued)")
    try:
        e.find_faces(media=["not a key"])
        f = e.wait_faces(timeout=30)
        c.expect(f.failed == 1 and "not a media key" in e.faces_jobs()["failed"][0][1], f"a file that can't be read says why ({e.faces_jobs()['failed']})")
    except Exception as ex:  # noqa: BLE001
        c.expect(False, f"a file that can't be read says why ({ex})")


def editing(c, e, dirpath):
    print("== Editing by the marks")
    kept = {k: e.preferences(k).get(k) for k in ("shell.match_first_clip", "shell.unpatched", "shell.unmarked_edit", "transitions.defaults", "speed.freeze_hold", "speed.freeze_how")}
    for k in kept:
        e.set_preference(k, remove=True)
    try:
        editing_jobs(c, e, dirpath)
    finally:
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)


def editing_jobs(c, e, dirpath):
    library = fresh_library(LIBRARIES)
    ingested(e, library, [SOURCE], transcribe=False, faces=False)
    key = e.list_media(library)[0].key
    path = os.path.join(dirpath, "editing.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    clip = e.add_clip("cam", key)
    info = e.clips([clip])[0]
    size, rate, names = (info["width"] + info["width"] % 2, info["height"] + info["height"] % 2), tuple(info["rate"]), info["tracks"]
    sound = [n for n in names if n.startswith("A")]
    bin_ = e.add_object("editbrain.bin", {"editbrain.name": "Cuts"})

    def version():
        """How many undo steps are made (and the state's version, so "nothing changed" holds too)."""
        return len([s for s in e.steps(limit=1000)["steps"] if s["made"]])

    def tracks(seq):
        return {t["label"]: t for t in e.timeline(seq)["tracks"]}

    def layout(seq):
        return {n: [(round(i["start"] / F), round(i["dur"] / F), round(i["source_in"] / F)) for i in t["items"]] for n, t in tracks(seq).items()}

    def last_step():
        made = [s["label"] for s in e.steps()["steps"] if s["made"]]
        return made[-1] if made else None

    def record_frame():
        return next(m for m in e.status().monitors if m.monitor == 1).frame

    # A new sequence: named, with its tracks, in the bin, one undo step.
    c.expect(e.new_sequence_name() == "Untitled sequence", "a sequence made without a name would be Untitled sequence")
    v0 = version()
    small = e.new_sequence(rate=(25, 1), size=(640, 360), bin=bin_)["sequence"]
    got = e.sequence(small)
    c.expect(got["props"].get("editbrain.name") == "Untitled sequence" and sorted(tracks(small)) == ["A1", "A2", "V1"],
             f"a new sequence: Untitled sequence with V1, A1 and A2 ({got['props'].get('editbrain.name')}, {sorted(tracks(small))})")
    c.expect(e.sequence_format(small)["size"] == (640, 360) and tuple(e.sequence_format(small)["rate"]) == (25, 1), "in the format asked for")
    c.expect(small in (e.object(bin_)["props"].get("editbrain.contents") or []), "in its bin")
    c.expect(version() == v0 + 1, "as one undo step")
    c.expect(e.new_sequence_name() == "Untitled sequence 2", "the next without a name would be Untitled sequence 2")
    seq = e.new_sequence("Cut", rate=rate, size=size, tracks=["V1", "V2", *sound], bin=bin_)["sequence"]
    ids = {n: t["id"] for n, t in tracks(seq).items()}
    c.expect(sorted(ids) == sorted(["V1", "V2", *sound]) and e.object(bin_)["props"]["editbrain.contents"] == [small, seq],
             f"another with the tracks named, after it in the bin ({sorted(ids)})")

    # The monitors: the clip in the source, the small sequence in the record.
    e.set_monitor("source")
    e.play_clip(clip)
    e.pause()
    e.seek_frame(10)
    e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)
    e.set_monitor("record")
    e.play_sequence(small)
    e.pause()

    # The first clip into an empty sequence of another format.
    v0 = version()
    got = e.edit_by_marks("overwrite")
    c.expect(got.get("ask") == "match_first" and "Match the sequence to the clip?" in got["text"] and version() == v0 and not any(layout(small).values()),
             f"the first clip into a sequence of another format: asked, nothing changed ({got.get('text')!r})")
    got = e.match_sequence(clip, first=True)
    c.expect(got.get("ask") == "match_first" and version() == v0, "asked the same by the rule alone")
    got = e.edit_by_marks("overwrite", match_first="match")
    f = e.sequence_format(small)
    c.expect(got.get("matched") and f["size"] == size and tuple(f["rate"]) == rate, f"told to match: the sequence takes the clip's format ({got.get('matched')})")
    c.expect(layout(small)["V1"] == [(0, 48, 10)] and got["dur"] == 48 * F and record_frame() == 48,
             f"and the clip is cut in from its marks at the playhead, the playhead after it ({layout(small)['V1']}, at {record_frame()})")
    c.expect(e.match_sequence(clip, first=True) == {}, "a sequence with items is left as it is")
    e.set_preference("shell.match_first_clip", "keep")

    # Three marks, the record marks cleared with the edit and back with its undo.
    e.play_sequence(seq)
    e.pause()
    e.set_monitor("source")
    e.seek_frame(10)
    e.set_marks(clip, mark_out=200 * F, clear_in=True)
    e.set_monitor("record")
    e.set_marks(seq, mark_in=500 * F, mark_out=548 * F)
    v0 = version()
    got = e.edit_by_marks("overwrite")
    c.expect(layout(seq)["V1"] == [(500, 48, 152)], f"a source out and both record marks: the source backtimed to end at its out ({layout(seq)['V1']})")
    c.expect(e.marks(seq) == (None, None) and record_frame() == 548 and version() == v0 + 1 and last_step() == "Overwrite",
             f"the record marks cleared, the playhead at the end, one undo step named Overwrite ({e.marks(seq)}, {record_frame()}, {last_step()})")
    c.expect(sorted(got["tracks"]) == sorted(names) and all(layout(seq)[n] == [(500, 48, 152)] for n in sound), f"its sound on the tracks of the same number ({got['tracks']})")
    e.undo()
    c.expect(e.marks(seq) == (500 * F, 548 * F) and not any(layout(seq).values()), f"undone: the marks are back ({e.marks(seq)})")
    e.set_marks(seq, clear_in=True, clear_out=True)
    try:
        e.set_marks(clip, clear_in=True, clear_out=True)
        e.edit_by_marks("overwrite")
        c.expect(False, "no out marked: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("mark an out" in str(ex), f"no out marked: refused ({ex})")
    e.set_preference("shell.unmarked_edit", "playhead")
    got = e.edit_by_marks("insert", source=clip, sequence=seq)
    end = round(info["length"] / F)
    c.expect(layout(seq)["V1"] == [(548, end - 10, 10)], f"set so, it runs from the source playhead to its end, at the record playhead ({layout(seq)['V1'][:1]}, the clip is {end})")
    e.undo()
    e.set_preference("shell.unmarked_edit", remove=True)

    # The patch, the selectors and the locks.
    e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)
    e.set_view(seq, "timeline.tracks_off", [ids[n] for n in sound])
    e.edit_by_marks("insert", at=100 * F)
    c.expect(layout(seq)["V1"] == [(100, 48, 10)] and not any(layout(seq)[n] for n in sound), f"sound tracks' selectors off: the picture alone goes in ({layout(seq)})")
    e.undo()
    e.set_view(seq, "timeline.tracks_off", remove=True)
    e.set_property(ids["V1"], "editbrain.locked", True)
    e.edit_by_marks("overwrite", at=100 * F)
    c.expect(layout(seq)["V2"] == [(100, 48, 10)] and not layout(seq)["V1"], f"V1 locked: the picture moves on to V2 ({layout(seq)['V2']})")
    e.undo()
    e.set_property(ids["V1"], "editbrain.locked", remove=True)
    e.set_view(seq, "timeline.patch", {"V1": ids["V2"]})
    e.edit_by_marks("overwrite", at=100 * F)
    c.expect(layout(seq)["V2"] == [(100, 48, 10)] and not layout(seq)["V1"], "patched to V2: it goes to V2")
    e.undo()
    e.set_view(seq, "timeline.patch", remove=True)
    e.edit_by_marks("overwrite", at=100 * F, track=ids["V2"], dropped=True)
    c.expect(layout(seq)["V2"] == [(100, 48, 10)] and not layout(seq)["V1"], "dropped on V2: its picture goes there")
    e.undo()
    if sound:
        bare = e.new_sequence("Picture only", rate=rate, size=size, tracks=["V1"])["sequence"]
        e.set_preference("shell.unpatched", "ask")
        v0 = version()
        got = e.edit_by_marks("overwrite", sequence=bare, source=clip)
        c.expect(got.get("ask") == "unpatched" and got["tracks"] == sound and "no record track to go to" in got["text"] and version() == v0,
                 f"source tracks with no record track: asked, nothing changed ({got.get('text')!r})")
        got = e.edit_by_marks("overwrite", sequence=bare, source=clip, unpatched="leave_out")
        c.expect(sorted(tracks(bare)) == ["V1"] and got["tracks"] == ["V1"], "told to leave them out: the picture alone")
        e.undo()
        got = e.edit_by_marks("overwrite", sequence=bare, source=clip, unpatched="add")
        c.expect(sorted(tracks(bare)) == sorted(names) and all(layout(bare)[n] for n in names), f"told to add tracks: they are added and filled ({sorted(tracks(bare))})")
        e.set_preference("shell.unpatched", remove=True)

    # Clips one after another, then the marked range lifted and extracted.
    v0 = version()
    got = e.storyboard([clip, {"clip": clip, "source_in": 100 * F, "source_out": 124 * F}, clip], kind="overwrite", at=0)
    c.expect(layout(seq)["V1"] == [(0, 48, 10), (48, 24, 100), (72, 48, 10)] and got["end"] == 120 * F and version() == v0 + 1 and record_frame() == 120,
             f"three clips cut in end to end, one undo step, the playhead after them ({layout(seq)['V1']})")
    c.expect(last_step() == "Storyboard overwrite of 3 clips", f"the step named for what it was ({last_step()})")
    e.set_marks(seq, mark_in=24 * F, mark_out=48 * F)
    e.remove_by_marks()
    c.expect(layout(seq)["V1"] == [(0, 24, 10), (48, 24, 100), (72, 48, 10)] and e.marks(seq) == (None, None) and record_frame() == 24,
             f"Lift: a hole where the marks were, the marks cleared, the playhead at the in ({layout(seq)['V1']})")
    e.undo()
    c.expect(e.marks(seq) == (24 * F, 48 * F), "undone: the marks are back")
    e.remove_by_marks(close=True)
    c.expect(layout(seq)["V1"] == [(0, 24, 10), (24, 24, 100), (48, 48, 10)], f"Extract: closed up ({layout(seq)['V1']})")
    try:
        e.remove_by_marks()
        c.expect(False, "Lift with no marks: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("mark an in and an out" in str(ex), f"Lift with no marks: refused ({ex})")

    # Fit to fill: 48 frames of the source over 96 of the record.
    e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)
    e.set_marks(seq, mark_in=200 * F, mark_out=296 * F)
    got = e.edit_by_marks("fit")
    it = next(i for i in tracks(seq)["V1"]["items"] if i["start"] == 200 * F)
    c.expect(got["speed"] == [1, 2] and it["dur"] == 96 * F and it["props"]["editbrain.speed"]["rate"] == [1, 2] and record_frame() == 296,
             f"Fit to fill: the source at half speed over the record's marks ({got.get('speed')}, {it['dur'] // F} frames)")
    e.undo()

    # A transition at the nearest cut, with the defaults.
    d = e.transition_defaults(rate)
    c.expect((d["kind"], d["align"], d["curve"], d["picture_frames"], d["sound_frames"]) == ("dissolve", "centre", "equal_power", 24, 6), f"the transition defaults ({d})")
    near = e.nearest_cut(seq, at=30 * F)
    c.expect(near["at"] == 24 * F and near["picture"] == [ids["V1"]] and near["sound"] == [ids[n] for n in sound],
             f"the cut nearest frame 30 is at 24, on V1 and the sound ({near['at'] // F}, {near['picture']}, {near['sound']})")
    v0 = version()
    got = e.transition_at_cut(seq, at=30 * F)
    rows = got["picture"] + got["sound"]
    c.expect(len(got["picture"]) == 1 and got["picture"][0]["frames"] == 24 and all(r["frames"] == 6 and r["curve"] == "equal_power" for r in got["sound"])
             and len(got["sound"]) == len(sound) and all(r["cut"] == 24 for r in rows) and version() == v0 + 1,
             f"a dissolve of 1 s on the picture and 6 frames on the sound, one undo step ({[(r['kind'], r['frames']) for r in rows]})")
    c.expect(len(e.transitions(seq)) == 1 + len(sound), "they play")
    e.transition_at_cut(seq, at=30 * F, remove=True)
    c.expect(e.transitions(seq) == [], "taken off again")
    e.set_preference("transitions.defaults", {"kind": "dip_black", "picture": {"frames": 10}, "align": "start"})
    e.set_view(seq, "timeline.tracks_off", [ids[n] for n in sound])
    got = e.transition_at_cut(seq, at=30 * F)
    r = got["picture"][0]
    c.expect((r["kind"], r["frames"], r["align"]) == ("dip_black", 10, "start") and not got["sound"], f"the defaults as the preference has them ({r['kind']}, {r['frames']}, {r['align']})")
    e.undo()
    try:
        e.set_view(seq, "timeline.tracks_off", [ids["V1"], ids["V2"]])
        e.transition_at_cut(seq, at=30 * F, kind="wipe_left")
        c.expect(False, "a wipe on sound tracks alone: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("a sound track takes dissolves" in str(ex), f"a wipe on sound tracks alone: refused ({ex})")
    e.set_view(seq, "timeline.tracks_off", remove=True)
    e.set_preference("transitions.defaults", remove=True)

    # A freeze frame and a speed keyframe.
    got = e.freeze_frame(seq, at=60 * F, seconds=1.0, how="overwrite")
    it = next(i for i in tracks(seq)["V1"]["items"] if i["start"] == 60 * F)
    c.expect(it["dur"] == 24 * F and it["props"]["editbrain.speed"]["rate"] == [0, 1] and it["source_in"] == 22 * F and got["track"] == ids["V1"],
             f"a freeze frame: the frame there held for a second on its track ({it['dur'] // F} frames from {it['source_in'] // F})")
    c.expect(last_step() == "Freeze frame", f"the step named Freeze frame ({last_step()})")
    e.undo()
    got = e.add_speed_key(sequence=seq, at=60 * F)
    it = next(i for i in tracks(seq)["V1"]["items"] if i["start"] <= 60 * F < i["start"] + i["dur"])
    keys = it["props"].get("editbrain.keys", {}).get("speed")
    c.expect(keys == [{"at": 22 * F, "v": 100.0}] and got["keys"][0]["item"] == it["id"], f"a speed keyframe at the playhead, at the speed it plays there ({keys})")
    try:
        e.add_speed_key(sequence=seq, at=5000 * F)
        c.expect(False, "a speed keyframe where nothing plays: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("park" in str(ex), f"a speed keyframe where nothing plays: refused ({ex})")

    # A new sequence starts at the format of the record monitor's sequence.
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    nf = e.new_sequence_format()
    c.expect(nf.get("of") == seq and tuple(nf["rate"]) == tuple(rate) and tuple(nf["size"]) == tuple(size),
             f"a new sequence's format: that of the record monitor's sequence ({nf})")

    # A sequence cut into an empty one of another rate: asked, then the empty one made its rate and cut.
    other = (25, 1) if tuple(rate) != (25, 1) else (24, 1)
    empty = e.new_sequence("Other rate", rate=other, size=(640, 360), bin=bin_)["sequence"]
    e.set_marks(seq, mark_in=0, mark_out=24 * F)
    v0 = version()
    got = e.edit_by_marks("overwrite", source=seq, sequence=empty)
    c.expect(got.get("ask") == "match_rate" and list(got["choices"]) == ["match"] and version() == v0 and tuple(e.sequence_format(empty)["rate"]) == other,
             f"a sequence into an empty one of another rate: asked, nothing changed ({got.get('text')!r}, {got.get('choices')})")
    got = e.edit_by_marks("overwrite", source=seq, sequence=empty, match_first="match")
    f = e.sequence_format(empty)
    c.expect(got.get("matched") and tuple(f["rate"]) == tuple(rate) and f["size"] == tuple(size) and any(layout(empty).values()),
             f"told to match: it takes the source sequence's rate and size, and the cut is made ({got.get('matched')}, {layout(empty)})")
    full = e.new_sequence("Other rate, full", rate=other, size=(640, 360), bin=bin_)["sequence"]
    e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)
    e.edit_by_marks("overwrite", source=clip, sequence=full, match_first="keep")
    e.set_marks(seq, mark_in=0, mark_out=24 * F)
    try:
        e.edit_by_marks("overwrite", source=seq, sequence=full, match_first="match")
        c.expect(False, "a sequence into one of another rate that has items: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("has items, so its rate stays" in str(ex) and "another frame rate is not built yet" in str(ex),
                 f"a sequence into one of another rate that has items: refused, saying both rates ({ex})")
    # The same of a drop.
    drop = e.new_sequence("Other rate, dropped", rate=other, size=(640, 360), bin=bin_)["sequence"]
    d = e.begin_drag(drop, clips=[{"clip": seq, "marks": True}])
    e.update_drag(d["drag"], 0, track=tracks(drop)["V1"]["id"], mode="overwrite")
    got = e.commit_drag(d["drag"])
    c.expect(got.get("ask") == "match_rate" and not got["committed"] and tuple(e.sequence_format(drop)["rate"]) == other and not any(layout(drop).values()),
             f"a sequence dropped into an empty one of another rate: asked, nothing changed ({got.get('text')!r})")
    got = e.commit_drag(d["drag"], match_first="match")
    c.expect(got.get("committed") and got.get("matched") and tuple(e.sequence_format(drop)["rate"]) == tuple(rate) and any(layout(drop).values()),
             f"told to match: it takes the rate and the drop is made ({got.get('matched')}, {layout(drop)})")


def keyframes(c, e, dirpath):
    print("== Keyframes and automation")
    kept = {k: e.preferences(k).get(k) for k in ("audio.automation_reduce", "shell.match_first_clip")}
    e.set_preference("audio.automation_reduce", remove=True)
    e.set_preference("shell.match_first_clip", "match")
    try:
        keyframe_jobs(c, e, dirpath)
    finally:
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)


def keyframe_jobs(c, e, dirpath):
    S = 705_600_000
    library = fresh_library(LIBRARIES)
    ingested(e, library, [SOURCE], transcribe=False, faces=False)
    key = e.list_media(library)[0].key
    path = os.path.join(dirpath, "keyframes.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    clip = e.add_clip("cam", key)
    info = e.clips([clip])[0]
    size, rate = (info["width"] + info["width"] % 2, info["height"] + info["height"] % 2), tuple(info["rate"])
    seq = e.new_sequence("Keys", rate=rate, size=size, tracks=["V1", "A1", "A2"])["sequence"]
    e.set_monitor("source")
    e.play_clip(clip)
    e.pause()
    n = min(240, info["length"] // F - 12)  # the piece's length in frames: long enough to play a pass over
    e.set_marks(clip, mark_in=10 * F, mark_out=(10 + n) * F)
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.edit_by_marks("overwrite", sequence=seq, at=0, unpatched="leave_out")
    e.seek_frame(0)

    def tracks():
        return {t["label"]: t for t in e.timeline(seq)["tracks"]}

    def item():
        return tracks()["V1"]["items"][0]

    def keys(owner, name):
        return ((owner.get("props") or {}).get("editbrain.keys") or {}).get(name)

    def last_step():
        made = [s["label"] for s in e.steps()["steps"] if s["made"]]
        return made[-1] if made else None

    def steps():
        return len([s for s in e.steps(limit=1000)["steps"] if s["made"]])

    def refused(what, words, fn):
        try:
            fn()
            c.expect(False, f"{what}: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect(words in str(ex), f"{what}: refused ({ex})")

    it = item()["id"]
    c.expect(item()["start"] == 0 and item()["dur"] == n * F and n >= 60 and item()["source_in"] == 10 * F, f"a piece of {n} frames of the clip from its frame 10 at the head of the sequence")

    # A key at the value the setting has: with no keys yet, as it is set.
    n0 = steps()
    got = e.set_key(it, "opacity", 12 * F, sequence_time=True)
    c.expect(got["added"] and got["at"] == 22 * F and got["value"] == [1.0] and keys(item(), "opacity") == [{"at": 22 * F, "v": 1.0}],
             f"a key with no value given, at a time of the sequence: at the item's clip time there, as opacity is set ({got['at'] // F}, {got['value']})")
    c.expect(steps() == n0 + 1 and last_step() == "Add keyframe", f"one undo step, Add keyframe ({last_step()})")
    e.set_key(it, "opacity", 46 * F, value=0.0, label="Fade out")
    c.expect(keys(item(), "opacity") == [{"at": 22 * F, "v": 1.0}, {"at": 46 * F, "v": 0.0}] and last_step() == "Fade out",
             "a second at a time of the clip with a value, the step named as asked")
    c.expect(e.key_value(it, "opacity", 24 * F, sequence_time=True) == [0.5] and e.key_value(it, "opacity", 34 * F) == [0.5], "half way between them the setting is half way, asked either way")
    got = e.key_values([(it, "opacity", [0, 12 * F, 18 * F, 36 * F, 47 * F], True), (it, "position", [0], True), (it, "speed", [0], True)])
    line = got[0]
    c.expect(line["keyed"] and line["values"] == [[1.0], [1.0], [0.75], [0.0], [0.0]] and line["at"][2] == 28 * F,
             f"many times at once: held before the first and after the last, the line between ({line['values']})")
    c.expect([(k["at"] // F, k["time"] // F, k["v"], k["i"]) for k in line["keys"]] == [(22, 12, [1.0], "linear"), (46, 36, [0.0], "linear")],
             "with its keys: their own times, where they play, how they move")
    c.expect(not got[1]["keyed"] and got[1]["values"] == [[0.0, 0.0]] and got[1]["keys"] == [] and got[2]["values"] == [[100.0]],
             f"a setting with no keys is as it is set, both its numbers; an item's speed is the percent it plays at ({got[1]['values']}, {got[2]['values']})")

    # At a key's time: that key changed. Between keys with no value: on the line.
    got = e.set_key(it, "opacity", 22 * F, value=0.8)
    c.expect(not got["added"] and keys(item(), "opacity") == [{"at": 22 * F, "v": 0.8}, {"at": 46 * F, "v": 0.0}] and last_step() == "Change keyframe",
             "a key at a key's time changes it: no second key there")
    got = e.set_key(it, "opacity", 24 * F, sequence_time=True)
    c.expect(got["added"] and got["value"] == [0.4] and [k["at"] // F for k in keys(item(), "opacity")] == [22, 34, 46], f"a key between two with no value given: on the line ({got['value']})")
    c.expect(e.key_value(it, "opacity", 40 * F) == [0.2], "the line as it was")

    # How a key moves, and a handle.
    got = e.set_key_interp([(it, "opacity", [22 * F])], "hold")
    c.expect(keys(item(), "opacity")[0].get("i") == "hold" and e.key_value(it, "opacity", 33 * F) == [0.8] and last_step() == "Hold", "Hold: the value stays until the next key")
    e.set_key_interp([(it, "opacity")], "auto")
    c.expect([k.get("i") for k in keys(item(), "opacity")] == ["auto"] * 3 and last_step() == "Auto Bezier", "every key of a setting made smooth")
    slope = e.key_values([(it, "opacity", [], False)])[0]["keys"][1]["out"][0]
    want = (0.0 - 0.8) / (24 * F / S)
    c.expect(abs(slope - want) < 1e-9, f"a smooth key's slope from its neighbors: -0.8 over the 24 frames between them ({slope})")
    e.set_key_handle(it, "opacity", 34 * F, 0, "out", 0.0, both=False)
    k = keys(item(), "opacity")[1]
    c.expect(k.get("i") == "bezier" and k["out"] == [0.0] and abs(k["in"][0] - want) < 1e-9 and last_step() == "Bezier handle",
             f"a handle dragged: the key bezier, that side's slope set, the other as it moved ({k})")
    e.set_key_handle(it, "opacity", 34 * F, 0, "in", 0.25)
    k = keys(item(), "opacity")[1]
    c.expect(k["in"] == [0.25] and k["out"] == [0.25], "both sides alike unless told")
    e.set_key_interp([(it, "opacity", [34 * F])], "linear")
    c.expect("in" not in keys(item(), "opacity")[1] and "i" not in keys(item(), "opacity")[1], "made linear, its slopes are gone")
    e.set_key(it, "opacity", 40 * F, value=0.3, interp="bezier", slope_in=[0.1], slope_out=[-0.1])
    c.expect(keys(item(), "opacity")[2] == {"at": 40 * F, "v": 0.3, "i": "bezier", "in": [0.1], "out": [-0.1]}, "a key set with its way and its slopes in one")
    e.delete_keys([(it, "opacity", [40 * F])])
    c.expect([k["at"] // F for k in keys(item(), "opacity")] == [22, 34, 46] and last_step() == "Delete keyframe", "one key deleted: Delete keyframe")

    # Keys moved.
    e.set_key_interp([(it, "opacity")], "linear")
    n0 = steps()
    got = e.move_keys([{"target": it, "setting": "opacity", "at": [34 * F], "dv": 0.9, "lo": 0.0, "hi": 1.0}], dt=2 * F)
    c.expect(keys(item(), "opacity")[1] == {"at": 36 * F, "v": 1.0} and got["moved"] == [{"target": it, "setting": "opacity", "from": 34 * F, "to": 36 * F}]
             and got["keys"][str(it)]["opacity"] == keys(item(), "opacity") and steps() == n0 + 1 and last_step() == "Move keyframes",
             f"a key moved two frames later and up, kept inside the range given, one step ({keys(item(), 'opacity')[1]})")
    e.move_keys([{"target": it, "setting": "opacity", "at": [36 * F]}], dt=10 * F, label="Keyframes later")
    c.expect(keys(item(), "opacity") == [{"at": 22 * F, "v": 0.8}, {"at": 46 * F, "v": 1.0}] and last_step() == "Keyframes later", "moved onto another key, it takes its place")
    e.undo()
    c.expect([k["at"] // F for k in keys(item(), "opacity")] == [22, 36, 46], "and Undo puts both back")
    e.set_key(it, "position", 22 * F, value=[10.0, 20.0])
    e.move_keys([{"target": it, "setting": "position", "at": [22 * F], "parts": [1], "dv": 5.0}])
    c.expect(keys(item(), "position") == [{"at": 22 * F, "v": [10.0, 25.0]}], "one of a key's two numbers moved alone")

    # A sequence time through the item's speed.
    e.begin("Half speed")
    e.set_speed([it], 1, 2)
    got = e.set_key(it, "rotation", 20 * F, sequence_time=True, value=90.0)
    e.commit()
    c.expect(got["at"] == 20 * F and e.key_values([(it, "rotation", [20 * F], True)])[0]["keys"][0]["time"] == 20 * F,
             f"at half speed, frame 20 of the sequence is frame 10 into the clip from its frame 10 ({got['at'] // F})")
    c.expect(last_step() == "Half speed", "inside a transaction, part of its step")
    e.undo()
    c.expect(keys(item(), "rotation") is None, "gone with it")

    # Deleting: a setting's keys, then everything.
    got = e.delete_keys([(it, "opacity")])
    c.expect(got["deleted"] == 3 and keys(item(), "opacity") is None and keys(item(), "position") and last_step() == "Delete keyframes", "every key of a setting deleted, the others left")
    n0 = steps()
    c.expect(e.delete_keys([(it, "opacity", [22 * F])])["deleted"] == 0 and steps() == n0, "nothing there to delete: nothing changes")
    e.delete_keys([(it,)])
    c.expect("editbrain.keys" not in item()["props"], "everything it had deleted: the property is gone")

    # Refused.
    refused("a key at a time the item is not at", "put the playhead on the item", lambda: e.set_key(it, "opacity", 500 * F, sequence_time=True))
    refused("a key of no setting there is", "wibble", lambda: e.set_key(it, "wibble", 22 * F, value=1.0))
    got = e.set_key(it, "speed", 22 * F)
    c.expect(got["value"] == [100.0] and got["added"] and keys(item(), "speed"), f"a speed key with no value: the speed the item plays at, a ramp begun ({got['value']})")
    e.delete_keys([(it, "speed")])
    e.set_speed([it], -1, 1)
    refused("a speed key with no value on an item played backwards", "a ramp goes forwards", lambda: e.set_key(it, "speed", 22 * F))
    e.undo()
    refused("a way keys do not move", "keyframes move linear", lambda: e.set_key_interp([(it, "opacity")], "wobbly"))
    refused("keys of nothing", "nothing has the id", lambda: e.set_key(987654321, "opacity", 0, value=1.0))
    c.expect("editbrain.keys" not in item()["props"], "and nothing kept of any of them")

    # A track's keys: in the sequence's own time; a level with none is the track's own.
    a1, a2 = tracks()["A1"]["id"], tracks()["A2"]["id"]
    e.set_property(a1, "editbrain.gain", 0.5)
    got = e.set_key(a1, "level", 2 * S, sequence_time=True)
    c.expect(got["at"] == 2 * S and abs(got["value"][0] + 6.0206) < 1e-3, f"a track's level key with no value: the level it is set to, in dB, at the sequence's time ({got['value']})")
    refused("a picture setting on a sound track", "a sound track's keyframes", lambda: e.set_key(a1, "opacity", 0, value=1.0))
    e.delete_keys([(a1,)])
    e.set_property(a1, "editbrain.gain", remove=True)

    print("== Keyframes reduced")
    wobble = [{"at": n * S // 24, "v": round(-min(n, 48) / 4 + (0.3 if n % 2 else -0.3), 3)} for n in range(97)]
    e.set_property(a1, "editbrain.keys", {"level": wobble})
    light = e.reduce_keys([(a1, "level")], strength="light")
    c.expect(light["before"] == 97 and light["after"] == len(keys(tracks()["A1"], "level")) and light["strength"] == "light", f"a wobbly line of 97 keys reduced lightly ({light['after']} left)")
    e.set_property(a1, "editbrain.keys", {"level": wobble})
    e.set_preference("audio.automation_reduce", "heavy")
    n0 = steps()
    got = e.reduce_keys([(a1, "")])
    c.expect(got["strength"] == "heavy" and got["after"] <= 6 and got["after"] <= light["after"] and steps() == n0 + 1 and last_step() == "Reduce keyframes",
             f"with no strength given, as the preference says: a fall and a hold to a few keys at heavy, one step ({got['after']} left)")
    ends = keys(tracks()["A1"], "level")
    c.expect(ends[0] == wobble[0] and ends[-1] == wobble[-1], "its first and last as they were")
    for _ in range(5):
        if (r := e.reduce_keys([(a1, "level")]))["before"] == r["after"]:
            break
    n0 = steps()
    got = e.reduce_keys([(a1, "level")])
    c.expect(got["before"] == got["after"] and steps() == n0, "nothing more to take away: nothing changes")
    e.set_preference("audio.automation_reduce", remove=True)
    e.set_property(a1, "editbrain.keys", {"level": wobble})
    got = e.reduce_keys([(a1, "level", 24 * S // 24, 72 * S // 24)], strength="heavy")
    now = [k["at"] * 24 // S for k in keys(tracks()["A1"], "level")]
    c.expect(now[:25] == list(range(25)) and now[-25:] == list(range(72, 97)) and len(now) < 60, f"a stretch alone: the keys outside it untouched, its ends kept ({len(now)} left)")
    refused("a strength there is not", "strength is", lambda: e.reduce_keys([(a1, "level")], strength="brutal"))
    e.delete_keys([(a1,)])

    print("== Mixer automation")
    AUTO = "editbrain.automation"

    def level(track="A1"):
        return [(round(k["at"] / S, 3), k["v"]) for k in keys(tracks()[track], "level") or []]

    # Touch, with the times given: written while held, back to where it was after.
    e.set_view(seq, AUTO, {str(a1): "touch"})
    n0 = steps()
    got = e.record_automation("touch", [(a1, "level", -6.0)], seq, at=1 * S)
    c.expect(got["pass"] and got["held"] == [[a1, "level"]] and got["writing"] == [[a1, "level"]] and got["timed"] and not got["refused"], "a fader held on a track in Touch: a pass, writing")
    e.record_automation("values", [(a1, "level", -12.0)], seq, at=2 * S)
    c.expect(e.automation_pass()["pass"] and level()[:2] == [(1.0, -6.0), (2.0, -12.0)], f"its moves are keys in the sequence as it goes ({level()})")
    c.expect(steps() == n0, "not yet an undo step")
    got = e.record_automation("release", [(a1, "level")], seq, at=3 * S)
    c.expect(got["held"] == [] and got["writing"] == [], "let go on Touch: it stops writing")
    got = e.record_automation("end", sequence=seq)
    c.expect(not got["pass"] and level() == [(1.0, -6.0), (2.0, -12.0), (3.0, -12.0), (3.25, -6.0)], f"the pass made: the moves, held to where it was let go, back in a quarter second ({level()})")
    c.expect(steps() == n0 + 1 and last_step() == "Automation A1", f"one undo step, named after the track ({last_step()})")
    # A second touch over part of it replaces what it plays over and glides back to the keys.
    e.record_automation("touch", [(a1, "level", -30.0)], seq, at=1.5 * S)
    e.record_automation("release", sequence=seq, at=2.5 * S)
    e.record_automation("end", sequence=seq)
    c.expect(level() == [(1.0, -6.0), (1.5, -30.0), (2.5, -30.0), (2.75, -12.0), (3.0, -12.0), (3.25, -6.0)], f"a touch over keys: what it played over replaced, back on the keys after ({level()})")
    e.undo()
    e.undo()
    c.expect(level() == [], "each pass undone as one")

    # Latch writes on after it is let go; Write writes what is not held; Read and Off nothing.
    e.set_view(seq, AUTO, {str(a1): "latch", str(a2): "write"})
    e.record_automation("touch", [(a1, "level", -3.0)], seq, at=1 * S)
    got = e.record_automation("release", sequence=seq, at=1.5 * S)
    c.expect(got["writing"] == [[a1, "level"]], "let go on Latch: it writes on")
    got = e.record_automation("values", [(a2, "pan", -0.5)], seq, at=2 * S)
    c.expect([a2, "pan"] in got["writing"] and not got["refused"], "a pan not held on a track in Write: written")
    e.record_automation("values", [(a1, "level", -9.0), (a2, "pan", 0.5)], seq, at=3 * S)
    e.record_automation("end", sequence=seq, at=4 * S)
    pan = [(round(k["at"] / S, 3), k["v"]) for k in keys(tracks()["A2"], "pan")]
    c.expect(level() == [(1.0, -3.0), (2.0, -3.0), (3.0, -9.0), (4.0, -9.0), (4.25, -3.0)] and pan == [(2.0, -0.5), (3.0, 0.5), (4.0, 0.5), (4.25, -0.5)],
             f"both to the end of the pass, one step for the two tracks ({level()}, {pan})")
    c.expect(last_step() == "Automation A1", f"named after the track it began on ({last_step()})")
    e.undo()
    e.set_view(seq, AUTO, {str(a2): "off"})
    got = e.record_automation("touch", [(a1, "level", -3.0), (a2, "level", -3.0)], seq, at=1 * S)
    why = {r["track"]: r["why"] for r in got["refused"]}
    c.expect(not got["pass"] and "Read" in why.get(a1, "") and "Off" in why.get(a2, ""), f"Read and Off record nothing, and say why ({why})")
    got = e.record_automation("values", [(a1, "level", -3.0)], seq, at=1 * S)
    c.expect(not got["pass"] and got["refused"], "nor does a control not held on a track not in Write")
    refused("a setting automation does not write", "automation writes", lambda: e.record_automation("touch", [(a1, "opacity", 1.0)], seq, at=0))
    refused("a picture track", "not a sound track", lambda: e.record_automation("touch", [(tracks()["V1"]["id"], "level", 0.0)], seq, at=0))

    # Between In and Out only.
    e.set_view(seq, AUTO, {str(a1): "write"})
    e.set_marks(seq, mark_in=2 * S, mark_out=3 * S)
    got = e.record_automation("values", [(a1, "level", -20.0)], seq, at=1 * S)
    c.expect(got["outside"] == "before_in" and got["writing"] == [], "before the In: nothing is written yet")
    got = e.record_automation("values", [(a1, "level", -20.0)], seq, at=2 * S)
    c.expect(got["outside"] is None and got["writing"] == [[a1, "level"]], "at the In it begins")
    got = e.record_automation("values", [(a1, "level", -40.0)], seq, at=3.5 * S)
    c.expect(got["outside"] == "past_out" and got["writing"] == [], "past the Out it has ended")
    e.record_automation("end", sequence=seq, at=4 * S)
    made = level()
    c.expect(made[0] == (2.0, -20.0) and made[1][0] == 3.0 and abs(made[1][1] + 33.333) < 0.01 and made[-1] == (3.25, -20.0) and len(made) == 3,
             f"what was written lies between the marks, to the Out at the value the fader had on its way there ({made})")
    e.set_marks(seq, clear_in=True, clear_out=True)

    # Stopped: a move on a track with keys sets the key at the playhead.
    e.set_view(seq, AUTO, remove=True)
    e.delete_keys([(a1,)])
    e.seek_frame(24)
    at = 24 * F
    got = e.record_automation("touch", [(a1, "level", -5.0)], seq)
    c.expect(not got["pass"] and "no keyframes" in got["refused"][0]["why"], "stopped, a track with no keys: the fader sets its level, no pass")
    e.set_key(a1, "level", 0, value=-10.0)
    n0 = steps()
    got = e.record_automation("touch", [(a1, "level", -10.0)], seq)
    c.expect(got["pass"] and not got["moving"], "stopped, a track with keys (even on Read): a pass")
    e.record_automation("values", [(a1, "level", -4.0)], seq)
    c.expect(len(level()) == 1 and steps() == n0, "nothing kept while it is held")
    got = e.record_automation("release", sequence=seq)
    now = keys(tracks()["A1"], "level")
    c.expect(not got["pass"] and now == [{"at": 0, "v": -10.0}, {"at": at, "v": -4.0}] and steps() == n0 + 1, f"let go: one key at the playhead, one step ({now})")
    c.expect(e.record_automation("end", sequence=seq)["pass"] is False and steps() == n0 + 1, "ending when no pass is on does nothing")

    # Playing: the engine takes the fader's value at its own playhead, and stopping makes the pass.
    e.delete_keys([(a1,)])
    e.set_view(seq, AUTO, {str(a1): "touch"})
    e.seek_frame(0)
    n0 = steps()
    e.play()
    time.sleep(0.2)
    got = e.record_automation("touch", [(a1, "level", -8.0)], seq)
    c.expect(got["pass"] and got["moving"] and not got["timed"] and got["writing"] == [[a1, "level"]], "playing, a fader held on Touch: a pass that follows the playhead")
    time.sleep(0.5)
    e.record_automation("values", [(a1, "level", -18.0)], seq)
    time.sleep(0.4)
    during = level()
    c.expect(len(during) >= 3 and during[0][1] == -8.0 and during[-1][1] == -18.0 and steps() == n0,
             f"as it plays the keys so far are in the sequence, the last ahead of the playhead with the fader's value ({during[:2]} … {during[-1]})")
    e.pause()
    until = time.time() + 5
    while e.automation_pass()["pass"] and time.time() < until:
        time.sleep(0.02)
    made = level()
    c.expect(not e.automation_pass()["pass"] and steps() == n0 + 1 and last_step() == "Automation A1", f"stopping makes the pass, one step ({last_step()})")
    first, last = made[0], made[-1]
    c.expect(first[0] > 0 and first[1] == -8.0 and last[1] == -8.0 and any(v == -18.0 for _, v in made) and len(made) <= 8,
             f"from where it was touched, down to the move, back to where it was, reduced to a few keys ({made})")
    c.expect(e.automation_pass().get("said") == "", "and nothing went wrong on the way")
    e.set_view(seq, AUTO, remove=True)


WORDS = [("Hello", 5.0, 5.4), ("there.", 5.5, 5.9), ("How", 7.0, 7.2), ("are", 7.3, 7.45), ("you?", 7.5, 7.9), ("Thanks", 8.5, 8.8)]
LEVEL_STEP = 0.005


def write_transcript(path):
    """A transcript as the transcriber writes one: "Hello there." Speaker 1's and "How are
    you?" Speaker 2's, both loud, and "Thanks" in near-silence."""
    db = [-90] * int(12 / LEVEL_STEP)
    for _, a, b in WORDS[:5]:
        for k in range(int(a / LEVEL_STEP), int(b / LEVEL_STEP)):
            db[k] = -20
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"model": "check", "language": "en",
                   "words": [{"text": w, "start": a, "end": b, "p": 0.9, "speaker": int(k >= 2)} for k, (w, a, b) in enumerate(WORDS)],
                   "speakers": [{"name": "Speaker 1"}, {"name": "Speaker 2"}],
                   "sentences": [[0, 1], [2, 4], [5, 5]],
                   "pauses": [[0, 5.0], [5.4, 5.5], [5.9, 7.0], [7.2, 7.3], [7.45, 7.5], [7.9, 8.5], [8.8, 12]],
                   "levels": {"step": LEVEL_STEP, "db": base64.b64encode(struct.pack(f"{len(db)}b", *db)).decode()}}, f)


def transcripts(c, e, dirpath):
    print("== Transcript fixes")
    kept = {k: e.preferences(k).get(k) for k in ("transcript.pad_in", "transcript.pad_out", "shell.match_first_clip", "shell.unpatched")}
    for k in kept:
        e.set_preference(k, remove=True)
    try:
        transcript_jobs(c, e, dirpath)
    finally:
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)


def transcript_jobs(c, e, dirpath):
    library = fresh_library(LIBRARIES)
    ingested(e, library, [SOURCE], transcribe=False, faces=False)
    m = e.list_media(library)[0]
    key, file = m.key, os.path.join(library, "transcripts", f"{m.id}.json")
    write_transcript(file)
    path = os.path.join(dirpath, "transcripts.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    clip = e.add_clip("cam", key)
    got = e.transcripts([key, f"{library}#987654"])
    tr = got[0]["transcript"]
    c.expect([w["text"] for w in tr["words"]] == [w for w, _, _ in WORDS] and tr["sentences"] == [[0, 1], [2, 4], [5, 5]] and [s["name"] for s in tr["speakers"]] == ["Speaker 1", "Speaker 2"]
             and "levels" not in tr and got[0]["stamp"] and got[1] == {"media": f"{library}#987654", "stamp": "", "transcript": None},
             f"a file's transcript as its library keeps it, without its levels unless asked; none for a file with none ({got[1]})")
    c.expect(e.transcripts(key, stamps=[got[0]["stamp"]]) == [{"media": key, "stamp": got[0]["stamp"], "same": True}] and e.transcript(key, levels=True)["levels"]["step"] == LEVEL_STEP,
             "asked again with its stamp: the same, nothing sent; with its levels when asked for")
    info = e.clips([clip])[0]
    size, rate = (info["width"] + info["width"] % 2, info["height"] + info["height"] % 2), tuple(info["rate"])
    seq = e.new_sequence("Words", rate=rate, size=size, tracks=["V1", "A1"])["sequence"]
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.storyboard([{"clip": clip, "source_in": 100 * F, "source_out": 300 * F}], kind="overwrite", at=0, match_first="keep", unpatched="leave_out")

    print("== Follow on")
    c.expect(e.follow_on(clip=clip) == {"want": [], "row": None}, "an empty edit list: nothing to look for")
    e.edit_list_add(clip=clip, first=0, last=1)
    got = e.follow_on(clip=clip)
    c.expect(got == {"want": ["how", "are", "you", "thanks"], "row": 2}, f"the words said after the edit list's last row, found in the clip at their first word ({got})")
    in_seq = e.follow_on(sequence=seq)
    row = in_seq["row"]
    c.expect(in_seq["want"] == got["want"] and row is not None and e.words(sequence=seq)["words"][row]["text"] == "How", f"and in a sequence that says them, by its own words' numbers ({in_seq})")
    c.expect("a clip or a sequence" in refusal(lambda: e.follow_on()), "refused: nothing named to look in")
    e.edit_list_clear()
    print("== Transcript fixes, the words")

    def on_disk(i):
        with open(file, encoding="utf-8") as f:
            return json.load(f)["words"][i]

    def shown():
        return e.words(sequence=seq)["words"]

    def fix(i, **what):
        return {"media": key, "index": i, **what}

    def refused(what, words, fn):
        try:
            fn()
            c.expect(False, f"{what}: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect(words in str(ex), f"{what}: refused ({ex})")

    rows = shown()
    c.expect([w["text"] for w in rows] == [w for w, _, _ in WORDS] and all(w["said"] for w in rows), f"the sequence's six words ({[w['text'] for w in rows]})")
    n0 = len(e.word_fixes()["undo"])

    # Taken out, typed over, brought back.
    got = e.fix_words([fix(3, removed=True)], "Take a word out")
    c.expect(got == {"label": "Take a word out", "words": 1} and on_disk(3).get("removed") is True and not shown()[3]["said"],
             f"a word taken out: in the take's transcript, no longer said ({got})")
    e.fix_words([fix(0, text="  Hi ")], "Correct a word")
    c.expect((on_disk(0)["text"], on_disk(0).get("was"), shown()[0]["text"]) == ("Hi", "Hello", "Hi"), f"typed over: what was heard is kept ({on_disk(0)})")
    e.fix_words([fix(0, text="Hey")])
    c.expect(e.word_fixes()["undo"][n0:] == ["Take a word out", "Correct a word", "Fix 1 word"], f"each a step, named ({e.word_fixes()['undo'][n0:]})")
    c.expect(e.undo_word_fix() == "Fix 1 word" and (on_disk(0)["text"], on_disk(0).get("was")) == ("Hi", "Hello"), f"typed over again and undone: the first typing ({on_disk(0)})")
    c.expect(e.search_words("hi there")["hits"] and not e.search_words("hello there")["hits"], "the search finds it by its new word at once, not its old")
    got = e.fix_words([fix(0, restore=True), fix(3, restore=True)], "Bring words back")
    c.expect("was" not in on_disk(0) and on_disk(0)["text"] == "Hello" and "removed" not in on_disk(3) and got["words"] == 2, f"brought back as heard ({on_disk(0)}, {on_disk(3)})")
    c.expect(e.word_fixes()["redo"] == [], "a new fix forgets the one undone")

    # Suspects: found only, then pointed out; one kept.
    got = e.mark_suspect_words(sequence=seq, dry_run=True)
    c.expect([(w["index"], w["why"]) for w in got["words"]] == [(5, "nothing as loud as speech there")] and got["label"] is None and "suspect" not in on_disk(5),
             f"the words likely not speech, found only: Thanks, nothing marked ({got})")
    got = e.mark_suspect_words(media=[key])
    c.expect(got["label"] == "Find suspect words" and on_disk(5).get("suspect") == "nothing as loud as speech there", f"pointed out in the transcript ({on_disk(5)})")
    c.expect(e.fix_words([fix(4, keep=True)])["label"] is None, "keeping a word that is not suspect changes nothing, no step")
    e.fix_words([fix(5, keep=True)], "Keep words")
    c.expect("suspect" not in on_disk(5), "kept: speech after all")
    c.expect(e.undo_word_fix() == "Keep words" and e.fix_words([fix(5, removed=True)])["words"] == 1 and "suspect" not in on_disk(5) and on_disk(5)["removed"] is True,
             "a suspect word taken out is no longer suspect")
    e.undo_word_fix()

    # Speakers.
    got = e.rename_speaker(key, 1, " Ann ")
    c.expect(got == {"label": "Rename Speaker 2 to Ann", "was": "Speaker 2", "name": "Ann"} and shown()[2]["speaker"] == "Ann", f"a speaker named ({got})")
    c.expect(e.rename_speaker(key, 1, "Ann")["label"] is None, "the name it has already: no step")
    got = e.set_word_speaker([(key, 0)], "ann")
    c.expect(got["label"] == "Spoken by ann" and on_disk(0)["speaker"] == 1, f"a word given to a speaker by name, case aside ({got})")
    e.set_word_speaker([(key, 1)], "Walter")
    with open(file, encoding="utf-8") as f:
        names = [x["name"] for x in json.load(f)["speakers"]]
    c.expect(names == ["Speaker 1", "Ann", "Walter"] and shown()[1]["speaker"] == "Walter", f"a new name adds a speaker ({names})")
    c.expect(e.undo_word_fix() == "Spoken by Walter" and e.undo_word_fix() == "Spoken by ann" and e.undo_word_fix() == "Rename Speaker 2 to Ann", "undone a step at a time")
    c.expect([w["speaker"] for w in shown()] == ["Speaker 1"] * 2 + ["Speaker 2"] * 4, f"as it was ({[w['speaker'] for w in shown()]})")
    c.expect(e.redo_word_fix() == "Rename Speaker 2 to Ann" and shown()[2]["speaker"] == "Ann" and e.undo_word_fix() == "Rename Speaker 2 to Ann", "redone, and undone again")

    # Refused, nothing changed.
    before = open(file, encoding="utf-8").read()
    refused("a word of media with no transcript", "it has no transcript", lambda: e.fix_words([{"media": f"{key.rpartition('#')[0]}#999999", "index": 0, "removed": True}]))
    refused("a word that is not there", "no word 99", lambda: e.fix_words([fix(1, removed=True), fix(99, removed=True)]))
    refused("a speaker that is not there", "no such speaker", lambda: e.rename_speaker(key, 7, "Bea"))
    refused("a speaker with no name", "needs a name", lambda: e.rename_speaker(key, 0, "  "))
    c.expect(open(file, encoding="utf-8").read() == before, "and the transcript is as it was")
    while len(e.word_fixes()["undo"]) > n0:
        e.undo_word_fix()
    c.expect(all("removed" not in on_disk(i) and "was" not in on_disk(i) and "suspect" not in on_disk(i) for i in range(6)), "every fix undone: the words as the transcriber gave them")

    print("== Pauses")
    def length():
        return max((it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"]), default=0)

    def steps():
        return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

    e.set_preference("transcript.pad_in", 2)
    e.set_preference("transcript.pad_out", 2)
    got = e.word_pauses(sequence=seq)
    spans = [(e.words(sequence=seq, first=k - 1, last=k - 1)["out"], e.words(sequence=seq, first=k, last=k)["in"]) for k in (2, 5)]
    c.expect([p["row"] for p in got["pauses"]] == [2, 5] and [(p["in"], p["out"]) for p in got["pauses"]] == spans and got["least"] == 705_600_000 * 2 // 5,
             f"the pauses of 0.4 s or more: before How and before Thanks, each with what taking it out removes ({got['pauses']})")
    c.expect([p["row"] for p in e.word_pauses(sequence=seq, least=705_600_000)["pauses"]] == [2], "of a second or more: the one before How")
    c.expect([p["row"] for p in e.word_pauses(clip=clip)["pauses"]] == [2, 5], "a clip's pauses too")
    e.set_marks(seq, mark_in=0, mark_out=24 * F)
    before, n = length(), len(steps())
    got = e.remove_pauses(close=True)
    gone = sum(o - i for i, o in spans)
    c.expect(got["pauses"] == 2 and got["flicks"] == gone and length() == before - gone and steps()[n:] == ["Delete pauses"] and e.marks(seq) == (None, None),
             f"every pause cut out: {gone / 705_600_000:.2f} s shorter, one undo step, the marks cleared ({got}, {steps()[n:]})")
    c.expect([w["text"] for w in shown()] == [w for w, _, _ in WORDS] and not e.word_pauses(sequence=seq)["pauses"], "every word kept, no long pause left")
    e.undo()
    c.expect(length() == before and [p["row"] for p in e.word_pauses(sequence=seq)["pauses"]] == [2, 5], "one undo puts both back")
    got = e.remove_pauses(rows=[5])
    a1 = next(t for t in e.timeline(seq)["tracks"] if t["label"] == "A1")
    c.expect(got["spans"] == [list(spans[1])] and length() == before and steps()[n:] == ["Lift pauses"] and len(a1["items"]) == 2 and a1["items"][1]["start"] == spans[1][1],
             f"one pause lifted: a hole where it was, the length the same ({got})")
    e.undo()
    refused("no pause that long", "no pauses of 5 s or more", lambda: e.remove_pauses(least=5 * 705_600_000))
    refused("a pause before a word that is not there", "no pause before word 9", lambda: e.remove_pauses(rows=[9]))
    e.set_preference("transcript.pad_in", 48)
    e.set_preference("transcript.pad_out", 48)
    c.expect(all(p["in"] is None for p in e.word_pauses(sequence=seq)["pauses"]), "padding longer than the pauses: nothing of them to take out")
    refused("the padding fills them", "the padding round the words fills these pauses", lambda: e.remove_pauses(close=True))
    e.set_preference("transcript.pad_in", 2)
    e.set_preference("transcript.pad_out", 2)
    e.set_view(seq, "timeline.tracks_off", [t["id"] for t in e.timeline(seq)["tracks"]])
    refused("no track on", "select the tracks to delete from", lambda: e.remove_pauses(close=True))
    e.set_view(seq, "timeline.tracks_off", remove=True)
    c.expect(length() == before and len(steps()) == n, "refused: nothing changed")


FOUNTAIN = """Title: The Kitchen

INT. KITCHEN - NIGHT #36#

Rain on the window.

JANE
You promised you'd be back by seven.

TOM
The ferry from the island was cancelled tonight.

JANE
It is always the ferry with you.

TOM
Then sail with me next time and see.

EXT. STREET - CONTINUOUS #37#

Tom runs through the rain.

TOM (V.O.)
I should have taken the ferry.
"""
WHOLE = "You promised you'd be back by seven. The ferry from the island was cancelled tonight. It is always the ferry with you. Then sail with me next time and see."
FDX = """<?xml version="1.0" encoding="UTF-8" standalone="no" ?>
<FinalDraft DocumentType="Script" Template="No" Version="5"><Content>
<Paragraph Number="40" Type="Scene Heading"><SceneProperties Page="44"/><Text>INT. HALL - DAY</Text></Paragraph>
<Paragraph Type="Character"><Text>JANE</Text></Paragraph>
<Paragraph Type="Dialogue"><Text>Mind the step.</Text></Paragraph>
</Content></FinalDraft>
"""


def write_said(path, text, t0=1.0, each=0.25):
    """A transcript of `text`, a word every quarter second from `t0`."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    words = [{"text": w, "start": round(t0 + k * each, 3), "end": round(t0 + (k + 0.8) * each, 3), "p": 0.9} for k, w in enumerate(text.split())]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"model": "check", "language": "en", "words": words}, f)


def pages(c, e, dirpath):
    print("== The script")
    kept = {k: e.preferences(k).get(k) for k in ("page.nearly", "transcript.pad_in", "transcript.pad_out", "shell.match_first_clip", "shell.unpatched")}
    for k in kept:
        e.set_preference(k, remove=True)
    try:
        page_jobs(c, e, dirpath)
    finally:
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)


def page_jobs(c, e, dirpath):
    import shutil
    library = fresh_library(LIBRARIES)
    copy = os.path.join(dirpath, "pages_cam2.mov")
    shutil.copy(SOURCE, copy)
    with open(copy, "ab") as fh:
        fh.write(b"\0")  # another file to the library: not the one it has
    ingested(e, library, [SOURCE], transcribe=False, faces=False)
    ingested(e, library, [copy], transcribe=False, faces=False)
    media = sorted(e.list_media(library), key=lambda m: m.id)
    keys = [m.key for m in media]
    files = [os.path.join(library, "transcripts", f"{m.id}.json") for m in media]
    write_said(files[0], "scene thirty six take one action " + WHOLE)
    write_said(files[1], "You promised you'd be sorry sorry You told me you'd be back by seven. The ferry from the island was cancelled tonight. Then sail with me next time and see.")
    path = os.path.join(dirpath, "pages.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    one, two = e.add_clip("36A-1", keys[0]), e.add_clip("36A-2", keys[1])
    e.index_words(keys)

    def steps():
        return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

    def refused(what, words, fn):
        try:
            got = fn()
            c.expect(False, f"{what}: refused ({got})")
        except Exception as ex:  # noqa: BLE001
            c.expect(words in str(ex), f"{what}: refused, saying why ({ex})")

    c.expect(e.script() == {"script": 0, "scenes": []}, f"a new project has no script ({e.script()})")
    file = os.path.join(dirpath, "kitchen.fountain")
    with open(file, "w", encoding="utf-8", newline="") as f:  # its bytes as FOUNTAIN's, on Windows too
        f.write(FOUNTAIN)
    n = len(steps())
    read = e.load_script(path=file, dry_run=True)["read"]
    c.expect(read["title"] == "The Kitchen" and [s["number"] for s in read["scenes"]] == ["36", "37"] and e.script()["script"] == 0 and len(steps()) == n,
             f"read only: the script as read, nothing kept ({read['title']}, {[s['number'] for s in read['scenes']]})")
    got = e.load_script(path=file)
    sc = e.script()
    c.expect(got["scenes"] == 2 and got["total"] == 2 and not got["added"] and got["kind"] == "fountain" and got["script"] == sc["script"] != 0 and steps()[n:] == ["Load the script"],
             f"loaded from a Fountain file: two scenes, one undo step ({got}, {steps()[n:]})")
    c.expect([s["key"] for s in sc["scenes"]] == ["36", "37"] and sc["scenes"][0]["title"] == "Scene 36 · INT. KITCHEN - NIGHT · page 1" and sc["scenes"][0]["who"] == ["JANE", "TOM"]
             and sc["title"] == "The Kitchen" and sc["source"] == {"name": "kitchen.fountain", "kind": "fountain"},
             f"its scenes read back: how each is named, its title, who speaks in it ({[(s['key'], s['title'], s['who']) for s in sc['scenes']]})")
    name, data = e.file(sc["file"])
    c.expect(name == "kitchen.fountain" and data == FOUNTAIN.encode(), "the file itself is kept in the project")
    lines = e.script(scene="36")["scene"]["lines"]
    c.expect([l["kind"] for l in lines] == ["heading", "action", "character", "dialogue", "character", "dialogue", "character", "dialogue", "character", "dialogue"]
             and lines[5] == {"kind": "dialogue", "text": "The ferry from the island was cancelled tonight.", "page": "1", "who": "TOM",
                              "spans": [[0, 3], [4, 9], [10, 14], [15, 18], [19, 25], [26, 29], [30, 39], [40, 48]]}
             and e.script(lines=True)["scenes"][1]["lines"][-1]["who"] == "TOM",
             f"a scene's lines: each one's kind, a speech with who says it and where its words are, TOM (V.O.) is TOM ({lines[5]})")
    e.undo()
    c.expect(e.script()["script"] == 0, "undone: no script")
    e.redo()
    c.expect(e.script()["script"] == sc["script"], "redone: the script again")

    draft = FOUNTAIN.replace("Rain on the window.", "Snow on the window.")
    got = e.load_script(text=draft)
    sc = e.script(lines=True)
    c.expect(not got["added"] and got["label"] == "New draft of the script" and steps()[-1] == "New draft of the script" and sc["scenes"][0]["lines"][1]["text"] == "Snow on the window."
             and sc["source"] == {"name": "pasted", "kind": "text"} and sc["file"] is None,
             f"pasted over it with the same scenes: a new draft, one undo step, no file ({got})")
    more = os.path.join(dirpath, "hall.fdx")
    with open(more, "w", encoding="utf-8") as f:
        f.write(FDX)
    got = e.load_script(path=more)
    sc = e.script()
    c.expect(got["added"] and got["kind"] == "fdx" and got["total"] == 3 and steps()[-1] == "Add to the script" and [s["key"] for s in sc["scenes"]] == ["36", "37", "40"]
             and sc["scenes"][2]["pages"] == ["44"] and sc["scenes"][2]["from"]["name"] == "hall.fdx" and sc["scenes"][0]["from"]["name"] == "pasted",
             f"a Final Draft file of another scene: added to the script in its order, each scene keeping its file ({got}, {[s['key'] for s in sc['scenes']]})")
    got = e.load_script(text=FOUNTAIN.replace("#37#", "#35#"), how="add")
    c.expect(got["added"] and [s["key"] for s in e.script()["scenes"]] == ["35", "36", "37", "40"], f"told to add: scene 36 replaced, 35 added before it ({[s['key'] for s in e.script()['scenes']]})")
    got = e.load_script(path=file, how="replace")
    c.expect(not got["added"] and [s["key"] for s in e.script()["scenes"]] == ["36", "37"], "told to replace: a new draft, the file's scenes")
    n = len(steps())
    refused("neither a file nor text", "name a script file", lambda: e.load_script())
    refused("a file that is not there", "couldn't read it", lambda: e.load_script(path=os.path.join(dirpath, "nothing.fountain")))
    refused("text with no script in it", "no script was found", lambda: e.load_script(text="nothing here\n"))
    bad = os.path.join(dirpath, "bad.fdx")
    with open(bad, "w", encoding="utf-8") as f:
        f.write("<FinalDraft><Content>")
    refused("a Final Draft file that is not one", "isn't a Final Draft file", lambda: e.load_script(path=bad))
    refused("another way to load", "how is", lambda: e.load_script(path=file, how="merge"))
    c.expect(len(steps()) == n and [s["key"] for s in e.script()["scenes"]] == ["36", "37"], "refused: nothing changed")

    print("== A scene's takes")
    info = e.clips([one])[0]
    size, rate = (info["width"] + info["width"] % 2, info["height"] + info["height"] % 2), tuple(info["rate"])
    seq = e.new_sequence("Scene 36", rate=rate, size=size, tracks=["V1"])["sequence"]
    got = e.suggest_takes("36")
    c.expect([(r["clip"], r["lines"]) for r in got] == [(one, [1, 2, 3, 4]), (two, [2, 4])],
             f"clips whose transcripts say the scene's lines are suggested, those saying most first ({got})")
    n = len(steps())
    got = e.add_scene_takes("36", [one, seq])
    c.expect(got["added"] == [one] and [r["clip"] for r in got["refused"]] == [seq] and "not sequences" in got["refused"][0]["why"] and steps()[n:] == ["Add 1 take to scene 36"],
             f"a clip added to a scene's takes, a sequence refused saying why: one undo step ({got}, {steps()[n:]})")
    sc = e.script(scene="36")
    c.expect(sc["scene"]["takes"] == [one] and sc["scene"]["bin"] == got["bin"] == sc["scenes"][0]["bin"] != 0 and sc["scenes"][1]["bin"] == 0, "the scene has its takes, kept in a bin of its own")
    c.expect([r["clip"] for r in e.suggest_takes("36")] == [two], "a take is suggested no longer")
    got = e.add_scene_takes("36", [one, two])
    c.expect(got["added"] == [two] and e.script(scene="36")["scene"]["takes"] == [one, two] and steps()[n:] == ["Add 1 take to scene 36"] * 2, "one its take already is left out")
    c.expect(e.add_scene_takes("36", [one])["added"] == [] and len(steps()) == n + 2, "nothing to add: no undo step")
    got = e.remove_scene_takes("36", [two, 999])
    c.expect(got == {"removed": [two]} and e.script(scene="36")["scene"]["takes"] == [one] and steps()[-1] == "Remove 1 take from scene 36" and e.objects(ids=[two])[0]["props"]["editbrain.name"] == "36A-2",
             f"a take taken off the scene, the clip still there ({got})")
    e.undo()
    c.expect(e.script(scene="36")["scene"]["takes"] == [one, two], "undone: its take again")
    refused("takes for a scene the script has not", "no scene 99", lambda: e.add_scene_takes("99", [one]))

    print("== Takes lined up, by the engine")
    c.expect(e.status().HasField("line_up") or all(t["passes"] is not None for t in e.scene_takes("36")["takes"]), "takes added: being lined up, unasked")
    e.wait_line_up(timeout=30)
    got = e.scene_takes("36")
    takes = {t["clip"]: t for t in got["takes"]}
    c.expect([(t["clip"], t["setup"], t["short"], t["words"]) for t in got["takes"]] == [(one, "36A", "1", True), (two, "36A", "2", True)] and got["nearly"] == 0.8
             and all(t["passes"] is not None for t in got["takes"]) and steps()[-1] == "Add 1 take to scene 36",
             f"each take by its setup, with a transcript, lined up by the engine as it was added, no undo step of its own ({[(t['setup'], t['short'], t['passes'] is not None) for t in got['takes']]})")

    def said(p):
        return {int(ln): r["status"] for ln, r in p["lines"].items()}

    a, b = takes[one]["passes"], takes[two]["passes"]
    c.expect(len(a) == 1 and said(a[0]) == {3: "as written", 5: "as written", 7: "as written", 9: "as written"} and a[0]["first"] == 6 and a[0]["summary"] == "lines 1–4",
             f"as written after the slate: one pass from the first line's first word ({[said(p) for p in a]}, {a and a[0]['summary']})")
    c.expect(len(b) == 2 and said(b[0]) == {3: "stopped"} and said(b[1]) == {3: "different", 5: "as written", 7: "skipped", 9: "as written"}
             and b[1]["lines"]["3"]["said"] == "You told me you'd be back by seven." and takes[two]["best"] == {"3": 2, "5": 2, "9": 2},
             f"a restart: two passes, the second with a line said differently and one skipped ({[said(p) for p in b]}, {takes[two]['best']})")
    words = e.words(clip=two)["words"]
    r = b[1]["lines"]["5"]
    c.expect(words[r["first"]]["text"] == "The" and words[r["last"]]["text"] == "tonight." and r["start"] == words[r["first"]]["start"] and r["end"] == words[r["last"]]["end"],
             "a line said says where: its first and last words, as GetWords numbers them")
    c.expect(e.line_up_takes("36")["takes"] == 0, "asked: what is kept is not lined up again")
    e.set_preference("page.nearly", 50)
    again = {t["clip"]: t for t in e.scene_takes("36")["takes"]}[two]["passes"][1]["lines"]["3"]
    c.expect(again["status"] == "nearly" and again["base"] == "different" and "1 nearly" in e.scene_takes("36")["takes"][1]["passes"][1]["summary"],
             f"the Nearly setting at 50%: the line said differently reads nearly as written, nothing lined up again ({again['status']}, {again['score']})")
    e.set_preference("page.nearly", remove=True)
    b36 = e.script(scene="36")["scene"]["bin"]

    def sigs():
        kept = e.view(b36).get(b36, {}).get("page.passes") or {}
        return {int(k): v.get("sig") for k, v in kept.items()}

    was = sigs()
    e.fix_words([{"media": keys[0], "index": 0, "removed": True}])
    going = e.status().HasField("line_up")
    e.wait_line_up(timeout=30)
    now = sigs()
    c.expect(going and now.get(one) not in (None, was.get(one)) and now.get(two) == was.get(two) and all(t["passes"] is not None for t in e.scene_takes("36")["takes"]),
             f"a word of a take fixed: that take alone lined up again by the engine, unasked ({going}, {was} then {now})")
    e.undo_word_fix()
    e.wait_line_up(timeout=30)
    c.expect(sigs() == was, "the fix undone: lined up again as it was")
    # Cancelled while the picture moves (nothing is lined up by itself then): what was to
    # be done stays undone until the scene changes again.
    e.play_clip(one)
    e.play()
    e.fix_words([{"media": keys[0], "index": 0, "removed": True}])
    due = e.status().HasField("line_up")
    left = e.cancel_line_up("36")
    e.pause()
    time.sleep(1.0)  # longer than the engine waits for changes to settle
    waiting = [t["clip"] for t in e.scene_takes("36")["takes"] if t["passes"] is None]
    c.expect(due and left == 1 and waiting == [one] and not e.status().HasField("line_up"),
             f"cancelled: the take not done reads as not lined up, and nothing starts it again, read or not ({due}, {left}, {waiting})")
    e.index_words([keys[0]])
    time.sleep(1.0)
    c.expect(not e.status().HasField("line_up") and e.scene_takes("36")["takes"][0]["passes"] is None, "its transcript said to have changed, but as it was: still not")
    e.fix_words([{"media": keys[0], "index": 1, "removed": True}])
    e.wait_line_up(timeout=30)
    c.expect(all(t["passes"] is not None for t in e.scene_takes("36")["takes"]) and sigs().get(one) not in (None, was.get(one)),
             f"the next change to the scene lines it up again by itself ({sigs()})")
    e.undo_word_fix()
    e.undo_word_fix()
    e.wait_line_up(timeout=30)
    c.expect(sigs() == was, "both fixes undone: as it was")
    e.line_up_takes("36", again=True)
    left = e.cancel_line_up("36")
    waiting = [t["clip"] for t in e.scene_takes("36")["takes"] if t["passes"] is None]
    c.expect(len(waiting) == left and not e.status().HasField("line_up"), f"lined up again when asked, and cancelled: the {left} not done read as not lined up, nothing going")
    c.expect(e.line_up_takes("36")["takes"] == left and e.wait_line_up(timeout=30) is None and all(t["passes"] is not None for t in e.scene_takes("36")["takes"]),
             "asked again, those left are lined up")
    refused("lining up a clip that is no take", "is not a take of scene 36", lambda: e.line_up_takes("36", clips=[seq]))
    n = len(steps())
    e.set_pass_note("36", two, 1, " false start ")
    c.expect(e.scene_takes("36")["takes"][1]["notes"] == {"1": "false start"} and len(steps()) == n + 1, "a note on a pass: kept with the scene, one undo step")
    e.set_pass_note("36", two, 1, "")
    c.expect(e.scene_takes("36")["takes"][1]["notes"] == {}, "an empty note takes it off")
    refused("a note in a scene with no takes", "scene 37 has no takes", lambda: e.set_pass_note("37", two, 1, "x"))

    print("== A take shown at a place on the page")
    got = e.scene_takes("36")
    lines = e.script(scene="36")["scene"]["lines"]
    a, b = got["takes"][0]["passes"], got["takes"][1]["passes"]
    p1, p2 = a[0]["lines"], b[1]["lines"]
    c.expect([t["pages"] for t in got["takes"]] == [["1"], ["1"]] and {lines[ln]["page"] for ln in (3, 5, 7, 9)} == {"1"},
             f"each take says the pages it says a speech on ({[t['pages'] for t in got['takes']]})")
    n = len(steps())
    showing = lambda: {m.monitor: (m.clip, m.sequence, m.active) for m in e.status().monitors}  # noqa: E731
    shown_before = showing()
    cue = e.show_take_place("36", one, 4.5, find_only=True)
    pause = p1["3"]["end"] + (p1["5"]["start"] - p1["3"]["end"]) / 2
    c.expect({k: v for k, v in cue.items() if k != "at"} == {"clip": one, "name": "36A-1", "pass": 1, "after": 3, "before": 5, "said": False}
             and p1["3"]["end"] < p1["5"]["start"] and abs(cue["at"] - pause) <= 1 and showing() == shown_before,
             f"half way down TOM's name, only his name between two lines the take says: half way through the pause between them; find only, the monitors as they were ({cue}, {pause})")
    mid = e.show_take_place("36", one, 5.5, find_only=True)
    c.expect(mid["said"] and (mid["after"], mid["before"]) == (5, 5) and abs(mid["at"] - (p1["5"]["start"] + p1["5"]["end"]) / 2) <= 1,
             f"half way down a line the take says: half way through where it says it ({mid['at']}, {p1['5']['start']}–{p1['5']['end']})")
    top = e.show_take_place("36", one, 1.0, find_only=True)
    c.expect(top["after"] is None and top["before"] == 3 and 0 <= top["at"] < p1["3"]["start"],
             f"on the action over the first line said: before that line, at the pace the pass says its lines, never before the take starts ({top['at']} before {p1['3']['start']})")
    lo, half, hi = (e.show_take_place("36", two, at, find_only=True) for at in (7.0, 7.5, 8.0))
    c.expect(lo["pass"] == half["pass"] == hi["pass"] == 2 and (lo["after"], lo["before"]) == (5, 9) and p2["5"]["end"] < lo["at"] < half["at"] < hi["at"] < p2["9"]["start"]
             and abs(half["at"] - (lo["at"] + hi["at"]) / 2) <= 1,
             f"no pass named: the one that says the lines either side; through a speech it skips, after the name before it and before the name after it ({p2['5']['end']}, {lo['at']}, {half['at']}, {hi['at']}, {p2['9']['start']})")
    only = e.show_take_place("36", two, 8.0, n=1, find_only=True)
    c.expect(only["pass"] == 1 and (only["after"], only["before"]) == (3, None) and b[0]["lines"]["3"]["end"] <= only["at"] <= b[1]["start"],
             f"by a pass that stopped before the place: on from where it stopped, no further than the pass after ({only['at']}, {b[0]['lines']['3']['end']}–{b[1]['start']})")
    e.set_monitor("record")
    shown = e.show_take_place("36", two, 7.5, n=2)
    source = lambda: next((m for m in e.status().monitors if m.clip == two), None)  # noqa: E731
    parked = lambda m: m is not None and abs(m.frame - shown["at"] * m.rate_num // (705_600_000 * m.rate_den)) <= 1  # noqa: E731
    for _ in range(100):
        if parked(source()):
            break
        time.sleep(0.02)
    src = source()
    c.expect(shown == half and src is not None and src.active and not src.playing and parked(src) and len(steps()) == n,
             f"shown: the take in the source monitor, the active one, parked at that place; no undo step (frame {src and src.frame}, {shown['at']} flicks)")
    refused("a place in a clip that is no take", "is not a take of scene 36", lambda: e.show_take_place("36", seq, 4.0))
    refused("a place by a pass that is not there", "36A-1 has no pass 7", lambda: e.show_take_place("36", one, 4.0, n=7))
    refused("a place that is no place", "place is a line's number", lambda: e.show_take_place("36", one, -1.0))

    print("== Selections")
    n = len(steps())
    got = e.add_selection("36", one, 3, 5)
    first = got["selection"]
    c.expect(got["index"] == 0 and (first["clip"], first["name"], first["n"], first["a"], first["b"], first["first"], first["last"]) == (one, "36A-1", 1, 3, 5, 6, 20),
             f"lines 1 and 2 of a take: a selection from the first word of one to the last of the other ({first})")
    got = e.add_selection("36", two, 3, 9, add=True)
    c.expect(got["index"] == 1 and got["selection"]["n"] == 2 and got["selection"]["first"] == 6, f"no pass named: the one that says most of the lines ({got['selection']})")
    sels = e.selections("36")
    spans = [(w["in"], w["out"]) for w in (e.words(clip=s["clip"], first=s["first"], last=s["last"]) for s in sels)]
    c.expect([(s["in"], s["out"]) for s in sels] == spans and len(sels) == 2 and len(steps()) == n, f"read back in order, each with its in and out round its words; no undo step ({spans})")
    got = e.change_selection("36", 1, first=13)
    c.expect(got[1]["first"] == 13 and e.change_selection("36", 1, last=2)[1]["last"] == 13, "trimmed to other words; its last word never before its first")
    refused("lines a take does not say", "36A-1 doesn't say those lines", lambda: e.add_selection("36", one, 0, 2, add=True))
    refused("a pass that is not there", "doesn't say those lines", lambda: e.add_selection("36", one, 3, 5, n=7, add=True))
    refused("a selection that is not there", "no selection 9", lambda: e.change_selection("36", 8, remove=True))
    c.expect(len(e.change_selection("36", 1, remove=True)) == 1 and len(e.selections("36")) == 1, "one taken off the list")
    e.add_selection("36", two, 9, 9, n=2, add=True)
    sels = e.selections("36")

    def length():
        return max((it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"]), default=0)

    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    n = len(steps())
    e.set_preference("shell.unpatched", "ask")
    got = e.splice_selections("36", match_first="keep")
    c.expect(got.get("ask") == "unpatched" and length() == 0 and len(steps()) == n, f"a source track with no record track: asked first, nothing changed ({got.get('ask')})")
    got = e.splice_selections("36", match_first="keep", unpatched="leave_out")
    frame = 705_600_000 * rate[1] // rate[0]
    want = sum(-(-(s["out"] - s["in"]) // frame) * frame for s in sels)
    v1 = next(t for t in e.timeline(seq)["tracks"] if t["label"] == "V1")
    c.expect(got["clips"] == 2 and steps()[n:] == ["Splice in 2 selections"] and abs(length() - want) <= 2 * frame and [it["source_in"] for it in v1["items"]] == [s["in"] for s in sels],
             f"every selection spliced in end to end from its in: one undo step ({got}, {steps()[n:]}, {length()} of {want})")
    e.undo()
    c.expect(length() == 0, "one undo takes them all out")
    one = e.splice_selections("36", match_first="keep", unpatched="leave_out", index=1, kind="overwrite")
    v1 = next(t for t in e.timeline(seq)["tracks"] if t["label"] == "V1")
    c.expect(one["clips"] == 1 and steps()[n:] == ["Overwrite 1 selection"] and [it["source_in"] for it in v1["items"]] == [sels[1]["in"]]
             and "no selection 5" in refusal(lambda: e.splice_selections("36", index=5)) and "kind is" in refusal(lambda: e.splice_selections("36", kind="swap")),
             f"one selection alone, overwritten in by one command, one undo step; one there is none of and a kind that is none refused ({steps()[n:]})")
    e.set_marks(seq, mark_in=48 * frame)
    shown = e.splice_selections("36", match_first="keep", unpatched="leave_out", index=0, show=True)
    mons = {m.monitor: m for m in e.status().monitors}
    c.expect(shown["at"] == 48 * frame and tuple(e.marks(seq)) == (None, None) and mons[2].clip == sels[0]["clip"] and tuple(e.marks(sels[0]["clip"])) == (sels[0]["in"], sels[0]["out"])
             and mons[1].active and steps()[n:] == ["Overwrite 1 selection", "Splice in 1 selection"],
             f"one alone goes at the sequence's mark in, cleared with the edit as a three-point edit clears it; with show its take is in the source monitor, marked round it, the record monitor the active one again ({shown['at'] // frame}, {e.marks(seq)}, {steps()[n:]})")
    e.undo()
    e.undo()
    e.change_selection("36", 0, remove=True)
    e.change_selection("36", 0, remove=True)
    refused("no selections", "scene 36 has no selections", lambda: e.splice_selections("36"))


LINE = "You told me you'd be back by seven"


def shot_answer(spans, duration=12.0):
    """A face worker's answer for a take of `spans`: [(from, to, [(person's numbers, x
    center, height of the frame's)])], a face for each at two frames a second."""
    faces, emb = [], b""
    for k in range(int(duration * 2)):
        t = k / 2
        for a, b, who in spans:
            if a <= t < b:
                for v, x, h in who:
                    emb += struct.pack("<128e", *near(v, 100 + len(faces)))
                    faces.append([t, x - h * 0.3, 0.2, h * 0.6, h, 0.95, len(faces)])
    return {"version": 1, "fps": 2.0, "width": 640, "height": 360, "duration": duration, "frames": int(duration * 2), "faces": faces,
            "embeddings": base64.b64encode(emb).decode(), "crops": {"0": base64.b64encode(b"a picture").decode()}, "seconds": 1.0, "read_s": 0.5, "find_s": 0.5}


def write_spoken(path, said, speakers=None):
    """A transcript of `said`: [(seconds, text, speaker index or None)], each run's words
    0.4 s apart."""
    words = []
    for t0, text, who in said:
        for k, w in enumerate(text.split()):
            row = {"text": w, "start": round(t0 + 0.4 * k, 3), "end": round(t0 + 0.4 * k + 0.32, 3), "p": 0.9}
            if who is not None:
                row["speaker"] = who
            words.append(row)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"model": "check", "language": "en", "words": words, **({"speakers": [{"name": n} for n in speakers]} if speakers else {})}, f)


def speakers_from_script(c, e, dirpath):
    print("== Speakers named from the script")
    pref = "transcript.speakers_from_script"
    kept = e.preferences(pref).get(pref)
    e.set_preference(pref, remove=True)
    try:
        speakers_jobs(c, e, dirpath, pref)
    finally:
        e.set_preference(pref, kept, remove=kept is None)


def speakers_jobs(c, e, dirpath, pref):
    import shutil
    library = fresh_library(LIBRARIES)
    copy = os.path.join(dirpath, "speakers_cam2.mov")
    shutil.copy(SOURCE, copy)
    with open(copy, "ab") as fh:
        fh.write(b"\0\0")
    ingested(e, library, [SOURCE], transcribe=False, faces=False)
    ingested(e, library, [copy], transcribe=False, faces=False)
    media = sorted(e.list_media(library), key=lambda m: m.id)
    keys = [m.key for m in media]
    files = [os.path.join(library, "transcripts", f"{m.id}.json") for m in media]
    l1, l2, l3, l4 = (x.strip() + "." for x in WHOLE.rstrip(".").split(". "))
    # The slate a third voice; JANE's first line and TOM's heard as one voice, JANE's
    # second with them; TOM's last line a voice of its own.
    write_spoken(files[0], [(1.0, "scene thirty six take one action", 2), (4.0, l1, 0), (8.0, l2, 0), (12.0, l3, 0), (16.0, l4, 1)], ["Speaker 1", "Speaker 2", "Speaker 3"])
    write_spoken(files[1], [(1.0, l1, 0), (5.0, l2, 0)], ["Speaker 1"])
    path = os.path.join(dirpath, "speakers.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    one, two = e.add_clip("36A-1", keys[0]), e.add_clip("36A-2", keys[1])
    e.index_words(keys)
    e.load_script(text=FOUNTAIN)

    def said(k):
        with open(files[k], encoding="utf-8") as f:
            tr = json.load(f)
        names = [s["name"] for s in tr.get("speakers", [])]
        runs = []
        for w in tr["words"]:
            who = names[w["speaker"]] if "speaker" in w else None
            if not runs or runs[-1][0] != who:
                runs.append([who, 0])
            runs[-1][1] += 1
        return [tuple(r) for r in runs], tr

    n1, n2, n3, n4 = (len(x.split()) for x in (l1, l2, l3, l4))
    fixes0 = e.word_fixes()["undo"]
    e.add_scene_takes("36", [one])
    e.wait_line_up(timeout=30)
    runs, tr = said(0)
    c.expect(runs == [("Speaker 3", 6), ("JANE", n1), ("TOM", n2), ("JANE", n3), ("TOM", n4)],
             f"a take lined up: each line its character's, the voice heard for both parted, the slate left to its own voice ({runs})")
    c.expect([s.get("by") for s in tr["speakers"]] == ["script", "script", None] and e.word_fixes()["undo"] == fixes0,
             f"the voices named by the script, the engine's own naming no undo step ({tr['speakers']}, {e.word_fixes()['undo'][len(fixes0):]})")
    idx = lambda t0: next(k for k, w in enumerate(tr["words"]) if w["start"] == t0)  # noqa: E731
    e.set_word_speaker([(keys[0], idx(4.0))], "Walter")
    e.rename_speaker(keys[0], 2, "Clapper")
    e.wait_line_up(timeout=30)
    runs, tr = said(0)
    c.expect(runs[:3] == [("Clapper", 6), ("Walter", 1), ("JANE", n1 - 1)] and e.name_speakers_from_script("36", dry_run=True)["words"] == 0,
             f"a word said by hand and a voice named by hand stay as they are ({runs[:3]})")
    got = e.name_speakers_from_script("36")
    c.expect(got["label"] is None and got["takes"] == [] and e.word_fixes()["undo"][-1].startswith("Rename"), f"asked with nothing to change: no undo step ({got})")
    try:
        got = e.name_speakers_from_script("99")
        c.expect(False, f"a scene the script has not: refused ({got})")
    except Exception as ex:  # noqa: BLE001
        c.expect("no scene 99" in str(ex), f"a scene the script has not: refused, saying why ({ex})")

    e.set_preference(pref, False)
    e.add_scene_takes("36", [two])
    e.wait_line_up(timeout=30)
    c.expect(said(1)[0] == [("Speaker 1", n1 + n2)], f"with the preference off the engine names nothing by itself ({said(1)[0]})")
    dry = e.name_speakers_from_script("36", clips=[two], dry_run=True)
    # The one voice says more of TOM's words: it is TOM's, and JANE's line goes to a speaker added.
    c.expect(dry["label"] is None and dry["words"] == n1 and [(t["words"], t["named"]) for t in dry["takes"]] == [(n1, ["TOM", "JANE"])] and said(1)[0] == [("Speaker 1", n1 + n2)],
             f"a dry run says what would change and changes nothing ({dry})")
    got = e.name_speakers_from_script("36", clips=[two])
    c.expect(got["label"] == "Name speakers from the script" and said(1)[0] == [("JANE", n1), ("TOM", n2)] and e.word_fixes()["undo"][-1] == "Name speakers from the script",
             f"asked: named, one step of the fixes' undo ({got}, {said(1)[0]})")
    c.expect(e.undo_word_fix() == "Name speakers from the script" and said(1)[0] == [("Speaker 1", n1 + n2)], f"undone: as heard ({said(1)[0]})")
    e.set_preference(pref, remove=True)
    e.line_up_takes("36", clips=[two], again=True)
    e.wait_line_up(timeout=30)
    c.expect(said(1)[0] == [("JANE", n1), ("TOM", n2)], f"the preference back on: named when the take is next lined up ({said(1)[0]})")
    e.close_project()


def characters(c, e, dirpath):
    print("== Characters and performances")
    kept = {k: e.preferences(k).get(k) for k in ("shell.match_first_clip", "shell.unpatched", "transcript.speakers_from_script")}
    for k in kept:
        e.set_preference(k, remove=True)
    # Who speaks is taken from the line-up and the faces here, with no voice named: the
    # engine's naming of speakers from the script has its own part above.
    e.set_preference("transcript.speakers_from_script", False)
    try:
        character_jobs(c, e, dirpath)
        new_project_where_one_was(c, e)
    finally:
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)


def new_project_where_one_was(c, e):
    """A person's bigger picture is kept in this machine's cache by the project's id: a new
    project made where the open one is has none of it."""
    print("== A new project where another was")
    path = e.project(header=True)["path"]
    who = next((p["id"] for p in e.faces_people() if e.person_picture(p["id"])[1]), None)
    c.expect(who is not None, "a person of the open project has a bigger picture in the cache")
    fresh_project(e, path)
    try:
        got = e.person_picture(who) if who is not None else None
    except Exception:  # noqa: BLE001  (no such person in the new project)
        got = (None, False)
    c.expect(got == (None, False), f"a new project made where it was shows none of its people's pictures ({got and got[1]})")


def character_jobs(c, e, dirpath):
    import shutil
    S = 705_600_000
    library = fresh_library(LIBRARIES)
    copy = os.path.join(dirpath, "characters_cam2.mov")
    shutil.copy(SOURCE, copy)
    with open(copy, "ab") as fh:
        fh.write(b"\0")  # another file to the library: not the one it has
    ingested(e, library, [SOURCE], transcribe=False, faces=False)
    ingested(e, library, [copy], transcribe=False, faces=False)
    media = sorted(e.list_media(library), key=lambda m: m.id)
    k0, k1 = [m.key for m in media]
    files = [os.path.join(library, "transcripts", f"{m.id}.json") for m in media]
    # Take one: an unnamed voice says the line while Jane alone is in shot, then three
    # words with no one in it. Take two (the same sound): its words 0.2 s late, and the
    # line again a little differently.
    write_spoken(files[0], [(2.5, LINE, 0), (10.2, "I am sorry", 0)], speakers=["Speaker 1"])
    write_spoken(files[1], [(2.7, LINE, None), (7.0, "You told me that you would be back by seven", None)])
    path = os.path.join(dirpath, "characters.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    one, two, other = e.add_clip("36A-1", k0), e.add_clip("36A-2", k1), e.add_clip("37B-1", k1)
    e.index_words([k0, k1])

    def steps():
        return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

    def refused(what, words, fn):
        try:
            got = fn()
            c.expect(False, f"{what}: refused ({got})")
        except Exception as ex:  # noqa: BLE001
            c.expect(words in str(ex), f"{what}: refused, saying why ({ex})")

    # Faces: no one to 2 s, Jane alone in close-up to 6, Jane and Tom wide to 10, no one
    # after; take two is Jane alone in close-up throughout.
    where = os.path.join(library, "faces")
    os.makedirs(where, exist_ok=True)
    jane_v, tom_v = person(1), person(2)
    for key, spans in ((k0, [(2, 6, [(jane_v, .5, .45)]), (6, 10, [(jane_v, .3, .10), (tom_v, .7, .09)])]), (k1, [(0, 12, [(jane_v, .5, .45)])])):
        with open(os.path.join(where, "stand-in-answer.json"), "w", encoding="utf-8") as f:
            json.dump(shot_answer(spans), f)
        e.find_faces(media=[key])
        f = e.wait_faces(timeout=30)
    ps = e.faces_people()
    c.expect(len(ps) == 2 and f.failed == 0, f"the takes' faces are found: two people ({[(p['name'], p['n']) for p in ps]}, {e.faces_jobs()['failed']})")
    jane, tom = ps[0]["id"], ps[1]["id"]
    e.set_person(jane, "Jane")
    e.set_person(tom, "Tom")

    got = e.characters(scenes=True, script_names=True)
    c.expect([p["name"] for p in got["characters"]] == ["Jane", "Tom"] and "centroid" not in got["characters"][0] and got["scenes"] == ["36", "37"] and got["script_names"] == []
             and (got["few"], got["not_characters"], got["seen_least"]) == (0, 0, 3),
             f"the characters, the most seen first, and the scenes the takes are slated with ({[p['name'] for p in got['characters']]}, {got['scenes']})")
    n = len(steps())
    c.expect(e.set_character(jane, actor=" Ann Actor ") == 1 and e.set_character(jane, actor="Ann Actor") == 0 and e.characters()["characters"][0].get("actor") == "Ann Actor",
             "an actor kept with the character; said again, nothing changes")
    c.expect(e.set_character([jane, tom], hidden=True) == 2 and e.characters()["characters"] == [] and len(e.characters(everyone=True)["characters"]) == 2,
             "marked Not a character: off the list, unless everyone is asked for")
    c.expect(e.set_character([jane, tom], hidden=False) == 2 and len(e.characters()["characters"]) == 2 and len(steps()) == n, "and characters again; no undo step")
    c.expect(e.set_character(tom, name=" Thomas ", actor="Tim Player") == 2 and [(p["name"], p.get("actor")) for p in e.characters()["characters"]] == [("Jane", "Ann Actor"), ("Thomas", "Tim Player")]
             and "one id" in refusal(lambda: e.set_character([jane, tom], name="Both")), "a character named and given an actor by one command; a name for two refused")
    e.set_character(tom, name="Tom", actor="")
    c.expect(e.set_character(fewer_takes=2, dry_run=True) == 1 and len(e.characters()["characters"]) == 2 and e.set_character(fewer_takes=2) == 1
             and [p["name"] for p in e.characters()["characters"]] == ["Jane"] and e.set_character(fewer_takes=1) == 0,
             "those in fewer than two takes marked Not a character: Tom, in one; asked first how many, nothing kept")
    c.expect(e.set_character([tom], hidden=False, only=True) == 2 and [p["name"] for p in e.characters()["characters"]] == ["Tom"],
             "only these kept as the characters: Tom one again, Jane marked")
    e.set_character([jane], hidden=False)
    refused("someone who is not there", "no person 987", lambda: e.set_character(987, hidden=True))

    shots = e.take_shots([k0, k1, f"{library}#999999"])
    shape = [(s["t0"], s["t1"], s["size"], s["count"], s["people"]) for s in shots[k0]["stretches"]]
    c.expect(shape == [(0.0, 2.0, None, "none", []), (2.0, 6.0, "cu", "single", [jane]), (6.0, 10.0, "wide", "two", [jane, tom]), (10.0, 12.0, None, "none", [])]
             and shots[k0]["reframes"] and not shots[k1]["reframes"] and set(shots) == {k0, k1} and shots[k0]["stretches"][1]["label"] == "Jane · Close-up · 0:02 for 4 s",
             f"a take's shots from its faces: how big, how many, who; one not read left out ({shape})")
    v = e.in_view(k0, 2.0, 5.5)
    c.expect(v["scanned"] and v["on_camera"] is True and v["people"] == {jane: 1.0} and v["shot"] == {"people": [jane], "size": "cu", "count": "single"},
             f"who is in view between two moments of a file, and the shot ({v})")
    v = e.in_view(k0, 10.5, 12.0)
    w = e.in_view(f"{library}#999999", 0, 5)
    c.expect(v["on_camera"] is False and v["people"] == {} and w["scanned"] is False and w["on_camera"] is None and w["shot"] is None,
             f"off camera where no face is; not known for a file not read ({v['faces']}, {w})")

    got = e.find_shots(who=["jane"], shots=["cu"])
    c.expect([t["name"] for t in got["takes"]] == ["36A-1", "36A-2", "37B-1"] and got["label"] == "Jane · Close-up" and got["read"] == 3 and got["unread"] == 0
             and got["takes"][0]["matches"][0]["label"] == "Jane · Close-up · 0:02 for 4 s" and (got["takes"][0]["in"], got["takes"][0]["out"]) == (2 * S, 6 * S),
             f"footage by character and shot, by scene, setup and take, each match in words ({[(t['name'], t['label']) for t in got['takes']]}, {got['label']})")
    c.expect(e.find_shots(who=[jane, "tom"], shots=["two", "cu"], scenes=["36"], mode="any", camera="speaking", label_only=True) == {"label": "Jane or Tom · Close-up · Two-shot · Speaking · sc 36"},
             "a search in a few words, nothing looked through")
    c.expect([t["name"] for t in e.find_shots(who=[jane], scenes=["37"])["takes"]] == ["37B-1"] and not e.find_shots(who=["Jane"], scenes=["12"])["takes"], "by scene; by id as by name")
    both, either = e.find_shots(who=["Jane", "Tom"], scenes=["36"])["takes"], e.find_shots(who=["Jane", "Tom"], mode="any", scenes=["36"])["takes"]
    c.expect([(t["name"], len(t["matches"])) for t in both] == [("36A-1", 1)] and [(t["name"], len(t["matches"])) for t in either] == [("36A-1", 2), ("36A-2", 1)],
             f"together: the shot that holds both; any: every shot with either ({[(t['name'], len(t['matches'])) for t in either]})")
    c.expect([t["name"] for t in e.find_shots(shots=["wide", "two"])["takes"]] == ["36A-1"] and not e.find_shots(shots=["cu", "two"])["takes"]
             and [(t["name"], len(t["matches"])) for t in e.find_shots(shots=["none"], scenes=["36"])["takes"]] == [("36A-1", 2)],
             "a size and a count together mean both; no one in shot")
    ref = e.find_shots(reframes=True)
    c.expect([t["name"] for t in ref["takes"]] == ["36A-1"] and ref["label"] == "Reframes", f"Reframes: the take whose shot changes part way ({ref['label']})")
    refused("a character who is not one", "no character called Nobody: Jane, Tom", lambda: e.find_shots(who=["Nobody"]))
    refused("a shot that is not one", "no shot called huge", lambda: e.find_shots(shots=["huge"]))

    c.expect(not e.find_shots(who=[jane], camera="speaking")["takes"], "before her voice is named, nothing is known to be her speaking")
    c.expect(e.name_voice(jane, dry_run=True) == {"takes": [[k0, 0]], "named": 0} and e.name_voice(tom)["takes"] == [],
             "whose voice: the unnamed speaker who talks mostly while Jane alone is in the shot")
    got = e.name_voice(jane)
    named = [s["name"] for s in json.load(open(files[0], encoding="utf-8"))["speakers"]]
    c.expect(got["named"] == 1 and named == ["Jane"], f"Name their voice: that take's speaker named Jane ({got}, {named})")
    sp, off = e.find_shots(who=[jane], camera="speaking")["takes"], e.find_shots(who=[jane], camera="off")
    c.expect([(t["name"], [(m["t0"], m["t1"]) for m in t["matches"]]) for t in sp] == [("36A-1", [(2.0, 6.0)])]
             and [(t["name"], [(m["t0"], m["t1"]) for m in t["matches"]]) for t in off["takes"]] == [("36A-1", [(10.0, 12.0)])] and off["label"] == "Jane · Off camera",
             f"speaking: seen and her voice talking; off camera: her voice while she is not seen ({[(t['name'], t['label']) for t in sp + off['takes']]})")

    e.set_character(tom, hidden=True)
    c.expect(not e.find_shots(shots=["two"])["takes"] and e.take_shots([k0])[k0]["stretches"][2]["people"] == [jane], "someone marked Not a character leaves every shot")
    e.set_character(tom, hidden=False)
    e.fix_shot(k0, 2.0, 6.0, "mcu")
    c.expect([t["name"] for t in e.find_shots(who=[jane], shots=["mcu"])["takes"]] == ["36A-1"] and len(e.find_shots(who=[jane], shots=["cu"])["takes"]) == 2
             and e.in_view(k0, 3.0, 4.0)["shot"]["size"] == "mcu", "a stretch said by hand to be a medium close-up is found as one")
    e.fix_shot(k0, 2.1, 6.1, "cu")
    c.expect(len(e.find_shots(who=[jane], shots=["cu"])["takes"]) == 3, "said again, the later say stands")
    refused("a shot said that is not one", "no shot called huge", lambda: e.fix_shot(k0, 2.0, 6.0, "huge"))

    got = e.find_shots(who=["Jane"], scenes=["36"])
    n = len(steps())
    bin_ = e.keep_shots_as_bin(got["takes"], got["label"])
    props = e.object(bin_)["props"]
    marks = [[m["at"] for m in e.markers(clip=t["clip"])["markers"]] for t in got["takes"]]
    c.expect(props["editbrain.name"] == "Jane · sc 36" and props["editbrain.contents"] == [one, two] and e.marks(one) == (2 * S, 6 * S) and marks == [[2 * S, 6 * S], [0]]
             and steps()[n:] == ["Keep Jane · sc 36 as a bin"],
             f"found takes kept as a bin: marks round the first match, a marker at each; one undo step ({props['editbrain.name']}, {marks}, {steps()[n:]})")
    e.undo()
    c.expect(e.marks(one) == (None, None) and not e.markers(clip=one)["markers"], "one undo takes the bin, the marks and the markers back")
    n = len(steps())
    laid = e.lay_out_shots(got["takes"], got["label"], unpatched="leave_out")
    v1 = sorted(next(t for t in e.timeline(laid["sequence"])["tracks"] if t["label"] == "V1")["items"], key=lambda it: it["start"])
    c.expect(laid["name"] == "Jane · sc 36" and laid["clips"] == 2 and [it["source"]["Clip"]["clip"] for it in v1] == [one, two] and v1[0]["start"] == 0
             and abs(v1[0]["source_in"] - 2 * S) < F and abs(v1[0]["dur"] - 4 * S) <= F and v1[1]["start"] == v1[0]["dur"] and abs(v1[1]["source_in"]) < F
             and e.marks(one) == (2 * S, 6 * S) and steps()[n:] == ["Lay out Jane · sc 36 in a sequence"],
             f"found takes laid out in a new sequence, each from its first match's start to its end and marked there; one undo step ({laid}, {steps()[n:]})")
    e.undo()
    c.expect(e.marks(one) == (None, None) and laid["sequence"] not in [q["id"] for q in e.sequence_names()], "one undo takes the sequence and the marks back")
    refused("nothing to lay out", "no takes to lay out", lambda: e.lay_out_shots([]))

    sub = e.add_object("editbrain.clip", {"editbrain.name": "36A-1 sub", "editbrain.subclip_of": one, "editbrain.range": [7 * S, 2 * S]})
    words = e.clip_characters([one, two, sub])
    c.expect(words[one] == {"characters": "Jane, Tom", "shots": "CU, Wide, 2-shot"} and words[two] == {"characters": "Jane", "shots": "CU"} and words[sub] == {"characters": "Jane, Tom", "shots": "Wide, 2-shot"},
             f"who is in a clip and its shots, in words; a subclip from the part it plays ({words})")

    # A cut of take one from 2 s to 7 s: the line is said from half a second in.
    info = e.clips([one])[0]
    size, rate = (info["width"] + info["width"] % 2, info["height"] + info["height"] % 2), tuple(info["rate"])
    seq = e.new_sequence("Cut", rate=rate, size=size, tracks=["V1", "A1"])["sequence"]
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.storyboard([{"clip": one, "source_in": 48 * F, "source_out": 168 * F}], kind="overwrite", at=0, match_first="keep", unpatched="leave_out")
    tl = e.timeline(seq)
    v_item = next(t for t in tl["tracks"] if t["label"] == "V1")["items"][0]
    there = e.in_view(item=v_item["id"])
    c.expect(there["media"] == k0 and abs(there["from"] - 48 * F / S) < 1e-6 and there["on_camera"] is True and set(there["people"]) == {jane, tom},
             f"who is in view in a sequence item: the engine finds its file and where ({there['media']}, {there['from']:.3f} to {there['to']:.3f}, {there['people']})")
    now, later = e.on_screen(seq, 1 * S), e.on_screen(seq, int(4.5 * S))
    c.expect(now == {"people": ["Jane"], "ids": [jane], "size": "cu", "count": "single", "clip": "36A-1"} and later["people"] == ["Jane", "Tom"] and later["count"] == "two",
             f"who is on screen at a moment of the sequence, and the shot ({now}, {later})")
    times = {r["name"]: (r["seen"], r["speaks"]) for r in e.screen_time(seq)}
    c.expect(abs(times["Jane"][0] - 5.0) < 0.1 and abs(times["Tom"][0] - 1.0) < 0.1 and abs(times["Jane"][1] - 8 * 0.32) < 0.05 and times["Tom"][1] == 0,
             f"screen time: how long each is seen in the cut, and how long each speaks ({times})")
    c.expect(not e.status().HasField("looking"), "status says no search is going once they are answered")

    small = e.person_picture(jane)
    c.expect(small == (b"a picture", False), f"a person's small picture, as kept with the take ({small[1]}, {len(small[0] or b'')} bytes)")
    made = e.make_person_picture(jane)
    big = e.person_picture(jane)
    c.expect(made and big[1] and (big[0] or b"")[:2] == b"\xff\xd8" and e.person_picture(jane, small=True)[0] == b"a picture",
             f"the bigger picture cut from a frame of a take, the best lit kept ({made}, {len(big[0] or b'')} bytes)")
    refused("a picture of no one", "no person 987", lambda: e.make_person_picture(987))

    # Performance search.
    refused("no marks", "Mark in and out round the words in the cut first", lambda: e.find_readings(seq))
    e.set_marks(seq, 100 * F, 115 * F)
    refused("marks round silence", "No words are said between the marks", lambda: e.find_readings(seq))
    e.set_marks(seq, 10 * F, 92 * F)
    only = e.find_readings(seq, scope="none")
    m = only["marked"]
    c.expect(m["text"] == LINE and m["clip"] == one and (m["scene"], m["setup"]) == ("36", "36A") and m["speaker"] == "Jane" and abs(m["start"] - (int(2.5 * S) - 48 * F)) <= 1 and only["readings"] == []
             and sorted((u["kind"], u["source_track"]) for u in m["source_tracks"]) == [("Audio", "A1"), ("Video", "V1")],
             f"the words between the marks, the take they are cut from and its tracks there ({m['text']!r}, {m['name']}, {m['speaker']})")
    got = e.find_readings(seq)
    rs = [(r["name"], r["status"], r["n"], round(r["t0"], 2), r["camera"], r["people"], r["kept"]) for r in got["readings"]]
    c.expect(rs == [("36A-2", "as written", 1, 2.7, None, ["Jane"], True), ("36A-2", "close", 2, 7.0, None, ["Jane"], True)] and got["unread"] == 0
             and {(r["speaker"], r["camera_why"]) for r in got["readings"]} == {("", "speaker")},
             f"every reading in the scene's takes, as written and close, the one the cut uses left out; who is in it; on or off camera not known, its transcript naming no speaker ({rs})")
    c.expect([r["name"] for r in e.find_readings(seq, scope="project")["readings"]] == ["36A-2", "37B-1", "36A-2", "37B-1"]
             and [r["status"] for r in e.find_readings(seq, scope="setup", close=False)["readings"]] == ["as written"],
             "the whole project: the other scene's takes too; close readings off: only those said as written")
    kept = lambda **f: [r["n"] for r in e.find_readings(seq, **f)["readings"] if r["kept"]]  # noqa: E731
    asked = e.find_readings(seq, camera="on")
    c.expect(kept(camera="on") == [] and kept(camera="off") == [] and (asked["unread"], asked["unread_speaker"]) == (2, 2)
             and kept(who="Jane") == [1, 2] and kept(who="Tom") == [] and kept(shots=["cu"]) == [1, 2] and kept(shots=["wide"]) == [],
             "readings kept by who is in the shot and by the kind of shot; on camera or off keeps neither while who speaks is not known, and counts them")
    # The script says who speaks: with the take lined up with its scene, the line is
    # JANE's, and Jane is the face of that name. No voice is named.
    e.load_script(text="INT. KITCHEN - NIGHT #36#\n\nJANE\nYou told me you'd be back by seven.\n\nTOM\nI am sorry.\n")
    e.add_scene_takes("36", [two])
    e.wait_line_up(timeout=60)
    asked = e.find_readings(seq, camera="on")
    c.expect([(r["n"], r["says"], r["says_by"], r["camera"], r["speaker"], r["kept"]) for r in asked["readings"]] == [(1, "Jane", "script", True, "", True), (2, "Jane", "script", True, "", True)]
             and (asked["unread"], asked["unread_speaker"]) == (0, 0) and kept(camera="off") == [],
             f"lined up with the script, who speaks is the script's character, found by the face of that name: on camera ({[(r['n'], r['says'], r['says_by'], r['camera']) for r in asked['readings']]})")
    n = len(steps())
    best = got["readings"][0]
    dry = e.cut_readings([best], seq, marked=m, dry_run=True)
    c.expect(abs(dry[0]["slip"] - 0.2 * S) <= 0.002 * S and dry[0]["by"] == "waveform" and dry[0]["tracks"] == [] and len(steps()) == n and len(e.timeline(seq)["tracks"]) == 2,
             f"asked only how a reading lines up: its sound 0.2 s earlier than its words say, nothing cut in ({dry})")
    placed = e.cut_readings([best], seq, marked=m)
    tl = e.timeline(seq)
    labels = [t["label"] for t in tl["tracks"]]
    a2 = next(t for t in tl["tracks"] if t["label"] == "A2")["items"][0]
    v2 = next(t for t in tl["tracks"] if t["label"] == "V2")["items"][0]
    sample = 705_600_000 // 48000
    said_at = a2["source_in"] + a2.get("slip", 0) * sample + (m["start"] - a2["start"])  # the take's time that meets the cut's first word
    c.expect(sorted(labels) == ["A1", "A2", "V1", "V2"] and placed[0]["by"] == "waveform" and placed[0]["match"] >= 0.55 and abs(said_at - 2.5 * S) <= 0.002 * S
             and (placed[0]["head"], placed[0]["tail"]) == (3, 3) and v2["start"] == a2["start"] == 9 * F and v2["start"] % F == 0 and steps()[n:] == ["Cut 1 performance in, stacked"],
             f"a reading cut in on tracks of its own, where its sound puts it (its words 0.2 s late): to the sample, 3 frames of handle; one undo step "
             f"({placed}, {said_at / S:.4f} s, {labels}, {steps()[n:]})")
    e.undo()
    c.expect([t["label"] for t in e.timeline(seq)["tracks"]] == ["V1", "A1"] or sorted(t["label"] for t in e.timeline(seq)["tracks"]) == ["A1", "V1"], "one undo takes the readings and their tracks out")
    by_words = e.cut_readings([best], seq, what="sound", waveforms=False, head=0, tail=0)
    tl = e.timeline(seq)
    a2 = next(t for t in tl["tracks"] if t["label"] == "A2")["items"][0]
    c.expect(by_words[0]["by"] == "words" and sorted(t["label"] for t in tl["tracks"]) == ["A1", "A2", "V1"]
             and abs(a2["source_in"] + a2.get("slip", 0) * sample + (m["start"] - a2["start"]) - 2.7 * S) <= 0.002 * S,
             f"by its first word when its sound is not asked for, sound alone, the words between the marks now ({by_words})")
    e.undo()
    refused("nothing chosen", "Choose the takes to cut in", lambda: e.cut_readings([], seq))

    # A reading tried in place of the cut's own, as a preview.
    def pieces(label):
        items = sorted(next(t for t in e.timeline(seq, preview=True)["tracks"] if t["label"] == label)["items"], key=lambda it: it["start"])
        return [(it["source"]["Clip"]["clip"], it["start"] // F, (it["start"] + it["dur"]) // F) for it in items]

    n = len(steps())
    whole = pieces("V1")
    tried = e.try_reading(best, seq, marked=m)
    c.expect(tried["tried"] and tried["name"] == "36A-2" and (tried["at"], tried["dur"], tried["change"]) == (10 * F, 82 * F, 0) and abs(tried["slip"] - 0.2 * S) <= 0.002 * S
             and pieces("V1") == pieces("A1") == [(one, 0, 10), (two, 10, 92), (one, 92, 120)] and len(steps()) == n and e.status().preview.open and e.status().preview.label == "Try 36A-2",
             f"a reading tried: the cut's own stretch out and the reading in its place on the tracks the cut's uses, lined up by its sound, as a preview ({tried}, {pieces('V1')})")
    a1 = next(t for t in e.timeline(seq, preview=True)["tracks"] if t["label"] == "A1")["items"]
    mine = next(it for it in a1 if it["source"]["Clip"]["clip"] == two)
    c.expect(abs(mine["source_in"] + (m["start"] - mine["start"]) - 2.5 * S) <= F, f"its sound where the cut's first word was, to the frame ({(mine['source_in'] + m['start'] - mine['start']) / S:.3f} s)")
    longer = e.try_reading(best, seq, marked=m, slip=tried["slip"], end_later=6)
    c.expect(longer["tried"] and (longer["dur"], longer["change"], longer["source_in"]) == (88 * F, 6 * F, tried["source_in"]) and pieces("V1") == [(one, 0, 10), (two, 10, 98), (one, 98, 126)],
             f"its end six frames later: put in anew, the cut rippling by the change ({pieces('V1')})")
    sooner = e.try_reading(best, seq, marked=m, slip=tried["slip"], start_later=-4, end_later=6)
    c.expect(sooner["source_in"] == tried["source_in"] - 4 * F and pieces("V1") == [(one, 0, 10), (two, 10, 102), (one, 102, 130)], f"its start four frames earlier ({pieces('V1')})")
    short = e.try_reading(best, seq, marked=m, slip=tried["slip"], start_later=82)
    c.expect(short["tried"] is False and pieces("V1") == [(one, 0, 10), (two, 10, 102), (one, 102, 130)], f"shorter than a frame: nothing changed ({short['dur'] // F})")
    e.commit()
    c.expect(steps()[n:] == ["Try 36A-2"] and pieces("V1") == [(one, 0, 10), (two, 10, 102), (one, 102, 130)], f"kept: one undo step ({steps()[n:]})")
    e.undo()
    c.expect(pieces("V1") == whole, "undone: the cut as it was")
    e.try_reading(best, seq, marked=m, what="picture", waveforms=False)
    c.expect(pieces("V1") == [(one, 0, 10), (two, 10, 92), (one, 92, 120)] and [p[0] for p in pieces("A1")] == [one, one], f"picture alone: the sound's own stretch out and room left ({pieces('A1')})")
    e.abort()
    c.expect(pieces("V1") == whole and len(steps()) == n and not e.status().preview.open, "dropped: the cut as it was, no undo step")
    refused("a take with none of the cut's tracks", "nothing to change", lambda: e.try_reading({"clip": 987654, "start": 0, "end": S}, seq, marked=m))
    refused("neither picture nor sound", "what is", lambda: e.try_reading(best, seq, what="sideways", marked=m))
    c.expect(not e.status().preview.open, "refused: no preview left open")

    # A take in a bin that is not read is looked in as the others are (37B-1: the scene's
    # own bin of takes is read for its line-up, and has 36A-2).
    e.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": [other]})
    e.set_marks(seq, 10 * F, 92 * F)
    found = lambda: [(r["name"], r["status"]) for r in e.find_readings(seq, scope="project")["readings"]]  # noqa: E731
    in_mind = lambda: other in {o["id"] for o in e.objects()}  # noqa: E731
    before = found()
    e.close_project()
    e.open_project(path)  # the bin made just now is held, so read: open once more
    e.close_project()
    e.open_project(path)
    unread = not in_mind()
    after = found()
    c.expect(unread and ("37B-1", "as written") in before and after == before and not in_mind(),
             f"readings in a take whose bin is not read: found as before, the bin still not read ({unread}, {after}, {in_mind()})")

SCENES_SCRIPT = """Title: The Quay

INT. QUAY - NIGHT #12#

JANE
You promised you'd be back by seven.

TOM
The ferry from the island was cancelled tonight.

EXT. STREET - DAY #40#

TOM
Nobody says this one.
"""


def scenes(c, e, dirpath):
    print("== Scenes in a cut")
    kept = {k: e.preferences(k).get(k) for k in ("scenes.absorb",)}
    for k in kept:
        e.set_preference(k, remove=True)
    try:
        scene_jobs(c, e, dirpath)
    finally:
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)


def scene_jobs(c, e, dirpath):
    import shutil
    library = fresh_library(LIBRARIES)
    media = ingested(e, library, [SOURCE], transcribe=False, faces=False)[0].media
    key = f"{library}#{media}"
    # The words of scene 12's first take, in the part of the file its piece plays.
    write_said(os.path.join(library, "transcripts", f"{media}.json"), "You promised you would be back by seven.", t0=100 * F / 705_600_000 + 0.2, each=0.2)
    path = os.path.join(dirpath, "scenes.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    seq = e.add_sequence("cut", (24000, 1001))
    for k, n in (("video", "V1"), ("audio", "A1"), ("audio", "A2"), ("audio", "A3"), ("audio", "A4"), ("audio", "A5")):
        e.add_track(seq, k, n)
    tid = {t["label"]: t["id"] for t in e.timeline(seq)["tracks"]}
    clips, at = {}, 0
    for i, (name, n) in enumerate((("12A-3", 48), ("30-2", 24), ("12B-1", 48), ("14-2", 48), ("14A-1", 48), ("15-5", 72), ("A20-2", 48), ("B20-1", 48))):
        clips[name] = e.add_clip(name, key)
        e.edit_source("overwrite", seq, clips[name], ["V1", "A1"], (100 + i * 120) * F, n * F, at * F)
        at += n
    # Scene 14's run-out: its sound on A2, 20 frames into scene 15; scene A20's own sound
    # on A2 and A3 at its start, where the run-out would land; the music on A4, locked.
    e.edit_source("overwrite", seq, clips["14A-1"], ["A1"], 900 * F, 36 * F, 200 * F, patch={"A1": tid["A2"]})
    e.edit_source("overwrite", seq, clips["A20-2"], ["A1"], 1000 * F, 12 * F, 288 * F, patch={"A1": tid["A2"]})
    e.edit_source("overwrite", seq, clips["A20-2"], ["A1"], 1100 * F, 42 * F, 288 * F, patch={"A1": tid["A3"]})
    music = e.add_clip("music", key)
    e.edit_source("overwrite", seq, music, ["A1"], 0, 300 * F, 0, patch={"A1": tid["A4"]})
    e.set_property(tid["A4"], "editbrain.locked", True)
    name_of = {v: k for k, v in clips.items()}

    def steps():
        return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

    def refused(what, words, fn):
        try:
            got = fn()
            c.expect(False, f"{what}: refused ({got})")
        except Exception as ex:  # noqa: BLE001
            c.expect(words in str(ex), f"{what}: refused, saying why ({ex})")

    def track(label):
        return next(t for t in e.timeline(seq)["tracks"] if t["label"] == label)

    def spans(label):
        return sorted((it["start"] // F, (it["start"] + it["dur"]) // F) for it in track(label)["items"])

    def v1_names():
        return [name_of.get(it["source"]["Clip"]["clip"]) for it in sorted(track("V1")["items"], key=lambda it: it["start"])]

    def names():
        return [g["name"] for g in e.scenes(seq)["groups"]]

    got = e.scenes(seq)
    gs = got["groups"]
    v1 = [en["id"] for en in got["entries"] if en["kind"] == "item"]
    c.expect([g["name"] for g in gs] == ["12", "14", "15", "A20", "B20"] and gs[0]["takes"] == 3 and gs[0]["borrowed"] == [v1[1]] and not gs[0]["by_hand"],
             f"scenes from the slates, 30's one shot taken into 12 and marked ({[(g['name'], g['takes'], g['borrowed']) for g in gs]})")
    c.expect([(u["group"], u["start"] // F, u["end"] // F) for u in got["units"]] == [(0, 0, 120), (1, 120, 216), (2, 216, 288), (3, 288, 336), (4, 336, 384)]
             and got["units"][0]["pieces"] == v1[:3] and [en["name"] for en in got["entries"]][:2] == ["12A-3", "30-2"],
             f"the cut laid out as units, each with its pieces ({[(u['group'], u['start'] // F, u['end'] // F) for u in got['units']]})")
    c.expect(got["suggestions"] == [[3, 4]], f"A20 and B20 suggested for joining, not joined ({got['suggestions']})")
    tabs = got["plan"]["tabs"]
    c.expect(len(tabs) == 1 and (tabs[0]["edge"], tabs[0]["state"], tabs[0]["unit"], tabs[0]["a"] // F, tabs[0]["b"] // F, tabs[0]["home"]) == ("out", "ok", 1, 216, 236, tid["A2"])
             and str(track("A4")["items"][0]["id"]) not in got["plan"]["items"],
             f"as it is: scene 14's sound runs 20 frames on, a run-out; the locked music in no unit ({tabs})")
    e.set_preference("scenes.absorb", 0)
    c.expect(names()[:3] == ["12", "30", "12"] and e.scenes(seq)["groups"][2]["key"] == "12#2", f"with 0 shots taken in, 30 is a scene of its own ({names()})")
    e.set_preference("scenes.absorb", remove=True)

    n = len(steps())
    e.keep_scene_shots("12", sequence=seq)
    c.expect(names()[:3] == ["12", "30", "12"] and steps()[n:] == ["Keep as their own scene"], f"the shot taken in kept as its own scene, one undo step ({names()}, {steps()[n:]})")
    e.undo()
    refused("a scene that took nothing in", "took in no other scene's shots", lambda: e.keep_scene_shots("14", sequence=seq))
    n = len(steps())
    e.join_scenes(["A20", "B20"], sequence=seq)
    g = e.scenes(seq)["groups"][-1]
    c.expect(g["name"] == "A20\u2013B20" and g["takes"] == 2 and g["by_hand"] and steps()[n:] == ["Join scenes A20 and B20"], f"joined: one scene A20–B20, one undo step ({g['name']}, {steps()[n:]})")
    e.undo()
    c.expect(names()[-2:] == ["A20", "B20"], "undone: apart again")
    n = len(steps())
    e.split_scene(v1[4], sequence=seq)
    c.expect(names()[1:3] == ["14", "14 (2)"] and steps()[n:] == ["Split scene 14"], f"split at its second piece: 14 and 14 (2) ({names()}, {steps()[n:]})")
    refused("split at a scene's first piece", "after the scene's first", lambda: e.split_scene(v1[3], sequence=seq))
    e.undo()
    n = len(steps())
    e.name_scene("Quay", scene="15", sequence=seq)
    c.expect(names()[2] == "Quay" and steps()[n:] == ["Rename scene 15"], f"renamed by hand ({names()}, {steps()[n:]})")
    e.name_scene("", scene="Quay", sequence=seq)
    c.expect(names()[2] == "15" and steps()[n:] == ["Rename scene 15", "Back to the slates"], f"back to what the slates say ({names()}, {steps()[n:]})")
    e.undo()
    e.undo()
    n = len(steps())
    e.name_scene("14", items=[v1[5]], sequence=seq)
    c.expect(names() == ["12", "14", "A20", "B20"] and e.scenes(seq)["groups"][1]["takes"] == 3 and steps()[n:] == ["Group as scene 14"], f"a piece grouped by hand into scene 14 ({names()}, {steps()[n:]})")
    e.undo()
    refused("no such scene", "no such scene", lambda: e.name_scene("x", scene="99", sequence=seq))

    print("== A scene moved")
    before, a2, music_at = v1_names(), spans("A2"), spans("A4")
    plan = e.scenes(seq, scene="14", to=2)
    cl = [t for t in plan["plan"]["tabs"] if t["state"] == "clash"]
    c.expect(plan["order"] == [0, 2, 1, 3, 4] and len(cl) == 1 and cl[0]["free"][:1] == [tid["A5"]] and cl[0]["free_labels"][:1] == ["A5"] and cl[0]["home_label"] == "A2" and cl[0]["scene"] == "14"
             and (cl[0]["a"] // F, cl[0]["b"] // F) == (288, 308),
             f"planned after scene 15: its run-out has no room on A2, A5 the nearest with room ({cl})")
    n = len(steps())
    got = e.move_scene(2, scene="14", sequence=seq)
    c.expect(got["moved"] is False and [(t["item"], t["edge"]) for t in got["ask"]] == [(cl[0]["item"], "out")] and v1_names() == before and len(steps()) == n,
             f"moved with no answer: asked, nothing changed ({got})")
    got = e.move_scene(2, scene="14", answers=[(cl[0]["item"], "out", "track", tid["A5"])], sequence=seq)
    c.expect(got["moved"] and got["label"] == "Move scene 14" and got["unit"] == 2 and steps()[n:] == ["Move scene 14"]
             and v1_names() == ["12A-3", "30-2", "12B-1", "15-5", "14-2", "14A-1", "A20-2", "B20-1"],
             f"answered: scene 14 after 15, one undo step ({v1_names()}, {steps()[n:]})")
    c.expect(spans("A5") == [(288, 308)] and (272, 288) in spans("A2") and (288, 300) in spans("A2") and spans("A4") == music_at,
             f"its run-out on A5 where the scene now ends, its sound up to there on A2, the locked music where it was ({spans('A5')}, {spans('A2')})")
    c.expect(spans("A1") == [(0, 48), (48, 72), (72, 120), (120, 192), (192, 240), (240, 288), (288, 336), (336, 384)], f"the sound under each take with it ({spans('A1')})")
    e.undo()
    c.expect(v1_names() == before and spans("A2") == a2 and not spans("A5"), "undone in one step: the cut as it was")
    e.move_scene(2, unit=1, answers=[(cl[0]["item"], "out", "straight")], sequence=seq)
    c.expect((272, 288) in spans("A2") and (288, 308) not in spans("A2") and not spans("A5"), f"a straight cut: the run-out ends at the scene's edge ({spans('A2')})")
    e.undo()
    tracks = len(e.timeline(seq)["tracks"])
    e.move_scene(2, unit=1, answers=[(cl[0]["item"], "out", "new")], sequence=seq)
    tl = e.timeline(seq)
    new = [t for t in tl["tracks"] if t["id"] not in tid.values()]
    c.expect(len(tl["tracks"]) == tracks + 1 and new and new[0]["kind"] == "Audio" and [(it["start"] // F, (it["start"] + it["dur"]) // F) for it in new[0]["items"]] == [(288, 308)],
             f"a new track: added, the run-out on it ({[t['label'] for t in new]})")
    e.undo()
    c.expect(v1_names() == before and len(e.timeline(seq)["tracks"]) == tracks, "undone in one step, the new track with it")
    e.move_scene(2, unit=1, answers=[(cl[0]["item"], "out", "over")], sequence=seq)
    c.expect((272, 308) in spans("A2") and (288, 300) not in spans("A2") and not spans("A5"), f"over what is there: A20's own sound overwritten ({spans('A2')})")
    e.undo()
    refused("moved to where it is", "there in the cut already", lambda: e.move_scene(1, scene="14", sequence=seq))
    refused("an answer that is none", "an answer is", lambda: e.move_scene(2, scene="14", answers=[(cl[0]["item"], "out", "somewhere")], sequence=seq))

    print("== A scene cut out whole and moved")
    e.set_property(tid["A4"], "editbrain.locked", remove=True)
    n = len(steps())
    got = e.move_scene(scene="14", at=288 * F, sounds="point", sequence=seq)
    c.expect(got["moved"] and got["by"] == 72 * F and got["sounds"] == "point" and steps()[n:] == ["Move scene 14"]
             and v1_names() == ["12A-3", "30-2", "12B-1", "15-5", "14-2", "14A-1", "A20-2", "B20-1"]
             and [(x["label"], x["edge"], x["by"] // F, x["at"] // F, x["now"] // F) for x in got["cut"]] == [("A2", "out", 20, 216, 288), ("A4", "in", 120, 120, 192), ("A4", "out", 84, 216, 288)],
             f"cut through at its first and last picture and moved after scene 15, one undo step; the sound that ran on 20 frames and the music under it are cut there, and said "
             f"({[(x['label'], x['edge'], x['by'] // F) for x in got['cut']]})")
    c.expect((272, 288) in spans("A2") and (120, 140) in spans("A2"), f"its sound up to the scene's end went with it; what ran on stays where it was in the cut ({spans('A2')})")
    over = e.run_sounds_over(got["cut"], sequence=seq)
    c.expect(over == {"extended": [], "kept": ["A2", "A4", "A4"]} and (272, 288) in spans("A2") and steps()[n:] == ["Move scene 14"],
             f"let run over again: no room on their tracks there, left cut, and no undo step of nothing ({over})")
    e.undo()
    c.expect(v1_names() == before and spans("A2") == a2, "undone: the cut as it was")
    n = len(steps())
    got = e.move_scene(scene="14", at=0, sounds="extend", sequence=seq)
    c.expect(got["ran_over"] == {"extended": ["A2"], "kept": ["A4", "A4"]} and steps()[n:] == ["Move scene 14", "Let them run over again"] and v1_names()[:2] == ["14-2", "14A-1"] and (80, 116) in spans("A2"),
             f"moved to the start with its sounds let run over at once: the sound runs on 20 frames again, a step of its own ({got['ran_over']}, {spans('A2')})")
    e.undo()
    e.undo()
    refused("moved into itself", "not moved into itself", lambda: e.move_scene(scene="14", at=150 * F, sequence=seq))
    refused("moved to where it is", "there in the cut already", lambda: e.move_scene(scene="14", at=216 * F, sequence=seq))
    e.set_property(tid["A4"], "editbrain.locked", True)

    print("== The cut beside the script")
    c.expect(e.script_said(seq) == {"script": False, "track": 0, "scenes": []}, "with no script: said so")
    file = os.path.join(dirpath, "quay.fountain")
    with open(file, "w", encoding="utf-8") as f:
        f.write(SCENES_SCRIPT)
    e.load_script(path=file)
    said = e.script_said(seq)
    words = e.words(sequence=seq)
    lines = said["scenes"][0]["lines"] if said["scenes"] else []
    c.expect(said["script"] and [s["scene"] for s in said["scenes"]] == ["12"] and said["track"] == words["track"] == tid["A1"]
             and (said["scenes"][0]["start"], said["scenes"][0]["end"]) == (0, 120 * F),
             f"the cut's scenes the script has, each with its place in the cut ({[s['scene'] for s in said['scenes']]})")
    first = lines[0]["first"] if lines else None
    c.expect([(ln["who"], ln["said"]) for ln in lines] == [("JANE", True), ("TOM", False)] and first is not None and words["words"][first]["text"] == "You"
             and lines[0]["first_word"] == {"media": words["words"][first]["media"], "index": words["words"][first]["index"], "item": words["words"][first]["item"]}
             and lines[1]["first"] is None and lines[1]["first_word"] is None,
             f"a line said a little differently is said, where it starts in the cut; one not said is not ({lines})")


def super_tracks(c, e, dirpath):
    print("== Super tracks")
    key = "timeline.super_partial_cut"
    kept = e.preferences(key).get(key)
    e.set_preference(key, remove=True)
    try:
        super_track_jobs(c, e, dirpath)
    finally:
        e.set_preference(key, kept, remove=kept is None)


def super_track_jobs(c, e, dirpath):
    import shutil
    library = fresh_library(LIBRARIES)
    media = ingested(e, library, [SOURCE], transcribe=False, faces=False)[0].media
    path = os.path.join(dirpath, "super.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("cam", f"{library}#{media}")
    seq = e.add_sequence("cut", (24000, 1001))
    v1, a1 = e.add_track(seq, "video", "V1"), e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], 100 * F, 2400 * F, 0)
    e.add_edit([v1, a1], 1500 * F)
    e.add_edit([a1], 1000 * F)
    prop, partial = "editbrain.super_tracks", "timeline.super_partial_cut"

    def refused(what, words, fn):
        try:
            got = fn()
            c.expect(False, f"{what}: refused ({got})")
        except Exception as ex:  # noqa: BLE001
            c.expect(words in str(ex), f"{what}: refused, saying why ({ex})")

    def layout():
        return {t["label"]: [(round(i["start"] / F), round(i["dur"] / F)) for i in t["items"]] for t in e.timeline(seq)["tracks"]}

    def kept():
        return (e.timeline(seq, end=-1).get("props") or {}).get(prop)

    def off():
        return sorted(e.view(seq).get(seq, {}).get("timeline.tracks_off") or [])

    start = layout()
    c.expect(start == {"V1": [(0, 1500), (1500, 900)], "A1": [(0, 1000), (1000, 500), (1500, 900)]}, f"cut at 1500 on both tracks, at 1000 on A1 alone ({start})")
    none = e.super_tracks(seq)
    c.expect(none["groups"] == [] and none["lanes"] == [] and none["hidden"] == [], f"a sequence with no super tracks ({none})")
    refused("one track", "two or more tracks", lambda: e.make_super_track([v1], sequence=seq))
    refused("no super track there", "in no super track", lambda: e.dissolve_super_track(track=v1, sequence=seq))

    version = e.project()["version"]
    made = e.make_super_track([v1, a1], sequence=seq)
    group = made["id"]
    c.expect(kept() == [{"id": group, "name": "", "tracks": [v1, a1]}] and e.project()["version"] == version + 1 and made["label"] == "Super track of 2 tracks",
             f"made of V1 and A1: kept in the sequence's property, one undo step ({kept()})")
    got = e.super_tracks(seq)
    g, lane = got["groups"][0], got["lanes"][0] if got["lanes"] else {}
    c.expect(got["collapsed"] == [group] and got["hidden"] == [a1] and g["collapsed"] and g["label"] == "V1 A1"
             and (lane.get("group"), lane.get("lead"), lane.get("tracks"), lane.get("label")) == (group, v1, [v1, a1], "V1 A1"),
             f"collapsed for the asker: one lane where V1 was, A1 with no lane of its own, called by both ({got['hidden']}, {lane.get('tracks')})")
    c.expect(g["cuts"] == [[0, [v1, a1]], [1000 * F, [a1]], [1500 * F, [v1, a1]], [2400 * F, [v1, a1]]] and g["partial"] == [1000 * F],
             f"its cuts and the tracks that have each; the one at 1000 only A1 has ({[(at // F, ts) for at, ts in g['cuts']]}, {g['partial']})")
    tl = e.timeline(seq)
    pv, pa = ([i["id"] for i in next(t for t in tl["tracks"] if t["id"] == tid)["items"]] for tid in (v1, a1))
    c.expect([(a // F, b // F, t, i) for a, b, t, i in lane["segments"]] == [(0, 1000, v1, pv[0]), (1000, 1500, v1, pv[0]), (1500, 2400, v1, pv[1])],
             f"the lane as drawn: its top track's piece between each pair of its cuts ({[(a // F, b // F) for a, b, _, _ in lane['segments']]})")
    c.expect(lane["beside"][str(pv[0])] == pa[:2] and lane["beside"][str(pa[2])] == [pv[1]],
             f"V1's first piece takes what is beside it on A1 ({lane['beside'].get(str(pv[0]))})")
    same = {(x["track"], x["at"] // F): (x["out"], x["in"]) for x in lane["same"]}
    c.expect(same.get((v1, 1500)) == ([[a1, 1500 * F]], [[a1, 1500 * F]]) and (a1, 1000) not in same,
             f"the cut at 1500 on V1 takes A1's there; A1's own cut at 1000 has none beside it ({same.get((v1, 1500))})")

    print("== On the lane")
    first = e.set_track_selector(v1, sequence=seq)
    c.expect(sorted(first["off"]) == sorted([v1, a1]) == off() and first["tracks"] == [v1, a1], f"a selector turned off: the lane's go together ({first})")
    c.expect(e.set_track_selector(a1)["off"] == [] and off() == [], "turned on from its other track: both on")
    c.expect(sorted(e.set_track_selector(a1, on=False, sequence=seq)["off"]) == sorted([v1, a1]) and e.set_track_selector(v1, on=True, sequence=seq)["off"] == [], "off and on as said")
    def colors():
        return [(t.get("props") or {}).get("editbrain.color") for t in e.timeline(seq)["tracks"] if t["id"] in (v1, a1)]

    def made():
        return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

    was = made()
    got = e.set_track_color(a1, "#ffe000", sequence=seq)
    c.expect(got["tracks"] == [v1, a1] and colors() == ["#ffe000", "#ffe000"] and made()[len(was):] == ["Color the super track"],
             f"a track colored: the lane's take it together, one undo step ({got}, {colors()}, {made()[len(was):]})")
    c.expect(e.set_track_color(v1)["tracks"] == [v1, a1] and colors() == [None, None], f"the color taken off both ({colors()})")
    points = [(v1, 1500 * F, "out"), (a1, 1500 * F, "out")]
    version = e.project()["version"]
    r = e.trim(points, -600 * F, label="Trim", as_far_as_it_goes=True, lanes=True)
    c.expect(layout() == {"V1": [(0, 900), (900, 900)], "A1": [(0, 900), (900, 900)]} and r["by"] == -600 * F and e.project()["version"] == version + 1,
             f"the cut at 1500 trimmed 600 frames earlier, past A1's cut at 1000: 600 frames go from both tracks, A1's cut with them, one undo step ({layout()})")
    e.undo()
    c.expect(layout() == start, "undone, as it was")
    e.set_preference(partial, "stop")
    r = e.trim(points, -600 * F, label="Trim", as_far_as_it_goes=True, lanes=True)
    now = layout()
    went = 1500 - now["V1"][0][1]
    c.expect(0 < went <= 500 and now["V1"][0][1] == now["A1"][1][0] + now["A1"][1][1] and now["A1"][0] == (0, 1000) and r["by"] == -went * F,
             f"set to stop at it: the trim stops short of A1's cut, both tracks trimmed alike ({went} frames)")
    e.undo()
    e.set_preference(partial, remove=True)
    r = e.trim(points, -200 * F, label="Trim", as_far_as_it_goes=True, lanes=True)
    c.expect(layout() == {"V1": [(0, 1300), (1300, 900)], "A1": [(0, 1000), (1000, 300), (1300, 900)]}, f"a trim short of that cut is a trim like any other ({layout()})")
    e.undo()

    print("== Expanded, named, dissolved")
    got = e.collapse_super_track(track=v1, collapsed=False, sequence=seq)
    now = e.super_tracks(seq)
    c.expect(got["collapsed"] is False and now["hidden"] == [] and now["lanes"] == [] and not now["groups"][0]["collapsed"] and kept() is not None,
             f"expanded: each track has its lane, the super track still the sequence's ({now['hidden']})")
    r = e.trim(points, -600 * F, label="Trim", as_far_as_it_goes=True, lanes=True)
    c.expect(0 < 1500 - layout()["V1"][0][1] <= 500 and layout()["A1"][0] == (0, 1000), f"expanded, a trim past A1's cut stops at it: no lane is trimmed ({layout()})")
    e.undo()
    c.expect(e.collapse_super_track(track=a1, sequence=seq)["collapsed"] is True and e.super_tracks(seq)["hidden"] == [a1], "collapsed again from either of its tracks")
    version = e.project()["version"]
    e.name_super_track("Scene", track=v1, sequence=seq)
    c.expect(kept()[0]["name"] == "Scene" and e.super_tracks(seq)["lanes"][0]["label"] == "Scene" and e.project()["version"] == version + 1, f"named, one undo step ({kept()})")
    e.dissolve_super_track(group=group, sequence=seq)
    now = e.super_tracks(seq)
    c.expect(kept() is None and now["groups"] == [] and now["hidden"] == [] and now["collapsed"] == [] and layout() == start, f"dissolved: the property gone, the tracks as they were ({kept()})")
    e.undo()
    c.expect(kept() == [{"id": group, "name": "Scene", "tracks": [v1, a1]}], f"undone, it is the sequence's again ({kept()})")

    print("== By kind")
    v2, a2 = e.add_track(seq, "video", "V2"), e.add_track(seq, "audio", "A2")
    m1, m2 = e.add_track(seq, "audio", "Music"), e.add_track(seq, "audio", "MX 2")
    steps = [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]
    made = e.make_super_track(by_kind=True, sequence=seq)
    after = [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]
    c.expect([(m["name"], m["tracks"]) for m in made["made"]] == [("Picture", [v1, v2]), ("Dialogue", [a1, a2]), ("Music", [m1, m2])] and after[len(steps):] == ["Group the tracks"]
             and [(g["name"], g["tracks"]) for g in kept()] == [("Picture", [v1, v2]), ("Dialogue", [a1, a2]), ("Music", [m1, m2])],
             f"grouped as Picture, Dialogue and Music, one undo step; V1 and A1 left the super track they were in ({[(g['name'], g['tracks']) for g in kept()]})")
    all_on = e.make_super_track(sequence=seq, name="All", collapsed=False)
    c.expect(len(all_on["tracks"]) == 6 and [g["name"] for g in kept()] == ["All"] and e.super_tracks(seq)["lanes"] == [],
             f"with no tracks named: those whose selectors are on, top down; left expanded when asked ({all_on['tracks']})")


def dialogue(c, e, dirpath):
    print("== Dialogue")
    FL = 705_600_000
    library = fresh_library(LIBRARIES)
    media = ingested(e, library, [SOUND], transcribe=False, faces=False)[0].media
    key = f"{library}#{media}"
    said = "The road reopened this morning. Crews cleared the fallen trees and cars came through."
    words = [{"text": w, "start": round(1.0 + k * 0.5, 3), "end": round(1.4 + k * 0.5, 3), "p": 0.9} for k, w in enumerate(said.split())]
    os.makedirs(os.path.join(library, "transcripts"), exist_ok=True)
    with open(os.path.join(library, "transcripts", f"{media}.json"), "w", encoding="utf-8") as f:
        json.dump({"model": "check", "language": "en", "words": words, "sentences": [[0, 4], [5, 13]], "pauses": []}, f)
    fresh_project(e, os.path.join(dirpath, "dialogue.ebp"))
    clip = e.add_clip("take", key)
    seq = e.add_sequence("scene", (24000, 1001))
    a1 = e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["A1"], 0, 480 * F, 0)
    trees = words[9]
    at = round((trees["start"] + trees["end"]) / 2 * FL)
    new = "Crews cleared the fallen branches and cars came through."
    line = e.dialogue_line(seq, at, text=new)
    c.expect(line["text"] == "Crews cleared the fallen trees and cars came through." and (line["first"], line["last"]) == (5, 13) and line["track"] == a1
             and line["media"].endswith(f"#{media}") and os.path.isfile(line["path"]),
             f"the line at a moment: its sentence, its item's track, its file ({line['text']!r})")
    a, b = line["range"]
    c.expect(line["start"] % F == 0 and line["start"] == line["base"] + round(a * FL) and a <= words[5]["start"] and b >= words[13]["end"] and a > words[4]["end"],
             f"taken in out to whole frames, clear of the sentence before ({a:.3f} to {b:.3f} s)")
    p = line["plan"]
    c.expect(p["mode"] == "replace" and p["gone"] == [4, 5] and p["new"] == ["branches"] and p["span"] == [3, 6] and p["new_span"] == [3, 6],
             f"what a new wording changes: a word replaced, one either side taken from the take too ({p})")
    c.expect(e.dialogue_line(seq, at, text=line["text"])["plan"] is None and e.dialogue_line(seq, at, text=line["text"] + " At last.")["plan"]["mode"] == "extend_end",
             "its own words change nothing; words after it are added at the end")
    empty = e.add_sequence("empty", (24000, 1001))
    said_no = refusal(lambda: e.dialogue_line(empty, 0))
    c.expect("nothing in this sequence has been transcribed" in said_no, f"a sequence with no transcript says so ({said_no})")
    said_no = refusal(lambda: e.fix_line(seq, at, line["text"]))
    c.expect("the new words are the line's own" in said_no, f"a fix that changes nothing is refused ({said_no})")

    vs = e.voices()
    built = vs["built_in"][0]
    ref = built["accents"].get("english") or next(iter(built["accents"].values()))
    c.expect(len(vs["built_in"]) == 10 and os.path.isfile(ref) and vs["voices"] == [] and isinstance(vs["ready"], bool) and vs["why_not"] == "",
             f"voices: none of the project's yet, ten built in with their files ({len(vs['built_in'])})")
    job = e.keep_voice("Narrator", path=ref, kind="file", about="a built-in voice's reference", seconds=14.6)
    vclip = e.wait_dialogue(job, timeout=120)["clip"]
    mine = e.voices()["voices"]
    the_bin = next((o for o in e.objects(kinds="editbrain.bin") if o["props"].get("editbrain.name") == "Voices"), None)
    c.expect(len(mine) == 1 and mine[0]["clip"] == vclip and mine[0]["name"] == "Narrator" and mine[0]["kind"] == "file" and not mine[0]["consent"]
             and mine[0]["seconds"] == 14.6 and os.path.isfile(mine[0]["path"]) and e.object(vclip)["props"]["editbrain.name"] == "Voice: Narrator"
             and the_bin is not None and vclip in the_bin["props"]["editbrain.contents"],
             f"a voice kept with the project: a clip in the Voices bin, its file found, not agreed ({mine})")
    kept = [j for j in e.dialogue_jobs() if j["job"] == job]
    c.expect(kept and kept[0]["kind"] == "keep_voice" and kept[0]["state"] == "done" and kept[0]["result"] == {"clip": vclip} and not e.status().dialogue,
             f"its job listed, done ({kept and kept[0]['state']})")
    e.set_voice_consent(vclip, True)
    c.expect(e.voices()["voices"][0]["consent"], "its speaker's agreement recorded")
    e.undo()
    c.expect(not e.voices()["voices"][0]["consent"], "an undo step: undone, not agreed")
    said_no = [refusal(lambda: e.set_voice_consent(clip, True)), refusal(lambda: e.keep_voice("", path=ref)), refusal(lambda: e.keep_voice("x", path=os.path.join(dirpath, "none.wav"))),
               refusal(lambda: e.put_take_in(999999)), refusal(lambda: e.make_voice_over(seq, 0, " \n ", {"kind": "project", "clip": vclip})),
               refusal(lambda: e.make_voice_over(seq, 0, "Words.", {"kind": "take"}))]
    c.expect("isn't one of the project's voices" in said_no[0] and "needs a name" in said_no[1] and "isn't there" in said_no[2] and "no dialogue job" in said_no[3]
             and "no words in the script" in said_no[4] and "needs a voice" in said_no[5], f"what is refused ({said_no})")
    c.expect(e.cancel_dialogue() == 0, "nothing to stop: none stopped")

    # A piece of synthetic speech in that voice, as a voice-over leaves one: its clip says what made it.
    recipe = {"tool": "editbrain-speech", "engine": "chatterbox", "model": "chatterbox", "mode": "voice_over", "voice": {"kind": "project", "name": "Narrator", "clip": vclip},
              "text": ["One road in.", "One road out."], "sentences": [{"text": "One road in.", "start": 0.0, "end": 0.9}, {"text": "One road out.", "start": 1.2, "end": 2.1}],
              "seed": 1, "watermark": "none", "created": "2026-01-01T00:00:00+0000"}
    vo = e.add_clip("VO 1: One road in.", key, props={"synth.recipe": recipe})
    track = e.add_track(seq, "audio", "VO")
    e.edit_source("overwrite", seq, vo, ["A1"], 0, 48 * F, 600 * F, patch={"A1": track})
    sp = e.synthetic_speech(seq)
    row = sp["rows"][0] if sp["rows"] else {}
    c.expect(len(sp["rows"]) == 1 and row["what"] == "voice-over" and row["voice"] == "Narrator" and row["said"] == "One road in. One road out." and row["track"] == "VO"
             and (row["start"], row["end"]) == (600 * F, 648 * F) and not row["agreed"] and sp["unagreed"] == [{"clip": vo, "name": "VO 1: One road in.", "voice": "Narrator"}],
             f"the synthetic speech in the sequence listed, its voice not agreed to ({row})")
    listed = e.write_synthetic_speech(seq, os.path.join(dirpath, "speech"))
    text = open(listed["path"], encoding="utf-8", newline="").read() if os.path.exists(listed["path"]) else ""
    c.expect(row.get("in") == "00:00:25:00" and row.get("out") == "00:00:27:00" and listed["path"].endswith("speech.csv") and listed["rows"] == 1
             and text == "Track,In,Out,What,Voice,Agreed,Says,Replaced,Made by\r\nVO,00:00:25:00,00:00:27:00,voice-over,Narrator,no,One road in. One road out.,,chatterbox\r\n",
             f"the list written as a CSV file, its times as timecode ({text!r})")
    renders = len(e.status().renders)
    asked = e.render(seq, "WAV stereo")
    c.expect(isinstance(asked, dict) and asked["ask"] == "unagreed_voices" and asked["voices"] == sp["unagreed"] and asked["choices"] == ["go"]
             and "VO 1: One road in.: Narrator" in asked["text"] and asked["text"].endswith("Render anyway?") and len(e.status().renders) == renders,
             f"a render of it asks first, nothing queued ({asked if not isinstance(asked, dict) else asked['ask']})")
    out = os.path.join(dirpath, "dialogue.edl")
    if os.path.exists(out):
        os.remove(out)
    asked = e.export_interchange(seq, out)
    c.expect(asked.get("ask") == "unagreed_voices" and asked["text"].endswith("Send it anyway?") and not os.path.exists(out), f"an export of it asks first, nothing written ({asked.get('ask')})")
    said_no = refusal(lambda: e.render(seq, "WAV stereo", unagreed_voices="yes"))
    c.expect('"go" or empty' in said_no, f"a choice that is none of them is refused ({said_no})")
    job = e.render(seq, "WAV stereo", path=os.path.join(dirpath, "dialogue.wav"), unagreed_voices="go")
    c.expect(isinstance(job, int) and job > 0 and any(r.id == job for r in e.status().renders), "with the choice stated it renders")
    e.cancel_render(job)
    e.set_voice_consent(vclip, True)
    got = e.export_interchange(seq, out)
    c.expect(e.synthetic_speech(seq)["unagreed"] == [] and got.get("files") and os.path.exists(out), "once its speaker has agreed nothing is asked: the export is written")
    e.remove_voice(vclip)
    c.expect(e.voices()["voices"] == [] and e.object(vclip)["props"].get("voice.name") is None and e.project()["undo"] == "Remove a voice"
             and e.synthetic_speech(seq)["unagreed"] != [],
             "a voice taken off the project's voices: its clip left, one undo step, speech in it no longer agreed to")


def generation(c, e, dirpath):
    print("== Generated shots and stills")
    import subprocess

    import gen_stand_ins as GS
    FL = 705_600_000
    PREFS = ("gen.spend_limit_usd", "gen.spent", "gen.ask_offsite", "gen.took", "gen.making", "gen.local_min_gb")
    month = time.strftime("%Y-%m")
    made, small = os.path.join(dirpath, "service.mp4"), os.path.join(dirpath, "comfy.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1280x720:r=24:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", made], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=832x480:r=24:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", small], check=True)
    v, srv = GS.services(made)
    fake, csrv = GS.comfy(small)
    saved = {k: e.preferences(k).get(k) for k in PREFS}
    for k in PREFS:
        e.set_preference(k, remove=True)

    def props_of(clip):
        return e.object(clip)["props"]

    def spent():
        return float((e.preferences("gen.spent").get("gen.spent") or {}).get(month, 0))

    def done(r, secs=180):
        return e.wait_generate(r["job"], secs)
    try:
        n = e.refresh_generate_models()["workflows"]
        c.expect(n > 0 and e.generators(fresh=True)["services"], f"a service's model list read again by the worker, answered when it has ({n} workflows)")
        library = fresh_library(LIBRARIES)
        media = ingested(e, library, [SOURCE], transcribe=False, faces=False)[0].media
        fresh_project(e, os.path.join(dirpath, "generation.ebp"))
        cam = e.add_clip("cam", f"{library}#{media}")
        seq = e.add_sequence("Scene 12", (24000, 1001), size=(1280, 720))
        e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, cam, ["V1"], 0, 240 * F, 0)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(48)

        g = e.generators(fresh=True)
        names = [m["name"] for m in g["services"]]
        c.expect(g["local"]["ok"] and [m["name"] for m in g["local"]["models"]] == ["ltx23_t2v", "ltx23_i2v", "wan22_5b", "sdxl_still"]
                 and {"hf_kling3_turbo", "fal_veo31", "fal_kling3_pro"} <= set(names) and "fal_wan_vace_inside" not in names
                 and names == [m["name"] for m in sorted(g["services"], key=lambda m: (m["vendor"], m["title"].lower()))] and g["limit"] == 20 and g["spent"] == 0
                 and g["why_not"] == "" and g["why_not_service"] == "",
                 f"what can make shots: this machine's models best first, the services' by vendor then title, the month's limit ({len(names)} of services')")

        print("== A service's price, and what a make would do")
        q = e.quote_generate("hf_kling3_turbo", 4, prompt="a road")
        c.expect(q["usd"] == 0.5 and not q["over"] and q["limit"] == 20 and q["for"]["sequence"] == seq and q["body"]["duration"] == 4 and not v.submitted,
                 f"Higgsfield's estimate, for the record monitor's sequence, nothing sent ({q['usd']})")
        q = e.quote_generate("fal_veo31", 5, prompt="a road")
        c.expect(abs(q["usd"] - 0.6) < 1e-9 and q["body"]["duration"] == "6s", f"fal: $0.10 a second times the 6 s it makes ({q['usd']})")
        p = e.generate_plan("hf_kling3_turbo", "a road", seconds=4)
        c.expect(p["service"] and p["name"].startswith("Gen_") and p["for"]["name"] == "Scene 12" and p["asks"]["aspect_ratio"] == "16:9" and p["asks"]["resolution"] == "720p"
                 and p["missing"] == "" and p["offsite"] == "" and p["why_not"] == "" and p["video"] is None,
                 f"a shot from words: a shot id for its name, what the service is asked, nothing of the footage sent ({p['name']}, {p['asks']})")
        p = e.generate_plan("wan22_5b", "fog", seconds=2, from_frame=True)
        c.expect(not p["service"] and p["asks"] == {"width": 1280, "height": 704, "fps": 24} and p["about_s"] == 45 + 56 * 2 and p["name"] == "cam_Gen_v001"
                 and p["started_from"]["sequence"] == seq and p["started_from"]["frame"] == 48 and p["started_from"]["timecode"] == "00:00:02:00",
                 f"this machine's from the record monitor's frame: the model's own size, about how long, named after the shot there ({p['name']}, {p['asks']})")

        print("== The month's limit, and the price agreed")
        e.set_preference("gen.spend_limit_usd", 5)
        e.set_preference("gen.spent", {month: 4.8})
        j = done(e.generate("hf_kling3_turbo", "a road", seconds=4, agreed_usd=0.5))
        c.expect(j["state"] == "failed" and "$5 limit" in j["error"] and not v.submitted, f"past the limit: not sent ({j['error']})")
        c.expect(e.quote_generate("hf_kling3_turbo", 4)["over"].startswith("it costs $0.50 and $4.80"), "and the quote says so beforehand")
        e.set_preference("gen.spent", remove=True)
        j = done(e.generate("hf_kling3_turbo", "a road", seconds=4, agreed_usd=0.25))
        c.expect(j["state"] == "failed" and "more than the $0.25 agreed" in j["error"] and not v.submitted and spent() == 0, f"a price risen past the one agreed: not sent ({j['error']})")
        e.set_preference("gen.spend_limit_usd", remove=True)

        print("== A service makes a shot")
        r = e.generate("hf_kling3_turbo", "a forest road at dusk", seconds=2, agreed_usd=0.5)
        going = [x for x in e.status().generating if x.job == r["job"]]
        c.expect(r["name"].startswith("Gen_") and going and going[0].service and going[0].name == r["name"] and not e.preferences("gen.making").get("gen.making"),
                 f"answered at once with its job and name; status says it is being made; editing does not wait ({r})")
        j = done(r)
        p = props_of(j["clip"]) if j["clip"] else {}
        c.expect(j["state"] == "made" and j["usd"] == 0.5 and p.get("editbrain.name") == r["name"] and "forest" not in r["name"] and p.get("gen.workflow") == "hf_kling3_turbo"
                 and p.get("gen.prompt") == "a forest road at dusk" and p.get("gen.cost_usd") == 0.5 and p.get("gen.where") == "elsewhere" and p.get("gen.service") == "higgsfield"
                 and p.get("gen.recipe", {}).get("request_id") and p["gen.recipe"]["for_sequence"]["sequence"] == seq and p.get("gen.asked", {}).get("seconds") == 2,
                 f"made: its clip named by a shot id, keeping service, model, prompt, cost and its whole recipe ({j['state']}: {j['error']})")
        gen_bin = [o for o in e.objects(kinds=("editbrain.bin",)) if o["props"].get("editbrain.name") == "Generated"]
        info = (e.clips([j["clip"]]) or [{}])[0] if j["clip"] else {}
        c.expect(gen_bin and j["clip"] in gen_bin[0]["props"].get("editbrain.contents", []) and info.get("length") == 48 * F and (info.get("width"), info.get("height")) == (1280, 720)
                 and j["format"] == "1280x720 at 24 fps made, 1280x720 at 23.976 fps delivered (retimed)",
                 f"in the Generated bin, delivered at the sequence's size and rate and trimmed to the 2 s asked ({j['format']})")
        sub = v.submitted[-1]
        c.expect(sub["endpoint"] == "kling-video/v3.0-turbo/text-to-video" and sub["body"] == {"prompt": "a forest road at dusk", "duration": 3, "aspect_ratio": "16:9", "resolution": "720p"}
                 and spent() == 0.5 and not j["kept"],
                 f"the service was sent its fields and nothing more; the month's spending is up by the price; no working folder is kept ({sub['body']})")

        print("== From a frame: asked before footage goes")
        fr = "hf:kling-video/v2.6/pro/image-to-video"
        n0 = len(v.submitted)
        r = e.generate(fr, "push in slowly", seconds=5, agreed_usd=0.5)
        c.expect(r.get("ask") == "offsite" and "the record monitor's frame, a picture from your footage to Higgsfield, outside this machine" in r["text"]
                 and set(r["choices"]) == {"send", "always"} and len(v.submitted) == n0 and not v.uploads, f"asked first, nothing sent ({r.get('ask')})")
        j = done(e.generate(fr, "push in slowly", seconds=5, agreed_usd=0.5, offsite="send"))
        up = v.uploads.get("f1")
        p = props_of(j["clip"]) if j["clip"] else {}
        st_ = p.get("gen.started_from") or {}
        c.expect(j["state"] == "made" and up and up[1] == "image/png" and not up[3] and v.submitted[-1]["body"].get("image_url", "").endswith("/public/f1") and j["name"] == "cam_Gen_v001",
                 f"with the choice stated: the record monitor's frame uploaded (never our key with it), the shot named after the shot it came from ({j['name']}: {j['error']})")
        anns = [x for x in e.project(annotations_of=[j["clip"]]).get("annotations") or [] if x["kind"] == "editbrain.image"] if j["clip"] else []
        kept = e.file(int(st_["file"]))[1] if st_.get("file") else b""
        c.expect(st_.get("sequence") == seq and st_.get("frame") == 48 and st_.get("timecode") == "00:00:02:00" and kept == up[0] and anns
                 and anns[0]["props"].get("editbrain.name") == "Started from: Scene 12, 00:00:02:00" and anns[0]["props"].get("editbrain.file") == st_.get("file"),
                 f"the frame it started from kept with its clip, and where it came from ({ {k: st_.get(k) for k in ('name', 'timecode')} })")
        rec = e.generated(j["clip"])
        c.expect(rec["model"] == fr and rec["prompt"] == "push in slowly" and rec["from_frame"] and rec["start_frame_file"] == st_.get("file") and rec["started_from"]["frame"] == 48
                 and e.generated(cam) is None, "what made it, as a make takes it; a clip nothing made says none")
        c.expect(rec["title"] == "cam_Gen" and rec["name"] == "cam_Gen_v001" and rec["made_with"] and rec["made_with"] != rec["title"],
                 f"its title is its name without the version, not the model's name ({rec['title']!r}, made with {rec['made_with']!r})")
        e.seek_frame(10)
        j2 = done(e.generate(fr, rec["prompt"], seconds=5, agreed_usd=0.5, offsite="send", start_frame_file=rec["start_frame_file"], started_from=rec["started_from"]))
        c.expect(j2["state"] == "made" and v.uploads.get("f2", (b"",))[0] == kept and j2["name"] == "cam_Gen_v002",
                 f"made again from the kept frame, not the record monitor's now; versioned up ({j2['name']}: {j2['error']})")

        print("== A piece of the cut sent, and the shot cut in")
        ref = "hf:bytedance/seedance-2.0/reference-to-video"
        said = refusal(lambda: e.generate(ref, "a plane flies in", seconds=4, agreed_usd=0.5, video_where="record", offsite="send"))
        c.expect("mark in and out on the record monitor" in said, f"no marks: refused, saying what to mark ({said})")
        e.set_marks(seq, mark_in=int(0.5 * FL), mark_out=int(1.0 * FL))
        p = e.generate_plan(ref, "a plane flies in", video_where="record")
        c.expect("0.5 s" in p["missing"] and "mark a longer piece" in p["missing"], f"a piece too short for the model: said ({p['missing']})")
        e.set_marks(seq, mark_in=int(0.5 * FL), mark_out=int(3.5 * FL))
        e.seek_frame(120)
        j = done(e.generate(ref, "a plane flies in", seconds=4, agreed_usd=0.5, video_where="record", offsite="send", cut_in=True, title="Big bang"), 300)
        up = v.uploads.get("f3")
        sent = os.path.join(dirpath, "sent.mp4")
        with open(sent, "wb") as f:
            f.write(up[0] if up else b"")
        kinds = sorted({x["codec_type"] for x in json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", sent], capture_output=True, text=True).stdout or "{}").get("streams", [])})
        p = props_of(j["clip"]) if j["clip"] else {}
        vf = p.get("gen.video_from") or {}
        c.expect(j["state"] == "made" and up and up[1] == "video/mp4" and kinds == ["video"] and vf.get("sequence") == seq and abs(vf.get("in_s", 0) - 0.5) < 0.01 and abs(vf.get("dur_s", 0) - 3.0) < 0.01
                 and j["name"] == "Big bang", f"the marked piece rendered and sent with picture only; where it came from kept; named by its title ({j['error']}; {kinds}; {vf})")
        v2 = next((tr for tr in e.timeline(seq)["tracks"] if tr.get("name") == "V2"), None)
        at = 120 * F
        c.expect(j["cut"] == "cut in at the playhead on V2" and v2 and [it["start"] for it in v2["items"]] == [at] and e.project()["undo"] == "Cut in the made shot",
                 f"cut in at the record playhead on V2, made for it ({j['cut']})")
        e.undo()
        c.expect(not any(tr.get("name") == "V2" for tr in e.timeline(seq)["tracks"]) and e.object(j["clip"])["props"].get("gen.workflow") == ref,
                 "one undo takes the cut-in out, track and all; the clip stays in its bin")
        j = done(e.generate(ref, "again", seconds=4, agreed_usd=0.5, video_where="record", offsite="send", title="Big bang"), 300)
        c.expect(j["name"] == "Big bang_v002", f"a title taken is versioned up ({j['name']})")
        e.set_marks(seq, clear_in=True, clear_out=True)

        print("== Stopped while the service has it queued")
        before = spent()
        v.steps, v.cancel_until = 500, 10 ** 9
        r = e.generate("hf_kling3_turbo", "something", seconds=3, agreed_usd=0.5)
        t0 = time.time()
        while time.time() - t0 < 20 and not any(x.stage == "queued" for x in e.status().generating):
            time.sleep(0.05)
        told = e.cancel_generate(r["job"])
        j = done(r, 60)
        v.steps, v.cancel_until = 2, 1
        c.expect(told == 1 and j["state"] == "failed" and "canceled (not charged)" in j["error"] and v.cancelled and spent() == before,
                 f"canceled at the service, not charged, nothing spent ({j['error']})")
        v.ending = "nsfw"
        j = done(e.generate("hf_kling3_turbo", "something", seconds=3, agreed_usd=0.5), 60)
        v.ending = "completed"
        c.expect(j["state"] == "failed" and "moderation" in j["error"] and spent() == before, f"refused by the service's moderation: said, nothing spent ({j['error']})")

        print("== Made on this machine: editing waits")
        e2 = Engine()
        fake.on_stopped = lambda: bool(e2.preferences("gen.making").get("gen.making"))
        fake.hold = True
        e.seek_frame(24)
        r = e.generate("wan22_5b", "a forest road in fog", seconds=2, seed=7, cut_in=True, by="the check")
        m = e.preferences("gen.making").get("gen.making") or {}
        c.expect(m.get("label") == r["name"] and m.get("workflow") == "wan22_5b" and m.get("by") == "the check" and m.get("id") == r["job"] and m.get("about_s") == 45 + 56 * 2,
                 f"gen.making says what is made, from the start ({m})")
        said = refusal(lambda: e.generate("sdxl_still", "a lake"))
        c.expect("one at a time" in said, f"a second one here meanwhile is refused ({said})")
        t0 = time.time()
        while time.time() - t0 < 20 and not fake.prompts:
            time.sleep(0.05)
        e.set_monitor("record")
        e.play()
        t0 = time.time()
        while time.time() - t0 < 5 and any(mm.playing for mm in e.status().monitors):
            time.sleep(0.05)
        c.expect(not any(mm.playing for mm in e.status().monitors), "playback started meanwhile is stopped again")
        fake.hold = False
        j = done(r)
        p = props_of(j["clip"]) if j["clip"] else {}
        sent = fake.prompts.get("p1", {})
        c.expect(j["state"] == "made" and j["usd"] is None and not j["service"] and p.get("gen.service") == "comfyui" and p.get("gen.where") == "local" and p.get("gen.seed") == 7
                 and p.get("gen.prompt") == "a forest road in fog" and p.get("gen.recipe", {}).get("api_workflow", {}).get("6", {}).get("inputs", {}).get("text") == "a forest road in fog"
                 and "gen.cost_usd" not in p and sent.get("3", {}).get("inputs", {}).get("seed") == 7 and (sent["55"]["inputs"]["width"], sent["55"]["inputs"]["height"]) == (1280, 704),
                 f"made by ComfyUI: the workflow sent with the prompt, the seed and the model's own size; the clip keeps it whole ({j['state']}: {j['error']})")
        c.expect(j["format"] == "832x480 at 24 fps made, 1280x720 at 23.976 fps delivered (retimed)" and fake.stopped == [True] and not e.preferences("gen.making").get("gen.making")
                 and j["cut"] == "cut in at the playhead on V2", f"delivered in the sequence's format; ComfyUI stopped while editing still waited; then editing goes on, the shot cut in ({j['format']}, {fake.stopped})")

        print("== Stop making")
        fake.hold = True
        fake.stopped.clear()
        r = e.generate("wan22_5b", "another", seconds=2)
        t0 = time.time()
        while time.time() - t0 < 20 and len(fake.prompts) < 2:
            time.sleep(0.05)
        e.cancel_generate(r["job"])
        j = done(r, 60)
        fake.hold = False
        c.expect(j["state"] == "failed" and "canceled" in j["error"] and fake.stopped == [True] and not e.preferences("gen.making").get("gen.making") and not e.status().generating,
                 f"the make ends, ComfyUI stopped, editing goes on ({j['error']})")
        fake.fail = "Allocation on device"
        j = done(e.generate("wan22_5b", "x", seconds=2), 60)
        fake.fail = None
        c.expect(j["state"] == "failed" and "Allocation on device" in j["error"] and "KSampler" in j["error"], f"a run that fails says ComfyUI's own words ({j['error']})")

        print("== The jobs, and the AI policy")
        jobs = e.generate_jobs()
        c.expect([x["job"] for x in jobs] == sorted((x["job"] for x in jobs), reverse=True) and jobs[0]["request"]["model"] == "wan22_5b" and jobs[0]["request"]["prompt"] == "x"
                 and {x["state"] for x in jobs} == {"made", "failed"} and "no generation job" in refusal(lambda: e.generate_jobs(9999)),
                 f"this session's makes, newest first, each with what was asked ({len(jobs)})")
        c.expect("no model nothing" in refusal(lambda: e.generate("nothing", "x")) and "say what to make" in refusal(lambda: e.generate("wan22_5b", ""))
                 and "doesn't start from a frame" in refusal(lambda: e.generate("sdxl_still", "x", from_frame=True)), "refused: a model there is none of, no words, a frame for a model that takes none")
        n0 = len(v.submitted)
        e.set_ai_policy(level="local")
        said = refusal(lambda: e.generate("hf_kling3_turbo", "a road", agreed_usd=0.5)), refusal(lambda: e.quote_generate("hf_kling3_turbo", 4))
        c.expect(all("uses a service" in s for s in said) and e.generators()["why_not_service"] and not e.generators()["why_not"] and len(v.submitted) == n0,
                 f"a production that keeps AI to this machine: a service's make and its price refused ({said[0][:60]})")
        e.set_ai_policy(level="none")
        said = refusal(lambda: e.generate("wan22_5b", "a road"))
        c.expect("no AI" in said and "no AI" in e.generate_plan("wan22_5b", "a road")["why_not"] and len(fake.prompts) == 3, f"a production with no AI: this machine's refused too ({said[:60]})")
        e.set_ai_policy(level="services")
    finally:
        try:
            e.cancel_generate()
            e.set_ai_policy(level="services")
        except Exception:  # noqa: BLE001
            pass
        for k, val in saved.items():
            e.set_preference(k, val) if val is not None else e.set_preference(k, remove=True)
        srv.shutdown()
        srv.server_close()
        csrv.shutdown()
        csrv.server_close()


def titles(c, e, dirpath):
    print("== The Titler: presets, titles and their files, scripts, Render roll")
    import subprocess
    SEC = 705_600_000

    def doc_of(clip):
        return e.object(clip)["props"].get("editbrain.titler")

    def ref_of(clip):
        return e.object(clip)["props"].get("editbrain.titler_file")

    def read(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def text(doc):
        return next(l for l in doc["layers"] if l.get("type") == "text")

    # Presets.
    ps = e.title_presets()
    names = [p["name"] for p in ps]
    c.expect(len([p for p in ps if not p["saved"]]) == 13 and names[0] == "lower_third_bar" and [f["key"] for f in ps[0]["fields"]] == ["name", "role", "accent", "speed"]
             and ps[0]["group"] == "Lower thirds" and {"end_credits", "news_ticker", "trailer_card"} <= set(names),
             f"the built-in presets listed, each with its fields in order ({len(names)})")
    d = e.title_preset("lower_third_bar", {"name": "Dr Ana Ruiz", "accent": "#00a676", "speed": 40})
    ly = {l["id"]: l for l in d["layers"]}
    c.expect(ly["name"]["content"] == "Dr Ana Ruiz" and ly["bar"]["fill"] == "#00a676" and ly["bar"]["keyframes"]["transform.scale"][-1]["t"] == 24 and e.titler("check", d)["ok"],
             "a preset's document with its fields filled: the name, the bar's color, twice as slow")
    again = e.titler("fill", d, values={"role": "Surgeon"})
    c.expect({l["id"]: l for l in again["layers"]}["role"]["content"] == "Surgeon" and {l["id"]: l for l in again["layers"]}["name"]["content"] == "Dr Ana Ruiz",
             "a field of a title made from one filled later, the rest as it was")
    c.expect("a color like" in refusal(lambda: e.titler("fill", d, values={"accent": "blue"})) and "no field" in refusal(lambda: e.titler("fill", d, values={"nope": 1}))
             and "lower_third_bar" in refusal(lambda: e.title_preset("nope")), "a color that is none, a field and a preset there are none of: refused, saying which there are")
    roll = e.title_preset("end_credits", {"credits": "# Cast\nMara | Lena Holt\n\nThanks"})
    c.expect(len(roll["layers"][0]["children"]) == 4, f"credits made into the roll's lines ({len(roll['layers'][0]['children'])})")
    csv = os.path.join(dirpath, "credits.csv")
    with open(csv, "w", encoding="utf-8") as f:
        f.write('Director,"Park, Jo"\n\n# Crew\nEditor,Robin Kay,Sam\n')
    c.expect(e.credits_from_file(csv) == "Director | Park, Jo\n\n# Crew\nEditor | Robin Kay, Sam", f"credits read from a CSV file ({e.credits_from_file(csv)!r})")
    kept = e.save_title_preset("Alone: Ana", doc=d)
    try:
        listed = [p for p in e.title_presets() if p["name"] == kept["name"]]
        c.expect(kept["name"] == "saved:Alone- Ana" and os.path.exists(kept["path"]) and listed and listed[0]["saved"] and listed[0]["group"] == "Saved"
                 and e.title_preset(kept["name"])["layers"][1]["content"] == "Dr Ana Ruiz", f"a title saved as a preset: its name made fit for a file, listed, and it makes the same title ({kept['name']})")
        c.expect("built-in" in refusal(lambda: e.remove_title_preset("lower_third_bar")), "a built-in preset is not removed")
        e.remove_title_preset(kept["name"])
        c.expect(not os.path.exists(kept["path"]) and kept["name"] not in [p["name"] for p in e.title_presets()], "the saved preset removed")
    finally:
        if os.path.exists(kept["path"]):
            os.remove(kept["path"])

    # A title made: before the project has media anywhere it has no file.
    fresh_project(e, os.path.join(dirpath, "titles.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "titles", "editbrain.contents": []})
    was = labels(e)
    r = e.make_title("Opening", content="THE LONG WAY HOME", bin=the_bin)
    first = r["clip"]
    c.expect(r["file"] is None and not r["cut"] and text(doc_of(first))["content"] == "THE LONG WAY HOME" and e.object(the_bin)["props"]["editbrain.contents"] == [first]
             and labels(e)[len(was):] == ["New title Opening"] and ref_of(first) is None,
             f"a title of one line made in its bin, one undo step; no library yet, so no file ({labels(e)[len(was):]})")
    e.begin("x")
    c.expect("not inside a transaction" in refusal(lambda: e.make_title("In a transaction")), "refused inside a transaction")
    e.abort()
    e.undo()
    c.expect(e.object(the_bin)["props"]["editbrain.contents"] == [] and not [o for o in e.objects(kinds="editbrain.clip")], "undone: the clip and its place in the bin gone together")
    c.expect(e.make_title()["name"] == "Title 1" and e.make_title()["name"] == "Title 2", "with no name: Title 1, then Title 2")

    # With media in a library, a title has its file there.
    library = fresh_library(LIBRARIES)
    media = ingested(e, library, [SOURCE], transcribe=False, faces=False)[0].media
    cam = e.add_clip("cam", f"{library}#{media}")
    seq = e.add_sequence("Scene 1", (24, 1), size=(480, 270))
    v1 = e.add_track(seq, "video", "V1")
    e.edit_source("overwrite", seq, cam, ["V1"], 0, 10 * SEC, 0)
    e.set_monitor("record")
    e.play_sequence(seq, size=(480, 270))
    e.pause()
    e.seek_frame(24)
    was = labels(e)
    r = e.make_title(preset="lower_third_bar", values={"name": "Dr Ana Ruiz"}, bin=the_bin, cut_in=True)
    lower = r["clip"]
    tl = e.timeline(seq)["tracks"]
    v2 = next((t for t in tl if t["name"] == "V2"), None)
    c.expect(r["name"] == "Name and role on a bar" and r["cut"] and v2 and [(i["start"], i["dur"]) for i in v2["items"]] == [(SEC, 119 * SEC // 24)] and labels(e)[len(was):] == ["New title Name and role on a bar"],
             f"made from a preset and cut in at the record playhead for its length in whole frames, on a track added above the picture, all one undo step ({labels(e)[len(was):]}, {v2 and v2['items']})")
    ref, fpath = ref_of(lower), r["file"]
    c.expect(ref and ref["path"] == "titles/Name and role on a bar.ebtitle" and fpath and os.path.dirname(fpath) == os.path.join(library, "media", "titles") and read(fpath) == doc_of(lower)
             and open(fpath, encoding="utf-8").read().startswith("{\n  "), f"its own file in the library's titles folder, readable ({ref}, {fpath})")
    e.seek_frame(48)
    other = e.make_title("Second", cut_in=True)
    tl = e.timeline(seq)["tracks"]
    c.expect(other["cut"] and sorted(t["name"] for t in tl) == ["V1", "V2", "V3"] and len(next(t for t in tl if t["name"] == "V3")["items"]) == 1,
             "another over it goes on the next track up, added: nothing of the first is written over")
    e.seek_frame(200)
    one = e.cut_title_in(other["clip"])
    c.expect(one["track"] == v2["id"] and one["at"] == 200 * SEC // 24, "a title cut in by itself goes on the lowest picture track above the first that is free there")

    # Kept as it is edited; its file follows, and an undo.
    doc = doc_of(lower)
    {l["id"]: l for l in doc["layers"]}["name"]["content"] = "Written to its file"
    was = labels(e)
    how = e.keep_title(lower, doc)
    c.expect(how == "written" and read(fpath) == doc_of(lower) == doc and len(labels(e)) == len(was) + 1, f"an edit kept: the clip's document set, one undo step, and written to the file ({how})")
    c.expect(e.keep_title(lower, doc) == "same" and len(labels(e)) == len(was) + 1, "kept again with nothing changed: no step, the file as it is")
    e.undo()
    t0 = time.time()
    while time.time() - t0 < 10 and "Written to its file" in open(fpath, encoding="utf-8").read():
        time.sleep(0.02)
    c.expect("Written to its file" not in open(fpath, encoding="utf-8").read() and read(fpath) == doc_of(lower), "undone: the file follows the clip by itself, nothing asked")
    e.redo()
    t0 = time.time()
    while time.time() - t0 < 10 and "Written to its file" not in open(fpath, encoding="utf-8").read():
        time.sleep(0.02)
    c.expect(read(fpath) == doc_of(lower) == doc, "done again: the file follows again")
    e.undo()
    t0 = time.time()
    while time.time() - t0 < 10 and "Written to its file" in open(fpath, encoding="utf-8").read():
        time.sleep(0.02)
    got = e.sync_title_files([lower, cam, first])
    c.expect(got == {"same": 1} and read(fpath) == doc_of(lower), f"brought together after: they say the same; clips that are no titles passed over ({got})")
    # Changed elsewhere (another project, a text editor): taken in.
    outside = read(fpath)
    {l["id"]: l for l in outside["layers"]}["name"]["content"] = "Changed elsewhere"
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(outside, f)
    was = labels(e)
    got = e.sync_title_files([lower])
    c.expect(got == {"taken": 1} and doc_of(lower) == outside and len(labels(e)) == len(was) + 1, f"a file changed elsewhere is taken into its clip, one undo step ({got})")
    c.expect(e.sync_title_files([lower]) == {"same": 1}, "and then they say the same")
    # Changed in both places: this project's kept, the other's saved beside it.
    here = doc_of(lower)
    {l["id"]: l for l in here["layers"]}["name"]["content"] = "Changed here"
    e.set_property(lower, "editbrain.titler", here)
    there = json.loads(json.dumps(outside))
    {l["id"]: l for l in there["layers"]}["name"]["content"] = "Changed there"
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(there, f)
    got = e.sync_title_files([lower])
    beside = os.path.join(os.path.dirname(fpath), "Name and role on a bar (changed elsewhere).ebtitle")
    c.expect(got == {"both": 1} and doc_of(lower) == here and read(fpath) == here and os.path.exists(beside) and read(beside) == there,
             f"changed in both places: kept here, the other saved beside it ({got})")
    # A title from before files is given one.
    old = e.add_title("From before", {"text": ""}, props={"editbrain.titler": doc_of(lower)})
    got = e.sync_title_files([old])
    c.expect(got == {"attached": 1} and (ref_of(old) or {}).get("path") == "titles/From before.ebtitle", f"a title with no file is given one ({got}, {ref_of(old)})")

    # Title files listed, brought in and removed.
    listed = e.title_files()
    by_path = {f["path"]: f for f in listed["files"]}
    c.expect(set(by_path) >= {ref["path"], "titles/Name and role on a bar (changed elsewhere).ebtitle", "titles/From before.ebtitle", "titles/Second.ebtitle"}
             and by_path[ref["path"]]["clips"] == [lower] and by_path["titles/Name and role on a bar (changed elsewhere).ebtitle"]["clips"] == []
             and by_path[ref["path"]]["file"] == fpath, f"the library's title files listed, each with the clips kept in it ({sorted(by_path)})")
    same = e.import_title_file(fpath, bin=the_bin)
    c.expect(ref_of(same["clip"]) == ref and doc_of(same["clip"]) == here and same["clip"] in e.object(the_bin)["props"]["editbrain.contents"],
             "a title file brought in from the library: a clip pointing at the same file, in the bin")
    scripted = json.loads(json.dumps(there))
    wave = dict(e.titler("script_examples")["text"])["Wave"]
    {l["id"]: l for l in scripted["layers"]}["name"]["animators"] = [{"name": "Wave", "unit": "chars", "script": {"code": wave}}]
    ext = os.path.join(dirpath, "handed over.ebtitle")
    with open(ext, "w", encoding="utf-8") as f:
        json.dump(scripted, f)
    was = labels(e)
    came = e.import_title_file(ext)
    cdoc = doc_of(came["clip"])
    c.expect(came["name"] == "handed over" and came["file"] == os.path.join(os.path.dirname(fpath), "handed over.ebtitle") and os.path.exists(came["file"]) and os.path.exists(ext)
             and labels(e)[len(was):] == ["New title handed over"], f"one from elsewhere: copied into the library's titles, one undo step ({came['file']})")
    c.expect({k: e.titler("scripts", cdoc)[k] for k in ("has", "held")} == {"has": True, "held": 1} and not {l["id"]: l for l in cdoc["layers"]}["name"]["animators"][0].get("baked"),
             "its script held as from elsewhere: not run")
    c.expect("not a title file" in refusal(lambda: e.import_title_file(csv)), "a file that is no title: refused")
    f0 = by_path[ref["path"]]
    c.expect("kept in it" in refusal(lambda: e.remove_title_file(f0["library"], f0["part"], f0["path"])) and os.path.exists(fpath), "a file a title of the project is kept in is not removed")
    fb = by_path["titles/Name and role on a bar (changed elsewhere).ebtitle"]
    e.remove_title_file(fb["library"], fb["part"], fb["path"])
    c.expect(not os.path.exists(beside) and fb["path"] not in [f["path"] for f in e.title_files()["files"]], "one no title is kept in: removed, to the trash")

    # Scripts.
    ex = e.titler("script_examples")
    c.expect({n for n, _ in ex["text"]} >= {"Wave", "Drop in"} and {n for n, _ in ex["title"]} >= {"Gentle drift"}, "the script examples")
    base = {"layers": [{"type": "text", "id": "t", "content": "Hello there", "style": {"size": 0.1}, "fill": "#ffffff", "transform": {"position": [0, 0]}}]}
    sd = json.loads(json.dumps(base))
    sd["layers"][0]["animators"] = [{"name": "Wave", "unit": "chars", "script": {"code": wave}}]
    sd["script"] = {"code": dict(ex["title"])["Gentle drift"]}
    ran = e.run_title_scripts(sd, length=48)
    an = ran["doc"]["layers"][0]["animators"][0]
    c.expect(ran["ran"] == 2 and not ran["errors"] and an["baked"]["unit"] == "chars" and len(an["baked"]["values"]["position"]) == 48 and ran["doc"]["script"]["baked"]["layers"]["t"]
             and e.titler("render", ran["doc"], width=480, height=270, frame=2)[1] != e.titler("render", ran["doc"], width=480, height=270, frame=14)[1],
             f"a text script and a title script run over the frames asked, what they worked out kept in the document, and it moves ({ran['ran']}, {ran['errors']})")
    c.expect(e.run_title_scripts(ran["doc"], length=48)["ran"] == 0 and e.run_title_scripts(ran["doc"], length=60)["ran"] == 2 and e.run_title_scripts(ran["doc"], length=48, force=True)["ran"] == 2,
             "run again only when the code, the text or the length changed, or when told")
    bad = json.loads(json.dumps(base))
    bad["layers"][0]["animators"] = [{"name": "Oops", "unit": "chars", "script": {"code": "def animate(unit, t):\n    return {'opacity': 1 / 0}\n"}}]
    br = e.run_title_scripts(bad, length=10)
    c.expect(len(br["errors"]) == 1 and br["errors"][0]["line"] == 2 and "ZeroDivisionError" in br["errors"][0]["message"] and br["errors"][0]["where"] == "Oops on t"
             and br["doc"]["layers"][0]["animators"][0]["script"]["error"] == br["errors"][0]["text"], f"a script that fails says where, which line and why, kept with it ({br['errors']})")
    held = e.titler("hold", sd)
    c.expect(e.titler("scripts", held)["held"] == 2 and e.run_title_scripts(held, length=48, force=True)["ran"] == 0, "scripts held as from elsewhere are never run")
    made = e.make_title("Scripted", doc=sd)
    mdoc = doc_of(made["clip"])
    c.expect(not made["script_errors"] and mdoc["layers"][0]["animators"][0].get("baked") and mdoc["script"].get("baked") and read(made["file"]) == mdoc,
             "a title made with scripts: they are run first, and what they worked out is in the clip and its file")
    theirs = e.make_title("Not the person's", doc=sd, hold_scripts=True)
    span = e.titler("scripts", clip=theirs["clip"])
    c.expect((span["has"], span["held"], span["length"], span["fps"]) == (True, 2, 119, 24.0) and not doc_of(theirs["clip"])["layers"][0]["animators"][0].get("baked"),
             f"one made with its scripts held: none run; they would run over its clip's length at the record monitor's rate ({span})")

    # Render roll.
    fast = {"name": "Roll", "layers": [{"type": "scroll", "id": "roll", "direction": "up", "speed": {"mode": "rate", "px_per_frame": 12},
                                        "children": [{"type": "text", "id": f"l{k}", "content": f"Credit line {k}", "style": {"size": 0.06}, "fill": "#ffffff",
                                                      "transform": {"position": [0, -k * 0.1]}} for k in range(12)]}]}
    rc = e.make_title("Roll", doc=fast, bin=the_bin)["clip"]
    want = max(p["frames"] for p in e.titler("scroll", fast, width=480, height=270)) + 1
    out = os.path.join(dirpath, "Roll roll.mov")
    job = e.render_roll(rc, path=out)
    seen = [(p.job, p.name) for p in e.status().rolls]
    row = e.wait_roll(job["job"], 120)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt,width,height,nb_frames", "-of", "csv=p=0", out],
                           capture_output=True, text=True).stdout.strip()
    c.expect(job["path"] == out and row["state"] == "done" and row["done"] == row["total"] == want and probe == f"prores,480,270,yuva444p12le,{want}" and not os.path.exists(out + ".part.mov")
             and seen in ([], [(job["job"], "Roll roll")]),
             f"Render roll: answered at once, then ProRes 4444 with its alpha, every frame of the roll at the record sequence's size ({row['state']} {row['error']}, {probe}, {want} frames)")
    e.seek_frame(120)
    was = labels(e)
    job = e.render_roll(rc, bin="Rolls", cut_in=True, name="End roll")
    row = e.wait_roll(job["job"], 300)
    rolls_bin = next((o for o in e.objects(kinds="editbrain.bin") if o["props"].get("editbrain.name") == "Rolls"), None)
    info = e.clips([row["clip"]])[0] if row["clip"] else {}
    c.expect(row["state"] == "done" and row["clip"] and rolls_bin and row["clip"] in rolls_bin["props"]["editbrain.contents"] and e.object(row["clip"])["props"]["editbrain.name"] == "End roll"
             and info.get("length") == want * SEC // 24 and row["cut"] == "cut in at the playhead" and not os.path.exists(os.path.dirname(job["path"])),
             f"brought in: the movie ingested into the bin named, cut in at the playhead, the working folder removed ({row['state']} {row['error']}, {row['cut']}, {info.get('length')})")
    long = e.render_roll(doc=fast, path=os.path.join(dirpath, "long.mov"), size=(1920, 1080), frames=5000)
    c.expect(e.cancel_render_roll(long["job"]) == 1, "a roll render told to stop")
    row = e.wait_roll(long["job"], 60)
    c.expect(row["state"] == "failed" and row["error"] == "canceled" and not os.path.exists(long["path"]) and not os.path.exists(long["path"] + ".part.mov") and not e.status().rolls,
             f"stopped: said so, nothing of it left ({row['state']} {row['error']})")
    c.expect("not a Titler title" in refusal(lambda: e.render_roll(cam)), "a clip that is no title: refused")


def particle_clips(c, e, dirpath):
    print("== Particles: a new clip, looks, sprites, listening, baked to media")
    import shutil
    import subprocess
    SEC = 705_600_000
    FRAME = SEC // 24
    PROP = "editbrain.particles"
    LONG = 72  # the three seconds asked for, in whole frames of the sequence: the clip's length, its document's and its item's

    def doc_of(clip):
        return e.object(clip)["props"].get(PROP)

    def uses(seq, clip):
        return [(t, it) for t in e.timeline(seq)["tracks"] for it in t.get("items") or [] if it["source"].get("Clip", {}).get("clip") == clip]

    def probe(path, what):
        return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", f"stream={what}", "-of", "csv=p=0", path],
                              capture_output=True, text=True).stdout.strip()

    fresh_project(e, os.path.join(dirpath, "particles.ebp"))

    # The looks.
    looks = e.particles_looks()
    built = [l for l in looks if not l["mine"]]
    c.expect([l["name"] for l in built] == ["snow", "rain", "sparks", "embers", "lights", "dust", "muzzle_flash", "burst", "ring", "flow", "drift"]
             and [l["title"] for l in built if l["music"]] == ["Burst (music)", "Ring (music)", "Flow (music)", "Drift (music)"], f"the built-in looks listed in order, the music looks said ({len(built)})")
    d = e.particles_look("sparks", frames=48, seed=5)
    c.expect((d["look"], d["frames"], d["seed"], d["emitter"]["kind"]) == ("sparks", 48, 5, "point"), "a look's document, as long and thrown as asked")
    c.expect("snow, rain" in refusal(lambda: e.particles_look("nope")), "a look there is none of: refused, saying which there are")

    # A cut with a beat every half second to put particles over.
    beats = os.path.join(dirpath, "beats.mov")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:s=640x360:r=24:d=4",
                    "-f", "lavfi", "-i", "aevalsrc='if(lt(mod(t,0.5),0.08),0.8*sin(2*PI*60*t),0)+0.05*sin(2*PI*3000*t)':s=48000:d=4",
                    "-c:v", "prores_ks", "-profile:v", "1", "-c:a", "pcm_s24le", "-shortest", beats], check=True)
    library = fresh_library(LIBRARIES)
    media = ingested(e, library, [beats], transcribe=False, faces=False)[0].media
    cam = e.add_clip("beats", f"{library}#{media}")
    seq = e.add_sequence("Beats", (24, 1), size=(480, 270))
    e.add_track(seq, "video", "V1")
    e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, cam, ["V1", "A1"], 0, 96 * FRAME, 0)
    e.set_monitor("record")
    e.play_sequence(seq, size=(480, 270))
    e.pause()
    e.seek_frame(12)

    # A new clip.
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "particles", "editbrain.contents": []})
    was = labels(e)
    r = e.make_particles("burst", bin=the_bin, cut_in=True, seconds=3)
    clip = r["clip"]
    d = doc_of(clip)
    placed = uses(seq, clip)
    c.expect(r["name"] == "Burst (music)" and r["cut"] and (d["look"], d["frames"], d["seed"]) == ("burst", LONG, 1) and e.object(clip)["props"]["editbrain.name"] == "Burst (music)"
             and len(placed) == 1 and placed[0][0]["name"] != "V1" and (placed[0][1]["start"], placed[0][1]["dur"]) == (12 * FRAME, LONG * FRAME)
             and e.object(the_bin)["props"]["editbrain.contents"] == [clip] and labels(e)[len(was):] == ["New particles Burst (music)"] and e.clips([clip])[0]["length"] == LONG * FRAME,
             f"a new particle clip from a look: named after it, in its bin, cut in above the cut at the playhead, one undo step ({labels(e)[len(was):]}, {len(placed)} placed)")
    item, track = placed[0][1]["id"], placed[0][0]["id"]
    plain = e.make_particles(name="Fall", seconds=2, rate=(30, 1))
    pd = doc_of(plain["clip"])
    c.expect(not plain["cut"] and (pd["look"], pd["frames"]) == ("snow", 60) and not uses(seq, plain["clip"]), "with no look: snow; its length counted in frames at the rate given; not cut in unless asked")
    e.undo()
    c.expect(not e.objects(ids=[plain["clip"]]), "undone: the clip gone")
    c.expect("snow, rain" in refusal(lambda: e.make_particles("nope")) and "no bin" in refusal(lambda: e.make_particles(bin=987654321)), "a look and a bin there are none of: refused")

    # Another look.
    e.set_property(clip, PROP, dict(d, emitter={"kind": "point", "x": 0.2, "y": 0.3}))
    was = labels(e)
    new = e.set_particles_look(clip, "sparks")
    c.expect(new == doc_of(clip) and (new["look"], new["frames"], new["seed"]) == ("sparks", 72, 1) and new["emitter"] == {"kind": "point", "x": 0.2, "y": 0.3}
             and labels(e)[len(was):] == ["set editbrain.particles"], "another look: its settings the look's, its length, seed and the point they come from kept, one undo step")
    c.expect("not a particle clip" in refusal(lambda: e.set_particles_look(cam, "snow")) and "snow, rain" in refusal(lambda: e.set_particles_look(clip, "nope")), "a clip that has no particles, a look there is none of: refused")

    # Sprites.
    made = []
    try:
        flake = e.set_particles_sprite(clip, "flake")
        c.expect(flake["sprite"] == {"kind": "flake"} and flake == doc_of(clip), "a built-in sprite")
        spr = e.set_particles_sprite(clip, "clip", path=beats, frames=10, size=64)["sprite"]
        made = list(spr.get("frames") or [])
        stamps = [os.path.getmtime(f) for f in made if os.path.exists(f)]
        c.expect(spr["kind"] == "file" and len(made) == 10 and len(stamps) == 10 and spr["fps"] == 24.0 and spr["from"] == beats
                 and probe(made[0], "width,codec_name") == "png,64" and made == sorted(made),
                 f"a clip's frames made into a sprite's pictures: as many and as wide as asked, in order, with the clip's rate ({len(made)} at {spr.get('fps')}, {made and probe(made[0], 'width,codec_name')})")
        again = e.set_particles_sprite(clip, "clip", path=beats, frames=10, size=64)["sprite"]
        c.expect(again["frames"] == made and [os.path.getmtime(f) for f in made] == stamps, "asked again: the pictures made once are used")
        e.begin("x")
        c.expect("not inside a transaction" in refusal(lambda: e.set_particles_sprite(clip, "star")), "refused inside a transaction")
        e.abort()
        c.expect("no sprite" in refusal(lambda: e.set_particles_sprite(clip, "nope")) and "not a file" in refusal(lambda: e.set_particles_sprite(clip, "file", path=os.path.join(dirpath, "none.png")))
                 and "no picture" in refusal(lambda: e.set_particles_sprite(clip, "clip", path=SOUND)), "a sprite there is none of, a picture that is no file, a clip with no picture: refused")
        c.expect("sprite" not in e.set_particles_sprite(clip, "dot") and doc_of(clip)["size"] == flake["size"], "soft dots again: no sprite")
    finally:
        if made:
            shutil.rmtree(os.path.dirname(made[0]), ignore_errors=True)

    # A look of the person's own.
    e.set_particles_sprite(clip, "star")
    e.set_property(clip, PROP, dict(doc_of(clip), bursts=[[3, 120]], keys={"rate": [{"t": 0, "v": 10}]}))
    kept = e.save_particles_look("Alone: fog", clip=clip)
    try:
        with open(kept["path"], encoding="utf-8") as f:
            on_disk = json.load(f)
        listed = [l for l in e.particles_looks() if l["name"] == kept["name"]]
        c.expect(kept["name"] == "mine:Alone- fog" and kept["title"] == "Alone- fog" and listed == [{"name": kept["name"], "title": "Alone- fog", "music": False, "mine": True}]
                 and on_disk["look"] == kept["name"] and on_disk["sprite"]["kind"] == "star" and not {"bursts", "keys", "frames", "sound"} & set(on_disk),
                 f"a look saved: its name made fit for a file, listed as the person's own, how it looks kept and not where or when ({kept['name']})")
        e.set_particles_look(clip, "snow")
        mine = e.set_particles_look(clip, kept["name"])
        c.expect(mine["look"] == kept["name"] and mine["sprite"]["kind"] == "star" and mine["frames"] == 72, "chosen: the clip has its settings")
        c.expect("built-in" in refusal(lambda: e.remove_particles_look("snow")), "a built-in look is not removed")
        e.remove_particles_look(kept["name"])
        c.expect(not os.path.exists(kept["path"]) and kept["name"] not in [l["name"] for l in e.particles_looks()] and "no saved look" in refusal(lambda: e.remove_particles_look(kept["name"])),
                 "the saved look removed; removed again: refused")
    finally:
        if os.path.exists(kept["path"]):
            os.remove(kept["path"])

    # Listening.
    e.set_particles_look(clip, "burst")
    was = labels(e)
    job = e.listen_particles()
    seen = [(p.job, p.kind) for p in e.status().particles]
    row = e.wait_particles(job, 120)
    snd = doc_of(clip).get("sound") or {}
    rows = snd.get("frames") or []
    on = [f for f, r in enumerate(rows) if r[4] >= 0.999]
    c.expect(row["state"] == "done" and row["kind"] == "listen" and (row["frames"], row["beats"]) == (LONG, 6) and snd.get("source") == "heard" and len(rows) == LONG and all(len(r) == 21 for r in rows)
             and on == [0, 12, 24, 36, 48, 60] and labels(e)[len(was):] == ["set editbrain.particles"] and seen in ([], [(job, "listen")]) and not e.status().particles,
             f"Listen: answered at once, then the sound under the clip at the playhead kept on it, a row a frame, the beats every 12 frames, one undo step ({row['state']} {row['error']}, {on})")
    e.seek_frame(90)
    c.expect("no particle clip under the record playhead" in refusal(lambda: e.listen_particles()) and "no particle clip" in refusal(lambda: e.listen_particles(item=uses(seq, cam)[0][1]["id"]))
             and "heard" in refusal(lambda: e.listen_particles(item=item, source="loud")), "nothing under the playhead, an item that is no particle clip's, a source there is none of: refused")
    row = e.wait_particles(e.listen_particles(item=item, source="all"), 120)
    c.expect(row["state"] == "done" and doc_of(clip)["sound"]["source"] == "all" and len(doc_of(clip)["sound"]["frames"]) == LONG, f"by its item, from anywhere, every track ({row['state']} {row['error']})")

    # Its settings, as its controls change them.
    e.seek_frame(20)
    n0, before = len(labels(e)), doc_of(clip)
    point = e.add_annotation(cam, "track.point", 0, 0, {"editbrain.name": "Nose", "track.samples": []})
    here = e.particles_here()
    c.expect(here["clip"] == clip and here["item"] == item and here["frame"] == 8 and here["doc"] == before and here["shot"]["clip"] == cam and here["shot"]["tracks"] == [{"id": point, "name": "Nose"}],
             f"what is under the record playhead to change: the particle clip, its frame shown, and the shot under it with its tracked points ({here['frame']}, {here['shot']})")
    was = labels(e)
    got = e.change_particles({"kind": "sim", "life": 5, "rate": 200}, clip=clip)["doc"]
    life = before.get("life")
    want_life = [5 - (life[1] - life[0]) / 2, 5 + (life[1] - life[0]) / 2] if isinstance(life, list) else 5
    c.expect(got["sim"] == {"floor": 0.85, "bounce": 0.4, "friction": 0.2} and got["rate"] == 200 and got["life"] == want_life and doc_of(clip) == got and labels(e)[len(was):] == ["set editbrain.particles"],
             f"settings changed by the engine's rules: simulated starts with a floor, a range keeps its width, one undo step ({got['life']}, {labels(e)[len(was):]})")
    got = e.change_particles({"burst": 0})["doc"]
    c.expect([8, 120] in got["bursts"], f"a burst on the frame the record monitor shows ({got['bursts']})")
    em = e.change_particles({"from": "track", "track": point}, item=item)["doc"]["emitter"]
    c.expect(em["kind"] == "track" and em["track"] == point and em["offset"] == [0.0, 0.0] and "samples" not in em and em["map"][1] > 0 and abs(em["map"][0] - 12 * em["map"][1]) < 1e-6,
             f"the emitter bound to a tracked point of the shot under it, with the map from its frames to the shot's file frames ({em['map']})")
    got = e.change_particles({"take": {"rate": {"8": 50.0, "20": 80.0}}, "lane": {"wind": {"0": 0.5}}}, clip=clip)["doc"]
    c.expect(got["keys"]["rate"] == [{"t": 8, "v": 50.0}, {"t": 20, "v": 80.0}] and got["keys"]["wind"] == [{"t": 0, "v": 0.5}], f"a performed take and a drawn lane kept as keys ({got['keys']})")
    e.seek_frame(90)
    c.expect("no particle setting" in refusal(lambda: e.change_particles({"sparkle": 1}, clip=clip)) and "no particle clip under the record playhead" in refusal(lambda: e.change_particles({"burst": 0}))
             and e.particles_here()["clip"] == 0, "refused: a setting there is none of; a burst with no particle clip under the playhead")
    for _ in range(len(labels(e)) - n0):
        e.undo()
    c.expect(doc_of(clip) == before, "all undone: the clip as it was")

    # Baked to media.
    e.seek_frame(20)
    was, jobs = labels(e), len(e.particles_jobs())
    ask = e.bake_particles()
    c.expect(ask.get("ask") == "form" and [k for k, _ in ask["choices"]] == ["prores", "dnxhr"] and "job" not in ask and len(e.particles_jobs()) == jobs, f"with no form: asked which, nothing done ({ask.get('text')})")
    out = os.path.join(dirpath, "baked")
    shutil.rmtree(out, ignore_errors=True)  # a folder left by a run before would take the names
    j = e.bake_particles(form="dnxhr", folder=out)
    row = e.wait_particles(j["job"], 300)
    recipe = {}
    if row["recipe"] and os.path.exists(row["recipe"]):
        with open(row["recipe"], encoding="utf-8") as f:
            recipe = json.load(f)
    baked_bin = next((o for o in e.objects(kinds="editbrain.bin") if o["props"].get("editbrain.name") == "Baked"), None)
    props = e.object(row["clip"])["props"] if row["clip"] else {}
    c.expect(row["state"] == "done" and row["name"] == "Burst (music) baked" and row["picture"] == os.path.join(out, "Burst (music) baked.mov") and row["matte"] == os.path.join(out, "Burst (music) baked matte.mov")
             and probe(row["picture"], "codec_name,width,height,nb_read_frames") == "dnxhd,480,270,72" and probe(row["matte"], "codec_name,nb_read_frames") == "dnxhd,72"
             and recipe.get("particles") == doc_of(clip) and recipe.get("baked") == {"form": "dnxhr", "size": [480, 270], "fps": [24, 1], "frames": 72, "picture": "Burst (music) baked.mov", "matte": "Burst (music) baked matte.mov"},
             f"DNxHR: the picture over black and its matte, every frame at the sequence's size, left in the folder named with the recipe beside them ({row['state']} {row['error']}, {row['picture'] and probe(row['picture'], 'codec_name,width,height,nb_read_frames')})")
    c.expect(baked_bin and row["clip"] in baked_bin["props"]["editbrain.contents"] and len(baked_bin["props"]["editbrain.contents"]) == 2 and props.get("editbrain.name") == "Burst (music) baked"
             and props.get("bake.recipe") == doc_of(clip) and props.get("bake.from") == clip and row["cut"] == "" and len(uses(seq, clip)) == 1 and sorted(labels(e)[len(was):]) == ["Bake to media", "ingest into Baked", "ingest into Baked"],
             f"both brought into Baked, the recipe on the picture's clip, the cut as it was ({row['cut']!r}, {labels(e)[len(was):]})")
    was = labels(e)
    j = e.bake_particles(form="prores", cut_in=True)
    seen = [(p.job, p.kind, p.total) for p in e.status().particles]
    row = e.wait_particles(j["job"], 300)
    props = e.object(row["clip"])["props"] if row["clip"] else {}
    now = uses(seq, row["clip"]) if row["clip"] else []
    c.expect(row["state"] == "done" and row["name"] == "Burst (music) baked 2" and props.get("editbrain.name") == "Burst (music) baked 2" and row["done"] == row["total"] == 72 and row["recipe"] is None and row["matte"] is None
             and not os.path.exists(os.path.dirname(row["picture"])) and props.get("bake.recipe") == doc_of(clip) and props.get("bake.from") == clip and seen in ([], [(j["job"], "bake", 72)]),
             f"ProRes: a name of its own, made in a working folder that is gone once it is in the library, its recipe on its clip ({row['state']} {row['error']}, {row['name']})")
    c.expect(row["cut"] == "in the cut" and len(now) == 1 and now[0][0]["id"] == track and (now[0][1]["start"], now[0][1]["dur"], now[0][1]["source_in"]) == (12 * FRAME, LONG * FRAME, 0) and not uses(seq, clip)
             and str(e.compositing(now[0][1]["id"])["compositing"]["blend"]).lower() == "add" and labels(e)[-1] == "Bake to media",
             f"in the cut in the particle clip's place, added to the picture as the glowing clip was, one undo step ({row['cut']}, {labels(e)[len(was):]})")
    info = e.clips([row["clip"]])[0] if row["clip"] else {}
    c.expect(info.get("length") == 72 * FRAME and (info.get("width"), info.get("height")) == (480, 270), f"the baked clip as long as the particles, at the sequence's size ({info.get('length')}, {info.get('width')}x{info.get('height')})")
    e.undo()
    c.expect(len(uses(seq, clip)) == 1 and not uses(seq, row["clip"]) and "bake.recipe" not in e.object(row["clip"])["props"], "undone: the particle clip back in the cut")
    c.expect("ProRes" in refusal(lambda: e.bake_particles(form="dnxhr", cut_in=True)) and "prores" in refusal(lambda: e.bake_particles(form="gif")), "a DNxHR bake cut in, a form there is none of: refused")
    e.set_property(clip, PROP, dict(doc_of(clip), frames=20000))
    long = e.bake_particles(item=item, form="prores", folder=out)
    c.expect(e.cancel_particles_job(long["job"]) == 1, "a bake told to stop")
    row = e.wait_particles(long["job"], 60)
    left = sorted(f for f in os.listdir(out) if "baked 3" in f or ".part" in f)
    c.expect(row["state"] == "failed" and row["error"] == "canceled" and not left and not e.status().particles and row["clip"] is None, f"stopped: said so, nothing of it left ({row['state']} {row['error']}, {left})")


def bins_and_jobs(c, e, dirpath):
    print("== Bins and jobs")
    library = fresh_library(LIBRARIES)
    rows = e.wait_ingest(e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False), timeout=300)
    c.expect([r["state"] for r in rows] == ["done", "done"] and all(r["key"] for r in rows) and [os.path.basename(r["source"]) for r in rows] == ["cam.mov", "recorder.wav"],
             f"an ingest waited for by one call: its jobs as they ended, in the order asked ({[(r['state'], r['key']) for r in rows]})")
    fresh_project(e, os.path.join(dirpath, "bins.ebp"))
    CONTENTS = "editbrain.contents"
    a = e.add_object("editbrain.bin", {"editbrain.name": "A", CONTENTS: []})
    b = e.add_object("editbrain.bin", {"editbrain.name": "B", CONTENTS: []})

    def listed(bin):
        return e.object(bin)["props"][CONTENTS]

    was = labels(e)
    got = e.put_in_bin(a, media=[{"key": rows[0]["key"], "name": "cam"}, {"key": rows[1]["key"], "name": "sound"}])
    cam, sound = got["made"]
    c.expect(listed(a) == [cam, sound] and got["added"] == [cam, sound] and [e.object(i)["props"]["editbrain.name"] for i in got["made"]] == ["cam", "sound"]
             and labels(e)[len(was):] == ["Make 2 clips"], f"a clip made of each file and listed in the bin, one undo step ({labels(e)[len(was):]})")
    e.undo()
    c.expect(listed(a) == [] and not e.objects(kinds="editbrain.clip"), "undone: the bin empty, the clips gone")
    e.redo()
    seq = e.new_sequence("cut", tracks=["V1", "A1"])["sequence"]
    title = e.add_title("A title")
    was = labels(e)
    got = e.put_in_bin(a, [seq, cam, title, seq], after=cam)
    c.expect(got["added"] == [seq, title] and listed(a) == [cam, seq, title, sound] and len(labels(e)) == len(was) + 1,
             f"a sequence and a clip put in after the one named, each once, one the bin lists already left where it is, one undo step ({listed(a)})")
    c.expect(e.put_in_bin(a, [cam])["added"] == [] and len(labels(e)) == len(was) + 1, "nothing new: nothing changed, no undo step")
    e.put_in_bin(b, [cam])
    c.expect("not a bin" in refusal(lambda: e.put_in_bin(cam, [sound])) and "not a clip or a sequence" in refusal(lambda: e.put_in_bin(a, [987654])),
             "refused: something that is no bin; an id the project does not have")
    got = e.take_out_of_bin(a, [title, 987654])
    c.expect(got["taken_out"] == [title] and listed(a) == [cam, seq, sound] and e.object(title)["id"] == title, "taken out of the bin: still in the project")
    e.put_in_bin(a, [title])
    e.overwrite(e.timeline(seq)["tracks"][0]["id"], 0, rows[0]["key"], 0, 24 * F)
    was = labels(e)
    plan = e.delete_from_bin(a, [cam, seq, title], dry_run=True)
    c.expect(plan["deleted"] == [seq, title] and plan["taken_out"] == [cam] and plan["what"] == "1 clip and 1 sequence" and labels(e) == was and listed(a) == [cam, seq, sound, title],
             f"a delete asked about first: what would go, the one in another bin too only taken out, nothing changed ({plan})")
    got = e.delete_from_bin(a, [cam, seq, title])
    c.expect(got["deleted"] == [seq, title] and got["taken_out"] == [cam] and got["had"] == [cam, seq, sound, title] and listed(a) == [sound] and listed(b) == [cam]
             and refusal(lambda: e.timeline(seq)) and not e.objects(ids=[title]) and labels(e)[len(was):] == ["Delete 1 clip and 1 sequence"],
             f"deleted: the sequence with its items and the clip gone from the project, the other only out of this bin, one undo step ({labels(e)[len(was):]})")
    e.undo()
    c.expect(listed(a) == [cam, seq, sound, title] and e.objects(ids=[title]) and len(e.timeline(seq)["tracks"][0]["items"]) == 1, "undone: all back, the sequence with its item")
    was = labels(e)
    e.delete_from_bin(a, [cam])
    c.expect(labels(e)[len(was):] == ["Take out of the bin"] and listed(a) == [seq, sound, title] and e.objects(ids=[cam]), "only one another bin lists too: taken out, named so")
    c.expect("name what to delete" in refusal(lambda: e.delete_from_bin(a, [])), "refused: nothing named")
    out = os.path.join(dirpath, "bins.wav")
    row = e.wait_render(e.render(seq, "WAV stereo", path=out), timeout=300)
    c.expect(row["state"] == "done" and row["path"] == out and os.path.getsize(out) > 1000 and "no render" in refusal(lambda: e.wait_render(987654, timeout=1)),
             f"a render waited for by one call: its row as it ended; one the engine does not have, said ({row['state']} {row['note']})")

    print("== A subclip")
    e.set_marks(cam, mark_in=24 * F, mark_out=72 * F)
    was = labels(e)
    got = e.make_subclip(cam, bin=b)
    sub = got["clip"]
    c.expect(got["name"] == "cam.Sub.01" and got["of"] == cam and got["range"] == [24 * F, 48 * F] and listed(b) == [cam, sub] and labels(e)[len(was):] == ["Subclip of cam"]
             and e.object(sub)["props"]["editbrain.subclip_of"] == cam and e.object(sub)["props"]["editbrain.range"] == [24 * F, 48 * F],
             f"a subclip of the clip between its marks, named and numbered by the engine, listed after the clip, one undo step ({got})")
    e.set_marks(sub, mark_in=12 * F, clear_out=True)
    got = e.make_subclip(sub, bin=a)
    c.expect(got["name"] == "cam.Sub.02" and got["of"] == cam and got["range"] == [36 * F, 36 * F] and listed(a)[-1] == got["clip"],
             f"a subclip of a subclip plays the first clip, from its own marks; an end not marked is its own; at the end of a bin that does not list the clip ({got})")
    e.set_monitor("source")
    e.play_clip(cam)
    e.pause()
    got = e.make_subclip()
    c.expect(got["name"] == "cam.Sub.03" and got["of"] == cam and got["clip"] not in listed(a) + listed(b), f"with none named: the source monitor's clip; with no bin, in none ({got['name']})")
    e.set_marks(cam, mark_in=72 * F, mark_out=72 * F)
    c.expect("The out is not after the in" in refusal(lambda: e.make_subclip(cam)) and "not a bin" in refusal(lambda: e.make_subclip(sub, bin=cam)), "refused: an out not after the in; a bin that is none")
    e.set_marks(cam, clear_in=True, clear_out=True)

    print("== Files ingested into a bin")
    dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: []})
    was = labels(e)
    jobs = e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False, bin_id=dailies)
    t0 = time.time()
    while len(listed(dailies)) < 2 and time.time() - t0 < 30:
        time.sleep(0.05)
    names = [e.object(i)["props"]["editbrain.name"] for i in listed(dailies)]
    notes = [j.note for j in e.status().ingest if (j.library, j.job) in [(x["library"], x["job"]) for x in jobs]]
    c.expect(sorted(names) == ["cam", "recorder"] and labels(e)[len(was):] == ["ingest into Dailies"] * 2 and all("in Dailies" in n for n in notes),
             f"files ingested into a bin by its id: each a clip named after its file in the bin once it is in (one the library has, at once), one undo step each, said in the job's note ({names}, {labels(e)[len(was):]})")
    c.expect("not a bin" in refusal(lambda: e.ingest(library, [SOURCE], bin_id=cam)) and "not both" in refusal(lambda: e.ingest(library, [SOURCE], bin="Dailies", bin_id=dailies)),
             "refused: an id that is no bin; a bin by name and by id at once")


def small_jobs(c, e, dirpath):
    print("== Small jobs")
    import subprocess
    green = os.path.join(dirpath, "green.mov")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00B140:s=640x360:r=24000/1001:d=2,drawbox=x=220:y=80:w=200:h=200:color=0xC08060:t=fill",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", green], check=True)
    library = fresh_library(LIBRARIES)
    rows = e.wait_ingest(e.ingest(library, [green, SOURCE, SOUND], transcribe=False, faces=False), timeout=300)
    fresh_project(e, os.path.join(dirpath, "small.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "small", "editbrain.contents": []})
    made = e.put_in_bin(the_bin, media=[{"key": r["key"], "name": n} for r, n in zip(rows, ("green", "cam", "sound"))])["made"]
    seq = e.new_sequence("small", tracks=["V1", "A1"], bin=the_bin)["sequence"]
    v1, a1 = (t["id"] for t in e.timeline(seq)["tracks"])
    screen = e.edit_source("overwrite", seq, made[0], ["V1"], 0, 24 * F, 0)["placed"][0]["item"]
    pic = e.overwrite(v1, 24 * F, rows[1]["key"], 0, 24 * F)
    snd1 = e.overwrite(a1, 0, rows[2]["key"], 0, 24 * F)
    snd2 = e.overwrite(a1, 24 * F, rows[2]["key"], 24 * F, 24 * F)

    def comp(item):
        return e.compositing(item)["compositing"]

    e.set_compositing(screen, {"opacity": 0.5, "rotation": 10, "border": True})
    e.set_property(snd1, "editbrain.gain", -6.0)
    copy = e.item_settings(screen)
    c.expect(copy["kind"] == "Video" and copy["name"] == "green" and sorted(copy["groups"]) == ["compositing", "correction", "effects", "frame", "mask", "transform"]
             and copy["groups"]["transform"]["rotation"] == 10 and copy["groups"]["compositing"]["opacity"] == 0.5 and copy["groups"]["frame"]["border"] is True,
             f"a picture item's settings in their groups, named for its clip ({copy['name']}, {sorted(copy['groups'])})")
    was = labels(e)
    got = e.paste_settings(copy["groups"], [pic, snd2], groups=["compositing", "transform"])
    c.expect(got == {"changed": 1, "groups": ["transform", "compositing"], "notes": []} and comp(pic)["rotation"] == 10 and comp(pic)["opacity"] == 0.5 and comp(pic)["border"] is False
             and labels(e)[len(was):] == ["Paste settings"], f"the groups named pasted onto the picture item, the sound item passed over, one undo step ({got})")
    e.undo()
    c.expect(comp(pic)["rotation"] == 0 and comp(pic)["opacity"] == 1, "undone: as it was")
    got = e.paste_settings(copy["groups"], [pic])
    c.expect(got["groups"] == ["transform", "mask", "frame", "effects", "compositing", "correction"] and comp(pic)["border"] is True, f"with no group named: all the copy holds ({got['groups']})")
    sound = e.item_settings(snd1)
    got = e.paste_settings(sound["groups"], [snd2, pic])
    props = next(it for it in e.timeline(seq)["tracks"][1]["items"] if it["id"] == snd2)["props"]
    c.expect(sound["kind"] == "Audio" and sound["groups"] == {"sound": {"editbrain.gain": -6.0, "editbrain.pan": None}} and got["changed"] == 1 and props.get("editbrain.gain") == -6.0 and "editbrain.pan" not in props,
             f"a sound item's level and pan onto the sound item only, one not set left unset ({sound['groups']})")
    c.expect("no settings" in refusal(lambda: e.paste_settings(copy["groups"], [pic], groups=["colour"])) and "name the items" in refusal(lambda: e.paste_settings(copy["groups"], [])),
             "refused: a group that is none; nothing to paste onto")

    print("== A delivery matte")
    was = labels(e)
    got = e.delivery_matte("2.39", sequence=seq, bin=the_bin)
    tracks = e.timeline(seq)["tracks"]
    top = next(t for t in tracks if any(it["id"] == got["item"] for it in t["items"]))
    it = top["items"][0]
    c.expect(got["made"] and len(tracks) == 3 and top["kind"] == "Video" and (it["start"], it["dur"]) == (0, 48 * F) and abs(it["props"]["editbrain.title"]["matte"]["aspect"] - 2.39) < 1e-9
             and e.object(the_bin)["props"]["editbrain.contents"][-1] == got["clip"] and e.object(got["clip"])["props"]["editbrain.name"] == "Matte 2.39"
             and labels(e)[len(was):] == ["Delivery matte 2.39"],
             f"a delivery matte: a title over the whole sequence on a new picture track, its clip in the bin, one undo step ({labels(e)[len(was):]})")
    again = e.delivery_matte("9:16", sequence=seq)
    it = next(i for t in e.timeline(seq)["tracks"] for i in t["items"] if i["id"] == got["item"])
    c.expect(not again["made"] and again["item"] == got["item"] and abs(it["props"]["editbrain.title"]["matte"]["aspect"] - 9 / 16) < 1e-9 and labels(e)[-1] == "Delivery matte 9:16",
             "with one there: its aspect changed, none added")
    off = e.delivery_matte("", sequence=seq)
    c.expect(off["item"] == 0 and not any("editbrain.title" in i["props"] for t in e.timeline(seq)["tracks"] for i in t["items"]) and labels(e)[-1] == "Remove delivery matte",
             "taken off, one undo step")
    c.expect("no delivery matte" in refusal(lambda: e.delivery_matte("", sequence=seq)) and "aspect is one of" in refusal(lambda: e.delivery_matte("3:1", sequence=seq)),
             "refused: none to take off; an aspect that is not offered")

    print("== A key with its screen's color found")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(3)
    e.seek_frame(2)
    t0 = time.time()
    while time.time() - t0 < 5 and e.status().pacer.shown_frame != 2:
        time.sleep(0.01)
    time.sleep(0.1)
    was = labels(e)
    got = e.add_key(screen)
    key = next(s for s in e.matte(screen)["sources"] if s["id"] == got["source"])
    col = got["colour"] or [0, 0, 0]
    c.expect(key["keyer"] == "chroma" and col[1] > 0.5 and col[1] > 2 * col[0] and col[1] > 2 * col[2] and max(abs(a - b) for a, b in zip(key["colour"], col)) < 1e-6 and got["note"] == ""
             and labels(e)[len(was):] == ["Add a chroma key", "Pick the screen's color"],
             f"a chroma key added, its color the green found at the picture's edges, each an undo step ({got['colour']}, {labels(e)[len(was):]}, {got['note']!r})")

    def despill():
        return next((x for x in comp(screen)["effects"] if x["effect"] == "despill"), None)

    c.expect(despill() and despill()["on"] and despill()["channel"] == 1, "its despill came with it, of the green")
    got = e.set_despill(screen)
    c.expect(got["on"] is False and despill()["on"] is False and labels(e)[-1] == "Despill off", "the despill turned off, by the other of what it was")
    got = e.set_despill(screen, amount=0.5, label="Despill amount")
    c.expect(abs(despill()["amount"] - 0.5) < 1e-6 and despill()["on"] is False and labels(e)[-1] == "Despill amount", "a setting of it changed, on and off staying")
    got = e.set_despill(screen, on=True)
    c.expect(despill()["on"] is True and labels(e)[-1] == "Despill on" and not got["added"], "and on again")
    luma = e.add_key(pic, "luma")
    c.expect(luma["colour"] is None and next(s for s in e.matte(pic)["sources"] if s["id"] == luma["source"])["keyer"] == "luma" and labels(e)[-1] == "Add a luma key",
             "a luma key: no color looked for")
    e.set_compositing(pic, {"effects": []})
    added = e.set_despill(pic, on=True)
    c.expect(added["added"] and added["despill"]["effect"] == "despill", "a despill added to a keyed item with none")
    bare = e.overwrite(v1, 48 * F, rows[1]["key"], 0, 12 * F)
    c.expect("\"chroma\", \"luma\" or \"difference\"" in refusal(lambda: e.add_key(screen, "blue")) and "no key" in refusal(lambda: e.set_despill(bare, on=True)),
             "refused: a keyer that is none; a despill for an item with no key")

    print("== Input color from a LUT file")
    lut = os.path.join(dirpath, "same.cube")
    with open(lut, "w", encoding="utf-8") as f:
        f.write("LUT_3D_SIZE 2\n" + "".join(f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
    was = labels(e)
    info = e.set_clip_colour(made[:2], lut_file=lut, gives="rec709")
    both = [e.clip_colour(k) for k in made[:2]]
    c.expect(info["input"] == "lut:same.cube" and all(b["input"] == "lut:same.cube" for b in both) and (both[0]["lut_purposes"].get("same.cube") or {}).get("gives") == "rec709"
             and labels(e)[len(was):] == ["color"], f"a LUT file copied into the clips' library and made both clips' input, what it gives kept, one undo step ({labels(e)[len(was):]}, {both[0]['lut_purposes']})")
    e.undo()
    c.expect(all(e.clip_colour(k)["input"] == "auto" for k in made[:2]), "undone: both as their files say")
    c.expect(refusal(lambda: e.set_clip_colour(made[:1], lut_file=os.path.join(dirpath, "none.cube"))) != "", "refused: a LUT file that is not there")


def more_small_jobs(c, e, dirpath):
    print("== A new title")
    library = fresh_library(LIBRARIES)
    rows = e.wait_ingest(e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False), timeout=300)
    fresh_project(e, os.path.join(dirpath, "more.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "more", "editbrain.contents": []})
    cam, _sound = e.put_in_bin(the_bin, media=[{"key": rows[0]["key"], "name": "harbor cam"}, {"key": rows[1]["key"], "name": "harbor sound"}])["made"]
    seq = e.new_sequence("more", tracks=["V1", "A1"], bin=the_bin)["sequence"]
    e.edit_source("overwrite", seq, cam, ["V1"], 0, 48 * F, 0)
    only = e.new_title("Made only", bin=the_bin, cut_in=False)
    c.expect(only["name"] == "Title 1" and only["item"] == 0 and e.object(the_bin)["props"]["editbrain.contents"][-1] == only["clip"] and e.title(only["clip"])["title"]["text"] == "Made only",
             f"a title only made: named by the engine, with its text, listed in the bin ({only})")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(12)
    was = labels(e)
    got = e.new_title("Over the picture", bin=the_bin)
    tracks = e.timeline(seq)["tracks"]
    on = next(t for t in tracks if t["id"] == got["track"])
    it = next(i for i in on["items"] if i["id"] == got["item"])
    c.expect(got["name"] == "Title 2" and len([t for t in tracks if t["kind"] == "Video"]) == 2 and on["label"] == "V2" and (it["start"], it["dur"]) == (12 * F, 120 * F)
             and e.object(the_bin)["props"]["editbrain.contents"][-1] == got["clip"] and labels(e)[len(was):] == ["New title Title 2"],
             f"a title cut in at the record playhead for 5 seconds, on a track added above the picture there, its clip in the bin, one undo step ({got}, {labels(e)[len(was):]})")
    e.seek_frame(60)
    third = e.new_title()
    c.expect(third["name"] == "Title 3" and len(e.timeline(seq)["tracks"]) == 4, "another where that one plays: on a track above it")
    e.seek_frame(200)
    free = e.new_title()
    c.expect(free["track"] == next(t["id"] for t in tracks if t["label"] == "V1"), "where no picture plays: on the first picture track")
    e.undo()
    e.undo()
    c.expect("not a bin" in refusal(lambda: e.new_title(bin=cam)), "refused: a bin that is none")

    print("== Check files")
    part = rows[0]["key"].split("#")[0]
    lib_id = next(x for x in e.libraries() if x["id"] == part)["library"]
    c.expect(e.file_check(lib_id) == {"last": None, "going": None, "ended": e.file_check()["ended"]}, "a library never checked here: no last check")
    c.expect(e.check_files([library])["started"], "a check of the library's files started")
    ended = e.wait_check_files(60)
    last = e.file_check(lib_id)["last"]
    c.expect(ended["library"] == lib_id and ended["found"] == {"files": 2, "folders": ended["found"]["folders"], "missing": []} and ended["error"] == ""
             and last["files"] == 2 and last["missing"] == [] and abs(last["at"] - time.time()) < 60 and not e.status().HasField("file_check"),
             f"it ended: every file there, what it found kept on this machine and read back ({ended}, {last})")
    media = {m.key: m.path for m in e.list_media(library, as_kept=True)}
    gone = media[rows[1]["key"]]
    os.rename(gone, gone + ".away")
    try:
        e.check_files([library])
        ended = e.wait_check_files(60)
        c.expect(ended["found"]["missing"] == [rows[1]["key"]] and e.file_check(lib_id)["last"]["missing"] == [rows[1]["key"]], f"a file taken away: found missing, by its key ({ended['found']})")
    finally:
        os.rename(gone + ".away", gone)
    c.expect(e.check_files(stop=True) == {"started": False, "stopping": False} and "name the library" in refusal(lambda: e.check_files([])), "asked to stop with none going: nothing; refused: no library named")
    try:
        from editbrain import runtime
        os.remove(os.path.join(runtime.cache_dir(), "file-checks", f"{lib_id}.json"))
    except OSError:
        pass

    print("== Find footage")
    e.add_marker(cam, 10 * F, name="harbor light", note="best of the morning")
    found = {g["title"]: g["rows"] for g in e.find_footage("HARBOR", seq)}
    c.expect([r["label"] for r in found.get("Bins", [])] == ["harbor cam", "harbor sound"] and found["Bins"][0] == {"label": "harbor cam", "clip": cam, "in": None, "dur": None},
             f"clips found by a word of their names, whatever its capitals ({found.get('Bins')})")
    found = {g["title"]: g["rows"] for g in e.find_footage("harbor morning", seq)}
    FL = 705_600_000
    c.expect(found.get("Markers and notes") == [{"label": "harbor light", "clip": cam, "in": 0, "dur": 4 * FL}] and "Bins" not in found,
             f"a marker of a clip in the sequence found by its name and note, a stretch round it; a group with nothing left out ({found})")
    c.expect(e.find_footage("  ", seq) == [] and e.find_footage("no such thing anywhere", seq) == [] and "Markers and notes" not in {g["title"] for g in e.find_footage("harbor light")},
             "nothing typed, or nothing found: no groups; with no sequence, no markers")

    print("== The transcriber")
    t = e.transcriber()
    c.expect(sorted(t) == ["folder", "install_folder", "installed", "why"] and bool(t["folder"]) != bool(t["why"]) and t["install_folder"].endswith(os.path.join("editbrain", "transcription")),
             f"where the transcriber is, or why it cannot run ({t})")


def gathering(c, e, dirpath):
    print("== A project's media gathered into its own library")
    import subprocess
    other = fresh_library(LIBRARIES)
    b_src, gone_src = os.path.join(dirpath, "gather-other.mp4"), os.path.join(dirpath, "gather-gone.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:size=640x360:rate=24000/1001:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", b_src], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:size=640x360:rate=24000/1001:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", gone_src], check=True)
    project = os.path.join(dirpath, f"gathered {os.getpid()}.ebp")
    fresh_project(e, project)
    c.expect("no library yet" in refusal(lambda: e.gather_media()), "refused: a project with no library of its own yet")
    a_key, b_key, gone_key = (r["key"] for r in e.wait_ingest(e.ingest(other, [SOURCE, b_src, gone_src], transcribe=False, faces=False), timeout=300))
    os.remove(gone_src)
    own = e.wait_ingest(e.ingest("", [SOURCE], location="test-media", transcribe=False, faces=False), timeout=300)
    here = own[0]["key"]
    mine = here.split("#")[0]
    try:
        cam, blue, red = e.add_clip("cam", a_key), e.add_clip("other", b_key), e.add_clip("gone", gone_key)

        def plays(clip):
            return {t["media"] for t in e.object(clip)["props"]["editbrain.tracks"]}

        was = labels(e)
        plan = e.gather_media(dry_run=True)
        c.expect(plan == {"files": 3, "relink": [{"key": a_key, "to": here}], "ingest": [{"key": b_key, "source": b_src}], "missing": ["gather-gone.mp4"]} and labels(e) == was and plays(cam) == {a_key},
                 f"asked first: the file its library has to relink, the one to ingest, the one whose source is gone, nothing changed ({plan})")
        e.pause_ingest(True)
        got = e.gather_media(resume=True)
        c.expect(not e.status().ingest_paused, "gathered with ingest paused and told to resume it: ingest goes on")
        c.expect(got["files"] == 3 and got["relinked"] == 1 and [(i["key"], i["source"]) for i in got["ingesting"]] == [(b_key, b_src)] and got["missing"] == ["gather-gone.mp4"]
                 and plays(cam) == {here} and labels(e)[len(was):] == ["Gather media"],
                 f"gathered: the one its library has played from it at once, an undo step; the other being ingested into it ({got['relinked']}, {got['ingesting']}, {labels(e)[len(was):]})")
        ended = e.wait_gather(300)
        c.expect([(x["key"], x["state"]) for x in ended] == [(b_key, "relinked")] and plays(blue) == {ended[0]["to"]} and ended[0]["to"].split("#")[0] == mine
                 and labels(e)[len(was):] == ["Gather media", "Gather media"] and plays(red) == {gone_key},
                 f"once in, the engine relinks to it, an undo step of its own; the one not found plays from where it was ({ended})")
        again = e.gather_media(dry_run=True)
        c.expect(again == {"files": 1, "relink": [], "ingest": [], "missing": ["gather-gone.mp4"]} and e.gather()["waiting"] == [], f"asked again: only the one not found is left ({again})")
        e.undo()
        c.expect(plays(blue) == {b_key}, "a relink undone: played from the other library again")
    finally:
        e.close_project()


def settings_in_a_file(c, e, dirpath):
    print("== Settings in a file")
    t = e.settings_table()
    by = {s["name"]: s for s in t["settings"]}
    c.expect(by["Sound/Fade at sound joins"]["machine"] is False and by["Output/Renders go to"]["machine"] and by["Sound/Fade at sound joins"]["section"] == "Sound"
             and "Sound" in t["sections"] and any(p["key"] == "renders.background" and p["section"] == "Playback" for p in t["preferences"])
             and any(p["key"] == "transcribe.tools" and p["machine"] for p in t["preferences"]),
             f"the table: each engine setting and each preference the engine reads, its section, and which are this machine's own ({len(t['settings'])} settings, {len(t['preferences'])} preferences)")
    fade0 = e.status().join_fade_ms
    kept = {k: e.preferences(k).get(k) for k in ("renders.background", "shell.layout", "transcribe.tools")}
    preset = "Engine alone preset"
    made = []
    try:
        e.set_sound_joins(fade_ms=7.0, save_as_default=True)
        e.set_preference("renders.background", False)
        e.set_render_preset(preset, {k: v for k, v in e.render_presets()[0].items() if k != "builtin"})
        path = os.path.join(dirpath, "mine.ebsettings")
        got = e.export_settings(path)
        with open(path, encoding="utf-8") as f:
            on_file = json.load(f)
        c.expect(got["path"] == path and got["data"] == on_file and on_file["format"] == "editbrain settings" and on_file["version"] == 1 and on_file["machine"] == e.status().machine,
                 f"exported: the file written, its contents answered ({os.path.getsize(path)} bytes, made {on_file.get('made')})")
        c.expect(abs(on_file["engine"]["Sound/Fade at sound joins"] - 7.0) < 1e-9 and on_file["preferences"]["renders.background"] is False
                 and preset in [p["name"] for p in on_file["render_presets"]] and not [p for p in on_file["render_presets"] if p.get("builtin")] and isinstance(on_file["engine"]["Playback/Fast shuttle caps"], str),
                 f"it holds the engine's settings as the Settings window shows them, the preferences the engine reads and the render presets of one's own ({sorted(on_file['engine'])[:3]}…)")
        c.expect("Output/Renders go to" not in on_file["engine"] and "Playback/Display latency" not in on_file["engine"] and "transcribe.tools" not in on_file["preferences"]
                 and not [k for k in on_file["preferences"] if k.startswith("shell.layout")],
                 "not this machine's own (where its renders go, its screen's latency, its tools), and no preference that is an interface's alone")
        c.expect(e.export_settings()["data"]["engine"] == on_file["engine"] and not os.path.exists(os.path.join(dirpath, ".ebsettings")), "with no path: only answered")

        e.set_sound_joins(fade_ms=3.0, save_as_default=True)
        e.set_preference("renders.background", True)
        e.set_render_preset(preset, remove=True)
        dry = e.import_settings(path, dry_run=True)
        c.expect({"Sound", "Playback", "Output and render presets"} <= set(dry["sections"]) and dry["order"].index("Playback") < dry["order"].index("Sound")
                 and "Sound/Fade at sound joins" in dry["sections"]["Sound"]["engine"] and "renders.background" in dry["sections"]["Playback"]["preferences"]
                 and dry["sections"]["Output and render presets"]["render_presets"] and "backup" not in dry and abs(e.status().join_fade_ms - 3.0) < 1e-9,
                 f"dry run: the file's sections said in the order offered, nothing changed ({dry['order']})")
        r = e.import_settings(path, sections=["Sound", "Keyboard"])
        made.append(r["backup"])
        with open(r["backup"], encoding="utf-8") as f:
            back = json.load(f)
        c.expect(r["taken"] == ["Sound"] and not r["problems"] and abs(e.status().join_fade_ms - 7.0) < 1e-9 and e.preferences("renders.background")["renders.background"] is True
                 and preset not in [p["name"] for p in e.render_presets()],
                 f"imported with Sound named: the fade comes back, the Playback preference and the presets stay; a section the engine's part has not is passed over ({r['taken']}, {r['problems']})")
        c.expect(os.path.basename(r["backup"]).startswith("before import ") and r["backup"].endswith(".ebsettings") and abs(back["engine"]["Sound/Fade at sound joins"] - 3.0) < 1e-9
                 and back["preferences"]["renders.background"] is True, f"a backup written first, holding the settings as they were ({os.path.basename(r['backup'])})")
        r = e.import_settings(path)
        made.append(r["backup"])
        c.expect(set(r["taken"]) == set(dry["sections"]) and not r["problems"] and e.preferences("renders.background")["renders.background"] is False
                 and preset in [p["name"] for p in e.render_presets()], f"with no section named: every one the file holds ({r['taken']}, {r['problems']})")
        r = e.import_settings(data=back)
        made.append(r["backup"])
        c.expect(abs(e.status().join_fade_ms - 3.0) < 1e-9 and e.preferences("renders.background")["renders.background"] is True and len(set(made)) == 3,
                 "the backup's contents given in place of a file: the settings as they were before; each backup a file of its own")
        theirs = {**on_file, "themes": {"x": {}}, "preferences": {**on_file["preferences"], "shell.layout": {"theirs": 1}, "transcribe.tools": "/nowhere"},
                  "engine": {**on_file["engine"], "Output/Renders go to": "/nowhere", "Sound/Fade at sound joins": "loud"}}
        r = e.import_settings(data=theirs, sections=["Sound", "Media and ingest", "Layouts and toolbars", "Output and render presets"])
        made.append(r["backup"])
        c.expect(e.preferences("shell.layout").get("shell.layout") == kept["shell.layout"] and e.preferences("transcribe.tools").get("transcribe.tools") == kept["transcribe.tools"]
                 and e.status().output_folder != "/nowhere" and [p[0] for p in r["problems"]] == ["Sound/Fade at sound joins"] and abs(e.status().join_fade_ms - 3.0) < 1e-9,
                 f"an interface's own parts and this machine's own settings named in a file are left as they are; a value that cannot be set is said, the rest set ({r['problems']})")
        bad = os.path.join(dirpath, "bad.ebsettings")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"hello": 1}, f)
        c.expect("bad.ebsettings is not an editbrain settings file" in refusal(lambda: e.import_settings(bad))
                 and "newer editbrain (version 2)" in refusal(lambda: e.import_settings(data={"format": "editbrain settings", "version": 2}))
                 and "reading" in refusal(lambda: e.import_settings(os.path.join(dirpath, "none.ebsettings"))) and "name a settings file" in refusal(e.import_settings),
                 "refused: a file that is not one, one from a newer editbrain, one that is not there, none named")
    finally:
        e.set_sound_joins(fade_ms=fade0, save_as_default=True)
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)
        if preset in [p["name"] for p in e.render_presets()]:
            e.set_render_preset(preset, remove=True)
        for p in made:
            if p and os.path.exists(p):
                os.remove(p)


def fresh_project(e, path):
    import shutil
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def refusal(fn):
    try:
        fn()
    except Exception as ex:  # noqa: BLE001
        return str(ex)
    return ""


def labels(e):
    return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]


def chosen_clips(c, e, dirpath):
    print("== Sync and Multicam on chosen clips")
    import subprocess
    # A shoot (scripts/sync_media.py): camera A from 10:00:20, camera B from 10:00:30, each
    # with the recorder's sound as its scratch; the recorder from 10:00:00.
    root = test_media("sync")
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sync_media.py"), root], check=True)
    files = [os.path.join(root, "src", *f) for f in (("cam-a", "a_1.mov"), ("cam-b", "b.mov"), ("recorder", "recorder.wav"), ("cam-a", "a_2.mov"))]
    library = fresh_library(LIBRARIES)
    ingested(e, library, files, transcribe=False, faces=False)
    key = {os.path.basename(m.source): m.key for m in e.list_media(library)}
    fresh_project(e, os.path.join(dirpath, "chosen.ebp"))
    cam_a = e.add_clip("16B-3 A cam", key["a_1.mov"])
    cam_b = e.add_clip("16B-3 B cam", key["b.mov"])
    rec = e.add_clip("16B-3 sound", key["recorder.wav"])
    other = e.add_clip("9-1", key["a_2.mov"])
    title = e.add_title("A title")
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "takes", "editbrain.contents": [cam_a, cam_b, rec, other]})
    SEC, near = 705_600_000, 705_600_000 // 500
    sm = e.sync_map(sources=True)
    order = [x["name"] for x in sorted(sm["clips"], key=lambda x: x["order"])]
    c.expect(order == ["9-1", "16B-3 A cam", "16B-3 B cam", "16B-3 sound"] and title not in [x["id"] for x in sm["clips"]] and all(x["sync"] is None for x in sm["clips"]),
             f"the sync map lists the clips to sync before any is placed, a title left out, in take order: scene 9 before 16, a take's cameras and sound together ({order})")
    c.expect(e.sync_map()["clips"] == [], "and without asking for them, only those with a device or a place")

    def sound_at(clip):
        return next(t["offset"] for t in e.object(clip)["props"]["editbrain.tracks"] if t["name"] == "A1")

    was = labels(e)
    words = refusal(lambda: e.sync_pairs([cam_a, cam_b]))
    c.expect("sound alone" in words and "Multicam" in words and labels(e) == was, f"cameras with no clip of sound alone: refused, nothing made ({words!r})")
    c.expect("sound alone" in refusal(lambda: e.sync_pairs([cam_a, cam_b], check=True)) and e.sync_pairs([cam_a, rec], check=True) == {} and labels(e) == was,
             "asked only whether they can be paired: the same refusal, or nothing said and nothing made")
    got = e.sync_pairs([cam_a, cam_b, rec, cam_a])
    made = e.objects(ids=got["made"])
    offs = [sound_at(m) for m in got["made"]]
    c.expect(len(made) == 2 and [o["props"]["editbrain.synced_from"] for o in made] == [[cam_a, rec], [cam_b, rec]] and got["left"] == []
             and got["names"] == ["16B-3 A cam (synced)", "16B-3 B cam (synced)"] and abs(offs[0] - 20 * SEC) < near and abs(offs[1] - 30 * SEC) < near,
             f"by their sound: each camera and the recorder a synced clip, the sound where the matching put it ({[o / SEC for o in offs]} s, want 20 and 30; {got['names']})")
    c.expect(labels(e)[len(was):] == ["Sync by waveform"] and e.object(the_bin)["props"]["editbrain.contents"][:4] == [cam_a, got["made"][0], cam_b, got["made"][1]],
             f"one undo step, each listed beside its picture ({labels(e)[len(was):]})")
    e.undo()
    c.expect(len(e.objects(kinds="editbrain.clip")) == 5 and e.sync_map()["clips"] == [], "undone: both gone, no clip left with a place")
    got = e.sync_pairs([cam_a, rec, other, cam_b], "timecode")
    offs = {e.object(m)["props"]["editbrain.synced_from"][0]: sound_at(m) / SEC for m in got["made"]}
    c.expect(set(offs) == {cam_a, other, cam_b} and abs(offs[cam_a] - 20) < 0.05 and abs(offs[cam_b] - 30) < 0.05 and abs(offs[other] - 50) < 0.05 and labels(e)[-1] == "Sync by timecode",
             f"by timecode: each camera with the recorder where its timecode puts it (read as the time of day it shows), right or not, one undo step ({offs})")
    e.undo()
    words = refusal(lambda: e.sync_pairs([title, rec], "timecode"))
    c.expect(len(e.objects(kinds="editbrain.clip")) == 5 and "A title" in words, f"a clip with no timecode: nothing runs with it, said by name, nothing made ({words!r})")
    words = refusal(lambda: e.sync_pairs([cam_a, rec], "marks"))
    c.expect("mark in" in words, f"by marks with no marks: refused ({words!r})")
    wild = e.add_clip("wild", key["recorder.wav"])
    e.set_marks(cam_a, mark_in=48 * F)
    e.set_marks(rec, mark_in=24 * F)
    got = e.sync_pairs([rec, cam_a], "marks")
    o = e.object(got["made"][0])["props"]
    c.expect(o["editbrain.synced_from"] == [cam_a, rec] and sound_at(got["made"][0]) == 24 * F - 48 * F and labels(e)[-1] == "Sync 16B-3 A cam (synced)",
             f"by marks: the one with picture is the picture whichever was chosen first, lined up by each one's mark in ({labels(e)[-1]!r})")
    e.undo()
    c.expect("both clips have picture" in refusal(lambda: e.sync_pairs([cam_a, cam_b], "marks")) and "two clips" in refusal(lambda: e.sync_pairs([cam_a], "marks"))
             and "neither clip has picture" in refusal(lambda: e.sync_pairs([rec, wild], "marks")) and "how is" in refusal(lambda: e.sync_pairs([cam_a, rec], "eye")),
             "by marks: two cameras, one clip and two sounds refused, each saying why; a way that is none refused")
    e.set_marks(cam_a, clear_in=True)
    e.set_marks(rec, clear_in=True)

    def places(*clips):
        return {x["id"]: (x["sync"] or {}).get("offset") for x in e.sync_map(list(clips))["clips"]}

    was = labels(e)
    mc = e.make_multicam([rec, cam_a, cam_b, cam_a])
    o = e.object(mc["id"])["props"]
    c.expect(mc["name"] == "16B-3 (mc)" == o["editbrain.name"] and mc["angles"] == ["16B-3 A cam", "16B-3 B cam", "16B-3 sound"] == [x["name"] for x in o["editbrain.angles"]]
             and o.get("editbrain.lined_up_by") == "audio" and labels(e)[len(was):] == ["Multicam by waveform"],
             f"a multicam by their sound: each clip an angle named for it, the cameras first, named for what their names share, one undo step ({mc}, {labels(e)[len(was):]})")
    at = places(cam_a, cam_b, rec)
    c.expect(abs(at[cam_b] - at[cam_a] - 10 * SEC) < near and abs(at[cam_a] - at[rec] - 20 * SEC) < near,
             f"lined up as their sound says: camera B 10 s after camera A, the recorder 20 s before ({(at[cam_b] - at[cam_a]) / SEC:.3f}, {(at[cam_a] - at[rec]) / SEC:.3f})")
    c.expect(e.object(the_bin)["props"]["editbrain.contents"][:2] == [cam_a, mc["id"]], "listed beside its first angle's clip")
    e.undo()
    again = e.add_clip("16B-3 A cam", key["a_1.mov"])
    twice = e.make_multicam([cam_a, again], "timecode", name="mine")
    c.expect(twice["name"] == "mine" and twice["angles"] == ["16B-3 A cam", "16B-3 A cam 2"] and labels(e)[-1] == "Multicam by timecode",
             f"two clips of one name: the second angle numbered; the name given kept; by timecode ({twice})")
    e.undo()
    e.set_marks(cam_a, mark_in=10 * F)
    e.set_marks(cam_b, mark_in=34 * F)
    mk = e.make_multicam([cam_a, cam_b], "in")
    at = places(cam_a, cam_b)
    c.expect(at[cam_a] - at[cam_b] == 24 * F and labels(e)[-1] == "Multicam by in marks" and e.object(mk["id"])["props"].get("editbrain.lined_up_by") == "marks",
             f"by in marks: lined up by each one's mark in ({(at[cam_a] - at[cam_b]) // F} frames)")
    e.undo()
    n = len(e.objects(kinds="editbrain.multicam"))
    c.expect("two or more" in refusal(lambda: e.make_multicam([cam_a])) and "has picture" in refusal(lambda: e.make_multicam([rec, wild], "timecode"))
             and "out point" in refusal(lambda: e.make_multicam([cam_a, cam_b], "out")) and "two or more" in refusal(lambda: e.make_multicam([cam_a], check=True))
             and e.make_multicam([cam_a, cam_b], check=True)["id"] == 0 and len(e.objects(kinds="editbrain.multicam")) == n,
             "refused: one clip, none with picture, a clip with no mark out; asked only whether it can be made, nothing is")
    plain = e.add_multicam("by ear", [cam_a, rec], sync="sound")
    at = places(cam_a, rec)
    c.expect([x["name"] for x in e.object(plain)["props"]["editbrain.angles"]] == ["A", "B"] and abs(at[cam_a] - at[rec] - 20 * SEC) < near,
             "AddMulticam by sound with no marks given: the engine matches the angles itself")
    e.undo()

    print("== A sync report applied; the Sync panel's steps in one")
    take = [cam_a, cam_b, rec]
    report = e.ingest_check(take)
    was, groups = labels(e), len(e.objects(kinds="editbrain.multicam"))
    made = e.apply_sync_report(report)
    sm = e.sync_map(take)
    by = {x["id"]: x for x in sm["clips"]}
    c.expect(len(made) == len(report["devices"]) == 3 and {by[x]["device"] for x in take} == set(made.values()) and all(by[int(k)]["role"] == v for k, v in report["roles"].items() if int(k) in by)
             and labels(e)[len(was):] == ["Apply the sync report"],
             f"a sync report applied: a device for each of its devices, its clips given it, each clip's role, one undo step ({len(made)} devices, {labels(e)[len(was):]})")
    c.expect(e.apply_sync_report(report) == {} and labels(e)[len(was):] == ["Apply the sync report"], "again: its clips have their devices, none is made, nothing changes")
    e.undo()
    c.expect(e.sync_map(take)["devices"] == [] and "report_json" in refusal(lambda: e.command(apply_sync_report=__import__("editbrain.v1.commands_pb2", fromlist=["x"]).ApplySyncReport(report_json="{"))),
             "undone: no devices; a report that is no JSON refused")
    got = e.sync_and_group(take, report=report)
    sm = e.sync_map(take)
    by = {x["id"]: x for x in sm["clips"]}
    c.expect(len(got["groups"]) == 1 and len(e.objects(kinds="editbrain.multicam")) == groups + 1 and all(by[x]["device"] and by[x]["sync"] for x in take)
             and abs(by[cam_b]["sync"]["offset"] - by[cam_a]["sync"]["offset"] - 10 * SEC) < near and len(got["devices"]) == 3 and got["solved"]["matches"] >= 2
             and labels(e)[len(was):] == ["Sync by waveform and group"],
             f"the four steps in one: devices and roles, each clip placed by its sound, one multicam group of them, one undo step ({labels(e)[len(was):]}, {got['solved']['matches']} matches)")
    e.undo()
    c.expect(e.sync_map(take)["devices"] == [] and all(x["sync"] is None for x in e.sync_map(take)["clips"]) and len(e.objects(kinds="editbrain.multicam")) == groups, "undone: none of it")
    got = e.sync_and_group(take, name="Take")
    c.expect(len(got["groups"]) == 1 and e.object(got["groups"][0])["props"]["editbrain.name"] == "Take" and len(got["report"]["clips"]) == 3, "with no report given the engine looks at the clips itself; the group named as asked")
    e.undo()


def what_plays(c, e, dirpath):
    print("== What plays where")
    library = fresh_library(LIBRARIES)
    media = ingested(e, library, [SOURCE], transcribe=False, faces=False)[0].media
    fresh_project(e, os.path.join(dirpath, "plays.ebp"))
    clip = e.add_clip("cam", f"{library}#{media}")
    sub = e.add_object("editbrain.clip", {"editbrain.subclip_of": clip, "editbrain.range": [1000 * F, 200 * F], "editbrain.name": "sub"})
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "dailies", "editbrain.contents": [clip]})
    seq = e.add_sequence("cut", (24000, 1001))
    v1, v2 = e.add_track(seq, "video", "V1"), e.add_track(seq, "video", "V2")
    e.edit_source("overwrite", seq, clip, ["V1"], 100 * F, 48 * F, 0)  # the clip's frames 100 on, at 0
    e.edit_source("overwrite", seq, sub, ["V1"], 20 * F, 48 * F, 48 * F)  # the subclip's 20 on (the clip's 1020), at 48
    e.edit_source("overwrite", seq, clip, ["V1"], 110 * F, 24 * F, 200 * F)  # the clip's 110 on again, at 200

    def items(track=v1):
        return next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)["items"]

    def mon(n):
        return next(m for m in e.status().monitors if m.monitor == n)

    first, second, third = (i["id"] for i in items())
    c.expect(all("retime" not in i for i in items()), "at 100% an item says nothing of its speed")
    plain = e.item_times(first, at=[0, 10 * F], clip=[105 * F], frames=[105])
    c.expect(plain["clip_at"] == [100 * F, 110 * F] and plain["at_clip"] == [5 * F] and plain["at_frame"] == [5 * F] and plain["frame_at"] == [100, 110] and plain["retime"] is None,
             f"one to one: which clip time plays at a moment of it, when a clip time and a file frame play ({plain})")
    e.set_speed([first], 1, 2)
    it = items()[0]
    c.expect(it["retime"]["label"] == "50%" and it["retime"]["label_sound"] == "50% sound left out" and it["retime"]["rate"] == [1, 2] and it["retime"]["percent"] == 50
             and it["retime"]["span"] == [100 * F, 124 * F] and not it["retime"]["ramp"], f"at 50% it says so, and the clip it uses ({it['retime']})")
    half = e.item_times(first, at=[0, 10 * F, 47 * F], clip=[105 * F], frames=[105, 110])
    c.expect(half["clip_at"] == [100 * F, 105 * F, 100 * F + 47 * F // 2] and half["at_clip"] == [10 * F] and half["at_frame"] == [10 * F, 20 * F] and half["frame_at"] == [100, 105, 123]
             and half["retime"] == it["retime"], f"through its speed: each clip frame twice ({half['clip_at'][2] / F}, {half['frame_at']})")
    moved = e.item_times(first, at=[1010 * F], clip=[105 * F], start=1000 * F)
    c.expect(moved["clip_at"] == [105 * F] and moved["at_clip"] == [1010 * F], "asked as drawn somewhere else: from where it is drawn")
    e.set_speed([first], -1, 1)
    back = e.item_times(first, at=[0, F, 2 * F])["clip_at"]
    c.expect(items()[0]["retime"]["label"] == "\u2190 100%" and back[1] - back[0] == -F == back[2] - back[1], f"backwards: said, and the clip runs back a frame a frame ({[b / F for b in back]})")
    e.set_speed([first], 0, 1)
    still = e.item_times(first, at=[0, 30 * F])
    c.expect(items()[0]["retime"]["label"] == "Freeze" and still["clip_at"][0] == still["clip_at"][1] and still["frame_at"][0] == still["frame_at"][1], "a freeze: one clip time all along")
    for _ in range(3):
        e.undo()
    c.expect("retime" not in items()[0] and items()[0]["source_in"] == 100 * F, "undone: as it was")
    c.expect(bool(refusal(lambda: e.item_times(clip, at=[0]))), "what is no item: refused")

    print("== The shot a monitor is on")
    e.set_monitor("source")
    e.play_clip(clip)
    e.pause()
    e.seek_frame(500)
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(10)
    path, info = e.clip_picture(clip)
    sh = e.shot("record", frames=[100, 110])
    c.expect(sh["clip"] == clip and sh["item"] == first and sh["sequence"] == seq and sh["number"] == 1 and (sh["frame"], sh["first"], sh["last"]) == (110, 100, 147)
             and sh["path"] == path and os.path.exists(path) and sh["size"] == [info.width, info.height] and sh["frames"] == info.frames and sh["at"] == [0, 10 * F]
             and sh["monitor_frames"] == [0, 10] and sh["marked"] is None,
             f"on the record monitor: the item under the playhead, its clip, the file and its frames in play ({sh['frame']}, {sh['first']}..{sh['last']})")
    e.set_marks(seq, mark_in=5 * F, mark_out=20 * F)
    c.expect(e.shot("record")["marked"] == [105, 119], f"with marks: the file frames in play between them ({e.shot('record')['marked']})")
    src = e.shot("source")
    c.expect(src["role"] == "source" and src["clip"] == clip and src["item"] == 0 and (src["frame"], src["first"], src["last"]) == (500, 0, info.frames - 1),
             f"on the source monitor: its clip, whole ({src['frame']}, {src['first']}..{src['last']})")
    by_item = e.shot(item=second)
    c.expect(by_item["item"] == second and by_item["clip"] == sub and (by_item["first"], by_item["last"]) == (1020, 1067) and e.shot(clip=sub)["path"] == path,
             f"an item named: its shot wherever the playhead is; a subclip's file is its clip's, its frames the clip's ({by_item['first']}..{by_item['last']})")
    e.seek_frame(150)
    c.expect(e.shot("record") is None, "nothing under the playhead: no shot")

    print("== A pass by naming the item")

    def run(**how):
        pid = e.start_pass("constant", params={"x": 0.25, "y": 0.75}, **how)
        t0 = time.time()
        while time.time() - t0 < 30:
            p = next(x for x in e.passes() if x["id"] == pid)
            if p["state"] not in ("running", "held"):
                return p
            time.sleep(0.03)
        return p

    p = run(item=third, range="item")
    t = e.track(p["track"])
    c.expect(p["state"] == "done" and p["clip"] == clip and t["clip"] == clip and [int(s[0]) for s in t["samples"]] == list(range(110, 134)),
             f"the engine finds the clip, its file and the frames the item plays ({p['state']}, {t['samples'][0][0] if t['samples'] else None}..{t['samples'][-1][0] if t['samples'] else None})")
    p = run(item=first, range="marks")
    c.expect(p["state"] == "done" and [int(s[0]) for s in e.track(p["track"])["samples"]] == list(range(105, 120)), "between the record monitor's marks: those frames alone")
    p = run(clip=sub, from_frame=1000, to_frame=1004)
    c.expect(p["state"] == "done" and len(e.track(p["track"])["samples"]) == 5, "by the clip and frames given, the file still found by the engine (a subclip's: its clip's)")
    c.expect("range" in refusal(lambda: e.start_pass("constant", clip, 0, 5, range="item")) and "range is" in refusal(lambda: e.start_pass("constant", item=first, range="some"))
             and "marks" in refusal(lambda: e.start_pass("constant", item=third, range="marks")),
             "refused: a range with no item, a range that is none, an item with nothing between the marks")
    e.set_marks(seq, clear_in=True, clear_out=True)

    print("== What plays at the playhead; Match frame")
    e.seek_frame(60)
    got = e.playing()
    c.expect(got["item"] == second and got["track"] == v1 and got["clip"] == sub and got["time"] == 32 * F and got["played"] == {"clip": sub, "time": 32 * F}
             and got["root"] == {"clip": clip, "time": 1032 * F} and [(x["clip"], [b["id"] for b in x["bins"]]) for x in got["in"]] == [(sub, []), (clip, [the_bin])],
             f"the item under the record playhead as a clip and its time; a subclip's clip, and the bins to find them in ({got})")
    c.expect(e.playing(seq, at=10 * F)["clip"] == clip and e.playing(seq, at=150 * F)["clip"] == 0 and e.playing(item=third)["time"] == 110 * F and e.playing(clip=sub)["root"]["clip"] == clip,
             "at a time given; nothing there said as none; an item named; a clip's root")
    e.set_view(seq, "timeline.tracks_off", [v1])
    c.expect(e.playing()["clip"] == 0 and "no clip under the playhead" in refusal(e.match_frame), "its track's selector off: nothing under the playhead, Match frame refused")
    e.set_view(seq, "timeline.tracks_off", remove=True)
    e.set_marks(clip, mark_out=1500 * F)
    e.seek_frame(10)
    got = e.match_frame()
    s = mon(2)
    c.expect(got == {"clip": clip, "time": 110 * F, "frame": 110} and s.clip == clip and s.active and s.frame == 110 and e.marks(clip) == (110 * F, 1500 * F),
             f"Match frame: the clip in the source monitor at the frame that plays there, active, marked in at it, its out kept ({got}, {e.marks(clip)})")
    e.set_monitor("record")
    e.seek_frame(60)
    got = e.match_frame()
    c.expect(got["clip"] == sub and mon(2).clip == sub and mon(2).frame == 32, f"on a subclip's item: the subclip as cut in, at its frame ({got})")
    got = e.match_frame()  # the source monitor is active, on the subclip
    c.expect(got["clip"] == clip and mon(2).frame == 1032, f"from the source monitor on a subclip: the clip it was made from, at the same frame ({got})")
    c.expect("not a subclip" in refusal(e.match_frame), "on the clip itself: refused")
    e.match_frame(item=third, at=205 * F)
    c.expect(mon(2).clip == clip and mon(2).frame == 115, "an item and a time named: that one matched")

    print("== Reverse match frame")
    e.set_monitor("source")
    e.seek_frame(112)
    e.set_monitor("record")
    e.seek_frame(0)
    went = [e.reverse_match_frame()["frame"] for _ in range(3)]
    c.expect(went == [12, 202, 12] and mon(1).active and mon(1).frame == 12, f"the source's frame found in the cut: the next place it plays, then the next, then round ({went})")
    e.set_monitor("source")
    e.play_clip(sub)
    e.pause()
    e.seek_frame(30)
    c.expect(e.reverse_match_frame()["frames"] == [58], "a subclip's frame found where its clip plays it")
    e.set_monitor("source")
    e.seek_frame(150)
    c.expect("not in the record monitor's sequence" in refusal(e.reverse_match_frame), "a frame the cut does not play: refused")

    print("== A picture pinned to a tracked plane")
    corners = [[0.2, 0.2], [0.6, 0.2], [0.6, 0.6], [0.2, 0.6]]
    shift = lambda k: [1, 0, 0.01 * k, 0, 1, 0, 0, 0, 1]  # noqa: E731  (the plane a hundredth of the picture further right a frame)
    plane = e.add_annotation(clip, "track.plane", 0, 0, {"editbrain.name": "Wall", "track.corners": corners, "track.reference": 100,
                                                         "track.samples": [[100 + k, *shift(k), 1.0] for k in range(0, 60)]})
    sign = e.add_title("Sign")
    e.edit_source("overwrite", seq, sign, ["V1"], 0, 12 * F, 4 * F, patch={"V1": v2})  # a picture over the shot, from its frame 4
    pinned = items(v2)[0]["id"]
    e.set_monitor("record")
    e.seek_frame(6)
    was = labels(e)
    got = e.pin_to_plane(plane)
    keys = items(v2)[0]["props"]["editbrain.keys"]["corners"]
    c.expect(got == {"item": pinned, "keys": 12, "plane": "Wall"} and labels(e)[len(was):] == ["Pin to Wall"] and [k["at"] for k in keys] == [k * F for k in range(12)]
             and keys[0]["v"] == [0.24, 0.2, 0.64, 0.2, 0.64, 0.6, 0.24, 0.6] and abs(keys[11]["v"][0] - 0.35) < 1e-9,
             f"the picture above the shot: its corners keyframed to the plane's on each frame it plays, one undo step ({got}, {keys[0]['v']})")
    e.undo()
    c.expect("editbrain.keys" not in items(v2)[0]["props"] and e.pin_to_plane(plane, item=pinned)["keys"] == 12, "undone; and by naming the picture")
    e.undo()
    e.seek_frame(60)
    c.expect("plane's shot" in refusal(lambda: e.pin_to_plane(plane)) and "isn't a plane" in refusal(lambda: e.pin_to_plane(e.add_annotation(clip, "track.point", 0, 0, {"track.samples": []}))),
             "refused: the record monitor on another shot; a track that is no plane")
    e.undo()
    e.seek_frame(30)
    c.expect("above the shot" in refusal(lambda: e.pin_to_plane(plane)), "no picture above the shot: said")

    print("== A keyed setting changed")
    e.set_key(third, "opacity", 200 * F, value=1.0, sequence_time=True)
    e.set_key(third, "opacity", 220 * F, value=0.0, sequence_time=True)
    was = labels(e)
    e.set_compositing(third, {"opacity": 0.25, "rotation": 10}, key_at=210 * F)
    got = e.key_values([(third, "opacity", [210 * F], True), (third, "rotation", [210 * F], True)])
    c.expect([k["at"] for k in got[0]["keys"]] == [110 * F, 120 * F, 130 * F] and got[0]["values"] == [[0.25]] and not got[1]["keyed"] and got[1]["values"] == [[10.0]]
             and labels(e)[len(was):] == ["Transform"],
             f"with the time given: the setting that has keyframes gets a key there at the new value, the one without is set, one undo step ({[k['at'] // F for k in got[0]['keys']]}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(len(e.key_values([(third, "opacity", [], True)])[0]["keys"]) == 2 and e.compositing(third)["compositing"]["rotation"] == 0, "undone: both back")
    e.set_compositing(third, {"opacity": 0.5})
    e.set_compositing(third, {"opacity": 0.75}, key_at=50 * F)
    c.expect(len(e.key_values([(third, "opacity", [], True)])[0]["keys"]) == 2, "with no time, or one the item does not play at: no key is set")

    print("== A transition box's lengths")
    kept = e.preferences("transitions.defaults").get("transitions.defaults")
    e.set_preference("transitions.defaults", remove=True)
    d = e.transition_defaults((24000, 1001), lengths=[{"seconds": 1}, {"seconds": 1.5}, {"frames": 6}])
    e.set_preference("transitions.defaults", kept, remove=kept is None)
    c.expect(d["frames"] == [24, 36, 6] and d["picture"] == {"seconds": 1} and d["sound"] == {"frames": 6} and d["kind"] == "dissolve" and d["align"] == "centre" and d["curve"] == "equal_power"
             and e.transition_defaults((25, 1), lengths=[{"seconds": 1.5}])["frames"] == [38],
             f"counted in frames at the rate asked; the defaults before any is set ({d})")


def several_at_once(c, e, dirpath):
    print("== One command for several things")
    library = fresh_library(LIBRARIES)
    rows = e.wait_ingest(e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False), timeout=300)
    fresh_project(e, os.path.join(dirpath, "several.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "several", "editbrain.contents": []})
    cam, cam2, _snd = e.put_in_bin(the_bin, media=[{"key": rows[0]["key"], "name": "cam"}, {"key": rows[0]["key"], "name": "cam 2"}, {"key": rows[1]["key"], "name": "sound"}])["made"]
    seq = e.new_sequence("several", tracks=["V1", "A1", "A2"], bin=the_bin)["sequence"]
    v1, a1, a2 = (t["id"] for t in e.timeline(seq)["tracks"])
    e.edit_source("overwrite", seq, cam, ["V1", "A1"], 0, 48 * F, 0)
    e.edit_source("overwrite", seq, cam, ["V1", "A1"], 100 * F, 48 * F, 48 * F)

    def items(track):
        return next(t["items"] for t in e.timeline(seq)["tracks"] if t["id"] == track)

    def props(target):
        return next((t for t in e.timeline(seq)["tracks"] if t["id"] == target), None)["props"] if target in (v1, a1, a2) else e.object(target)["props"]

    s1, s2 = (i["id"] for i in items(a1))
    was = labels(e)
    e.set_properties([(s1, "editbrain.gain", 0.5), (s2, "editbrain.gain", 0.25), (v1, "editbrain.locked", True), (a2, "editbrain.locked", True)], label="Levels and locks")
    got = [i["props"].get("editbrain.gain") for i in items(a1)]
    c.expect(got == [0.5, 0.25] and props(v1).get("editbrain.locked") is True and props(a2).get("editbrain.locked") is True and labels(e)[len(was):] == ["Levels and locks"],
             f"properties set on two items and two tracks: one undo step, named ({got}, {labels(e)[len(was):]})")
    e.set_properties([(s1, "editbrain.gain", None), (v1, "editbrain.locked", None), (a2, "editbrain.locked", None)])
    c.expect("editbrain.gain" not in items(a1)[0]["props"] and items(a1)[1]["props"].get("editbrain.gain") == 0.25 and "editbrain.locked" not in props(v1) and labels(e)[-1] == "set properties",
             "a value of none takes a property off; the rest as they were")
    e.undo()
    e.undo()
    c.expect(all("editbrain.gain" not in i["props"] for i in items(a1)) and "editbrain.locked" not in props(a2), "undone: all of them back")
    words = refusal(lambda: e.set_properties([(s1, "editbrain.gain", 0.5), (999_999_999, "editbrain.gain", 0.5)]))
    c.expect(words and "editbrain.gain" not in items(a1)[0]["props"], f"one of them refused: none is set ({words!r})")
    was = labels(e)
    e.set_properties([(cam, "editbrain.source_levels", 0.5, ["A1", "gain"]), (cam, "editbrain.source_levels", -1.0, ["A1", "pan"]), (cam, "editbrain.source_levels", 2.0, ["A2", "gain"])], label="Level")
    c.expect(props(cam).get("editbrain.source_levels") == {"A1": {"gain": 0.5, "pan": -1.0}, "A2": {"gain": 2.0}} and labels(e)[len(was):] == ["Level"],
             f"members set inside a property that is a map: the map built, one undo step ({props(cam).get('editbrain.source_levels')})")
    e.set_properties([(cam, "editbrain.source_levels", None, ["A2", "gain"]), (cam, "editbrain.source_levels", 0.0, ["A1", "pan"])])
    c.expect(props(cam).get("editbrain.source_levels") == {"A1": {"gain": 0.5, "pan": 0.0}}, "a member taken off leaves no empty map; another set beside it")
    e.set_properties([(cam, "editbrain.source_levels", None, ["A1", "gain"]), (cam, "editbrain.source_levels", None, ["A1", "pan"])])
    c.expect("editbrain.source_levels" not in props(cam), "the last members taken off: the property goes")

    e.add_edit([v1, a1], 24 * F)
    e.add_edit([v1], 72 * F)
    was = labels(e)
    e.join_edit(points=[(v1, 24 * F), (a1, 24 * F), (v1, 72 * F)], label="Join edit")
    c.expect([len(items(t)) for t in (v1, a1)] == [2, 2] and labels(e)[len(was):] == ["Join edit"], f"through edits at two times joined: one undo step ({[len(items(t)) for t in (v1, a1)]})")
    e.undo()
    c.expect([len(items(t)) for t in (v1, a1)] == [4, 3], "undone: the through edits back")
    e.undo()
    e.undo()

    was = labels(e)
    e.lift(items=[items(v1)[0]["id"], items(a1)[1]["id"]], label="Lift")
    c.expect([[i["start"] // F for i in items(t)] for t in (v1, a1)] == [[48], [0]] and labels(e)[len(was):] == ["Lift"],
             f"two chosen items lifted, each its own stretch of its own track: one undo step, the holes left ({[[i['start'] // F for i in items(t)] for t in (v1, a1)]})")
    e.undo()
    e.cut(items=[i["id"] for t in (v1, a1) for i in items(t)[:1]], label="Extract")
    c.expect([[i["start"] // F for i in items(t)] for t in (v1, a1)] == [[0], [0]] and labels(e)[len(was):] == ["Extract"] and "no item" in refusal(lambda: e.lift(items=[999_999_999])),
             "two cut out and closed up: one undo step; one that is no item: refused")
    e.undo()
    c.expect([len(items(t)) for t in (v1, a1)] == [2, 2], "undone: back")

    was = labels(e)
    cap = e.add_track(seq, "caption", props={"editbrain.language": "fr-FR", "editbrain.purpose": "subtitles"})
    t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == cap)
    c.expect(t["kind"] == "Caption" and t["props"].get("editbrain.language") == "fr-FR" and t["props"].get("editbrain.purpose") == "subtitles" and labels(e)[len(was):] == ["new track"],
             f"a track made with its properties: one undo step ({t['props']}, {labels(e)[len(was):]})")
    a3 = e.add_track(seq, "audio")
    was = labels(e)
    e.remove_track(seq, [cap, a3], label="Delete C1, A3")
    c.expect([t["id"] for t in e.timeline(seq)["tracks"]] == [v1, a1, a2] and labels(e)[len(was):] == ["Delete C1, A3"], "two tracks removed: one undo step, named")
    e.undo()
    c.expect({cap, a3} <= {t["id"] for t in e.timeline(seq)["tracks"]}, "undone: both back")
    e.remove_track(seq, [cap, a3])

    pic = items(v1)[0]["id"]
    was = labels(e)
    got = e.set_key(pic, "opacity", 10 * F, sequence_time=True, also=[(s1, "level")])
    c.expect(got["target"] == pic and [g["target"] for g in got["also"]] == [s1] and got["also"][0]["setting"] == "level" and str(s1) in got["also"][0]["keys"]
             and "editbrain.keys" in items(v1)[0]["props"] and "editbrain.keys" in items(a1)[0]["props"] and labels(e)[len(was):] == ["Add keyframes"],
             f"a key on a picture's opacity and a sound's level at once: one undo step, each answered ({labels(e)[len(was):]})")
    e.undo()
    c.expect("editbrain.keys" not in items(v1)[0]["props"] and "editbrain.keys" not in items(a1)[0]["props"], "undone: both keys gone")

    first = e.add_insert(s1, "amplify", params={"gain": -6.0})
    second = e.add_insert(s1, "denoise")
    e.set_key(s1, f"insert.{first}.gain", 10 * F, value=-3.0, sequence_time=True)
    was = labels(e)
    new = e.add_insert(s1, "parametric_eq", replace=first, label="Replace with EQ")
    chain = [(i["id"], i["kind"]) for i in e.inserts(s1)["inserts"]]
    c.expect(chain == [(new, "parametric_eq"), (second, "denoise")] and "editbrain.keys" not in items(a1)[0]["props"] and labels(e)[len(was):] == ["Replace with EQ"],
             f"an insert put in another's place: where it was, that one's keyframes gone with it, one undo step ({chain})")
    e.undo()
    c.expect([i["id"] for i in e.inserts(s1)["inserts"]] == [first, second] and "editbrain.keys" in items(a1)[0]["props"] and "no insert" in refusal(lambda: e.add_insert(s1, "amplify", replace="nope")),
             "undone: the first back with its keyframes; one that is not there to replace: refused")

    was = labels(e)
    point = e.set_sync_point(a2, 24 * F)
    ann = {x["id"]: x for x in e.timeline(seq, -1, -1, ["editbrain.sync_point"])["annotations"]}
    ref = ann[point]["props"]["against"]
    c.expect(len(ann) == 2 and ann[point]["target"] == a2 and ann[ref]["target"] == v1 and ann[ref]["start"] == 24 * F == ann[point]["start"] and labels(e)[len(was):] == ["set sync point"],
             f"a sync point: one on the track, one on the first picture track it is held against, one undo step ({labels(e)[len(was):]})")
    e.remove_sync_point(point)
    c.expect(e.timeline(seq, -1, -1, ["editbrain.sync_point"])["annotations"] == [] and labels(e)[-1] == "remove sync point" and "not a sync point" in refusal(lambda: e.remove_sync_point(point)),
             "taken off: its reference's with it, one undo step; one that is gone: refused")

    print("== A drop into an empty sequence of another format")
    kept = e.preferences("shell.match_first_clip").get("shell.match_first_clip")
    e.set_preference("shell.match_first_clip", "ask")
    other = e.new_sequence("other format", rate=(25, 1), size=(1280, 720), tracks=["V1", "A1"], bin=the_bin)["sequence"]
    ov1 = e.timeline(other)["tracks"][0]["id"]
    d = e.begin_drag(other, clips=[{"clip": cam, "source_in": 0, "source_out": 48 * F}])
    e.update_drag(d["drag"], 0, ov1)
    was, head = labels(e), e.project(header=True)["head"]
    got = e.commit_drag(d["drag"])
    c.expect(got["committed"] is False and got.get("ask") == "match_first" and set(got["choices"]) == {"match", "keep"} and e.project(header=True)["head"] == head and labels(e) == was,
             f"let go, told to ask: nothing kept, the drag still under way, the question answered ({got.get('text')!r})")
    got = e.commit_drag(d["drag"], match_first="match")
    o = e.timeline(other)
    c.expect(got["committed"] and got.get("matched") and len(o["tracks"][0]["items"]) == 1 and o["tracks"][0]["items"][0]["dur"] == 48 * F and labels(e)[len(was):] == ["sequence format", got["label"]],
             f"sent again with the choice: the sequence matched to the clip, then the drop where it was let go ({got.get('matched')}, {labels(e)[len(was):]})")
    e.undo()
    e.undo()
    d = e.begin_drag(other, clips=[{"clip": cam, "source_in": 0, "source_out": 48 * F}])
    e.update_drag(d["drag"], 0, ov1)
    got = e.commit_drag(d["drag"], match_first="keep")
    c.expect(got["committed"] and "matched" not in got and len(e.timeline(other)["tracks"][0]["items"]) == 1 and labels(e)[len(was):] == [got["label"]], "kept: the drop alone")
    e.set_preference("shell.match_first_clip", kept, remove=kept is None)

    print("== A live switch that begins its pass")
    e.set_marks(cam, mark_in=0)
    e.set_marks(cam2, mark_in=0)
    mc = e.make_multicam([cam, cam2], "in")
    live = e.new_sequence("live", tracks=["V1"], bin=the_bin)["sequence"]
    e.edit_source("overwrite", live, mc["id"], ["V1"], 0, 96 * F, 0)
    c.expect("no live pass" in refusal(lambda: e.record_switch(mc["angles"][1], time=24 * F)), "a switch with no pass and no sequence named: refused")
    got = e.record_switch(mc["angles"][1], time=24 * F, sequence=live, scope="video")
    again = e.record_switch(mc["angles"][0], time=48 * F, sequence=live)
    c.expect(got.get("pass", {}).get("take") == "Take 1" and got["applied"] and "pass" not in again and again["applied"],
             f"the first switch names the sequence: the pass begun and the switch made by one command; the next is of that pass ({got.get('pass')})")
    e.end_live_pass(keep=False)


def by_hand(c, e, dirpath):
    print("== Sync mode: a picture and its sound by eye and ear")
    library = fresh_library(LIBRARIES)
    rows = e.wait_ingest(e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False), timeout=300)
    fresh_project(e, os.path.join(dirpath, "by hand.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "takes", "editbrain.contents": []})
    cam, rec = e.put_in_bin(the_bin, media=[{"key": rows[0]["key"], "name": "cam"}, {"key": rows[1]["key"], "name": "recorder"}])["made"]
    SEC, SAMPLE = 705_600_000, 705_600_000 // 48000
    info = {r["id"]: r for r in e.clips([cam, rec])}
    scratch = [n for n in info[cam]["tracks"] if n.startswith("A")]
    c.expect("picture first" in refusal(lambda: e.sync_by_hand("sound", rec)) and "no picture" in refusal(lambda: e.sync_by_hand("picture", rec))
             and "drop the sound in first" in refusal(lambda: e.sync_by_hand("make")) and e.sync_by_hand("clear")["sequence"] == 0,
             "before a picture: a sound, a clip with no picture and making are refused; clearing does nothing")
    was = labels(e)
    m = e.sync_by_hand("picture", cam)
    seq = m["sequence"]
    tl = e.timeline(seq)
    video = [i for t in tl["tracks"] if t["kind"] == "Video" for i in t["items"]]
    sound = sorted((t for t in tl["tracks"] if t["kind"] == "Audio"), key=lambda t: t["number"])
    frame = SEC * m["rate"][1] // m["rate"][0]
    c.expect(e.sequence(seq)["name"] == "Sync mode" and m["rate"] == list(info[cam]["rate"]) and m["picture"] == cam and m["sound"] == 0 and m["scratch"] == len(scratch)
             and len(video) == 1 and video[0]["start"] == 0 and video[0]["dur"] == m["picture_length"] == info[cam]["length"] // frame * frame
             and len(sound) == len(scratch) and all(len(t["items"]) == 1 and t["items"][0]["start"] == 0 for t in sound)
             and labels(e)[len(was):] == ["Sync mode: the picture and its scratch sound"],
             f"a picture: a sequence of its own at its rate, all of it from the start, its own sound as scratch below, one undo step ({m}, {labels(e)[len(was):]})")
    c.expect("mark in on the record monitor" in refusal(lambda: e.sync_by_hand("sound", rec)), "the sound before the picture's sync point is marked: refused")
    e.set_marks(seq, mark_in=48 * frame)
    c.expect("mark in at the sound's sync point" in refusal(lambda: e.sync_by_hand("sound", rec)), "and before its own is")
    e.set_marks(rec, mark_in=96 * frame)  # the recorder started 48 frames before the camera
    was = labels(e)
    m = e.sync_by_hand("sound", rec)
    tl = e.timeline(seq)
    sound = sorted((t for t in tl["tracks"] if t["kind"] == "Audio"), key=lambda t: t["number"])
    below = [i for t in sound[len(scratch):] for i in t["items"]]
    c.expect(m["sound"] == rec and m["at"] == 48 * frame and below and all(i["start"] == 0 and i["source_in"] % SAMPLE == 0 for i in below) and m["offset"] == 48 * frame
             and all(t["items"] for t in sound[:len(scratch)]) and labels(e)[len(was):] == ["Sync mode: the sound"],
             f"the sound: below the scratch, its mark at the picture's, on its own samples, one undo step ({m['offset'] / frame:.3f} frames, want 48)")
    before = m["offset"]
    m = e.sync_by_hand("slip", frames=1)
    c.expect(m["offset"] - before == -frame and labels(e)[-1] == "Sync mode: slip", f"slipped a frame later ({(m['offset'] - before) / frame:+.2f} frames)")
    m = e.sync_by_hand("slip", frames=-1, quarters=1)
    q = m["offset"] - before
    c.expect(abs(q + frame / 4) < frame / 20, f"a frame back and a quarter frame on: by samples ({q / frame:+.3f} frames)")
    for _ in range(4):
        m = e.sync_by_hand("slip", quarters=1)
    c.expect(abs(m["offset"] - before + frame * 5 / 4) < frame / 20, f"four quarters more: a whole frame of it, the slip never a frame ({(m['offset'] - before) / frame:+.3f} frames)")
    m = e.sync_by_hand("slip", frames=-1, quarters=-1)
    lined = m["offset"]
    n = len(e.objects(kinds="editbrain.clip"))
    m = e.sync_by_hand("make")
    made = e.object(m["made"])["props"]
    a1 = next(t for t in made["editbrain.tracks"] if t["name"] == "A1")
    rec_a1 = next(t for t in e.object(rec)["props"]["editbrain.tracks"] if t["name"] == "A1")
    c.expect(made["editbrain.synced_from"] == [cam, rec] and m["name"] == made["editbrain.name"] and abs(a1.get("offset", 0) - rec_a1.get("offset", 0) - lined) <= SAMPLE
             and len(e.objects(kinds="editbrain.clip")) == n + 1 and m["picture"] == 0 and m["sound"] == 0 and m["sequence"] == seq
             and all(not t["items"] for t in e.timeline(seq)["tracks"]) and e.marks(seq) == (None, None),
             f"made: a synced clip of the two, the sound where it was slipped to; the sequence cleared for the next, its marks too ({m['name']!r})")
    m = e.sync_by_hand("picture", cam)
    e.sync_by_hand("clear")
    c.expect(all(not t["items"] for t in e.timeline(seq)["tracks"]) and labels(e)[-1] == "Sync mode: clear", "a picture placed and cleared again")
    m = e.sync_by_hand("end")
    c.expect(m["sequence"] == 0 and seq not in [x["id"] for x in e.sequence_names()] and e.sync_by_hand("end")["sequence"] == 0,
             "ended: the sequence removed; ending again does nothing")



def whole_jobs(c, e, dirpath):
    print("== One command for a whole job")
    import sqlite3
    library = fresh_library(LIBRARIES)
    first = e.ingest(library, [SOURCE], transcribe=False, faces=False, there="ask")
    rows = e.wait_ingest(first, timeout=300)
    c.expect([r["state"] for r in rows] == ["done"], "asked to ask about files the library has: with none of them there, ingested at once")
    asked = e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False, there="ask")
    c.expect(isinstance(asked, dict) and asked.get("ask") == "there" and [os.path.basename(f) for f in asked["there"]] == ["cam.mov"]
             and not any(j.source.endswith("recorder.wav") and j.library == first[0]["library"] for j in e.status().ingest), f"one of two files there already: nothing ingested, the answer names it ({asked})")
    e.pause_ingest(True)
    jobs = e.ingest(library, [SOURCE, SOUND], transcribe=False, faces=False, there="use", resume=True)
    c.expect(jobs[0]["state"] == "done" and jobs[0]["key"] == rows[0]["key"] and not e.status().ingest_paused, "sent again with use: the one there used as it is, and ingest paused resumed with it")
    rows += e.wait_ingest(jobs[1:], timeout=300)
    c.expect("\"ask\", \"use\" or \"again\"" in refusal(lambda: e.ingest(library, [SOURCE], there="maybe")), "refused: an answer that is none of them")
    again = e.wait_ingest(e.ingest(library, [SOURCE], transcribe=False, faces=False, there="again"), timeout=300)
    c.expect(again[0]["state"] == "done" and again[0]["key"] == rows[0]["key"], "sent again with again: ingested again under the same media")

    other = fresh_library(LIBRARIES)
    e.pause_ingest(True)
    held = e.ingest(other, [SOURCE, SOUND], transcribe=False, faces=False)
    c.expect(e.cancel_ingest(of=[(j["library"], j["job"]) for j in held]) == 2 and {j.state for j in e.status().ingest if (j.library, j.job) in {(h["library"], h["job"]) for h in held}} == {"cancelled"},
             "jobs canceled by their libraries and ids, in one command")
    tried = e.retry_ingest([(held[0]["library"], held[0]["job"])], resume=True)
    done = e.wait_ingest(tried, timeout=300)
    c.expect([os.path.basename(j["source"]) for j in tried] == ["cam.mov"] and done[0]["state"] == "done" and not e.status().ingest_paused,
             f"a canceled job tried again: its file ingested into its library ({[(j['source'], j['state']) for j in done]})")
    c.expect("only a failed or canceled job" in refusal(lambda: e.retry_ingest([(done[0]["library"], done[0]["job"])])) and "no ingest job" in refusal(lambda: e.retry_ingest([(other, 987654)])),
             "refused: a job that went through; one there is not")
    c.expect(e.carry_on_ingest() == 0, "nothing left waiting from before: nothing carried on")
    parts = [first[0]["library_id"], tried[0]["library_id"]]
    plan = e.move_library_part(parts, "no-such-location", dry_run=True)
    c.expect(plan["bytes"] == 0 and len(plan["refused"]) == 1 and "no media location" in plan["refused"][0] and "no media location" in refusal(lambda: e.move_library_part(parts, "no-such-location")),
             f"two parts' move asked about together: why not, each reason once; the move refused with it ({plan['refused']})")
    plan = e.move_library_part(parts, "test-media", dry_run=True)
    c.expect(plan["files"] >= 2 and plan["bytes"] > 0 and plan["free"] > 0, f"to a location there is: their files and sizes summed, and the room there ({plan})")

    fresh_project(e, os.path.join(dirpath, "whole.ebp"))
    NAME, PARENT, CONTENTS = "editbrain.name", "editbrain.parent", "editbrain.contents"
    day = e.add_object("editbrain.folder", {NAME: "Day 1"})
    scene = e.add_object("editbrain.folder", {NAME: "Scene 4", PARENT: day})
    a = e.add_object("editbrain.bin", {NAME: "4A", CONTENTS: []})
    b = e.add_object("editbrain.bin", {NAME: "Selects", CONTENTS: []})

    def parent(i):
        return e.object(i)["props"].get(PARENT, 0)

    was = labels(e)
    got = e.move_bins([a, b, a], scene)
    c.expect(got == {"moved": [a, b], "folder": scene, "inside": 0} and parent(a) == scene and parent(b) == scene and labels(e)[len(was):] == ["Move into Scene 4"],
             f"two bins into a folder: one undo step, named for it ({got}, {labels(e)[len(was):]})")
    c.expect(e.move_bins([a], scene)["moved"] == [] and len(labels(e)) == len(was) + 1, "one there already: nothing moved, no undo step")
    c.expect("Day 1 cannot go inside itself" in refusal(lambda: e.move_bins([day], scene)) and "not a folder" in refusal(lambda: e.move_bins([b], a))
             and "not a bin or a folder" in refusal(lambda: e.move_bins([987654], 0)), "refused: a folder into one inside it; into a bin; something that is neither")
    e.move_bins([b], 0)
    c.expect(parent(b) == 0 and labels(e)[-1] == "Move into the top", "back to the top")
    was = labels(e)
    got = e.move_bins([day, b], trash=True)
    trash = got["folder"]
    c.expect(got["moved"] == [day, b] and got["inside"] == 2 and e.object(trash)["props"] == {NAME: "Trash", "editbrain.trash": True} and parent(day) == trash and parent(b) == trash
             and parent(a) == scene and labels(e)[len(was):] == ["Delete"], f"a folder and a bin deleted: the Trash made, both in it, what is inside the folder counted, one undo step ({got}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(parent(day) == 0 and parent(b) == 0 and not e.objects(ids=[trash]), "undone: both back, the Trash gone with them")
    e.redo()
    e.move_bins([b], 0)
    e.move_bins([b, trash], trash=True)
    c.expect(parent(b) == trash and labels(e)[-1] == "Delete Selects" and len([o for o in e.objects(kinds="editbrain.folder") if o["props"].get("editbrain.trash")]) == 1,
             "deleted again: into the Trash there is, named for the one; the Trash itself never moved")
    e.move_bins([b, a], 0)

    cam, snd = e.put_in_bin(a, media=[{"key": rows[0]["key"], "name": "cam"}, {"key": rows[1]["key"], "name": "sound"}])["made"]

    def held(clip):
        return [(x["kind"], x["props"]) for x in e.project(annotations_of=[clip])["annotations"]]

    picture = os.path.join(dirpath, "still.frame.png")
    with open(picture, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + bytes(64))
    was = labels(e)
    with open(picture, "rb") as f:
        added = e.attach(cam, [{"name": "still.frame.png", "data": f.read()}, {"url": "file:///home/me/Call%20sheet.pdf"}, {"url": "https://example.com/notes/day1.html?x=1"}])
    got = held(cam)
    c.expect(len(added) == 3 and [k for k, _ in got] == ["editbrain.image", "editbrain.document", "editbrain.document"] and got[0][1]["editbrain.name"] == "still.frame"
             and e.file(got[0][1]["editbrain.file"])[1][:4] == b"\x89PNG" and [p["editbrain.name"] for _, p in got[1:]] == ["Call sheet.pdf", "day1.html"]
             and got[2][1]["editbrain.url"].startswith("https://example.com/") and labels(e)[len(was):] == ["Attach 3 to cam"],
             f"a picture and two documents attached to a clip: the picture kept in the project, the documents linked and named, one undo step ({labels(e)[len(was):]}, {[p.get('editbrain.name') for _, p in got]})")
    c.expect("picture (name and data) or a document (url)" in refusal(lambda: e.attach(cam, [{}])) and len(held(cam)) == 3, "refused: something that is neither")
    note = e.add_annotation(cam, "editbrain.note", 0, 0, {"editbrain.text": "first"}, label="Add a note")
    was = labels(e)
    new = e.add_annotation(cam, "editbrain.note", 0, 0, {"editbrain.text": "second"}, label="Change a note", replaces=note)
    ids = [x["id"] for x in e.project(annotations_of=[cam])["annotations"]]
    c.expect(new != note and note not in ids and new in ids and [p.get("editbrain.text") for k, p in held(cam) if k == "editbrain.note"] == ["second"] and labels(e)[len(was):] == ["Change a note"],
             "a note put in another's place: the other gone, one undo step")
    e.undo()
    c.expect([p.get("editbrain.text") for k, p in held(cam) if k == "editbrain.note"] == ["first"], "undone: the first note back")
    was = labels(e)
    e.remove_annotation(added[1:] + [note], label="Remove 3 from the clip")
    c.expect([k for k, _ in held(cam)] == ["editbrain.image"] and labels(e)[len(was):] == ["Remove 3 from the clip"], "three taken off the clip: one undo step")
    c.expect(refusal(lambda: e.remove_annotation([added[0], 987654])) != "" and len(held(cam)) == 1, "one of them not there: none is taken off")

    was = labels(e)
    e.set_properties([(cam, "editbrain.color", "#aa3322"), (snd, "editbrain.color", "#aa3322")], label="Color 2 clips")
    c.expect(all(e.object(i)["props"].get("editbrain.color") == "#aa3322" for i in (cam, snd)) and labels(e)[len(was):] == ["Color 2 clips"], "two clips given a color in the bin: one undo step")
    cam2 = e.put_in_bin(a, media=[{"key": rows[0]["key"], "name": "cam 2"}])["made"][0]
    was = labels(e)
    e.set_clip_colour([cam], "rec709", label="Camera spaces", also=[([cam2], "slog3-sgamut3cine")])
    c.expect((e.clip_colour(cam)["input"], e.clip_colour(cam2)["input"]) == ("rec709", "slog3-sgamut3cine") and labels(e)[len(was):] == ["Camera spaces"],
             f"two clips each given its own input: one undo step ({e.clip_colour(cam)['input']}, {e.clip_colour(cam2)['input']})")
    e.undo()
    c.expect((e.clip_colour(cam)["input"], e.clip_colour(cam2)["input"]) == ("auto", "auto"), "undone: both as their files say")

    def listed(bin):
        return e.object(bin)["props"][CONTENTS]

    def named(seq):
        return next(q["name"] for q in e.sequence_names() if q["id"] == seq)

    reel = e.new_sequence("Reel 2", tracks=["V1", "A1"], bin=a)["sequence"]
    other_reel = e.new_sequence("Reel 3 v2", tracks=["V1", "A1"], bin=a)["sequence"]
    e.edit_source("overwrite", reel, cam, ["V1", "A1"], 0, 48 * F, 0)
    was = labels(e)
    got = e.new_versions([reel, other_reel], bin=a)
    v2, v3 = got["made"]
    c.expect(got["names"] == ["Reel 2 v2", "Reel 3 v3"] and [named(v) for v in got["made"]] == got["names"] and listed(a) == [cam, snd, cam2, reel, v2, other_reel, v3]
             and labels(e)[len(was):] == ["Duplicate 2 sequences"], f"a version of each of two sequences, each with the next number, beside it in the bin: one undo step ({got['names']}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(listed(a) == [cam, snd, cam2, reel, other_reel] and len(e.sequence_names()) == 2, "undone: both gone, the bin as it was")
    e.redo()
    was = labels(e)
    mine = e.new_version(reel, bin=a, label="Duplicate Reel 2")
    c.expect(named(mine) == "Reel 2 v3" and listed(a)[listed(a).index(reel) + 1] == mine and labels(e)[len(was):] == ["Duplicate Reel 2"], f"one more, unnamed: the next number no sequence has ({named(mine)})")
    was = labels(e)
    got = e.new_versions([reel], new_bin="Reel 2 mine bin")
    c.expect(e.object(got["bin"])["props"][NAME] == "Reel 2 mine bin" and listed(got["bin"]) == got["made"] and len(labels(e)) == len(was) + 1, "a version in a new bin made for it: one undo step")
    c.expect("not both" in refusal(lambda: e.new_versions([reel], bin=a, new_bin="x")) and "no sequence" in refusal(lambda: e.new_versions([987654])), "refused: a bin and a new bin; a sequence there is not")

    e.set_property(e.timeline(v2)["tracks"][1]["items"][0]["id"], "editbrain.gain", 0.5)
    keys = [d["key"] for d in e.compare(reel, v2)["changes"]]
    was = labels(e)
    took = e.take_changes(None, v2, keys, label="Take a change", make_of=[reel], bin=a)
    result = took["made"][0]
    c.expect(len(keys) == 1 and not e.compare(result, v2)["changes"] and listed(a)[listed(a).index(reel) + 1] == result and named(result) == "Reel 2 v5" and labels(e)[len(was):] == ["Take a change"],
             f"a first take: the result made, a new version beside the first side in the bin, and the change taken into it, one undo step ({named(result)}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(result not in listed(a) and result not in [q["id"] for q in e.sequence_names()], "undone: the result gone with its take")

    was = labels(e)
    e.set_sequence_format(reel, size=(1280, 720), name="Reel 2 small")
    c.expect(named(reel) == "Reel 2 small" and e.sequence_format(reel)["size"] == (1280, 720) and labels(e)[len(was):] == ["Sequence settings"], "a sequence named and sized: one undo step")
    e.undo()
    c.expect(named(reel) == "Reel 2" and e.sequence_format(reel)["size"] != (1280, 720), "undone: its name and size back")
    e.set_sequence_format(reel, name="Reel 2 again")
    c.expect(named(reel) == "Reel 2 again", "named only")

    e.wait_ingest(e.ingest("", [SOURCE], location="test-media", transcribe=False, faces=False), timeout=300)
    lut = os.path.join(dirpath, "view.cube")
    with open(lut, "w", encoding="utf-8") as f:
        f.write("LUT_3D_SIZE 2\n" + "".join(f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
    was = labels(e)
    name = e.import_lut(lut, takes="rec709", gives="rec709", viewing=True)
    c.expect(name == "view.cube" and e.color_management()["viewing_lut"]["name"] == "view.cube" and labels(e)[len(was):] == ["viewing LUT"], "a LUT file copied in and made the viewing LUT by one command: an undo step")
    e.undo()
    c.expect(not e.color_management()["viewing_lut"]["name"] and "view.cube" in e.color_management()["viewing_lut"]["luts"], "undone: no viewing LUT, the file still in the library")
    e.close_project()

    backup = os.path.join(dirpath, "old (before bins).ebp")
    restored = os.path.join(dirpath, "old restored.ebp")
    for f in (backup, restored):
        if os.path.exists(f):
            os.remove(f)
    db = sqlite3.connect(backup)
    db.executescript("""CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
        CREATE TABLE journal (n INTEGER PRIMARY KEY, label TEXT NOT NULL, changes TEXT NOT NULL, undo TEXT NOT NULL);
        CREATE TABLE snapshots (n INTEGER PRIMARY KEY, state TEXT NOT NULL);
        CREATE TABLE versions (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
        CREATE TABLE view (target INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (target, key));
        CREATE TABLE files (id INTEGER PRIMARY KEY, name TEXT NOT NULL, data BLOB NOT NULL);
        INSERT INTO meta VALUES ('schema', 2), ('head', 0), ('version', 1), ('uid', 42);""")
    db.commit()
    db.close()
    c.expect(refusal(lambda: e.open_project(backup)) != "", "a backup from before bins is never opened itself")
    e.restore_backup(backup, restored, open=True)
    c.expect(e.project(header=True).get("path") == restored and os.path.exists(backup), "a backup copied as a project of its own and opened, by one command")
    e.close_project()


def moved_media(c, e, dirpath):
    print("== Media that has moved, while the old place can still be read")
    import shutil
    import tempfile
    # Outside the check's folder, which is a media location of its own.
    base = tempfile.mkdtemp(prefix="editbrain-moved-")
    old, new = os.path.join(base, "old"), os.path.join(base, "new")
    os.makedirs(old)
    e.set_media_location("moved_old", old)
    rows = e.wait_ingest(e.ingest(os.path.join(old, "lib"), [SOURCE], transcribe=False, faces=False), timeout=300)
    key = rows[0]["key"]
    lid = key.rpartition("#")[0]
    fresh_project(e, os.path.join(old, "MyFilm.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "moved", "editbrain.contents": []})
    e.put_in_bin(the_bin, media=[{"key": key, "name": "cam"}])
    e.close_project()
    # A copy of the project and its library on another drive: the library's folder named
    # as editbrain names one, the old place still there and still a media location.
    os.makedirs(new)
    shutil.copy2(os.path.join(old, "MyFilm.ebp"), new)
    shutil.copytree(os.path.join(old, "MyFilm Bins"), os.path.join(new, "MyFilm Bins"))
    beside = os.path.join(new, f"MyFilm_{lid[:6]}_edit1")
    shutil.copytree(os.path.join(old, "lib"), beside)

    def where():
        return next((os.path.realpath(x["path"]) for x in e.libraries() if x["id"] == lid and x.get("online")), None)

    e.open_project(os.path.join(old, "MyFilm.ebp"))
    c.expect(where() == os.path.realpath(os.path.join(old, "lib")), f"the project where it was uses the library where it was ({where()})")
    e.close_project()
    e.open_project(os.path.join(new, "MyFilm.ebp"))
    c.expect(where() == os.path.realpath(beside), f"the copy opened uses the library beside it, not the one remembered where it was, which can still be read ({where()})")
    c.expect(e.media_info(key) is not None, "its media is there")
    e.close_project()
    # A media location removed: the libraries remembered in it are looked for again.
    e.set_media_location("moved_new", new)
    e.set_media_location("moved_new", "")
    c.expect(where() == os.path.realpath(os.path.join(old, "lib")), f"the media location it was remembered in removed, the library is found in the locations left ({where()})")
    e.set_media_location("moved_old", "")
    c.expect(where() is None, f"none of the locations left holding it, it is not found ({where()})")
    shutil.rmtree(base, ignore_errors=True)


def in_one_go(c, e, dirpath):
    print("== What a person does in one go: one command")
    library = fresh_library(LIBRARIES)
    rows = e.wait_ingest(e.ingest(library, [SOURCE], transcribe=False, faces=False), timeout=300)
    fresh_project(e, os.path.join(dirpath, "in one go.ebp"))
    the_bin = e.add_object("editbrain.bin", {"editbrain.name": "in one go", "editbrain.contents": []})
    cam = e.put_in_bin(the_bin, media=[{"key": rows[0]["key"], "name": "cam"}])["made"][0]
    seq = e.new_sequence("in one go", tracks=["V1", "A1"], bin=the_bin)["sequence"]
    v1, a1 = (t["id"] for t in e.timeline(seq)["tracks"])
    e.edit_source("overwrite", seq, cam, ["V1"], 0, 48 * F, 0)
    e.edit_source("overwrite", seq, cam, ["V1"], 100 * F, 48 * F, 48 * F)

    def tracks():
        return e.timeline(seq)["tracks"]

    def items(track):
        return next(t["items"] for t in tracks() if t["id"] == track)

    def named(label):
        return next((t for t in tracks() if t["label"] == label), None)

    def contents():
        return e.object(the_bin)["props"]["editbrain.contents"]

    def name_of(clip):
        return e.object(clip)["props"]["editbrain.name"]

    # Generated clips: made, listed and cut in.
    was = labels(e)
    black = e.new_generated("color", bin=the_bin)
    c.expect(black["name"] == "Black" and black["items"] == [] and contents()[-1] == black["clip"] and labels(e)[len(was):] == ["New color Black"]
             and e.title(black["clip"])["title"]["fill"]["stops"][0]["colour"] == "#000000",
             f"a color clip with no sequence in the record monitor: black, named after its color, listed in its bin, one undo step ({black}, {labels(e)[len(was):]})")
    again = e.new_generated("color", fill={"kind": "solid", "stops": [{"colour": "#000000", "at": 0}]})
    ramp = e.new_generated("color", fill={"kind": "linear", "stops": [{"colour": "#000000", "at": 0}, {"colour": "#ffffff", "at": 1}]}, cut_in=True)
    red = e.new_generated("color", fill={"kind": "solid", "stops": [{"colour": "#C02010", "at": 0}]}, name="  ")
    c.expect((again["name"], ramp["name"], red["name"]) == ("Black 2", "Gradient", "#c02010") and ramp["items"] == [] and again["clip"] not in contents(),
             f"the next black is Black 2, a gradient Gradient, any other color its own; with no bin named it is in none ({again['name']}, {ramp['name']}, {red['name']})")
    e.undo()
    e.undo()
    e.undo()
    e.undo()
    c.expect(contents() == [cam, seq] and labels(e) == was, "undone: each clip and its place in the bin gone together")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(12)
    was = labels(e)
    v2 = e.add_track(seq, "video", "V2")
    got = e.new_generated("color", fill={"kind": "solid", "stops": [{"colour": "#ffffff", "at": 0}]}, bin=the_bin, cut_in=True, patch={"V1": v2})
    on = items(v2)
    c.expect(got["name"] == "White" and [i["id"] for i in on] == got["items"] and (on[0]["start"], on[0]["dur"]) == (12 * F, 120 * F) == (got["at"], got["dur"])
             and labels(e)[len(was):] == ["new track V2", "New color White"] and len(items(v1)) == 2,
             f"cut in at the record playhead for 5 seconds on the track V1 is patched to, over nothing else: one undo step ({got}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(items(v2) == [] and contents() == [cam, seq], "undone: not cut in, not in the bin, no clip")
    got = e.new_generated("color", cut_in=True)
    c.expect([i["id"] for i in items(v1) if i["start"] == 12 * F] == got["items"], "with no patch said: on the sequence's first picture track")
    e.undo()
    e.remove_track(seq, [v2])
    was = labels(e)
    bars = e.new_generated("bars", bin=the_bin, cut_in=True)
    sound = [t for t in tracks() if t["kind"] == "Audio"]
    c.expect(name_of(bars["clip"]) == bars["name"] == "Bars and tone" and len(bars["items"]) == 3 and [t["label"] for t in sound] == ["A1", "A2"] and all(len(t["items"]) == 1 for t in sound)
             and bars["at"] == 12 * F and labels(e)[len(was):] == ["New bars and tone"] and e.clips([bars["clip"]])[0]["generated"] == "bars",
             f"bars and tone cut in whole, each of its tracks on the track of its name, the A2 the sequence lacked added: one undo step ({bars}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(named("A2") is None and len(items(v1)) == 2 and contents() == [cam, seq], "undone: the track added, the items and the clip gone together")
    was = labels(e)
    layer = e.new_generated("adjustment", bin=the_bin, cut_in=True)
    top = named("V2")
    c.expect(top is not None and [i["id"] for i in top["items"]] == layer["items"] and len(items(v1)) == 2 and labels(e)[len(was):] == ["New adjustment layer"],
             f"an adjustment layer goes above the picture, on a track added for it, nothing below written over ({layer}, {labels(e)[len(was):]})")
    e.seek_frame(300)
    more = e.new_generated("adjustment", cut_in=True)
    c.expect([i["id"] for i in named("V2")["items"]][-1:] == more["items"] and named("V3") is None, "the next, where that track is free, goes on it: no track added")
    e.undo()
    e.undo()
    e.seek_frame(12)
    made = e.new_generated("silence")
    c.expect(made["items"] == [] and e.clips([made["clip"]])[0]["generated"] == "silence" and "no generated clip" in refusal(lambda: e.new_generated("noise"))
             and bool(refusal(lambda: e.new_generated("bars", bin=999_999_999))), "only made when not asked to cut it in; a kind there is none of and a bin that is none: refused")
    e.undo()

    # A second window to correct.
    first, second = (i["id"] for i in items(v1))
    was = labels(e)
    win = e.isolate(second)
    top = named("V2")
    stack = e.matte(win["item"])["sources"]
    c.expect(top is not None and win["track"] == top["id"] and [(i["id"], i["start"], i["dur"]) for i in top["items"]] == [(win["item"], 48 * F, 48 * F)]
             and name_of(win["clip"]) == "Window" and [(s["id"], s["kind"], [round(v, 4) for v in s["centre"] + s["size"]], s["feather_inner"] + s["feather_outer"]) for s in stack] == [(win["source"], "ellipse", [0.5, 0.5, 0.4, 0.5], 40.0)]
             and labels(e)[len(was):] == ["Isolate"],
             f"a window over an item: an adjustment layer for the whole of it on a track above, an ellipse its mask, one undo step ({win}, {labels(e)[len(was):]}, {stack}, {top and top['items']})")
    e.undo()
    c.expect(named("V2") is None and labels(e) == was, "undone: the layer, its track and its clip gone")
    c.expect("not an item" in refusal(lambda: e.isolate(999_999_999)), "what is no item: refused")

    # Settings on several items, each keeping something of its own.
    def comp(item):
        return e.compositing(item)["compositing"]

    e.set_compositing(first, {"scale": [1.0, 2.0], "flip": [True, False]})
    e.set_compositing(second, {"scale": [3.0, 4.0]})
    was = labels(e)
    e.set_compositing(first, {"scale": [0.5, 2.0]}, label="Scale X", also=[(second, {"scale": [0.5, 4.0]})])
    c.expect(comp(first)["scale"] == [0.5, 2.0] and comp(second)["scale"] == [0.5, 4.0] and labels(e)[len(was):] == ["Scale X"],
             f"one half of a pair set on two items, each keeping its other half: one undo step ({comp(first)['scale']}, {comp(second)['scale']})")
    e.undo()
    c.expect(comp(first)["scale"] == [1.0, 2.0] and comp(second)["scale"] == [3.0, 4.0], "undone: both back")
    was = labels(e)
    e.set_compositing([first, second], flip="horizontal", label="Flip horizontally")
    c.expect(comp(first)["flip"] == [False, False] and comp(second)["flip"] == [True, False] and labels(e)[len(was):] == ["Flip horizontally"],
             "flipped: each turned over from how it was, one undo step")
    e.set_compositing([first, second], flip="vertical")
    c.expect(comp(first)["flip"] == [False, True] and comp(second)["flip"] == [True, True] and "horizontal" in refusal(lambda: e.set_compositing(first, flip="sideways")), "the other way; a way there is none of: refused")
    e.set_compositing(first, {"effects": [{"effect": "sharpen"}]})
    was = labels(e)
    e.set_compositing([first, second], add_effect="blur", label="Add blur")
    c.expect([x["effect"] for x in comp(first)["effects"]] == ["sharpen", "blur"] and [x["effect"] for x in comp(second)["effects"]] == ["blur"] and labels(e)[len(was):] == ["Add blur"],
             "an effect added at the end of each item's own, one undo step")
    e.set_compositing(second, {"effects": [{"effect": "blur"}] * 8})
    words = refusal(lambda: e.set_compositing([first, second], add_effect="mosaic"))
    c.expect("at most 8 effects" in words and len(comp(first)["effects"]) == 2, f"one with no room: refused, and none is given it ({words!r})")
    e.set_compositing(first, {"mask_shape": "ellipse", "mask_feather": 5.0})
    e.add_matte_source(second, kind="rectangle")
    e.add_matte_source(second, kind="ellipse")
    was = labels(e)
    e.set_compositing([first, second], no_mask=True, label="Remove mask")
    c.expect(comp(first)["mask_shape"] == "none" and comp(first)["mask_feather"] == 20.0 and e.matte(first)["sources"] == [] and e.matte(second)["sources"] == [] and labels(e)[len(was):] == ["Remove mask"],
             f"the whole mask off both: the one mask and every source of a stack, one undo step ({labels(e)[len(was):]})")
    e.undo()
    c.expect(len(e.matte(second)["sources"]) == 2 and len(e.matte(first)["sources"]) == 1, "undone: back")

    # A look LUT copied in and chosen.
    lut = os.path.join(dirpath, "look.cube")
    with open(lut, "w", encoding="utf-8") as f:
        f.write("LUT_3D_SIZE 2\n" + "".join(f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
    was = labels(e)
    name = e.import_lut(lut, cam, takes="rec709", gives="rec709", look_of=[first, second])
    c.expect(name == "look.cube" and e.correction(first)["correction"]["look"] == e.correction(second)["correction"]["look"] == "look.cube" and labels(e)[len(was):] == ["Color look"]
             and os.path.exists(os.path.join(library, "luts", "look.cube")),
             f"a LUT file copied into the clip's library and made two items' look by one command: one undo step ({name}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(e.correction(first)["correction"].get("look") in (None, ""), "undone: no look, the file still in the library")
    c.expect(bool(refusal(lambda: e.import_lut(lut, cam, look_of=[a1]))), "what takes no correction: refused")

    # A title made and cut in, as a preset is tried over the cut.
    e.seek_frame(24)
    was = labels(e)
    title = e.add_title("Tried", {"text": "Tried"}, cut_in=True, label="Preview a title preset")
    top = named("V2")
    c.expect(top is not None and len(top["items"]) == 1 and top["items"][0]["start"] == 24 * F and labels(e)[len(was):] == ["Preview a title preset"] and name_of(title) == "Tried",
             f"a title made and cut in over the picture by one command: one undo step ({labels(e)[len(was):]})")
    e.undo()
    e.begin("Preview a title preset", preview=True)
    e.add_title("Tried", {"text": "Tried"}, cut_in=True)
    seen = named("V2") is not None
    e.abort()
    c.expect(seen and named("V2") is None and labels(e) == was, "in a preview it shows, and is gone with the preview: no undo step")

    # Several strokes changed, and taken away.
    e.seek_frame(10)
    time.sleep(0.3)

    def stroke(points):
        e.begin_stroke(first, "colour", brush={"size": 40, "hardness": 1.0, "opacity": 1.0, "spacing": 0.1, "pressure": "neither"})
        e.update_stroke([list(p) + [1.0] for p in points])
        return e.commit_stroke()["stroke"]

    def strokes(item):
        return {r["id"]: r for r in e.paint(item)["strokes"]}

    one, two, three = stroke([(100, 100), (200, 120)]), stroke([(300, 200), (350, 260)]), stroke([(500, 300), (520, 340)])
    e.seek_frame(20)
    time.sleep(0.3)
    before = strokes(first)
    was = labels(e)
    e.set_stroke(first, one, label="Extend the strokes to here", also=[(first, two, {"extend_to": "playhead"})], extend_to="playhead")
    now = strokes(first)
    c.expect(now[one]["to"] == now[two]["to"] > before[one]["to"] and now[three] == before[three] and labels(e)[len(was):] == ["Extend the strokes to here"],
             f"two strokes made to reach the frame shown, the third as it was: one undo step ({before[one]['to']} to {now[one]['to']}, {labels(e)[len(was):]})")
    e.undo()
    c.expect(strokes(first) == before, "undone: both as they were")
    was = labels(e)
    e.remove_stroke(first, one, also=[(first, three)])
    c.expect(list(strokes(first)) == [two] and labels(e)[len(was):] == ["Remove strokes"], f"two strokes taken away, one left: one undo step ({labels(e)[len(was):]})")
    words = refusal(lambda: e.remove_stroke(first, two, also=[(first, 999)]))
    c.expect("no stroke 999" in words and list(strokes(first)) == [two], f"one that is no stroke: refused, none taken away ({words!r})")
    e.undo()
    c.expect(sorted(strokes(first)) == sorted([one, two, three]), "undone: all three back")

    # A tracked point put right by hand, and tracked on.
    def wait_pass(pid):
        t0 = time.time()
        while time.time() - t0 < 30:
            p = next(x for x in e.passes() if x["id"] == pid)
            if p["state"] not in ("running", "held"):
                return p
            time.sleep(0.03)
        return p

    p = wait_pass(e.start_pass("constant", cam, 0, 9, params={"x": 0.25, "y": 0.75}))
    track = p["track"]

    def samples():
        return {int(s[0]): [round(v, 4) for v in s[1:4]] for s in e.track(track)["samples"]}

    was = labels(e)
    none = e.start_pass("constant", cam, 4, 4, track=track, correct=[0.5, 0.6])
    c.expect(none == 0 and samples()[4] == [0.5, 0.6, 1.0] and samples()[3] == samples()[5] != [0.5, 0.6, 1.0] and len(samples()) == 10 and len(labels(e)) == len(was) + 1,
             f"a point put right on one frame: its sample there set, sure, the rest as they were, one undo step, no pass run ({samples()[4]})")
    p = wait_pass(e.start_pass("constant", cam, 6, 9, track=track, correct=[0.4, 0.3]))
    got = samples()
    c.expect(p["state"] == "done" and got[6][:2] == [0.4, 0.3] and all(got[f][:2] == [0.4, 0.3] for f in (7, 8, 9)) and got[5][:2] == [0.25, 0.75],
             f"put right and tracked on by one command: the pass goes from where it was put over what came after ({[got[f][:2] for f in (5, 6, 9)]})")
    c.expect("[x, y]" in refusal(lambda: e.start_pass("constant", cam, 4, 4, track=track, correct=[0.5])), "a place that is not [x, y]: refused")
    e.close_project()


if __name__ == "__main__":
    main()
