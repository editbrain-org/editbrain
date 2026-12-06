#!/usr/bin/env bash
# M1 acceptance check. Ingests the mixed test folder, interrupts the queue partway,
# resumes it, and checks every result against the media spec and the catalog.
# Usage: scripts/m1_check.sh <work dir>
set -euo pipefail
cd "$(dirname "$0")/.."
work=${1:?usage: m1_check.sh <work dir>}
src=$work/m1src
lib=$work/m1lib
bin=target/release/editbrain-ingest

cargo build --release -q -p ingest
[ -d "$src" ] || scripts/m1_fixtures.sh "$src" > /dev/null
rm -rf "$lib"
$bin --library "$lib" add "$src"

echo "== first run, killed once two jobs have finished"
$bin --library "$lib" run --workers 2 &
pid=$!
db=$lib/catalog.db
until python3 -c "import sqlite3,sys; c=sqlite3.connect('$db'); sys.exit(0 if c.execute(\"select count(*) from jobs where state='done'\").fetchone()[0] >= 2 else 1)" 2>/dev/null; do
  sleep 0.2
done
kill -9 $pid
wait $pid 2>/dev/null || true
before=$(python3 -c "import sqlite3; c=sqlite3.connect('$db'); print(sorted(r[0] for r in c.execute(\"select id from jobs where state='done'\")))")
echo "finished before the kill: jobs $before"

echo "== resumed run"
$bin --library "$lib" run --workers 2
$bin --library "$lib" status

echo "== checks"
python3 - "$db" "$before" "$lib" <<'EOF'
import sqlite3, sys, ast, subprocess
db, before, lib = sys.argv[1], ast.literal_eval(sys.argv[2]), sys.argv[3]
c = sqlite3.connect(db)
jobs = {r[0]: r for r in c.execute("select id, source, state, attempts, note from jobs")}
media = {r[0]: r for r in c.execute(
    "select j.source, m.path, m.width, m.height, m.profile, m.rate_num, m.rate_den, m.frames, m.timecode,"
    " m.drop_frame, m.reel, m.audio_tracks, m.conformed_from, m.deinterlaced, m.in_place, m.source_hash"
    " from jobs j join media m on m.id = j.media_id")}
name = lambda p: p.rsplit('/', 1)[-1]
by = {name(k): v for k, v in media.items()}
fails = []
def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok: fails.append(what)

for j in before:
    check(jobs[j][3] == 1, f"job {j} finished before the kill was not redone")
expected = {"a001_h264_1080p2398.mov", "b002_hevc10_uhd25.mov", "c003_h264_1080i.mov",
            "d004_phone_vfr.mp4", "e005_dnxhr_ready.mov"}
check(set(by) == expected, "every media file was ingested")
states = {name(r[1]): r[2] for r in jobs.values()}
check(states.get("f006_hevc12.mov") == "rejected", "12-bit source rejected: render it to 10-bit first")
check(states.get("notes.txt") == "rejected", "non-media file rejected")
a, b, i, v, e = (by.get(k) for k in sorted(expected))
check(a and a[4] == "DNXHR HQ" and (a[5], a[6]) == (24000, 1001), "8-bit H.264 -> DNxHR HQ at 23.976")
check(a and a[8] == "01:00:00:00" and a[10] == "A001", "timecode and reel name kept")
check(a and a[11] == 2, "stereo source -> two mono tracks")
check(b and b[4] == "DNXHR HQX" and (b[2], b[3]) == (3840, 2160), "10-bit HEVC UHD -> DNxHR HQX at native size")
check(b and b[11] == 4, "4-channel source -> four mono tracks")
check(i and i[13] == 1 and (i[5], i[6]) == (30000, 1001), "1080i deinterlaced at its frame rate (29.97p)")
check(i and i[8] == "10:00:00;00" and i[9] == 1, "drop-frame timecode kept")
check(v and v[12] is not None and (v[5], v[6]) == (30, 1), "variable-rate phone clip conformed to 30 and logged")
check(e and e[14] == 1, "in-spec DNxHR indexed in place, not transcoded")
check(all(m[15] and len(m[15]) == 64 for m in media.values()), "every file links to its source with a content hash")
for m in media.values():
    r = subprocess.run(["target/release/editbrain-ingest", "--library", lib, "validate", m[1]], capture_output=True, text=True)
    check(r.returncode == 0, f"{name(m[1])} passes validation again from disk")
sys.exit(1 if fails else 0)
EOF
