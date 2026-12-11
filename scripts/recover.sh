#!/usr/bin/env bash
# Back up after a catastrophe: a new machine to editbrain built, checked and running, and
# what git doesn't hold saved beforehand and put back after.
#
#     scripts/recover.sh                 everything a fresh clone needs, then a check
#     scripts/recover.sh --check         only say what is there and what is missing
#     scripts/recover.sh --media         also make the checks' test media (hours, ~100 GB)
#     scripts/recover.sh --backup <dir>  save what git doesn't hold into <dir>
#     scripts/recover.sh --restore <dir> put a backup back (before the rest, on a new machine)
#
# Each step is skipped when its work is there already, so it can be run again after a
# stop, or now and then to see that a machine is whole. System packages are installed
# with sudo (Arch/Omarchy with pacman; Debian, Ubuntu and Mint with apt), so run it in a
# terminal. Nothing in the system's own config is changed: NAS mounts and window-manager
# rules are said, not written.
set -u
cd "$(dirname "$0")/.."
REPO=$(pwd)
CHECK= MEDIA= BACKUP= RESTORE=
while [ $# -gt 0 ]; do
  case $1 in
    --check) CHECK=1 ;;
    --media) MEDIA=1 ;;
    --backup) BACKUP=${2:?--backup needs a folder}; shift ;;
    --restore) RESTORE=${2:?--restore needs a folder}; shift ;;
    -h|--help) sed -n 2,17p "$0"; exit 0 ;;
    *) echo "recover: unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
. "$REPO/scripts/folders.sh"
CONF=$(config_home)/editbrain
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/editbrain
MEMORY=$HOME/.claude/projects/$(echo "$REPO" | tr '/' '-')/memory
TEST_MEDIA=${EDITBRAIN_TEST_MEDIA:-$HOME/editbrain-test}
missing=()
ok() { printf '  ok    %s\n' "$*"; }
need() { printf '  NEED  %s\n' "$*"; missing+=("$*"); }
did() { printf '  did   %s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }

# What git doesn't hold: the engine's settings and library list, the shell's keymaps and
# layouts (all in ~/.config/editbrain), the NAS mount lines, and Claude's notes on the
# project. Secrets (the NAS credentials file, ssh keys) are not copied: said instead.
if [ -n "$BACKUP" ]; then
  stamp=$(date +%Y-%m-%d_%H%M)
  to="$BACKUP/editbrain-$(hostname)-$stamp"
  mkdir -p "$to" || exit 1
  # A copy that fails (the drive full, or gone) is said, never passed as a backup.
  bad=""
  if [ -d "$CONF" ]; then cp -a "$CONF" "$to/config" || bad="$bad the settings ($CONF);"; fi
  if [ -d "$MEMORY" ]; then cp -a "$MEMORY" "$to/claude-memory" || bad="$bad Claude's notes ($MEMORY);"; fi
  grep -E '^\s*[^#].*\s(cifs|nfs|nfs4|fuse.sshfs)\s' /etc/fstab > "$to/fstab-shares" 2>/dev/null
  { echo "editbrain backup of $(hostname), $(date)"
    echo "repo: $(git remote get-url origin 2>/dev/null) at $(git rev-parse --short HEAD) ($(git status --porcelain | wc -l) files changed, not committed)"
    echo "test media: $TEST_MEDIA (synthetic: scripts/test_media.sh makes it again)"
    echo "not copied (secrets): the NAS credentials file the mount lines name, ~/.ssh keys"
  } > "$to/README.txt" || bad="$bad its README;"
  if [ -n "$bad" ]; then
    echo "recover: the backup in $to is NOT whole: couldn't copy$bad" >&2
    exit 1
  fi
  echo "backed up to $to:"; ls "$to"
  exit 0
fi
if [ -n "$RESTORE" ]; then
  from=$RESTORE
  [ -f "$from/README.txt" ] || from=$(ls -d "$RESTORE"/editbrain-* 2>/dev/null | sort | tail -1)
  [ -n "$from" ] && [ -f "$from/README.txt" ] || { echo "recover: no backup in $RESTORE" >&2; exit 1; }
  echo "restoring $from"; head -2 "$from/README.txt"
  if [ -d "$from/config" ]; then
    if [ -d "$CONF" ]; then mv "$CONF" "$CONF.before-restore.$(date +%s)"; echo "  (the config here kept as $CONF.before-restore.*)"; fi
    mkdir -p "$(dirname "$CONF")" && cp -a "$from/config" "$CONF" && did "settings and library list -> $CONF"
  fi
  if [ -d "$from/claude-memory" ]; then
    mkdir -p "$MEMORY" && cp -an "$from/claude-memory/." "$MEMORY/" && did "Claude's notes -> $MEMORY (files here already kept)"
  fi
  [ -s "$from/fstab-shares" ] && { echo "  NAS mounts to add to /etc/fstab by hand (and their credentials file):"; sed 's/^/      /' "$from/fstab-shares"; }
  echo "now run scripts/recover.sh to build and check the rest"
  exit 0
fi

step "system packages"
if command -v pacman >/dev/null; then
  PM=pacman
  PKGS=(base-devel clang pkgconf git curl ffmpeg alsa-lib dbus rtkit sqlite vulkan-icd-loader xcb-util-cursor
        xorg-xset xorg-xwd xorg-xrandr cifs-utils uv ttf-dejavu ttf-liberation libsecret lilv tk)
  have() { pacman -Q "$1" >/dev/null 2>&1; }
  install() { sudo pacman -S --needed --noconfirm "$@"; }
elif command -v apt-get >/dev/null; then
  PM=apt
  PKGS=(build-essential clang pkg-config git curl ffmpeg libavcodec-dev libavformat-dev libavutil-dev libswscale-dev libasound2-dev libdbus-1-dev
        rtkit sqlite3 libvulkan1 libxcb-cursor0 x11-xserver-utils x11-apps cifs-utils python3-venv fonts-dejavu-core libsecret-tools
        liblilv-dev libclang-dev python3-tk)
  have() { dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "ok installed"; }
  install() { sudo apt-get update && sudo apt-get install -y "$@"; }
else
  PM=; need "a package manager this knows (pacman or apt): install by hand what docs/dependencies.md lists"
fi
if [ -n "$PM" ]; then
  lack=(); for p in "${PKGS[@]}"; do have "$p" || lack+=("$p"); done
  if [ ${#lack[@]} -eq 0 ]; then ok "all ${#PKGS[@]} packages ($PM)"
  elif [ -n "$CHECK" ]; then need "packages: ${lack[*]}"
  else echo "  installing: ${lack[*]}"; install "${lack[@]}" && did "installed ${lack[*]}" || need "packages: ${lack[*]}"
  fi
fi
if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then ok "GPU: $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | head -1)"
elif ls /usr/share/vulkan/icd.d/*.json /etc/vulkan/icd.d/*.json >/dev/null 2>&1; then ok "a Vulkan driver ($(ls /usr/share/vulkan/icd.d /etc/vulkan/icd.d 2>/dev/null | grep json | tr '\n' ' '))"
else need "a graphics driver with Vulkan (NVIDIA's, or Mesa's for AMD and Intel): the engine draws on the GPU"; fi
if ! command -v uv >/dev/null && [ ! -x "$HOME/.local/bin/uv" ]; then
  if [ -n "$CHECK" ]; then need "uv (the tools venv's Python 3.12)"
  else curl -LsSf https://astral.sh/uv/install.sh | sh && did "uv in ~/.local/bin" || need "uv"; fi
fi
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"

step "Rust and the engine"
if ! command -v cargo >/dev/null; then
  if [ -n "$CHECK" ]; then need "Rust (rustup)"
  else curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile default && . "$HOME/.cargo/env" && did "Rust $(rustc --version)" || need "Rust"; fi
fi
if command -v cargo >/dev/null; then
  ok "$(rustc --version)"
  if [ -n "$CHECK" ]; then
    [ -x target/release/editbrain-engine ] && ok "engine built ($(date -r target/release/editbrain-engine '+%F %H:%M'))" || need "the engine built (cargo build --release)"
  else
    echo "  cargo build --release (minutes on a fresh clone)"
    cargo build --release -q 2>&1 | grep -E "^error" -A 5; [ "${PIPESTATUS[0]}" -eq 0 ] && ok "engine built" || need "the engine to build: cargo build --release says why"
  fi
fi

step "the shell's .venv"
if [ -x .venv/bin/python ] && .venv/bin/python -c "import PySide6, numpy, grpc_tools, mcp" 2>/dev/null; then ok ".venv ($(.venv/bin/python --version), PySide6 $(.venv/bin/python -c 'import PySide6; print(PySide6.__version__)'))"
elif [ -n "$CHECK" ]; then need ".venv with scripts/requirements-shell.txt"
else
  [ -x .venv/bin/python ] || python3 -m venv .venv
  .venv/bin/python -m pip install -q --upgrade pip
  # The pins as last run clean; a newer Python with no wheels for them takes the newest.
  .venv/bin/python -m pip install -q -r scripts/requirements-shell.txt || .venv/bin/python -m pip install -q PySide6 numpy grpcio-tools mcp cryptography
  .venv/bin/python -c "import PySide6, numpy, grpc_tools, mcp" && did ".venv" || need ".venv: pip install -r scripts/requirements-shell.txt"
fi
if [ -x .venv/bin/python ]; then
  bash scripts/gen_python_api.sh >/dev/null 2>&1 && ok "Python API made from proto/" || need "the Python API (scripts/gen_python_api.sh)"
fi

step "the engine runs"
if [ -x target/release/editbrain-engine ] && [ -x .venv/bin/python ]; then
  # An engine of its own, on a socket and settings of its own, asked for its status and stopped.
  t=$(mktemp -d)
  EDITBRAIN_SOCKET=$t/engine.sock EDITBRAIN_CONFIG=$t target/release/editbrain-engine > "$t/engine.log" 2>&1 &
  pid=$!
  got=
  for _ in $(seq 100); do
    got=$(EDITBRAIN_SOCKET=$t/engine.sock PYTHONPATH=python/editbrain_api .venv/bin/python -c "from editbrain.client import Engine; s = Engine().status(); print('up')" 2>/dev/null) && break
    sleep 0.1
  done
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
  if [ "$got" = up ]; then ok "the engine starts and answers ($(grep -m1 -o 'NVIDIA[^;]*\|engine: [^;]*' "$t/engine.log" | head -1))"
  else need "the engine to start: its log says why ($t/engine.log)"; t=; fi
  [ -n "$t" ] && rm -rf "$t"
else
  need "the engine and .venv first"
fi
if [ -n "${WAYLAND_DISPLAY:-}" ]; then
  [ -n "${DISPLAY:-}" ] && ok "XWayland (the shell and the checks run on it)" || need "XWayland: the shell needs it on a Wayland desktop"
  if command -v hyprctl >/dev/null; then
    rules=$(cat "${XDG_CONFIG_HOME:-$HOME/.config}"/hypr/*.lua "${XDG_CONFIG_HOME:-$HOME/.config}"/hypr/*.conf 2>/dev/null)
    echo "$rules" | grep -q 'editbrain' && ok "a Hyprland rule for editbrain's windows" || need "Hyprland rules (README, Running it): float editbrain's other windows, and a workspace that floats for the checks"
  fi
fi

step "your settings, projects and notes"
[ -f "$CONF/engine.conf" ] && ok "engine settings ($CONF/engine.conf)" || echo "  (no engine settings yet: editbrain makes them as it is set up, or --restore <backup> puts saved ones back)"
[ -f "$CONF/libraries.json" ] && ok "the library list" || echo "  (no library list yet: the engine finds libraries in the media locations, and remembers them as it does)"
[ -d "$MEMORY" ] && ok "Claude's notes on this project ($(ls "$MEMORY" | wc -l) files)"
for m in $(grep -E '^\s*[^#].*\scifs\s' /etc/fstab 2>/dev/null | awk '{print $2}' | head -1); do ok "NAS shares in /etc/fstab (e.g. $m)"; done
grep -E '^location ' "$CONF/engine.conf" 2>/dev/null | while read -r _ name _ path; do
  [ -d "$path" ] && ok "media location $name ($path)" || need "media location $name: $path isn't there (a share not mounted?)"
done

step "the checks' tools and media"
TOOLS=${EDITBRAIN_TOOLS:-$TEST_MEDIA/tools}
# piper run, not only there: a venv copied from another folder keeps that folder in its
# scripts' first lines, and they no longer start.
if "$TOOLS/venv/bin/piper" --help >/dev/null 2>&1 && [ -f "$TOOLS/en_US-lessac-medium.onnx" ]; then ok "tools venv ($TOOLS)"
elif [ -n "$CHECK" ]; then need "tools venv (whisper, piper) in $TOOLS"
elif command -v uv >/dev/null; then
  mkdir -p "$TOOLS"
  ( cd "$TOOLS" && { [ -x venv/bin/piper ] && ! venv/bin/piper --help >/dev/null 2>&1 && mv venv "venv.moved-$(date +%Y%m%d)"; true; } \
    && { [ -x venv/bin/python ] || uv venv -q --python 3.12 venv; } \
    && uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-tools.txt" \
    && for f in en_US-lessac-medium.onnx en_US-lessac-medium.onnx.json; do
         [ -s $f ] || { curl -sfL -o $f.part "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/$f" \
                        && [ -s $f.part ] && mv $f.part $f; } || { rm -f $f.part; exit 1; }; done ) \
    && did "tools venv ($TOOLS)" || need "the tools venv: see scripts/requirements-tools.txt"
fi
AVID=${EDITBRAIN_AVID:-$(data_home)/editbrain/avid}
if [ -x "$AVID/venv/bin/python" ] && "$AVID/venv/bin/python" -c "import avb, aaf2, mypy" 2>/dev/null; then ok "Avid converter venv ($AVID)"
elif [ -n "$CHECK" ]; then need "the Avid converter's venv: scripts/avid_setup.sh"
else scripts/avid_setup.sh >/dev/null && did "Avid converter venv ($AVID)" || need "the Avid converter's venv: scripts/avid_setup.sh"
fi
# The venvs the checks use beyond the stand-ins: the face worker's (tracking and stabilizing
# use it too) and the 3D camera solve's.
for t in faces:cv2:"face and tracking tools" solve:pycolmap:"3D camera solve"; do
  IFS=: read -r name module what <<< "$t"
  dir=$(data_home)/editbrain/$name
  if [ -x "$dir/venv/bin/python" ] && "$dir/venv/bin/python" -c "import $module" 2>/dev/null; then ok "$what ($dir)"
  elif [ -n "$CHECK" ]; then need "$what: scripts/${name}_setup.sh"
  else scripts/${name}_setup.sh >/dev/null 2>&1 && did "$what ($dir)" || need "$what: scripts/${name}_setup.sh"
  fi
done
if [ -f "$TEST_MEDIA/m5/lib/catalog.db" ]; then ok "test media ($TEST_MEDIA, $(du -sh "$TEST_MEDIA" 2>/dev/null | cut -f1))"
elif [ -n "$MEDIA" ] && [ -z "$CHECK" ]; then scripts/test_media.sh "$TEST_MEDIA" && did "test media" || need "test media: scripts/test_media.sh $TEST_MEDIA"
else need "test media (only for the checks): scripts/recover.sh --media, or scripts/test_media.sh $TEST_MEDIA"
fi

step "done"
if [ ${#missing[@]} -eq 0 ]; then echo "  editbrain is whole here: scripts/editbrain starts it"
else echo "  still needed:"; printf '    - %s\n' "${missing[@]}"; fi
[ ${#missing[@]} -eq 0 ]
