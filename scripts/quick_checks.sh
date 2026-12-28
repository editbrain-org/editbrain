#!/usr/bin/env bash
# The checks that need no engine running, no screen and no test media: the tests of the
# crates that are logic alone (the edit model, the sync rules, interchange, color,
# scopes, sound effects, the project file, particles) and the Python checks that read
# only the source. A few minutes on any machine that builds editbrain.
#
#     bash scripts/quick_checks.sh
#
# The whole suite, which drives a real engine and shell, is scripts/all_checks.sh.
set -u
cd "$(dirname "$0")/.."
failed=()
# Every face loaded, those not shown yet too (shells.HIDDEN), as all_checks.sh does.
export EDITBRAIN_SHOW_FACES=paper
echo "== cargo test: timeline, sync, interchange, color, scopes, audio-dsp, project, particles"
cargo test --release -q -p timeline -p sync -p interchange -p color -p scopes -p audio-dsp -p project -p particles 2>&1 \
  | grep -E "FAILED|panicked|test result: F|^error" && failed+=("cargo test") || echo "cargo test: ok"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
py=.venv/bin/python
[ -x "$py" ] || py=python3
run() {
  name=$1; shift
  if "$py" "$@" > "$work/$name.log" 2>&1; then
    echo "$name: $(tail -n 1 "$work/$name.log")"
  else
    echo "$name: FAILED"; grep -E "FAIL|Error|Traceback" "$work/$name.log" | head -20
    failed+=("$name")
  fi
}
run style python/style_check.py
run engine_line python/engine_line_check.py
run text python/text_check.py
run help_pages python/help_pages_check.py
run speech_licences python/speech_licences_check.py
run preview_changes python/preview_changes_check.py --dir "$work/preview_changes"
run volumes python/volumes_check.py --dir "$work/volumes"
run file_check python/file_check_check.py --dir "$work/file_check"
if [ ${#failed[@]} -eq 0 ]; then echo "== all passed"; else echo "== FAILED: ${failed[*]}"; exit 1; fi
