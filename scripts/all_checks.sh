#!/usr/bin/env bash
# The whole check suite, on an engine and settings of its own: $EDITBRAIN_CONFIG holds
# the checks' settings, preferences and library list, $EDITBRAIN_CACHE their cache (the
# word index, read copies, sound indexes), $EDITBRAIN_SOCKET their engine, so a run
# never touches the user's settings, cache, projects or media.
#
#     DISPLAY=:0 setsid --wait bash scripts/all_checks.sh <folder for logs and work>
#
# ONLY="m5b api_reference" runs just those checks (and skips cargo test).
# GROUP="faces" runs a group's (shell, engine, faces, modern, paper, flow, lanes, screen,
# or a pattern on the names: GROUP="bin*"); scripts/check_groups.py --list names them.
# LANES=0 runs every check one after another (see Lanes, below); STAMP=1 times each line
# of the checks' logs.
#
# The user's engine must not be running (the checks' windows and timings share the one
# screen and GPU); the checks' engine is started here if it isn't already.
set -u
cd "$(dirname "$0")/.."
S=${1:?give a folder for the logs and work}
if [ -n "${GROUP:-}" ]; then
  # shellcheck disable=SC2086
  names=$(python3 scripts/check_groups.py $GROUP) || exit 2
  export ONLY="${ONLY:+$ONLY }$names"
  echo "== $GROUP: $(wc -w <<< "$names") checks"
  unset GROUP  # the script started again (the idle inhibitor, below) has them in ONLY
fi
# A source file git does not know would be checked here and missing from the commit: the
# checks pass and what is merged is broken. A new file is added (git add) before a run.
new=$(git ls-files --others --exclude-standard -- python crates proto scripts 2>/dev/null)
[ -z "$new" ] || { echo "files git does not know (git add them first, or remove them):"; echo "$new"; exit 2; }
mkdir -p "$S"
# One run at a time on this machine, from whichever worktree: the runs share the checks'
# engine, settings and screen, so a second waits here until the first is done. The lock
# goes with this script's process (fd 9, kept from the engine it starts); the script
# started again under an idle inhibitor (below) holds it already.
LOCK=${XDG_RUNTIME_DIR:-/tmp}/editbrain-checks.lock
if [ -z "${EDITBRAIN_CHECKS_LOCKED:-}" ]; then
  exec 9<>"$LOCK"
  if ! flock -n 9; then
    echo "== waiting for the check run already going: $(cat "$LOCK" 2>/dev/null)"
    flock 9
    echo "== its turn now"
  fi
  echo "$(pwd), since $(date +%H:%M) (pid $$)" > "$LOCK"
  export EDITBRAIN_CHECKS_LOCKED=1
fi
export PYTHONPATH=python/editbrain_api
# The checks run against the Python API made from proto/ as it is now.
bash scripts/gen_python_api.sh
export EDITBRAIN_CONFIG=${EDITBRAIN_CONFIG:-$HOME/.local/share/editbrain-checks}
# Kept from run to run, as a person's is: what the timing checks find made already (a
# long file's sound index, read copies) is there for them as it would be.
export EDITBRAIN_CACHE=${EDITBRAIN_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/editbrain-checks}
export EDITBRAIN_SOCKET=${EDITBRAIN_SOCKET:-${XDG_RUNTIME_DIR:-/tmp}/editbrain-checks/engine.sock}
# The checks run only from here (or windows_checks.py), on this engine: editbrain.runtime's
# guard_checks refuses a check started any other way.
export EDITBRAIN_CHECKS=1
# Every face loaded, those not shown yet too (shells.HIDDEN), so each is held to its checks.
export EDITBRAIN_SHOW_FACES=paper
# The engine's workers and services stood in for (the face worker, the voice services,
# generation's services and ComfyUI): scripts/checks_setup.py has them, for this runner and
# windows_checks.py alike. Each lane has generation addresses of its own (below).
eval "$("$(pwd -P)/.venv/bin/python" scripts/checks_setup.py --sh)"
# The test media by its real path: the engine names a path it is given by the real one, so a
# check that compares the library it asked for with the one the engine reports finds
# nothing when ~/editbrain-test is a link to another drive.
TEST_MEDIA=$(realpath -m "${EDITBRAIN_TEST_MEDIA:-$HOME/editbrain-test}")
# On a Wayland desktop the checks' windows go on XWayland, like the shell's: the engine
# draws its monitors by X11 window id. The desktop's own choice for Qt (Omarchy sets
# "wayland;xcb" for every program) is set aside; a check that asks for "offscreen" itself
# still gets it.
# Every window the checks open is named "editbrain-checks" for the window manager: the X11
# instance name here (i3, Openbox, KDE and others match it), and the shells' class too
# (Hyprland matches the class: docs/testing.md, The screen).
export RESOURCE_NAME=editbrain-checks
if [ -n "${WAYLAND_DISPLAY:-}" ]; then
  [ -n "${DISPLAY:-}" ] || { echo "the checks need XWayland on a Wayland desktop (no DISPLAY)"; exit 2; }
  case "${QT_QPA_PLATFORM:-}" in ""|wayland*) export QT_QPA_PLATFORM=xcb ;; esac
  # There the shell takes its interface size from the desktop's GDK_SCALE (200% on a 2x
  # screen); the checks measure in pixels at 100%, as on an unscaled X11 desktop.
  export GDK_SCALE=1
fi
# The checks' windows have to be on a screen that is on and unlocked: a locked session's
# screens are off, frames are held back and screen reads come back stale.
why=$(cd python && ../.venv/bin/python -c "from check_media import asleep; print(asleep())" 2>/dev/null)
[ -z "$why" ] || { echo "the checks need the screen on and unlocked: $why"; exit 2; }
# And kept so while they run: idle (the screensaver, a lock) held off, and given back as
# it was when they end, finished or stopped. Omarchy has its own switch; elsewhere the
# login session's idle inhibitor (GNOME, KDE and others honor it).
if command -v omarchy >/dev/null 2>&1; then
  case "$(omarchy toggle idle status 2>/dev/null)" in
    *'"enabled":true'*) ;;  # held off already: left so
    *) omarchy toggle idle stay-awake >/dev/null 2>&1
       IDLE_BACK='omarchy toggle idle allow-idle >/dev/null 2>&1' ;;
  esac
elif command -v systemd-inhibit >/dev/null 2>&1 && [ -z "${EDITBRAIN_CHECKS_INHIBITED:-}" ]; then
  export EDITBRAIN_CHECKS_INHIBITED=1
  exec systemd-inhibit --what=idle --who="editbrain checks" --why="the checks need the screen on" "$0" "$@"
fi
# The libraries the checks make are cleared when the run ends, finished or stopped. A
# check's project gets a library of its own in the test media's folder, named for the
# project, six hex digits and this machine ("shell_3b3c3c_edit1"), a new one each run:
# hundreds were left after a few days of runs. Only folders that were not there when
# the run began, are named so and hold a catalog are deleted: the test media itself and
# anything from before are never touched.
ls -1 "$TEST_MEDIA" > "$S/test-media-before.txt" 2>/dev/null
clear_libraries() {
  [ -s "$S/test-media-before.txt" ] || return 0
  .venv/bin/python -c "from editbrain.client import Engine; Engine().close_project()" >/dev/null 2>&1
  .venv/bin/python - "$TEST_MEDIA" "$S/test-media-before.txt" <<'PY'
import os, re, shutil, sys
root, before = os.path.realpath(sys.argv[1]), set(open(sys.argv[2]).read().splitlines())
gone = size = 0
for name in sorted(os.listdir(root)):
    path = os.path.join(root, name)
    if (name in before or not re.search(r"_[0-9a-f]{6}_[^/]+$", name) or os.path.islink(path)
            or not os.path.isfile(os.path.join(path, "catalog.db"))):
        continue
    size += sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs if not os.path.islink(os.path.join(d, f)))
    shutil.rmtree(path, ignore_errors=True)
    gone += 1
if gone:
    print(f"== {gone} libraries the checks made are cleared ({size / 1e6:.0f} MB)")
PY
  : > "$S/test-media-before.txt"
}
SOCK=$EDITBRAIN_SOCKET
# Nothing is heard: the checks' engines play into a sink of the run's own that goes
# nowhere, and the desktop's sound is as it was. Made where PipeWire's (or PulseAudio's)
# pactl is; the engines are sent to it by name (PIPEWIRE_NODE for PipeWire's ALSA device,
# PULSE_SINK for PulseAudio's). The sink is kept from suspending, so its waking is never
# part of a timing. The run's own engine is stopped
# when the run ends, so none is left playing to the speakers once the sink is gone.
QUIET_SINK=editbrain_checks
QUIET_MODULE=
if command -v pactl >/dev/null 2>&1 && pactl info >/dev/null 2>&1; then
  if ! pactl list short sinks 2>/dev/null | awk '{print $2}' | grep -qx "$QUIET_SINK"; then
    QUIET_MODULE=$(pactl load-module module-null-sink sink_name=$QUIET_SINK "sink_properties=device.description=editbrain-checks session.suspend-timeout-seconds=0" 2>/dev/null)
  fi
  if pactl list short sinks 2>/dev/null | awk '{print $2}' | grep -qx "$QUIET_SINK"; then
    export PULSE_SINK=$QUIET_SINK PIPEWIRE_NODE=$QUIET_SINK
  fi
fi
quiet_end() {
  [ -n "${PIPEWIRE_NODE:-}" ] || return 0
  local pid
  pid=$(engine_pid 2>/dev/null)
  [ -n "$pid" ] && { kill "$pid" 2>/dev/null; for _ in $(seq 50); do [ -d /proc/$pid ] || break; sleep 0.1; done; }
  [ -n "$QUIET_MODULE" ] && pactl unload-module "$QUIET_MODULE" 2>/dev/null
  return 0
}
trap 'clear_libraries; eval "${IDLE_BACK:-}"; quiet_end' EXIT
trap 'exit 143' TERM INT
# The run's engines: this one, and the lanes' (below), each on a socket under here.
FAMILY=$(dirname "$SOCK")
# An engine on a socket other than the checks' own, said as whose it is: its socket and
# its program (which worktree built it). Nothing for the checks' own or one gone.
other_engine() {
  local env sock
  env=$(tr '\0' '\n' < /proc/$1/environ 2>/dev/null) || return 0
  sock=$(sed -n 's/^EDITBRAIN_SOCKET=//p' <<< "$env")
  [ -n "$sock" ] && [[ "$sock" != "$FAMILY"/* ]] && echo "pid $1, socket $sock, $(readlink /proc/$1/exe)"
}
others() { for pid in $(pgrep -x editbrain-engin); do other_engine $pid; done; }
for pid in $(pgrep -x editbrain-engin); do
  # One still exiting (a checks engine just stopped) cannot have its environment read:
  # it is given 3 s to go before it counts as the user's.
  for _ in $(seq 30); do
    [ -r /proc/$pid/environ ] && tr '\0' '\n' < /proc/$pid/environ >/dev/null 2>&1 && break
    [ -e /proc/$pid ] || break
    sleep 0.1
  done
  [ -e /proc/$pid ] || continue
  # The user's engine is one started without EDITBRAIN_SOCKET (scripts/editbrain's mine()
  # says so too). One on a socket of its own (a tutorial's, another worktree's test
  # engine) isn't, and doesn't stop a run: refusing it would keep a run from
  # starting beside an engine being worked on. Another checks run is
  # still waited for, by the lock above.
  if ! tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -q "^EDITBRAIN_SOCKET="; then
    echo "the user's engine is running (pid $pid): quit editbrain first"; exit 2
  fi
  # Any other engine (a tutorial's, another worktree's test engine) shares the GPU, the
  # decoders and the CPU with the checks, and their timings fail beside it:
  # refused too, naming it.
  # The checks' own, on this run's socket, is kept (or started again below).
  if [ "$(other_engine "$pid")" ]; then
    echo "another engine is running: $(other_engine "$pid"): stop it first"; exit 2
  fi
done
make_config() {
  mkdir -p "$EDITBRAIN_CONFIG"
  if [ ! -f "$EDITBRAIN_CONFIG/engine.conf" ]; then
    # The machine's measured speeds from the user's settings, and the test media's location.
    { echo "# editbrain engine defaults (the checks')"
      grep -E "^(working_space|measured_on|copy_mb_s|decode_busy_us) " "${XDG_CONFIG_HOME:-$HOME/.config}/editbrain/engine.conf" 2>/dev/null
      echo "location test-media = $TEST_MEDIA"; } > "$EDITBRAIN_CONFIG/engine.conf"
  fi
  # The test media's location as it is now (a settings folder made before it moved, or
  # before it was named by its real path, still names the old one).
  sed -i "s|^location test-media = .*|location test-media = $TEST_MEDIA|" "$EDITBRAIN_CONFIG/engine.conf"
  # Media locations the engine made for a check's own folders (media used where it lay)
  # go when the folder has, or when it is not in this run's folder: a run starts with
  # none left over from the last. (Each is gone through at every listing of the
  # libraries: hundreds left by earlier runs in other folders made that listing, and
  # the checks that time it, slower run by run.)
  python3 - "$EDITBRAIN_CONFIG/engine.conf" "$S" <<'PY'
import os, sys
path = sys.argv[1]
here = os.path.realpath(sys.argv[2]) + os.sep
lines = open(path, encoding="utf-8").read().splitlines()
made = {l.split(None, 1)[1].strip() for l in lines if l.startswith(("location_linked ", "location_read_only "))}
at = {l.split("=", 1)[0].split(None, 1)[1].strip(): l.split("=", 1)[1].strip() for l in lines if l.startswith("location ") and "=" in l}
gone = {n for n in made if not os.path.isdir(at.get(n, "")) or not (os.path.realpath(at[n]) + os.sep).startswith(here)}
# copy_project_check's own (copyproject-*), whose folder has gone, as a run stopped in it
# leaves them: a third place for a library makes ingesting into a bin ask where.
gone |= {n for n, p in at.items() if n.startswith("copyproject-") and not os.path.isdir(p)}
keep =[l for l in lines if not ((l.startswith(("location_linked ", "location_read_only ")) and l.split(None, 1)[1].strip() in gone)
                                 or (l.startswith(("location ", "location_was ")) and "=" in l and l.split("=", 1)[0].split(None, 1)[1].strip() in gone))]
# An output folder a check set in a run's folder that has since gone: a check that puts
# back the one it found is refused it, and leaves its own for the next run to find gone.
keep = [l for l in keep if not (l.startswith("output_folder") and "=" in l and not os.path.isdir(l.split("=", 1)[1].strip()))]
if keep != lines:
    open(path, "w", encoding="utf-8").write("\n".join(keep) + "\n")
PY
}
make_config
# Each check's time and the whole run's (how long a passing
# run takes), from here, the engine's start and cargo test included.
START=$SECONDS
: > "$S/times.txt"
: > "$S/failed.txt"
mins() { printf '%dm %02ds' $(($1 / 60)) $(($1 % 60)); }
[ -z "${ONLY:-}" ] && { echo "== cargo test"; t=$SECONDS; cargo test --release -q 2>&1 | grep -E "FAILED|panicked|test result: F|^error" || echo "cargo test: ok"; echo "  (cargo test $(mins $((SECONDS - t))))"; }
engine_pid() { for pid in $(pgrep -x editbrain-engin); do tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -qx "EDITBRAIN_SOCKET=$SOCK" && echo $pid; done | head -1; }
# One kept from an earlier run but built since (its program file replaced) would test
# the old code: stopped cleanly and started again.
old=$(engine_pid)
# So would one another worktree built: the engine checked is this one's.
exe=$([ -n "$old" ] && readlink /proc/$old/exe)
if [ -n "$old" ] && { [[ "$exe" == *"(deleted)" ]] || [ "$exe" != "$(pwd -P)/target/release/editbrain-engine" ]; }; then
  echo "== the checks' engine was built since it started, or is another worktree's ($exe): started again"
  .venv/bin/python -c "from editbrain.client import Engine; Engine().stop_engine()" 2>/dev/null
  for _ in $(seq 100); do [ -d /proc/$old ] || break; sleep 0.1; done
fi
start_engine() {
  # The checks' remembered libraries whose folders are gone are dropped before the engine
  # reads them: the engine keeps one whose whole folder is missing as away on a drive, so
  # every scratch folder deleted since leaves a row behind (531 of 900 at one time,
  # and the Media tab check, whose time grows with the rows, failed on them).
  .venv/bin/python - "$EDITBRAIN_CONFIG/libraries.json" <<'PY'
import json, os, sys
try:
    known = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit(0)
kept = {i: l for i, l in known.items() if os.path.isdir(l.get("at", ""))}
if len(kept) < len(known):
    for l in kept.values():
        l["seen"] = [p for p in l.get("seen", []) if os.path.isdir(p)]
    tmp = sys.argv[1] + ".tmp"
    json.dump(kept, open(tmp, "w"), indent=2)
    os.replace(tmp, sys.argv[1])
    print(f"== {len(known) - len(kept)} libraries the checks remembered are gone: forgotten ({len(kept)} left)")
PY
  setsid nohup ${EDITBRAIN_ENGINE_WRAP:-} target/release/editbrain-engine >> "$EDITBRAIN_CONFIG/engine.log" 2>&1 < /dev/null 9>&- &
  for _ in $(seq 100); do [ -S "$SOCK" ] && .venv/bin/python -c "from editbrain.client import Engine; Engine()" 2>/dev/null && break; sleep 0.1; done
  # Background rendering off for the checks: a render starting by itself in a check's
  # sequence would take the GPU and the decoders from what is measured. The renders check
  # turns it on for itself. And files that can be cut as they are, are used where they
  # are without the shell asking (the originals check asks for itself). Transcribing and
  # finding faces at ingest, on unless set off, are off: a check that wants them turns them on.
  .venv/bin/python scripts/checks_setup.py --preferences
}
# An engine of the checks' left from before the sink was made plays to the speakers: it
# is started again, into the sink.
old=$(engine_pid)
if [ -n "$old" ] && [ -n "${PIPEWIRE_NODE:-}" ] && ! tr '\0' '\n' < /proc/$old/environ 2>/dev/null | grep -qx "PIPEWIRE_NODE=$PIPEWIRE_NODE"; then
  kill "$old"; for _ in $(seq 50); do [ -d /proc/$old ] || break; sleep 0.1; done
fi
if [ -z "$(engine_pid)" ]; then
  start_engine
else
  .venv/bin/python scripts/checks_setup.py --preferences
fi
# The engine's core dumps since a time (seconds since 1970), as "PID time" lines.
dumps_since() {
  command -v coredumpctl >/dev/null 2>&1 || return 0
  coredumpctl list --no-pager --no-legend -q --since="@$1" 2>/dev/null | awk '/editbrain-engine/ {for (i = 1; i <= NF; i++) if ($i ~ /^[0-9]+$/ && $i > 1) {print $i, $2, $3; break}}'
}
T=$(.venv/bin/python -c "from editbrain.client import test_media; print(test_media())")
D=$T/m5
[ -f "$D/lib/catalog.db" ] || { echo "no test media at $T: make it with scripts/test_media.sh $T"; exit 2; }
ELOG=$(readlink /proc/$(engine_pid)/fd/2)
# Lanes: the checks named in scripts/parallel_checks.txt measure no timing and need no
# window on the screen, so they run side by side once the others are done, LANES of them
# at once (0: none, everything one after another as before), each lane on an engine,
# settings and socket of its own, its windows off screen. The checks that measure timing
# never run beside another engine. LANES_ALL=1 puts every check in a lane (to find which
# can go there: it proves nothing about the ones that measure timing).
LANES=${LANES:-6}
: > "$S/lanes.queue"
in_lanes() {
  [ "$LANES" -gt 0 ] || return 1
  [ -n "${LANES_ALL:-}" ] && return 0
  grep -qx "$1" scripts/parallel_checks.txt 2>/dev/null
}
lane() {
  LANE=$1
  local base=$SOCK
  export EDITBRAIN_CONFIG=$EDITBRAIN_CONFIG-lane$LANE EDITBRAIN_SOCKET=$FAMILY/lane$LANE/engine.sock
  export QT_QPA_PLATFORM=offscreen
  export EDITBRAIN_GEN_SERVICES_AT="http://127.0.0.1:$((47420 + 2 * LANE))" EDITBRAIN_GEN_COMFY_AT="http://127.0.0.1:$((47421 + 2 * LANE))"
  SOCK=$EDITBRAIN_SOCKET
  mkdir -p "$(dirname "$SOCK")"
  # A lane's settings made anew each run: its list of recent projects from the run
  # before held one a check that stopped part way had left unreadable, and every check
  # that deletes media carefully was then refused ("can't be read to see what media
  # they use").
  [ -n "$LANE" ] && rm -f "$EDITBRAIN_CONFIG/engine.conf"
  make_config
  # The libraries the checks' own engine knows (the test media's among them), as it has
  # them now: a lane starts where the one-after-another run would.
  cp "${EDITBRAIN_CONFIG%-lane$LANE}/libraries.json" "$EDITBRAIN_CONFIG/libraries.json" 2>/dev/null
  old=$(engine_pid); [ -n "$old" ] && { kill "$old"; for _ in $(seq 50); do [ -d /proc/$old ] || break; sleep 0.1; done; }
  start_engine
  ELOG=$(readlink /proc/$(engine_pid)/fd/2)
  while IFS= read -r line <&3; do
    IFS=$'\x1f' read -ra job <<< "$line"
    run "${job[@]//$base/$SOCK}" < /dev/null
  done 3< "$S/lane_$LANE.jobs"
  old=$(engine_pid); [ -n "$old" ] && kill "$old"
}
# What the checks' engine put in the Trash, taken out again (python/checks_trash.py: only
# what lies inside a Trash; anything else listed is refused, said, and the run fails it).
empty_trash() {
  local said
  # The run's own settings folder and each lane's (a lane's engine keeps its list in its
  # own, $EDITBRAIN_CONFIG-lane<n>).
  said=$(.venv/bin/python python/checks_trash.py "$EDITBRAIN_CONFIG" "$EDITBRAIN_CONFIG"-lane* 2>&1) || { echo "FAIL: $said" >> "$S/reg_$1.log"; grep -qxF "$1" "$S/failed.txt" 2>/dev/null || echo "$1" >> "$S/failed.txt"; }
  [ -n "$said" ] && echo "== $1: $said"
  return 0
}
run_lanes() {
  [ -s "$S/lanes.queue" ] || return 0
  local t=$SECONDS n
  n=$(wc -l < "$S/lanes.queue")
  # Checks sharing a work folder stay together and in order; each group goes to the lane
  # with the least to do so far, by the times of the last run that timed them.
  .venv/bin/python - "$S" "$LANES" scripts/check_times.txt <<'PY'
import sys
s, lanes, times = sys.argv[1], int(sys.argv[2]), {}
try:
    for line in open(sys.argv[3]):
        secs, name = line.split()
        times[name] = max(int(secs), times.get(name, 0))
except OSError:
    pass
groups, order = {}, []
for line in open(f"{s}/lanes.queue").read().splitlines():
    args = line.split("\x1f")
    key = args[args.index("--dir") + 1] if "--dir" in args else args[0]
    if key not in groups:
        groups[key] = []
        order.append(key)
    groups[key].append(line)
load = [0] * lanes
out = [[] for _ in range(lanes)]
for key in sorted(order, key=lambda k: -sum(times.get(l.split("\x1f")[0], 20) for l in groups[k])):
    i = load.index(min(load))
    out[i] += groups[key]
    load[i] += sum(times.get(l.split("\x1f")[0], 20) for l in groups[key])
for i, jobs in enumerate(out):
    open(f"{s}/lane_{i + 1}.jobs", "w").write("".join(j + "\n" for j in jobs))
PY
  echo "== $n checks side by side in $LANES lanes"
  local pids=()
  for i in $(seq "$LANES"); do
    [ -s "$S/lane_$i.jobs" ] || continue
    lane "$i" > "$S/lane_$i.log" 2>&1 &
    pids+=($!)
  done
  wait "${pids[@]}"
  empty_trash lanes  # once the lanes are done: a check beside another may still use what it put there
  for i in $(seq "$LANES"); do [ -f "$S/lane_$i.log" ] && cat "$S/lane_$i.log"; done
  echo "  (the lanes took $(mins $((SECONDS - t))))"
}
run() {
  name=$1; shift
  [ -n "${ONLY:-}" ] && [[ " $ONLY " != *" $name "* ]] && return
  # A check that can run beside others is kept for the lanes (below), after the checks
  # that must have the machine and the screen to themselves.
  if [ -z "${LANE:-}" ] && in_lanes "$name"; then
    (IFS=$'\x1f'; echo "$name"$'\x1f'"$*") >> "$S/lanes.queue"
    return
  fi
  echo "== $name"
  a=$(wc -l < "$ELOG")
  t=$SECONDS
  if [ -z "$(engine_pid)" ]; then echo "== $(date +%H:%M:%S) the engine wasn't running: started"; start_engine; fi
  before=$(engine_pid); since=$(date +%s)
  if [ -n "${STAMP:-}" ]; then
    # STAMP=1: each line of the check's log with the seconds since it started, to see
    # where a slow check spends its time.
    timeout 2400 .venv/bin/python -u "$@" 2>&1 | .venv/bin/python -u -c 'import sys, time
t = time.time()
for line in sys.stdin:
    sys.stdout.write(f"{time.time() - t:7.1f}  {line}")' > $S/reg_$name.log; rc=${PIPESTATUS[0]}
  else
    timeout 2400 .venv/bin/python "$@" > $S/reg_$name.log 2>&1; rc=$?
  fi
  took=$((SECONDS - t)); echo "$took $name" >> "$S/times.txt"
  [ -z "${LANE:-}" ] && empty_trash "$name"  # a check run alone: what it put in the Trash, taken out
  # The checks' engine died in the check (after a crash, every
  # check after it fails in 0 s, "connection refused"): said, with its core dump, the
  # check failed, and the engine started again for the next. A check that restarts the
  # engine itself (stop_engine, project_locks) leaves one running, so isn't taken for it;
  # a crash it started again after still has the old engine's core dump.
  dump=""
  if [ -n "$before" ]; then
    for _ in $(seq 50); do  # systemd-coredump takes a moment to write it
      dump=$(dumps_since "$since" | awk -v p="$before" '$1 == p' | head -1)
      [ -n "$dump" ] || [ -e /proc/$before ] && break
      sleep 0.2
    done
  fi
  if [ -n "$before" ] && [ -z "$(engine_pid)" ]; then
    why="the engine stopped (no core dump)"; [ -n "$dump" ] && why="the engine crashed (core dump: coredumpctl info ${dump%% *})"
    echo "== $(date +%H:%M:%S) $why in $name: started again"
    echo "FAIL: $why" >> $S/reg_$name.log
    rc=1
    start_engine
  elif [ -n "$dump" ]; then
    why="the engine crashed (core dump: coredumpctl info ${dump%% *}); the check started it again"
    echo "== $(date +%H:%M:%S) $why in $name"
    echo "FAIL: $why" >> $S/reg_$name.log
    rc=1
  fi
  echo "exit $rc ($(mins $took))"; grep -E "PASS|FAIL" $S/reg_$name.log | tail -4
  [ $rc -ne 0 ] && echo "$name" >> "$S/failed.txt"
  # An engine not the checks' still running after the check (one started beside the run,
  # or a check's own left behind) is said, as its timings may have suffered from it.
  o=$(others); [ -n "$o" ] && echo "== $(date +%H:%M:%S) another engine running after $name: $o"
  # A failure keeps the engine's own log of that check, to explain itself.
  if [ $rc -ne 0 ]; then sed -n "$((a + 1)),\$p" "$ELOG" > $S/reg_$name.engine.log; echo "engine log of the check: $S/reg_$name.engine.log"; fi
  # A check that restarts the engine logs elsewhere: follow it.
  ELOG=$(readlink /proc/$(engine_pid)/fd/2 2>/dev/null || echo "$ELOG")
  [ -r "$ELOG" ] || ELOG=$EDITBRAIN_CONFIG/engine.log
}
run m5_five python/m5_check.py --library $D/lib --audio $T/m3/hour24.mov --run five --space half --play-seconds 20
run m5_mixed python/m5_check.py --library $D/lib --audio $T/m3/hour24.mov --run mixed --space half --play-seconds 20
run m5b python/m5b_check.py --library $D/lib
run m6 python/m6_check.py --socket $SOCK --dir $S/reg
run m7_proxies python/m7_proxies_check.py --library $D/lib --audio $D/sound48.mov --run hd8 --play-seconds 10
run m7_stream python/m7_stream_check.py --socket $SOCK --dir $S/reg
run m7_sync python/m7_sync_check.py --socket $SOCK --dir $S/reg
run m7_containers python/m7_containers_check.py --socket $SOCK --dir $S/reg
run m7_multicam python/m7_multicam_check.py --dir $S/reg
run m7_ingest python/m7_ingest_check.py --dir $S/reg
run m7_sound python/m7_sound_check.py --dir $S/m7s
run sync python/sync_check.py --dir $S/sync
run multicam_shell python/multicam_shell_check.py --dir $S/mcshell
run m7_roles python/m7_roles_check.py --dir $S/m7r
run m7_preview python/m7_preview_check.py --dir $S/m7p
run m7_picture python/m7_picture_check.py --dir $S/m7v --part monitors
run m7_api python/m7_api_check.py --dir $S/m7a
run m7_shell python/m7_shell_check.py --dir $S/m7h --part model
run m7_shell python/m7_shell_check.py --dir $S/m7h --part shell
run m7_shell_keys python/m7_shell_check.py --dir $S/m7h --part keys
run m7_shell_panels python/m7_shell_check.py --dir $S/m7h --part panels
run m7_shell_resize python/m7_shell_check.py --dir $S/m7h --part resize
run m7_shell_resize_150 python/m7_shell_check.py --dir $S/m7h --part resize --scale 150
run m7_shell_screening python/m7_shell_check.py --dir $S/m7h --part screening
run startup_prompt python/startup_prompt_check.py --dir $S/startup_prompt
run m7_timeline python/m7_timeline_check.py --dir $S/m7t
run m7_locations python/m7_locations_check.py --dir $S/m7l
run copy_project python/copy_project_check.py --dir $S/copyproject
run copy_used python/copy_used_check.py --dir $S/copyused
run close_releases python/close_releases_check.py --dir $S/closereleases
run folders python/folders_check.py
run m7_bins python/m7_bins_check.py --dir $S/m7b
run bin_colours python/bin_colours_check.py --dir $S/bincol
run bin_tidy python/bin_tidy_check.py --dir $S/bintidy
run bin_billboards python/bin_billboards_check.py --dir $S/binboard
run bins_tools python/bins_tools_check.py --dir $S/binstools
run m7_keyboard python/m7_keyboard_check.py --dir $S/m7k
run m7_done python/m7_done_check.py --dir $S/m7d
run m7c_projects python/m7c_projects_check.py --dir $S/m7c
run m7c_media python/m7c_media_check.py --dir $S/m7c
run m7c_output python/m7c_output_check.py --dir $S/m7c
run m7c_output_picture python/m7c_output_picture_check.py --dir $S/m7op
run m7c_output_panel python/m7c_output_panel_check.py --dir $S/m7opanel
run m7c_deletes python/m7c_deletes_check.py --dir $S/m7del
run m7c_deletes_shell python/m7c_deletes_shell_check.py --dir $S/m7dels
run help python/help_check.py --dir $S/help
run shell_errors python/shell_errors_check.py --dir $S/shell_errors
run bug_notes python/bug_notes_check.py --dir $S/bug_notes
run bug_send python/bug_send_check.py --dir $S/bug_send
run about python/about_check.py --dir $S/about
run ai_policy python/ai_policy_check.py --dir $S/ai_policy
run passes python/passes_check.py --dir $S/passes
run tracking python/tracking_check.py --dir $S/tracking
run particles python/particles_check.py --dir $S/particles
run monitor_switch python/monitor_switch_check.py --dir $S/monitor_switch
run m7c_format python/m7c_format_check.py --dir $S/m7c
run m7c_sequence_shell python/m7c_sequence_shell_check.py --dir $S/m7c
run m8_transitions python/m8_transitions_check.py --dir $S/m8
run m8_transitions_shell python/m8_transitions_shell_check.py --dir $S/m8s
run m8_sound_dissolves python/m8_sound_dissolves_check.py --dir $S/m8a
run m8_titles python/m8_titles_check.py --dir $S/m8ti
run m8_titles_shell python/m8_titles_shell_check.py --dir $S/m8tsh
run m8_colour python/m8_colour_check.py --dir $S/m8c
run hdr python/hdr_check.py --dir $S/hdr
run raw python/raw_check.py --dir $S/raw
run m8_colour_shell python/m8_colour_shell_check.py --dir $S/m8csh
run m8_correction python/m8_correction_check.py --dir $S/m8k
run m8_scopes python/m8_scopes_check.py --dir $S/m8sc
run m8_correction_shell python/m8_correction_shell_check.py --dir $S/m8ksh
run surround python/surround_check.py --dir $S/surround
run ofx python/ofx_check.py --dir $S/ofx
run shots python/shots_check.py --dir $S/shots
run shot_matte python/shot_matte_check.py --dir $S/shot_matte
run compositing python/compositing_check.py --dir $S/comp
run source_transform python/source_transform_check.py --dir $S/source_transform
run keyframes python/keyframes_check.py --dir $S/keys
run keyframes_shell python/keyframes_shell_check.py --dir $S/keys-shell
run alpha python/alpha_check.py --dir $S/alpha
run stills python/stills_check.py --dir $S/stills
run frame_export python/frame_export_check.py --dir $S/frame-export
run speed python/speed_check.py --dir $S/speed
run audio_graph python/audio_graph_check.py --dir $S/audio-graph
run eq python/eq_check.py --dir $S/eq
run denoise python/denoise_check.py --dir $S/denoise
run plugins python/plugins_check.py --dir $S/plugins
run plugins_shell python/plugins_shell_check.py --dir $S/plugins_shell
run captions python/captions_check.py --dir $S/captions
run speed_shell python/speed_shell_check.py --dir $S/speed-shell
run audio_inserts_shell python/audio_inserts_shell_check.py --dir $S/audio-inserts-shell
run captions_shell python/captions_shell_check.py --dir $S/captions-shell
run output_match python/output_match_check.py --dir $S/output-match
run matte python/matte_check.py --dir $S/matte
run mask python/mask_check.py --dir $S/mask
run mask_shell python/mask_shell_check.py --dir $S/mask_shell
run automask python/automask_check.py --dir $S/automask
run automask_shell python/automask_shell_check.py --dir $S/automask_shell
run key python/key_check.py --dir $S/key
run key_shell python/key_shell_check.py --dir $S/key_shell
run paint python/paint_check.py --dir $S/paint
run paint_shell python/paint_shell_check.py --dir $S/paint_shell
run stabilize python/stabilize_check.py --dir $S/stabilize
run stabilize_shell python/stabilize_shell_check.py --dir $S/stabilize_shell
run flow python/flow_check.py --dir $S/flow
run alpha_shell python/alpha_shell_check.py --dir $S/alpha
run waveform python/waveform_check.py --dir $S/wave
run shell_watchdog python/shell_watchdog_check.py --dir $S/watchdog
run asked_aside python/asked_aside_check.py --dir $S/asked_aside
run choosers python/choosers_check.py --dir $S/choosers
run shell_requests python/shell_requests_check.py --dir $S/requests
run ai_connector python/ai_connector_check.py --dir $S/connector
run ingest_bin python/ingest_bin_check.py --dir $S/ingest-bin
run gen_comfy python/gen_comfy_check.py --dir $S/gen-comfy
run gain python/gain_check.py --dir $S/gain
run inspector python/inspector_check.py --dir $S/insp
run source_transform_shell python/source_transform_shell_check.py --dir $S/source_transform_shell
run add_edit python/add_edit_check.py --dir $S/addedit
run tracks python/tracks_check.py --dir $S/tracks
run drop_tracks python/drop_tracks_check.py --dir $S/drop_tracks
run super_tracks_shell python/super_tracks_shell_check.py --dir $S/super_tracks
run trim_sets python/trim_sets_check.py --dir $S/trim_sets
run three_point python/three_point_check.py --dir $S/threepoint
run within_media python/within_media_check.py --dir $S/within_media
run audio_levels python/audio_levels_check.py --dir $S/levels
run markers python/markers_check.py --dir $S/markers
run compare python/compare_check.py --dir $S/compare
run markers_shell python/markers_shell_check.py --dir $S/markers_shell
run undo_history python/undo_history_check.py --dir $S/undo_history
run sub_master python/sub_master_check.py --dir $S/sub_master
run sub_master_shell python/sub_master_shell_check.py --dir $S/sub_master_shell
run compare_shell python/compare_shell_check.py --dir $S/compare_shell
run word_tips python/word_tips_check.py --dir $S/word_tips
run transcript_panel python/transcript_panel_check.py --dir $S/transcript_panel
run word_search python/word_search_check.py --dir $S/word_search
run bin_reading python/bin_reading_check.py --dir $S/bin_reading
run editlist python/editlist_check.py --dir $S/editlist
run transcribe python/transcribe_check.py --dir $S/transcribe
run match_frame python/match_frame_check.py --dir $S/match_frame
run sequence_cut python/sequence_cut_check.py --dir $S/seqcut
run source_tab python/source_tab_check.py --dir $S/srctab
run channels python/channels_check.py --dir $S/channels
run generated python/generated_check.py --dir $S/generated
run ui_scale python/ui_scale_check.py --dir $S/ui_scale
run hyprland_place python/hyprland_place_check.py --dir $S/hyprland_place
run assistant python/assistant_check.py --dir $S/assistant
run preview_changes python/preview_changes_check.py --dir $S/preview_changes
run assistant_primer python/assistant_primer_check.py
run assistant_services python/assistant_services_check.py
run key_presets python/key_presets_check.py
run interface_packages python/interface_packages_check.py --dir $S/interface_packages
run gen_interface python/gen_interface_check.py --dir $S/gen_interface
run gen_services python/gen_services_check.py --dir $S/gen-services
run bin_delete python/bin_delete_check.py --dir $S/bin-delete
run settings python/settings_check.py --dir $S/settings
run settings_file python/settings_file_check.py --dir $S/settings_file
run file_names python/file_names_check.py --dir $S/names
run library_parts python/library_parts_check.py --dir $S/parts
run library_orphans python/library_orphans_check.py --dir $S/orphans
run project_locks python/project_locks_check.py --dir $S/locks
run project_locks_shared python/project_locks_check.py --shared --dir $S/locks-shared
run buttons python/buttons_check.py --dir $S/buttons
run default_layout python/default_layout_check.py --dir $S/default_layout
run shells python/shells_check.py --dir $S/shells
run modern python/modern_check.py --dir $S/modern
run workspace_face python/workspace_face_check.py --dir $S/workspace_face
run flow_face python/flow_face_check.py --dir $S/flow_face
run timeline_scenes python/timeline_scenes_check.py --dir $S/timeline_scenes
run paper_face python/paper_face_check.py --dir $S/paper_face
run audio_mixer_shell python/audio_mixer_shell_check.py --dir $S/mixer
run surround_shell python/surround_shell_check.py --dir $S/surround_shell
run shots_shell python/shots_shell_check.py --dir $S/shots_shell
run ofx_shell python/ofx_shell_check.py --dir $S/ofx_shell
run automation_shell python/automation_shell_check.py --dir $S/automation
run interchange python/interchange_check.py --dir $S/interchange
run drag python/drag_check.py --dir $S/drag
run script python/script_check.py --dir $S/script
run align python/align_check.py --dir $S/align
run avid python/avid_check.py --socket $SOCK --dir $S/avid
run controls python/controls_check.py
run panel_header python/panel_header_check.py --dir $S/panel_header
run panel_lifecycle python/panel_lifecycle_check.py --dir $S/panel_lifecycle
run shared_display python/shared_display_check.py --dir $S/shared_display
run page_beside python/page_beside_check.py --dir $S/page_beside
run performances python/performances_check.py --dir $S/performances
run maximize python/maximize_check.py --dir $S/maximize
run bins_fold python/bins_fold_check.py --dir $S/bins_fold
run assistant_security python/assistant_security_check.py --dir $S/assistant_security
run engine_alone python/engine_alone_check.py --dir $S/alone
run long_gop python/long_gop_check.py --dir $S/long_gop
run project_media python/project_media_check.py --dir $S/project_media
run bin_incoming python/bin_incoming_check.py --dir $S/bin_incoming
run recipes python/recipes_check.py --dir $S/recipes
run faces python/faces_check.py --dir $S/faces
run characters python/characters_check.py --dir $S/characters
run library_worker python/library_worker_check.py --dir $S/library_worker
run media_moves python/media_moves_check.py --dir $S/media_moves
run media_tool python/media_tool_check.py --dir $S/media_tool
run style python/style_check.py
run hidden_faces python/hidden_faces_check.py
run engine_line python/engine_line_check.py
run text python/text_check.py
run help_pages python/help_pages_check.py
run speech_licences python/speech_licences_check.py
run speech python/speech_check.py --dir $S/speech
run dialogue python/dialogue_check.py --dir $S/dialogue
run dialogue_panel python/dialogue_panel_check.py --dir $S/dialogue_panel
run voice_engines python/voice_engines_check.py --dir $S/voice_engines
run pages python/pages_check.py --dir $S/pages
run titler python/titler_check.py --dir $S/titler
run titler_monitor python/titler_monitor_check.py --dir $S/titler_monitor
run renders python/renders_check.py --dir $S/renders
run analytics python/analytics_check.py --dir $S/analytics
run activity python/activity_check.py --dir $S/activity
run source_mixer python/source_mixer_check.py --dir $S/srcmix
run gang python/gang_check.py --dir $S/gang
run alpha_finishes python/alpha_finishes_check.py --dir $S/finishes
run ingest_again python/ingest_again_check.py --dir $S/again
run fast_track python/fast_track_check.py --dir $S/fast
run hand_moved python/hand_moved_check.py --dir $S/moved
run lazy_bins python/lazy_bins_check.py --dir $S/lazy
run bin_hiding python/bin_hiding_check.py --dir $S/hiding
run proxies_forced python/proxies_forced_check.py --dir $S/forced
run proxy_buttons python/proxy_buttons_check.py
run rotation python/rotation_check.py --dir $S/rotation
run originals_in_place python/originals_in_place_check.py --dir $S/originals
run gather python/gather_check.py --dir $S/gather
run versions python/versions_check.py --dir $S/versions
run stop_engine python/stop_engine_check.py --dir $S/stop
run colours python/colours_check.py --dir $S/colours
run context_menus python/context_menus_check.py --dir $S/context_menus
run user_icons python/user_icons_check.py --dir $S/user_icons
run marks_undo python/marks_undo_check.py --dir $S/marks_undo
run tools python/tools_check.py --dir $S/tools
run timecode python/timecode_check.py --dir $S/timecode
run runtime python/runtime_check.py --dir $S/runtime
run volumes python/volumes_check.py --dir $S/volumes
run file_check python/file_check_check.py --dir $S/file_check
run api_reference python/api_reference_check.py --dir $S/api
# Crashes the checks' engine on purpose, to see the run notice it, fail it and go on: only
# when ONLY names it ("ONLY='crash_engine crash_engine_after'"), never in the whole suite;
# the check after it should pass, on the engine started again.
[ -n "${ONLY:-}" ] && run crash_engine python/crash_engine_check.py
[ -n "${ONLY:-}" ] && run crash_engine_after python/crash_engine_check.py --after
run_lanes
clear_libraries
empty_trash end
echo "== all done in $(mins $((SECONDS - START))) ($(wc -l < "$S/times.txt") checks)"
longest=$(sort -rn "$S/times.txt" | head -5 | while read -r secs n; do printf '%s %s, ' "$n" "$(mins $secs)"; done)
[ -s "$S/times.txt" ] && echo "  longest: ${longest%, }"
# Said last and in the run's own exit status, however a check failed (one that stopped
# on an error prints no FAIL line of its own): a run is clean only when this says so.
if [ -s "$S/failed.txt" ]; then
  echo "== FAILED ($(wc -l < "$S/failed.txt")): $(tr '\n' ' ' < "$S/failed.txt")"
  exit 1
fi
echo "== every check passed"
