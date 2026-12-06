# Sourced by the setup scripts (and anything else in sh that needs them): the folders
# editbrain keeps its things in, as the engine has them (crates/platform's paths) and
# editbrain.runtime works them out. An XDG variable first where it names an absolute
# folder, else the system's own: macOS's Application Support and Caches, Linux's
# ~/.local/share, ~/.config and ~/.cache. "editbrain" is added by the caller.
#     . "$(dirname "$0")/folders.sh"; DIR=$(data_home)/editbrain/faces
data_home() {
    case ${XDG_DATA_HOME:-} in
        /*) printf '%s\n' "$XDG_DATA_HOME" ;;
        *) if [ "$(uname)" = Darwin ]; then printf '%s\n' "$HOME/Library/Application Support"; else printf '%s\n' "$HOME/.local/share"; fi ;;
    esac
}
config_home() {
    case ${XDG_CONFIG_HOME:-} in
        /*) printf '%s\n' "$XDG_CONFIG_HOME" ;;
        *) if [ "$(uname)" = Darwin ]; then printf '%s\n' "$HOME/Library/Application Support"; else printf '%s\n' "$HOME/.config"; fi ;;
    esac
}
cache_home() {
    case ${XDG_CACHE_HOME:-} in
        /*) printf '%s\n' "$XDG_CACHE_HOME" ;;
        *) if [ "$(uname)" = Darwin ]; then printf '%s\n' "$HOME/Library/Caches"; else printf '%s\n' "$HOME/.cache"; fi ;;
    esac
}
