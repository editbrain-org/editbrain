"""Starting keys like Premiere's and Resolve's, as near as the commands here allow.

Each is made from the default keys (Avid's, actions.DEFAULT): the editing keys that are
Avid's own are taken off, the program's own keys put on, and editbrain's keys for what
the program has no like of (the palette, the Assistant, focus keys, the keypad's
timecode) stay where they do not get in the way. A section other than "anywhere" is a
panel's: its None takes a key the panel binds itself off, so the key means what
"anywhere" says there too. A key of the program's for a command editbrain does not
have is left unbound. docs/keys-and-mouse.md lists what each preset has.
"""

# Avid's own editing keys in the default map: not carried into another program's keys.
AVID_ONLY = ("e", "r", "d", "f", "g", "q", "w", "a", "s", "v", "b", "z", "x", "h", "u", "3", "4", "5", "\\",
             "shift+f", "shift+d", "ctrl+shift+d", "ctrl+r", "alt+s")


def carried(default, drop=()):
    return {k: b for k, b in default["anywhere"].items() if k not in AVID_ONLY and k not in drop}


def premiere(default):
    anywhere = carried(default, ("ctrl+k", "ctrl+shift+i", "ctrl+shift+m", "ctrl+shift+a", "ctrl+n", "ctrl+e", "ctrl+shift+e", "ctrl+alt+b"))
    anywhere.update({
        # Transport and marks.
        "arrowup": "editbrain.previous_edit", "arrowdown": "editbrain.next_edit",
        "shift+i": "editbrain.go_to_in", "shift+o": "editbrain.go_to_out",
        "ctrl+shift+i": "editbrain.clear_in", "ctrl+shift+o": "editbrain.clear_out", "ctrl+shift+x": "editbrain.clear_marks",
        # Editing.
        ",": "editbrain.splice_in", ".": "editbrain.overwrite", ";": "editbrain.lift", "'": "editbrain.extract",
        "ctrl+k": "editbrain.add_edit", "f": "editbrain.match_frame", "shift+r": "editbrain.reverse_match_frame",
        "ctrl+d": "transition.quick", "ctrl+shift+d": "transition.quick", "shift+d": "transition.quick",
        "ctrl+r": "speed.box", "shift+e": "timeline.off_on", "shift+t": "trim.mode", "s": "timeline.snapping",
        "m": "marker.add", "shift+m": "marker.next", "ctrl+shift+m": "marker.previous",
        # Tools.
        "v": "timeline.tool_arrow", "a": "timeline.tool_select_forward", "shift+a": "timeline.tool_select_back", "b": "timeline.tool_ripple",
        "n": "timeline.tool_roll", "r": "timeline.tool_rate_stretch", "c": "timeline.tool_blade", "y": "timeline.tool_slip",
        "u": "timeline.tool_slide", "h": "timeline.tool_hand", "z": "timeline.tool_zoom",
        # Panels.
        "shift+1": "shell.go_to_bin", "shift+2": "shell.go_to_source", "shift+3": "shell.go_to_timeline", "shift+4": "shell.go_to_record",
        "shift+5": "inspector.window", "shift+6": "audio.mixer",
        # Files.
        "ctrl+n": "editbrain.new_sequence", "ctrl+alt+n": "project.new", "ctrl+i": "media.ingest", "ctrl+shift+e": "frames.export_frame",
        "ctrl+b": "bins.new_bin", "ctrl+/": "bins.new_bin", "ctrl+f": "window.find", "ctrl+u": "bin.subclip",
        "ctrl+alt+k": "shell.keyboard", "ctrl+shift+p": "shell.palette",
    })
    return {
        "anywhere": anywhere,
        "timeline": {
            "arrowup": "editbrain.previous_edit", "arrowdown": "editbrain.next_edit",
            "alt+arrowup": "timeline.keys_up", "alt+arrowdown": "timeline.keys_down",
            "=": "timeline.zoom_in", "-": "timeline.zoom_out", "\\": "timeline.zoom_fit",
            "shift+=": "timeline.taller", "shift+-": "timeline.shorter",
            "ctrl+arrowleft": "timeline.trim_left_1", "ctrl+arrowright": "timeline.trim_right_1",
            "ctrl+shift+arrowleft": "timeline.trim_left_10", "ctrl+shift+arrowright": "timeline.trim_right_10",
            "enter": "timeline.render_in_out", "ctrl+shift+a": "timeline.let_go",
            # The panel's own keys that are another thing in Premiere.
            ",": None, ".": None, "m": None, "/": None, "n": None,
            "shift+d": None, "ctrl+shift+d": None, "ctrl+/": None, "ctrl+u": None, "ctrl+alt+k": None,
        },
        "monitor": {},
        "bin": {"ctrl+b": None, "ctrl+alt+b": "bin.billboard", "ctrl+shift+/": "bin.duplicate"},
        "bins": {"ctrl+n": None},
    }


def resolve(default):
    anywhere = carried(default, ("ctrl+m", "ctrl+shift+m", "ctrl+t", "ctrl+shift+l", "ctrl+n"))
    anywhere.update({
        # Transport and marks.
        "arrowup": "editbrain.previous_edit", "arrowdown": "editbrain.next_edit",
        "shift+i": "editbrain.go_to_in", "shift+o": "editbrain.go_to_out",
        "alt+i": "editbrain.clear_in", "alt+o": "editbrain.clear_out", "alt+x": "editbrain.clear_marks",
        # Editing.
        "f9": "editbrain.splice_in", "f10": "editbrain.overwrite", "shift+f11": "editbrain.fit_to_fill",
        # Resolve lifts and extracts what is chosen (Backspace, Delete); lifting and extracting
        # what is marked has no key of its own there, so Avid's stay.
        "z": "editbrain.lift", "x": "editbrain.extract",
        "ctrl+b": "editbrain.add_edit", "ctrl+\\": "editbrain.add_edit", "alt+\\": "editbrain.join_edit",
        "f": "editbrain.match_frame", "alt+f": "editbrain.find_bin",
        "m": "marker.add", "ctrl+m": "marker.add_note", "shift+arrowdown": "marker.next", "shift+arrowup": "marker.previous",
        "ctrl+t": "transition.quick", "alt+t": "transition.quick", "shift+t": "transition.quick",
        "n": "timeline.snapping", "ctrl+shift+l": "timeline.linked", "ctrl+alt+l": "colour.viewing_lut",
        "d": "timeline.off_on", "t": "trim.mode", "a": "timeline.tool_arrow", "b": "timeline.tool_blade",
        "r": "speed.box", "ctrl+r": "speed.box", "shift+r": "speed.freeze_frame",
        # Viewing and panels.
        "ctrl+f": "shell.screening", "p": "shell.screening", "shift+f": "shell.expand_panel",
        "ctrl+1": "shell.go_to_bin", "ctrl+3": "shell.go_to_source", "ctrl+4": "shell.go_to_timeline", "ctrl+5": "shell.go_to_record",
        "ctrl+9": "inspector.window", "shift+8": "output.window",
        # Files.
        "ctrl+n": "editbrain.new_sequence", "ctrl+shift+n": "bins.new_bin", "ctrl+alt+n": "project.new", "ctrl+i": "media.ingest",
        "ctrl+alt+k": "shell.keyboard",
    })
    return {
        "anywhere": anywhere,
        "timeline": {
            "arrowup": "editbrain.previous_edit", "arrowdown": "editbrain.next_edit",
            "alt+arrowup": "timeline.keys_up", "alt+arrowdown": "timeline.keys_down",
            "shift+arrowup": None, "shift+arrowdown": None,
            "ctrl+=": "timeline.zoom_in", "ctrl+-": "timeline.zoom_out", "shift+z": "timeline.zoom_fit",
            "shift+,": "timeline.trim_left_10", "shift+.": "timeline.trim_right_10",
            "v": "timeline.nearest_edit",
            "y": "timeline.select_right", "alt+y": "timeline.select_right", "ctrl+y": "timeline.select_left",
            "ctrl+shift+a": "timeline.let_go",
            # The panel's own keys that are another thing in Resolve.
            "m": None, "/": None, "p": None, "ctrl+1": None, "ctrl+alt+k": None, "ctrl+alt+y": None,
        },
        "monitor": {},
        "bin": {"ctrl+shift+n": None},
        "bins": {"ctrl+n": None, "ctrl+shift+n": None},
    }
