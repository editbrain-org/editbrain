# Sourced by the launchers, with ROOT set to this copy's folder: where its programs and
# its Python are. An installed release has them in bin/ and runtime/ (docs/releases.md);
# a checkout has its build (target/release) and .venv.
if [ -x "$ROOT/bin/editbrain-engine" ]; then
    BIN=$ROOT/bin
    PY=$ROOT/runtime/bin/python
    # The release's own ffmpeg and ffprobe, and uv for the tools' environments.
    PATH=$BIN:$PATH
else
    BIN=$ROOT/target/release
    PY=$ROOT/.venv/bin/python
fi
export PATH

# The Python API is made from proto/ (and not kept in git): made again when a proto is
# newer, so a shell after a merge never talks to the engine with the old messages. A
# release has it made already, and no proto/.
make_api() {
    [ -d "$ROOT/proto" ] || return 0
    local gen=$ROOT/python/editbrain_api/editbrain/v1/control_pb2.py
    if [ ! -f "$gen" ] || [ -n "$(find "$ROOT/proto" -name '*.proto' -newer "$gen" -print -quit)" ]; then
        "$ROOT/scripts/gen_python_api.sh"
    fi
}
