"""Icons: a drawing for every action that makes sense as a button, in the theme's colors.

The drawings are the two signed-off sheets' (icons_data.SVG: 24-point grid, 1.75
stroke, rounded ends; marks blue, splice yellow, overwrite red, trims gold), each
standing for one or more actions (ICONS). An action with no icon is listed in
NOT_BUTTONS with why; icons_check fails on an action in neither.

    icons.pixmap("editbrain.mark_in", 20, theme)   # a QPixmap, drawn for the screen

A drawing names its colors in braces ({ink}, {marks}, ...); COLORS says which theme
color each is, so a theme recolors every button.

One's own icons: a file in ~/.config/editbrain/icons named as a drawing is ("mark_in.svg"
or "mark_in.png"; "<name>_on" for how it is drawn lit) is drawn instead of it,
everywhere it is used. In an SVG, currentColor is the theme's icon color. The built-in
drawings stay in the program: delete one's file, or have one that can't be read, and
the built-in one is drawn again (problems() says which can't be read and why).
save_builtin() writes them all into the folder's built-in/, which is never read, to
copy from. Folders inside it are never read.
"""

import os

from PySide6 import QtCore, QtGui, QtSvg

from editbrain import runtime
from editbrain import text as TX
from editbrain_shell.icons_data import SVG

# A drawing's color names -> the theme's colors.
COLOURS = {"ink": "icon", "marks": "marks", "splice": "splice", "overwrite": "overwrite", "trim": "trim",
           "marker": "marker", "swatch": "transition", "source": "source_monitor", "record": "record_monitor"}

# The groups the Buttons panel shows, in order: (title, [(action, drawing)]).
GROUPS = [
    (TX.tr_later("Playback"), [
        ("editbrain.play_stop", "play"), ("editbrain.shuttle_back", "play_backwards"), ("editbrain.stop", "stop"),
        ("editbrain.shuttle_forward", "play"), ("editbrain.step_back", "step_back"), ("editbrain.step_forward", "step_forward"),
        ("editbrain.go_to_start", "go_to_start"), ("editbrain.go_to_end", "go_to_end"),
        ("editbrain.previous_edit", "previous_edit"), ("editbrain.next_edit", "next_edit")]),
    (TX.tr_later("Marks"), [
        ("editbrain.mark_in", "mark_in"), ("editbrain.mark_out", "mark_out"), ("editbrain.clear_in", "clear_in"),
        ("editbrain.clear_out", "clear_out"), ("editbrain.clear_marks", "clear_marks"),
        ("editbrain.go_to_in", "go_to_in"), ("editbrain.go_to_out", "go_to_out"), ("editbrain.type_timecode", "type_timecode"),
        ("editbrain.match_frame", "match_frame"), ("editbrain.reverse_match_frame", "reverse_match_frame"),
        ("editbrain.match_frame_by_monitor", "match_frame"), ("editbrain.find_bin", "find_the_clips_bin"), ("multicam.source_grid", "every_angle"),
        ("marker.add", "add_marker"), ("marker.add_sequence", "add_marker"), ("marker.add_note", "add_marker"), ("window.markers", "add_marker"), ("window.transcript", "transcript"), ("window.editlist", "edit_list"), ("window.page", "script_page"), ("window.performances", "performances"), ("window.people", "characters"), ("window.tracking", "tracking"), ("window.particles", "particles"), ("editlist.add", "edit_list_add"),
        ("editlist.make_sequence", "edit_list_make")]),
    (TX.tr_later("Edits and choosing"), [
        ("editbrain.splice_in", "splice_in"), ("editbrain.overwrite", "overwrite"), ("editbrain.sync_point_overwrite", "sync_point_overwrite"), ("editbrain.fit_to_fill", "fit_to_fill"), ("editbrain.lift", "lift"),
        ("editbrain.extract", "extract"), ("editbrain.add_edit", "add_edit"), ("editbrain.join_edit", "join_through_edit"),
        ("editbrain.undo", "undo"), ("editbrain.redo", "redo"), ("window.history", "undo"),
        ("bin.storyboard_splice", "storyboard_splice"), ("bin.storyboard_overwrite", "storyboard_overwrite"),
        ("timeline.off_on", "clips_off_on"), ("timeline.only_this", "only_this_one"), ("bin.subclip", "subclip"),
        ("timeline.select_left", "select_before_the_playhead"), ("timeline.select_right", "select_after_the_playhead"),
        ("timeline.all_tracks", "select_every_track"), ("timeline.invert_tracks", "invert_the_track_selection"), ("timeline.let_go", "let_go")]),
    (TX.tr_later("Trims"), [
        ("timeline.nearest_edit", "nearest_edit_point"), ("trim.mode", "tool_roll"), ("timeline.trim_left_1", "trim_a_frame_earlier"),
        ("timeline.trim_left_10", "trim_10_frames_earlier"), ("timeline.trim_right_1", "trim_a_frame_later"),
        ("timeline.trim_right_10", "trim_10_frames_later"), ("timeline.snapping", "snapping"),
        ("timeline.side_out", "tool_ripple"), ("timeline.side_in", "tool_ripple"), ("timeline.side_both", "tool_roll")]),
    (TX.tr_later("Transitions"), [
        ("transition.quick", "quick_transition"), ("transition.dissolve", "dissolve"), ("transition.dip_black", "dip_to_black"),
        ("transition.dip_white", "dip_to_white"), ("transition.wipe_left", "wipe_left"), ("transition.wipe_right", "wipe_right"),
        ("transition.wipe_up", "wipe_up"), ("transition.wipe_down", "wipe_down"), ("transition.box", "transition_box"),
        ("transition.remove", "remove_transition"), ("timeline.remove_transition", "remove_transition")]),
    (TX.tr_later("Tracks and sound"), [
        ("timeline.new_video_track", "new_picture_track"), ("timeline.new_audio_track", "new_sound_track"),
        ("timeline.delete_tracks", "delete_tracks"), ("timeline.taller", "taller_tracks"), ("timeline.shorter", "shorter_tracks"),
        ("timeline.mute_tracks", "mute"), ("timeline.solo_tracks", "solo"), ("audio.mixer", "audio_mixer"),
        *((f"timeline.keep_tracks_{n}", "keep_track_selection") for n in range(1, 10)),
        *((f"timeline.recall_tracks_{n}", "call_up_track_selection") for n in range(1, 10))]),
    (TX.tr_later("Timeline tools"), [
        ("timeline.tool_arrow", "tool_arrow"), ("timeline.tool_select_forward", "tool_select_forward"),
        ("timeline.tool_select_back", "tool_select_back"), ("timeline.tool_ripple", "tool_ripple"), ("timeline.tool_roll", "tool_roll"),
        ("timeline.tool_overwrite_trim", "tool_overwrite_trim"), ("timeline.tool_slip", "tool_slip"), ("timeline.tool_slide", "tool_slide"),
        ("timeline.tool_rate_stretch", "tool_rate_stretch"), ("timeline.tool_blade", "tool_blade"), ("timeline.tool_hand", "tool_hand"), ("timeline.tool_zoom", "tool_zoom"),
        ("timeline.linked", "linked_selection"), ("timeline.show_tools", "tools_strip")]),
    (TX.tr_later("Zoom"), [
        ("timeline.zoom_in", "zoom_in"), ("timeline.zoom_out", "zoom_out"), ("timeline.zoom_fit", "zoom_to_fit"),
        ("timeline.zoom_medium", "medium_zoom"), ("timeline.zoom_close", "close_zoom")]),
    (TX.tr_later("Color"), [
        ("colour.window", "colour_tab"), ("colour.layout", "colour_layout"), ("window.scopes", "scopes"),
        ("colour.target_item", "correct_this_use"), ("colour.target_track", "correct_the_whole_track"),
        ("colour.bypass", "bypass_the_correction"), ("colour.reset", "reset_the_correction"),
        ("colour.copy_to_uses", "copy_to_the_clip_s_other_uses"), ("colour.copy", "copy_settings"), ("colour.paste", "paste_settings"), ("colour.import_look", "import_a_look")]),
    (TX.tr_later("Inspector"), [
        ("inspector.window", "inspector_tab"), ("inspector.lock_scale", "lock_scale"), ("inspector.flip_horizontal", "flip_horizontal"), ("inspector.flip_vertical", "flip_vertical"),
        ("inspector.copy_settings", "copy_settings"), ("inspector.paste_settings", "paste_settings"), ("inspector.paste_settings_choose", "paste_settings_choose"),
        ("inspector.reset_transform", "reset_transform"), ("inspector.reset_frame", "reset_frame"), ("inspector.reset_compositing", "reset_compositing"), ("inspector.linear_blend", "linear_blend"),
        ("inspector.add_blur", "add_blur"), ("inspector.add_sharpen", "add_sharpen"), ("inspector.add_vignette", "add_vignette"), ("inspector.add_mosaic", "add_mosaic"),
        ("inspector.remove_effects", "remove_effects"), ("inspector.reset_mask", "reset_mask"), ("inspector.reset_matte", "reset_matte"), ("inspector.show_matte_track", "show_matte_track")]),
    (TX.tr_later("Masks"), [
        ("mask.tool_select", "mask_select"), ("mask.tool_add", "mask_add_point"), ("mask.tool_pen", "mask_pen"),
        ("mask.tool_rectangle", "mask_rectangle"), ("mask.tool_ellipse", "mask_ellipse"), ("mask.tool_feather", "mask_feather"), ("mask.tool_auto", "mask_auto")]),
    (TX.tr_later("Monitors and titles"), [
        ("monitor.toggle_guides", "guides_on_off"), ("monitor.toggle_waveform", "waveform_on_off"), ("monitor.waveform_closer", "waveform_closer"), ("monitor.waveform_wider", "waveform_wider"), ("shell.full_screen", "full_screen_window"), ("shell.screening", "full_screen_play"), ("editbrain.gang", "gang_monitors"), ("title.new", "new_title"),
        ("title.edit", "edit_title"), ("title.done", "done_editing_the_title"), ("title.window", "new_title"), ("titler.window", "new_title"), ("titler.new", "new_title"),
        ("media.new_colour", "colour_clip"), ("media.new_bars", "bars_and_tone"), ("media.new_leader", "countdown_leader"),
        ("media.new_silence", "silence"), ("media.new_adjustment", "adjustment_layer"), ("media.transcribe", "transcript")]),
    (TX.tr_later("Bins"), [
        ("window.bins", "bin"), ("shell.show_bins", "bin"), ("bins.new_bin", "new_bin"), ("bins.new_folder", "new_folder"), ("bin.ingest", "ingest"),
        ("bin.show_frames", "show_as_frames"), ("bin.show_list", "show_as_a_list"), ("bin.stack", "stack"),
        ("bin.unstack", "unstack"), ("bin.add_note", "add_a_note"), ("bin.find_clip", "find_the_source_clip"), ("window.find", "find_the_source_clip"),
        ("bin.load", "load_into_its_monitor"), ("bin.next_take", "next_take"), ("bin.previous_take", "previous_take"),
        ("bin.thumbnail_to_in", "bin_frame_at_mark_in"), ("bins.show_all", "show_all_bins"), ("bin.toggle_map", "bin_map"),
        ("shell.fold_bins", "fold_the_bins_list"), ("shell.fold_panel", "fold_the_bins_list")]),
    (TX.tr_later("Projects and output"), [
        ("project.window", "projects"), ("project.new", "new_project"),
        ("project.open", "open_project"), ("project.save", "save_now"), ("editbrain.new_sequence", "new_sequence"),
        ("editbrain.sequence_settings", "sequence_settings"), ("output.window", "output"), ("output.render", "render"),
        ("output.render_again", "render_again"), ("frames.export_frame", "export_frame"), ("frames.export_marked", "export_marked_frames"),
        ("window.interchange", "interchange")]),
    (TX.tr_later("Interface"), [
        ("shell.buttons", "buttons"), ("shell.palette", "command_palette"), ("shell.settings", "settings"),
        ("shell.keyboard", "keyboard"), ("shell.text_larger", "larger_text"), ("shell.text_smaller", "smaller_text"),
        ("shell.default_layout", "default_layout"), ("shell.save_layout_as", "save_layout_as"),
        ("help.context", "help"), ("help.contents", "help"), ("help.note_bug", "note_a_bug")]),
]
ICONS = {a: d for _, members in GROUPS for a, d in members}
GROUP_OF = {a: g for g, members in GROUPS for a, _ in members}

# The bin map (the Bin header's Map, docs/design-guide.md): frames in small, the part in view
# outlined.
SVG = {**SVG, "bin_map": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M6 8h3M11 8h3M16 8h2M6 12h3M11 12h3M6 16h3"/>'
                         '<rect x="10" y="10.5" width="9" height="7" rx="1"/>'}

# Fold the Bins list (the Bins header): the bin area, its left part the list, a chevron
# pointing the way it goes.
SVG = {**SVG, "fold_the_bins_list": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/><path d="M16.5 9l-3 3 3 3"/>'}

# Every angle at once (a multicam group in the source monitor): four tiles, one of them
# filled, as the angle that cuts in is outlined among the others.
SVG = {**SVG, "every_angle": '<rect x="3" y="4" width="8" height="7" rx="1" fill="{ink}" fill-opacity="0.45"/><rect x="13" y="4" width="8" height="7" rx="1"/>'
                             '<rect x="3" y="13" width="8" height="7" rx="1"/><rect x="13" y="13" width="8" height="7" rx="1"/>'}

# Find the clip's bin: a bin with a looking glass over its corner. Invert the track
# selection: three tracks, the selectors of the outer two on and the middle one's off,
# with the two arrows of a swap. Neither is on the sheets.
SVG = {**SVG, "find_the_clips_bin": '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5V11"/><path d="M3 6.5v11A1.5 1.5 0 0 0 4.5 19H11"/>'
                                    '<circle cx="16" cy="15.5" r="3.2"/><path d="M18.4 17.9L21 20.5"/>',
       "invert_the_track_selection": '<rect x="3" y="4" width="5" height="4" rx="1" fill="{ink}" fill-opacity="0.45"/><rect x="3" y="10" width="5" height="4" rx="1"/>'
                                     '<rect x="3" y="16" width="5" height="4" rx="1" fill="{ink}" fill-opacity="0.45"/>'
                                     '<path d="M12 8h8l-2.5-2.5M20 16h-8l2.5 2.5"/>'}

# The Buttons panel's own icon (it has no sheet tile: drawn like Show as frames).
SVG = {**SVG, "buttons": '<rect x="3" y="4" width="7" height="7" rx="1.5"/><rect x="14" y="4" width="7" height="7" rx="1.5"/>'
                         '<rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M17.5 14v7M14 17.5h7"/>'}

# Help ▸ Note a bug…, as a button too: a bug, its body an
# oval with a line down its back, a head, legs three a side and two feelers.
SVG = {**SVG, "note_a_bug": '<ellipse cx="12" cy="14" rx="5" ry="6"/><path d="M12 8v12"/><circle cx="12" cy="6" r="2"/>'
                            '<path d="M7 11l-3-2M7 14H3.5M7 17l-3 2M17 11l3-2M17 14h3.5M17 17l3 2M11 4.5L9.5 2.5M13 4.5l1.5-2"/>'}

# The timeline's tools: the strip at the timeline's left.
SVG.update({
    # The tool strip's last four.
    "performances": '<path d="M5 5h14v7a7 7 0 0 1-14 0z"/><path d="M8.5 9.5h2M13.5 9.5h2"/><path d="M9.5 13.5c1.5 1.3 3.5 1.3 5 0"/>',
    "characters": '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20c0-4 3-6.5 7-6.5s7 2.5 7 6.5"/>',
    "tracking": '<circle cx="12" cy="12" r="3"/><path d="M12 3v4M12 17v4M3 12h4M17 12h4"/><path d="M5 8V5h3M16 5h3v3M19 16v3h-3M8 19H5v-3"/>',
    "particles": '<circle cx="7" cy="8" r="1.5"/><circle cx="15" cy="6" r="1"/><circle cx="12" cy="13" r="2"/><circle cx="18.5" cy="13.5" r="1.2"/><circle cx="7" cy="17.5" r="1"/><circle cx="16" cy="19" r="1.5"/>',
    "transcript": '<path d="M4 6h16M4 10h16M4 14h9"/><path d="M15 15.5h5v3.5l-1.5-1.5"/><path d="M4 18h7"/>',
    # The Edit list: rows of lines; one added (+); rows made into a strip of clips.
    "script_page": '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4"/><path d="M9 10h7M11 13h4M9 16h7M11 19h3"/>',
    "edit_list": '<path d="M4 5h3M9 5h11M4 10h3M9 10h11M4 15h3M9 15h11M4 20h3M9 20h7"/>',
    "edit_list_add": '<path d="M4 5h3M9 5h11M4 10h3M9 10h11M4 15h3M9 15h5"/><path d="M18 14v7M14.5 17.5h7"/>',
    "edit_list_make": '<path d="M4 4h3M9 4h11M4 8h3M9 8h11"/><path d="M12 10.5v3M10 12l2 2 2-2"/><rect x="3" y="16" width="5" height="5" rx="0.8"/><rect x="9.5" y="16" width="5" height="5" rx="0.8" fill="{ink}" fill-opacity="0.35"/><rect x="16" y="16" width="5" height="5" rx="0.8"/>',
    "type_timecode": '<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 10v4M10 10v4" stroke-width="1.6"/><path d="M14 12h5"/><path d="M17 10l2 2-2 2"/>',
})
# Export frames: a picture with an arrow down out of it; marked, a marker flag on it.
SVG.update({
    "export_frame": '<rect x="3" y="3.5" width="14" height="11" rx="1.5"/><path d="M5.5 12l3.2-3.5 2.3 2.3 1.5-1.5 2.5 2.7"/><path d="M19.5 11v9"/><path d="M16.5 17l3 3 3-3"/>',
    "export_marked_frames": '<rect x="3" y="3.5" width="14" height="11" rx="1.5"/><path d="M7 12V5.5"/><path d="M7 6h5l-1.4 2 1.4 2H7" fill="{marker}" stroke="{marker}"/><path d="M19.5 11v9"/><path d="M16.5 17l3 3 3-3"/>',
})
# Interchange: a cut going out to another system above, one coming in below.
SVG.update({
    "interchange": '<rect x="2.5" y="4.5" width="8" height="6" rx="1"/><path d="M13 7.5h8"/><path d="M18.5 5l2.5 2.5-2.5 2.5"/>'
                   '<rect x="13.5" y="13.5" width="8" height="6" rx="1"/><path d="M11 16.5H3"/><path d="M5.5 14L3 16.5 5.5 19"/>',
})
# Show all bins: an eye over a bin (hiding bins).
SVG.update({
    "show_all_bins": '<path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.6"/>',
})
# The Inspector.
SVG.update({
    "inspector_tab": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h3M14 8h2M8 12h3M14 12h2M8 16h3M14 16h2"/>',
    "flip_horizontal": '<path d="M12 3v18" stroke-dasharray="2 2"/><path d="M9 7 3 17h6z"/><path d="M15 7l6 10h-6z" fill="{ink}" fill-opacity="0.35"/>',
    "flip_vertical": '<path d="M3 12h18" stroke-dasharray="2 2"/><path d="M7 9 17 3v6z"/><path d="M7 15l10 6v-6z" fill="{ink}" fill-opacity="0.35"/>',
    "reset_transform": '<rect x="7" y="7" width="10" height="10" rx="1" stroke-dasharray="2 2"/><path d="M4 9V4h5"/><path d="M4 4l5 5"/><path d="M20 15v5h-5"/><path d="M20 20l-5-5"/>',
    "reset_frame": '<rect x="4" y="4" width="13" height="13" rx="3.5"/><path d="M8 20h11a1 1 0 0 0 1-1V8" opacity="0.55"/><path d="M8 8.5l5 4M13 8.5l-5 4"/>',
    "reset_compositing": '<rect x="3" y="3" width="12" height="12" rx="1.5"/><rect x="9" y="9" width="12" height="12" rx="1.5" fill="{ink}" fill-opacity="0.35"/>',
    # The chain link: broken while each scale is its own, joined (and lit) when locked.
    "lock_scale": '<path d="M10 7.5 8.6 6.1a3.4 3.4 0 0 0-4.8 4.8l2.1 2.1"/><path d="M14 16.5l1.4 1.4a3.4 3.4 0 0 0 4.8-4.8l-2.1-2.1"/><path d="M8 3.5v2M3.5 8h2M16 20.5v-2M20.5 16h-2"/>',
    "lock_scale_on": '<path d="M10.6 13.4a3.4 3.4 0 0 0 4.8 0l3.5-3.5a3.4 3.4 0 0 0-4.8-4.8l-1.6 1.6" stroke="{source}"/><path d="M13.4 10.6a3.4 3.4 0 0 0-4.8 0l-3.5 3.5a3.4 3.4 0 0 0 4.8 4.8l1.6-1.6" stroke="{source}"/>',
    "copy_settings": '<rect x="3" y="7" width="11" height="13" rx="1.5"/><path d="M7 7V5.5A1.5 1.5 0 0 1 8.5 4h10A1.5 1.5 0 0 1 20 5.5v10a1.5 1.5 0 0 1-1.5 1.5H14"/><path d="M6 11h5M6 14h5M6 17h3"/>',
    "paste_settings": '<rect x="5" y="5" width="14" height="16" rx="1.5"/><path d="M9 3.5h6v3H9z"/><path d="M8.5 11h7M8.5 14h7M8.5 17h4"/>',
    "paste_settings_choose": '<rect x="5" y="5" width="14" height="16" rx="1.5"/><path d="M9 3.5h6v3H9z"/><path d="M8 11.5l1.3 1.3 2.2-2.6M8 16.5l1.3 1.3 2.2-2.6"/><path d="M13.5 12h3M13.5 17h3"/>',
    "linear_blend": '<path d="M3 21 21 3"/><circle cx="8" cy="9" r="4"/><circle cx="16" cy="15" r="4" fill="{ink}" fill-opacity="0.35"/>',
    # Effects and the mask (Alpha 2 step 3).
    "adjustment_layer": '<rect x="3" y="13" width="18" height="7" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="3" y="4" width="18" height="7" rx="1" stroke-dasharray="2 2"/><path d="M8 7.5h8M12 9.5v2.5"/>',
    "add_blur": '<circle cx="11" cy="11" r="7" opacity="0.35"/><circle cx="11" cy="11" r="4.5" opacity="0.65"/><circle cx="11" cy="11" r="2"/><path d="M19 15v6M16 18h6"/>',
    "add_sharpen": '<path d="M3 16 9 6l4 7 3-5 3 8"/><path d="M3 19h11"/><path d="M19 15v6M16 18h6" transform="translate(0 0)"/>',
    "add_vignette": '<rect x="2" y="4" width="16" height="12" rx="1.5"/><ellipse cx="10" cy="10" rx="5" ry="3.5" fill="{ink}" fill-opacity="0.25"/><path d="M19 15v6M16 18h6"/>',
    "add_mosaic": '<path d="M3 3h5v5H3zM8 8h5v5H8zM3 13h5v5H3z" fill="{ink}" fill-opacity="0.35"/><path d="M3 3h10v15H3zM8 3v15M3 8h10M3 13h10"/><path d="M19 15v6M16 18h6"/>',
    "remove_effects": '<text x="3" y="15" font-size="10" font-style="italic" font-family="serif" fill="{ink}" stroke="none">fx</text><path d="M14 14l6 6M20 14l-6 6"/>',
    "reset_matte": '<rect x="3" y="3" width="11" height="11" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="7" y="7" width="11" height="11" rx="1" stroke-dasharray="2 2"/><path d="M15 15l6 6M21 15l-6 6"/>',
    "show_matte_track": '<rect x="3" y="3" width="11" height="11" rx="1" fill="{ink}" fill-opacity="0.35"/><path d="M8 18c2.5-4 10.5-4 13 0-2.5 4-10.5 4-13 0z"/><circle cx="14.5" cy="18" r="1.6"/>',
    "reset_mask": '<rect x="3" y="3" width="14" height="14" rx="1.5" stroke-dasharray="2 2"/><ellipse cx="10" cy="10" rx="4.5" ry="3.5"/><path d="M15 15l6 6M21 15l-6 6"/>',
})
SVG.update({
    "tool_arrow": '<path d="M7 3v15l4-4 3 6.5 2.4-1-3-6.3H19z"/>',
    "tool_select_forward": '<path d="M4 5v14"/><path d="M8 12h11"/><path d="M15 8l4 4-4 4"/>',
    "tool_select_back": '<path d="M20 5v14"/><path d="M16 12H5"/><path d="M9 8l-4 4 4 4"/>',
    "tool_ripple": '<path d="M10 5H6v14h4" stroke="{trim}"/><path d="M13 12h7"/><path d="M17 9l3 3-3 3"/>',
    "tool_roll": '<path d="M5 5h4v14H5" stroke="{trim}"/><path d="M19 5h-4v14h4" stroke="{trim}"/><path d="M12 3v18" stroke-dasharray="2 2"/>',
    "tool_overwrite_trim": '<path d="M10 5H6v14h4" stroke="{overwrite}"/><rect x="13" y="8" width="7" height="8" rx="1"/><path d="M13 16l7-8"/>',
    "tool_slip": '<rect x="3" y="6" width="18" height="12" rx="1.5"/><path d="M8 12h8"/><path d="M10 10l-2 2 2 2"/><path d="M14 10l2 2-2 2"/>',
    "tool_slide": '<path d="M3 6v12"/><path d="M21 6v12"/><rect x="8" y="7" width="8" height="10" rx="1"/><path d="M5 12h2"/><path d="M17 12h2"/>',
    "tool_rate_stretch": '<path d="M4 5v14" stroke="{trim}"/><path d="M20 5v14" stroke="{trim}"/><path d="M7 12h10"/><path d="M10 9l-3 3 3 3"/><path d="M14 9l3 3-3 3"/>',
    "tool_blade": '<path d="M12 2v5"/><path d="M12 11v2"/><path d="M12 17v5"/><path d="M7 7h10l-2.5 4h-5z"/>',
    "tool_hand": '<path d="M8 13V6.5a1.5 1.5 0 0 1 3 0V12"/><path d="M11 11V5a1.5 1.5 0 0 1 3 0v6"/><path d="M14 11V6.5a1.5 1.5 0 0 1 3 0V14a6 6 0 0 1-6 6h-.5c-2 0-3.3-.9-4.4-2.4L4.6 14a1.5 1.5 0 0 1 2.3-1.9L8 13.5"/>',
    "tool_zoom": '<circle cx="10" cy="10" r="6"/><path d="M14.5 14.5L20 20"/><path d="M7.5 10h5"/><path d="M10 7.5v5"/>',
    "linked_selection": '<rect x="3" y="9" width="10" height="6" rx="3"/><rect x="11" y="9" width="10" height="6" rx="3"/>',
    "tools_strip": '<rect x="4" y="3" width="7" height="18" rx="1.5"/><path d="M6.5 7h2"/><path d="M6.5 11h2"/><path d="M6.5 15h2"/><path d="M14 8h6"/><path d="M14 12h6"/><path d="M14 16h6"/>',
})

# Reverse match frame: Match frame's drawing mirrored, the frame found going the other way.
SVG["reverse_match_frame"] = '<g transform="translate(24 0) scale(-1 1)">' + SVG["match_frame"] + '</g>'

# A drawing as its button shows it while on, where that differs: the monitors ganged
# fill in their colors (the signed-off board).
SVG["gang_monitors_on"] = SVG["gang_monitors"].replace('stroke="{source}"/>', 'stroke="{source}" fill="{source}"/>').replace(
    'stroke="{record}"/>', 'stroke="{record}" fill="{record}"/>')

# Actions with no button, and why: what icons_check holds every other action to.
NOT_BUTTONS = {  # not text: notes the check reads
    "timeline.scene_grouping": "the timeline's Scene grouping switch, in its header",
    "timeline.scene_size": "the timeline's scene sizes, in its header while Scene grouping is on",
    "timeline.group_scene": "a scene block's right-click in the timeline, for the pieces chosen",
    "timeline.ungroup_scene": "a scene block's right-click in the timeline, for the pieces chosen",
    "avid.convert": "once a film: File ▸ Import",
    "bin.billboard": "on a chosen stack: Bin ▸ Stack and the stack's right-click; a double-click on an open stack's billboard",
    "bin.remove_billboard": "on a chosen stack: Bin ▸ Stack, the stack's right-click and the Billboard window",
    "media_tool.open": "now and then: File ▸ Media tool",
    "media.ingest": "File ▸ Import: a bin's Ingest files into the bin is the button",
    "settings.back": "Escape in the Settings panel, and its ⋯ menu",
    "audio.reload_insert": "a stopped plugin's banner (Reload, in words) and its insert's right-click",
    "audio.plugin_window": "a plugin insert's row (Window, in words) and its right-click",
    "audio.replace_insert": "a missing plugin's banner (Replace…, in words) and its insert's right-click",
    "colour.isolate": "the Color panel's Window row (a button in words)",
    "inspector.add_mask_ellipse": "the Inspector's Mask Add ▾ menu", "inspector.add_mask_rectangle": "the Inspector's Mask Add ▾ menu",
    "inspector.add_mask_track": "the Inspector's Mask Add ▾ menu", "inspector.draw_mask": "the Inspector's Mask Add ▾ menu",
    "inspector.draw_polygon": "the Inspector's Mask Add ▾ menu", "inspector.remove_mask_source": "the Inspector's Mask settings (a button in words)",
    "mask.auto_key": "a toggle in the record monitor's mask tools", "mask.onion": "a toggle in the record monitor's mask tools",
    "mask.view_composite": "the matte view's three-way, in the record monitor's mask tools and its right-click menu",
    "mask.view_matte": "the matte view's three-way, in the record monitor's mask tools and its right-click menu",
    "mask.view_matte_overlay": "the matte view's three-way, in the record monitor's mask tools and its right-click menu",
    "mask.close": "Enter on the record monitor while the pen draws", "mask.done": "Esc on the record monitor, and its right-click menu",
    "mask.propagate": "Propagate, the record monitor's primary in its mask tools while Auto is chosen",
    "mask.stop_propagating": "Stop, in the record monitor's mask tools while propagating",
    "mask.range_marks": "the Propagate range's three-way, in the record monitor's mask tools",
    "mask.range_item": "the Propagate range's three-way, in the record monitor's mask tools",
    "mask.range_shot": "the Propagate range's three-way, in the record monitor's mask tools",
    "inspector.add_mask_auto": "the Inspector's Mask Add ▾ menu and Effects ▸ Mask",
    "inspector.freeze_mask": "Freeze to a matte, in the Inspector's automatic mask settings",
    "inspector.clear_mask_clicks": "Clear, in the Inspector's automatic mask settings",
    "audio.add_insert": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.apply_chain_preset": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.insert_on": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.remove_insert": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.move_insert": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.edit_insert": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.store_chain": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.recall_chain": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.save_chain_preset": "a chain's commands, shown as an insert's row and its right-click in the Mixer and Inspector",
    "audio.learn_noise": "the Noise Reduction panel's Learn from the marks says it in words",
    "audio.add_bus": "the Mixer's Add bus button says it in words (and Sequence ▸ Sound)",
    "audio.remove_bus": "a bus strip's right-click in the Mixer",
    "audio.route": "the chooser at the foot of a track's strip in the Mixer",
    "audio.bus_layout": "a bus strip's layout button in the Mixer, in words",
    "window.captions": "Window ▸ Other panels",
    "window.eq": "a panel opened from an insert's Edit, and Window ▸ Other panels",
    "window.noise_reduction": "a panel opened from an insert's Edit, and Window ▸ Other panels",
    "window.insert": "a panel opened from an insert's Edit, and Window ▸ Other panels",
    "timeline.column_all": "the buttons over the track headers' columns, above the first track",
    "timeline.auto_patching": "a choice that stays on: Settings ▸ Timeline, a track header's right-click and the Timeline menu",
    "titler.delete_layer": "the Titler's Delete layer button (and Delete in it) says it in words",
    "script.add_takes": "dropping clips on the Page adds them as the scene's takes",
    "script.remove_takes": "right-click a take's column, or a setup at the Page's left: Remove from scene",
    "script.show_scene": "the list at the top of the Page switches scenes",
    "script.show_take_place": "a double-click on a take's column or lane on the Page, where the take says no line",
    "script.pass_note": "typed in the note field a pass's right-click opens on the Page (Note for pass N…)",
    "script.suggest_takes": "the Page's Find takes button says it in words",
    "script.bring_in": "the Page's Load script button, and File ▸ Load the script, say it in words",
    "titler.import_file": "File ▸ Import title file… says it in words",
    "titler.from_preset": "the Titler's New from preset list names each preset in words",
    "editbrain.edits_every_track": "a setting's switch: Mark ▸ Go to ▸ Edits on every track, ticked when on",
    "help.check_updates": "once in a while: the Help menu",
    "help.whats_new": "once in a while: the Help menu",
    "help.send_bug_note": "Help ▸ Send a bug note…, and Save and send… in the Note a bug box, in words",
    "page.load_script": "the Page's Load script button says it in words",
    "page.replace_script": "the Page's ⋯ menu (Load a script in place of this one), in words",
    "page.line_up_again": "the Page's ⋯ menu (Line up the takes again)",
    "page.slate_differences": "the Page's ⋯ menu (Check take names against their sound files…)",
    "page.hide_without_dialogue": "the Page's Hide without dialogue switch says it in words; a tick box in its ⋯ menu",
    "page.mini_map": "the Page's Mini map switch says it in words; a tick box in its ⋯ menu",
    "page.only_covering": "a tick box in the Page's ⋯ menu and a right-click on a page of the script, naming the marked lines",
    "page.take_thumbnails": "the Page's Thumbnails switch says it in words; a tick box in its ⋯ menu",
    "page.setup_order": "the Order setups submenu of the Page's ⋯ menu and a setup's right-click (Give up this scene's own order)",
    "page.order_setups": "takes an order: the Order setups submenu of the Page's ⋯ menu and a setup's right-click, and Settings",
    "page.hide_setup": "a setup's right-click in the Page's grid (Hide)",
    "page.show_setup": "the list under the Page's hidden button names each hidden setup in words",
    "page.show_all_setups": "the list under the Page's hidden button, and its ⋯ menu (Show all)",
    "page.expand_setup": "a setup's right-click in the Page's grid (Expand to its takes, Collapse to one column), and a double-click on its heading",
    "page.expand_all": "the Page's ⋯ menu (Expand all setups)",
    "page.collapse_all": "the Page's ⋯ menu (Collapse all setups)",
    "page.move_setup_left": "a setup's right-click in the Page's grid (Move left); its heading is dragged",
    "page.move_setup_right": "a setup's right-click in the Page's grid (Move right); its heading is dragged",
    "page.find_setup": "the Page's ⋯ menu (Find a setup…)",
    "page.close_all": "the Page's ⋯ menu and a take's right-click (Close all)",
    "bin.thumbnails_to_middle": "Bin ▸ Clip and a bin's right-click (Set thumbnail to the middle)",
    "page.original": "the Page's Text and Original buttons say which in words",
    "page.next_scene": "a key in the Page, beside the list of scenes at its top",
    "inspector.delete_chosen": "the Delete key in the Inspector; the Remove buttons of its Paint and Mask sections say it in words",
    "tracking.delete": "the Delete key in the Tracking panel, and its list's right-click (Delete the point or plane)",
    "page.delete_chosen": "the Delete key on the Page, and a take's right-click (Remove from scene)",
    "timeline.delete_chosen": "the Delete key in the timeline, and its tab's menu ▸ Clips, in words",
    "page.previous_scene": "a key in the Page, beside the list of scenes at its top",
    "clip.sound_tracks": "a clip's setting: Bin ▸ Clip and a bin's right-click",
    "sync.mode": "Bin ▸ Clip and a bin's right-click; its bar on the timeline while on",
    "sync.by_marks": "Bin ▸ Clip and a bin's right-click on two chosen clips",
    "window.sync": "the Window menu and a bin's right-click (Sync…)",
    "window.dialogue": "the Window menu (Dialogue)",
    "performances.find_marked": "the marked words' right-click in the timeline, and Bin ▸ Find footage",
    "performances.find": "the Performances panel's Find button says it in words",
    "performances.hear": "the Performances panel's Hear button, a double-click or Space on a reading",
    "performances.cut_in": "the Performances panel's Cut N in, stacked button says it in words",
    "window.generate": "the Window menu (Generate), and the AI menu",
    "sync.clips": "a bin's right-click on the chosen clips, and Bin ▸ Clip",
    "sync.by_waveform": "Clip ▸ Sync and a bin's right-click ▸ Sync, on the chosen clips, in words",
    "sync.by_timecode": "Clip ▸ Sync and a bin's right-click ▸ Sync, on the chosen clips, in words",
    "multicam.make_by_waveform": "Clip ▸ Multicam and a bin's right-click ▸ Multicam, on the chosen clips, in words",
    "multicam.make_by_timecode": "Clip ▸ Multicam and a bin's right-click ▸ Multicam, on the chosen clips, in words",
    "multicam.make_by_in": "Clip ▸ Multicam and a bin's right-click ▸ Multicam, on the chosen clips, in words",
    "multicam.source_sound": "the source monitor's Sound list, with a multicam loaded, names each angle in words",
    "multicam.make_by_out": "Clip ▸ Multicam and a bin's right-click ▸ Multicam, on the chosen clips, in words",
    "timeline.move_into_sync": "on the right-click of a piece out of sync (its offset in red on it)",
    "timeline.slip_into_sync": "on the right-click of a piece out of sync (its offset in red on it)",
    "timeline.insert_mode": "the Overwrite/Insert button under the timeline, beside Snap, says which in words",
    "interchange.export": "takes a sequence and a file: the Interchange panel is its form",
    "interchange.import": "takes a file: the Interchange panel is its form",
    "shell.adopt_default_interface": "the Window menu's Interface submenu",
    "shell.default_interface": "the Window menu's Interface submenu",
    "shell.interfaces_folder": "the Window menu's Interface submenu",
    "shell.load_interface": "the Window menu's Interface submenu",
    "shell.my_interface": "the Window menu's Interface submenu",
    "shell.save_interface": "the Window menu's Interface submenu",
    "shell.selection": "answers scripts and the AI connector: nothing to see on screen",
    "shell.restart": "kept to the menu (Help), and for the AI connector",
    "shell.screenshot": "for the AI connector and the Help menu, rarely wanted at hand",
    "shell.icons": "Settings ▸ Appearance and scale ▸ Icons, and the Edit menu",
    "shell.icons_folder": "the Icons window and Settings",
    "shell.icons_save_builtin": "the Icons window and Settings",
    "shell.icons_use_builtin": "the Icons window: it acts on the icons chosen there",
    "clip.gain": "acts on chosen clips: their right-click, and the Clip menu",
    "audio.wave_zoom": "takes a number, for scripts: Settings sets it",
    "audio.wave_taller": "a key (Alt+=) and the Window menu: no drawing on the sheets yet",
    "audio.wave_shorter": "a key (Alt+-) and the Window menu: no drawing on the sheets yet",
    "audio.wave_actual": "a key (Alt+0) and the Window menu: no drawing on the sheets yet",
    "editbrain.go_to_timecode": "takes the timecode, for scripts: Type a timecode has the button",
    "timeline.thumbnails": "takes a style: the timeline's right-click Video thumbnails submenu, and Settings",
    "timeline.lock_tracks": "each track header's lock button, and the track's right-click",
    "timeline.paint_drawers": "the brush button in a painted track's header, Alt+P, and Timeline ▸ Show",
    "timeline.paint_drawers_close": "a paint drawer's right-click",
    "timeline.remove_strokes": "Delete in a paint drawer, and its right-click",
    "timeline.key_values": "a keyframe drawer's right-click, and Settings",
    "timeline.key_mode": "the timeline's Keyframes menu and a sound track's drawer's right-click",
    "timeline.source_keys": "the timeline's Keyframes menu (Ctrl+Alt+K)",
    "timeline.keyframes": "the timeline's Keyframes menu, its keyframe drawers and their keys",
    "timeline.add_keyframe": "the timeline's Keyframes menu, its keyframe drawers and their keys",
    "timeline.delete_keyframes": "the timeline's Keyframes menu, its keyframe drawers and their keys",
    "timeline.reduce_keys": "the timeline's Keyframes menu and its keyframe drawers' right-click",
    "timeline.render_in_out": "Sequence ▸ Render and the ruler's right-click",
    "timeline.render_needed": "Sequence ▸ Render and the ruler's right-click",
    "timeline.render_items": "Sequence ▸ Render, the ruler's right-click and a clip's right-click",
    "timeline.delete_renders_in_out": "Sequence ▸ Render and the ruler's right-click",
    "timeline.show_render_bar": "a tick box in Timeline ▸ Show and the ruler's right-click",
    "timeline.show_bottom_ruler": "a tick box in Timeline ▸ Show and the ruler's right-click",
    "timeline.lock_ruler": "a tick box in Timeline ▸ Show and the ruler's right-click",
    "timeline.keep_renders": "a tick box in Sequence ▸ Render and the ruler's right-click",
    "renders.cache": "Sequence ▸ Render, the ruler's right-click and Settings ▸ Render cache",
    "analytics.measure": "Settings ▸ System analytics and its results page",
    "analytics.show": "Settings ▸ System analytics",
    "renders.delete_unused": "Sequence ▸ Render, Settings ▸ Render cache and the cache's page",
    "timeline.background_renders": "a tick box in Sequence ▸ Render, the ruler's right-click and Settings",
    "timeline.keys_up": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_down": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_earlier": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_later": "its keyframe drawers, their right-click and their keys",
    "timeline.solo_keys": "its keyframe drawers, their right-click and their keys",
    "timeline.solo_keys_off": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_linear": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_hold": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_bezier": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_auto": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_ease_in": "its keyframe drawers, their right-click and their keys",
    "timeline.keys_ease_out": "its keyframe drawers, their right-click and their keys",
    "timeline.tool": "takes a tool's name, for scripts: each tool has a button of its own",
    "marker.next": "a key (F6) and the Mark menu: no drawing on the sheets yet",
    "marker.previous": "a key (Shift+F6) and the Mark menu: no drawing on the sheets yet",
    "marker.set_boss": "where it goes is a clip: its right-click, and the Mark menu at the playhead",
    "marker.set_worker": "where it goes is a track: its header's right-click, and the Mark menu at the playhead",
    "marker.break_pair": "the Boss's or Worker's right-click, and the Mark menu",
    "shell.make_default_layout": "once in a while: the Window menu and Settings",
    "shell.factory_layout": "the Window menu and Settings; Default layout has the button",
    "shell.forget_default_layout": "the Window menu and Settings",
    "marker.clear_boss": "a track header's right-click while a Boss waits, and the Mark menu",
    "markers.edit": "the Markers panel: Enter or a double-click on a row",
    "markers.remove": "the Markers panel: Delete on a row",
    "history.go": "the Undo history panel: a click or Enter on a step",
    "timeline.make_sub_master": "Sequence ▸ Render and a clip's right-click: it opens a box of choices",
    "timeline.sub_master_again": "a sub-master's right-click in the timeline",
    "timeline.sub_master_show": "a sub-master's right-click in the timeline",
    "timeline.sub_master_send": "a sub-master's right-click in the timeline",
    "timeline.sub_master_take_away": "a sub-master's right-click in the timeline",
    "shell.expand_panel": "acts on the panel under the mouse: a key and the tab's menu",
    "shell.screening_timecode": "a choice: full-screen playback's right-click menu and Settings",
    "shell.screening_play_state": "a choice: full-screen playback's right-click menu and Settings",
    "shell.screening_screen": "a choice of screen: full-screen playback's right-click menu (Play on) and Settings",
    "timeline.new_video_track_numbered": "asks for a number: New picture track is the button; the track header's menu and Timeline ▸ Tracks",
    "timeline.new_audio_track_numbered": "asks for a number: New sound track is the button; the track header's menu and Timeline ▸ Tracks",
    "audio.mixer_clips": "a choice on the Audio Mixer itself", "audio.mixer_tracks": "a choice on the Audio Mixer itself",
    "clip.colour": "a box of choices, from the Clip menu",
    "media.say_where": "asks for folders: the notice at the menu bar's right and Clip ▸ Media",
    "clip.camera_luts_auto": "a box listing clips, from the Clip menu", "clip.no_named_colour": "a box listing clips, from the Clip menu",
    "colour.look_purpose": "asks a question: the Color panel's Look list and Effects ▸ Color",
    "colour.viewing_lut": "a view state on a key: Effects ▸ Color and Settings",
    "clip.alpha_straight": "a choice for shots with their own alpha: Clip ▸ Alpha and the clip's menu",
    "clip.alpha_premultiplied": "a choice for shots with their own alpha: Clip ▸ Alpha and the clip's menu",
    "clip.alpha_ignore": "a choice for shots with their own alpha: Clip ▸ Alpha and the clip's menu",
    "clip.alpha_invert": "a choice for shots with their own alpha: Clip ▸ Alpha and the clip's menu",
    "bin.clip_colour": "takes a color: a clip's right-click Color menu",
    "editbrain.match_sequence_to_clip": "asked when the first clip goes in; in the Sequence menu too",
    "editbrain.source_drop": "what a drop of the source's picture does", "editbrain.storyboard": "takes clips (the bin's storyboard buttons are its forms)",
    "help.show": "takes a page", "media.bring_in": "once in a while, on the Project media tab's notice and its right-click", "project.people": "once in a while, in the File menu and a project's right-click", "sharing.open_for_editing": "offered on a bin when someone closes it, and in the Bin menu", "sharing.ask": "offered on what someone else holds, and in the Bin menu", "sharing.take_over": "offered on what a stopped engine holds, and in the Bin menu", "sharing.duplicate_mine": "a locked sequence's right-click, and the Bin menu", "settings.export": "once in a while, in the Edit menu and the Settings window", "settings.import": "once in a while, in the Edit menu and the Settings window", "help.shell_log": "the Help menu and the error notice: no drawing on the sheets yet", "help.slow_waits": "once in a while: the Help menu", "help.bug_notes": "once in a while: the Help menu", "help.about": "once in a while: the Help menu", "project.ai_policy": "once in a production: the File menu and the badge at the foot of the window", "particles.new": "Bin ▸ New ▸ Particles…, once in a while", "media.trash": "a careful delete, kept to the menu", "media.move_to_library": "moves files between libraries: the Project media tab's right-click", "media.take_in": "once in a while: the Project media tab's line and right-click", "media.check_files": "the Project media tab's Check files button says it in words", "playback.proxies_auto": "a choice: Play ▸ Proxies, a monitor's right-click, Settings", "playback.proxies_where_made": "a choice: Play ▸ Proxies, a monitor's right-click, Settings", "playback.proxies_half": "a choice: Play ▸ Proxies, a monitor's right-click, Settings", "playback.proxies_quarter": "a choice: Play ▸ Proxies, a monitor's right-click, Settings", "playback.proxies_eighth": "a choice: Play ▸ Proxies, a monitor's right-click, Settings", "playback.originals": "a choice: Play ▸ Proxies, a monitor's right-click, Settings", "playback.make_missing_proxies": "once in a while: Play ▸ Proxies, a monitor's and a bin's right-click", "bins.hide": "acts on chosen bins: the bins tree's right-click and the Bin menu", "bins.unhide": "acts on chosen bins: the bins tree's right-click and the Bin menu", "bins.hide_from_others": "acts on chosen bins: the bins tree's right-click and the Bin menu", "bins.hide_not_mine": "a tick box: the bins tree's right-click, the Bin menu and Settings", "media.cancel_transcribe": "stops jobs: the Project media tab's right-click", "media.delete_transcript": "a careful delete, kept to the menu", "media.transcribe_on_ingest": "a tick box on the Project media tab and in Settings",
    "monitor.guides": "takes the guides (Guides on / off is the button)",
    "monitor.waveform": "takes its parts (Waveform on / off is the button)", "output.delete_preset": "a careful delete, kept to the menu",
    "output.save_preset": "named as it is saved, from the Output panel", "project.add_folder": "set up once, from the Projects and libraries window",
    "project.copy_with_media": "the Projects and libraries window's Copy with media… button and File ▸ Copy project say it in words",
    "project.copy_without_media": "the Projects and libraries window's Copy without media… button and File ▸ Copy project say it in words",
    "project.bring_back": "the Projects and libraries window's Bring back… button and File ▸ Copy project say it in words",
    "bins.clear_came_back": "done once after a trip, from the bin list's right-click",
    "project.close": "kept to the menu", "project.duplicate": "the Projects and libraries window's", "project.remove_folder": "takes a folder",
    "project.rename": "the Projects and libraries window's", "project.save_as": "kept to the menu (Save now is the button)",
    "project.trash": "a careful delete, kept to the menu", "project.trash_with_media": "a careful delete, kept to the menu",
    "sequence.matte": "takes the aspect, from the Delivery matte menu", "shell.default_keymap": "kept to the menu",
    "shell.go_to_bin": "a focus key", "shell.go_to_record": "a focus key", "shell.go_to_source": "a focus key",
    "shell.go_to_timeline": "a focus key", "shell.next_panel": "a focus key", "shell.previous_panel": "a focus key",
    "shell.quit": "kept to the menu", "shell.quit_and_stop": "kept to the menu", "shell.save_keymap_as": "kept to the menu", "shell.keys_avid": "kept to the menu", "shell.keys_premiere": "kept to the menu", "shell.keys_resolve": "kept to the menu", "shell.export_keymap": "kept to the menu", "shell.import_keymap": "kept to the menu", "shell.set_keymap": "takes a keymap",
    "shell.text_normal": "kept to the menu (Larger and Smaller are the buttons)", "shell.use_keymap": "takes a name",
    "shell.use_layout": "takes a name", "transition.default_length": "a setting: Settings ▸ Editing",
    "window.plugin_panel": "takes a panel kind", "window.record": "a panel always there", "window.source": "a panel always there", "window.timeline": "a panel always there",
    "window.monitor_buttons": "kept to the menu", "shell.toolbar_top": "kept to the menu", "shell.toolbar_side": "kept to the menu", "shell.tool_strip": "kept to the menu, and the strip's own right-click", "shell.toolbar_area": "a choice of places, in the Window menu and the toolbar's own",
    "media.new_bars_cut_in": "Bin ▸ New, cut in", "media.new_leader_cut_in": "Bin ▸ New, cut in",
    "media.new_silence_cut_in": "Bin ▸ New, cut in", "media.new_adjustment_cut_in": "Bin ▸ New, cut in",
    "timeline.forget_tracks": "takes a track selection",
    "timeline.slip_trim": "a clip's right-click in trim mode, and a double-click on it there",
    "timeline.slide_trim": "a clip's right-click in trim mode, and a second double-click on it there",
    "trim.dual": "a setting: Settings ▸ Timeline, and a monitor's right-click ▸ Trim shows",
    "trim.watch_other": "the pointer over a monitor's picture, and a monitor's right-click ▸ Trim shows",
    "timeline.last_trim": "Timeline ▸ Trim ▸ Trim selections, and a chosen edit point's right-click",
    "timeline.keep_trim": "Timeline ▸ Trim ▸ Trim selections, and a chosen edit point's right-click",
    "timeline.rename_trim": "takes a trim selection", "timeline.forget_trim": "takes a trim selection",
    "timeline.trim_typed": "a number typed on the keypad first", "trim.enter": "a number typed on the keypad first",
    **{f"timeline.{w}_trim_{n}": "Timeline ▸ Trim ▸ Trim selections, numbered, and a chosen edit point's right-click"
       for w in ("keep", "recall") for n in range(1, 10)}, "timeline.save_tracks": "named as it is saved", "timeline.waveforms": "a tick in a right-click menu and the Timeline menu's Show", "timeline.save_view": "named as it is saved", "timeline.use_view": "chosen by name from a menu", "timeline.forget_view": "chosen by name from a menu",
    "timeline.keep_close": "kept to the menu", "timeline.keep_medium": "kept to the menu", "timeline.rename_track": "typed on the header",
    "bin.choose_down": "a key for moving through a bin", "bin.choose_down_more": "a key for moving through a bin",
    "bin.choose_left": "a key for moving through a bin", "bin.choose_left_more": "a key for moving through a bin",
    "bin.choose_right": "a key for moving through a bin", "bin.choose_right_more": "a key for moving through a bin",
    "bin.choose_up": "a key for moving through a bin", "bin.choose_up_more": "a key for moving through a bin",
    "bin.delete": "the Delete key in a bin, and its right-click", "bin.show": "a clip's or sequence's right-click, and scripts",
    "ingest.pause": "the jobs pop-up's own", "ingest.cancel": "the jobs pop-up's own", "ingest.fast_track": "a switch: the jobs pop-up's own",
    "ingest.carry_on": "the jobs pop-up's own, while files are left waiting",
    "project_media.others": "a tick in the Project media tab's ⋯ menu", "project_media.read_again": "the Project media tab's ⋯ menu",
    "project_media.make_clips": "Enter or a double-click on the Project media tab",
    "project_media.make_proxies": "a worded button in the Project media tab's work band",
    "project_media.make_waveforms": "a worded button in the Project media tab's work band",
    "project_media.show": "the Project media tab's Show choice and its work band's counts",
    "bin.project_media": "the Bin menu and Ctrl+Alt+M: a tab among the bins'",
    "library.adopt": "takes a library: its right-click in the Projects and libraries window",
    "library.delete": "a careful delete, kept to the menu", "projects.read_again": "the Projects and libraries window's ⋯",
    "media.gather": "the Project media tab's ⋯", "library.rename_folders": "the Project media tab's ⋯", "bin.paste_files": "Ctrl+V in a bin",
    "window.jobs": "the activity indicator at the right of the status bar, and the Window menu",
    "bin.cancel_incoming": "takes a file coming in: its row's right-click in its bin",
    "bin.retry_incoming": "takes a file that didn't come in: its row's right-click in its bin",
    "bin.remove_incoming": "takes a file that didn't come in: its row's right-click in its bin",
    "window.assistant": "the Window menu and Ctrl+Alt+A",
    "bin.close_stack": "Esc in a bin", "bin.new_field": "named as it is made", "bin.remove": "a delete, kept to the menu",
    "bin.rename": "typed in the bin", "bin.duplicate": "on a sequence chosen in the bin", "bin.compare": "on two versions chosen in the bin", "compare.open": "takes sequences: a bin's Compare… on them", "bin.load_source": "on a sequence chosen in the bin", "timeline.show_source": "the Source tab above the timeline", "bin.select_all": "a key in the bin", "bin.stack_top": "a key in the bin",
    **{n: "on a bin's right-click and the Bin menu" for n in ("bin.arrange_row", "bin.arrange_column", "bin.arrange_grid", "bin.sort_frames", "bin.tidy", "bin.straighten", "bin.arrange_back")},
    "bins.delete": "a careful delete, kept to the menu", "bins.open": "Enter in the Bins panel", "bins.rename": "typed in the Bins panel",
    "bins.close_all": "once in a while: the Bin menu, the Bins panel's and a bin tab's right-click",
    "help.back": "Help's own button", "help.close": "Help's own key", "help.find": "Help's own box", "help.forward": "Help's own button",
    "keyboard.redo": "the Keyboard panel's own", "keyboard.reset_all": "the Keyboard panel's own", "keyboard.reset_key": "the Keyboard panel's own",
    "keyboard.show_keyboard": "the Keyboard panel's own", "keyboard.show_list": "the Keyboard panel's own",
    "keyboard.take_off": "the Keyboard panel's own", "keyboard.undo": "the Keyboard panel's own",
    "output.delete_chosen": "the Output panel's own", "output.render_chosen": "the Output panel's own",
    "buttons.add_top": "the Buttons panel's own", "buttons.add_side": "the Buttons panel's own",
    "buttons.add_monitors": "the Buttons panel's own",
    "timeline.mark_in_here": "the time ruler's right-click (Mark in is the button)",
    "timeline.mark_out_here": "the time ruler's right-click (Mark out is the button)",
    "bins.ingest": "a bin's right-click in the Bins panel (Ingest is the button)",
    "mixer.reset_level": "a strip's right-click, or a double-click on its fader",
    "mixer.reset_pan": "a strip's right-click, or a double-click on its pan",
    "mixer.surround_panner": "the words over a surround track's pad in the Mixer, and its strip's right-click",
    "audio.speaker_test": "takes a speaker: the picture of the speakers in Settings ▸ Sound is its form",
    "mixer.automation": "the letter on each mixer strip, which shows the mode",
    "mixer.automation_all": "a mixer strip's right-click",
    "output.cancel_render": "the Output queue's own, and a render's right-click",
    "output.show_render": "the Output queue's own, and a render's right-click",
    "output.clear_finished": "the Output queue's own, and its right-click",
    "colour.reset_curve": "the Color tab's Curves section's Reset this curve button says it in words",
    "colour.pick_secondary": "the Color tab's Secondaries section's Pick button says it in words",
    "colour.add_secondary": "the Color tab's Secondaries section's Add button says it in words",
    "colour.remove_secondary": "the Color tab's Secondaries section's Remove button says it in words",
    "media.find_speakers": "once per clip: the Project media tab's right-click and Clip ▸ Transcript and faces",
    "media.find_faces": "once per file: the Project media tab's right-click and Clip ▸ Transcript and faces",
    "people.find_all": "the Characters panel's Find faces in every take button says it in words",
    "characters.find": "the Characters panel's Find button says it in words",
    "characters.screen_time": "the Characters panel's Work out screen time button says it in words",
    "characters.not_characters": "a right-click in the Characters panel's list, on those chosen there",
    "characters.only_chosen": "a right-click in the Characters panel's list, on those chosen there",
    "characters.fewer_takes": "the Characters panel's menu: it asks for a number",
    "characters.rule": "the Characters panel's menu: it opens Settings at the rule",
    "characters.search": "takes who, scenes and shots; Bin ▸ Find footage ▸ By character… shows the Characters panel, its form",
    "found.load": "a click on a found take", "found.play": "a double-click or Space on a found take",
    "found.next_match": "a found take's right-click", "found.previous_match": "a found take's right-click",
    "found.keep": "the results panel's Keep as a bin button says it in words", "found.lay_out": "the results panel's Lay out in a sequence button says it in words",
    "media.find_faces_not_done": "once in a while, on a whole library: the Project media tab's right-click and Clip ▸ Transcript and faces",
    "media.transcribe_not_done": "once in a while, on a whole library: the Project media tab's right-click and Clip ▸ Transcript and faces",
}
NOT_BUTTONS_PREFIXES = {  # not text: notes the check reads
    "find.": "the Find panel's own: its field, a click on a result and its right-click", "paper.": "the Paper shell's own pages, gutter and strip: their buttons, keys and menus", "plugins.": "Settings ▸ Plugins (buttons in words) and Sequence ▸ Sound ▸ Plugins", "captions.": "the Captions panel's bar, rows and footer, and Sequence ▸ Captions", "keyer.": "the Keyer panel's own controls, and Sequence ▸ Picture ▸ Key", "paint.": "the record monitor's paint tools, the Inspector's Paint section, and Sequence ▸ Picture ▸ Paint",
                        "stabilize.": "the Inspector's Stabilize section, a picture item's right-click, and Effects ▸ Stabilize", "multicam.": "the multicam bar's own buttons, across the top of the source monitor", "speed.": "a clip's right-click Speed submenu, the Edit menu's Speed and the Inspector's Speed section", "shot.": "Clip ▸ Shot: commands in words, on the clip chosen", "shell.scale_": "a menu of sizes", "shell.unpatched_": "a choice of three, in Settings",
                        "shell.match_first_": "a choice of three, in Settings", "clip.channels_": "a choice of channel roles",
                        "transition.picture_length_": "a setting: Settings ▸ Editing", "transition.sound_length_": "a setting: Settings ▸ Editing",
                        "transition.sound_curve_": "a setting: Settings ▸ Editing", "compare.": "the Compare page's keys, its panel's menu and buttons",
                        "transcript.": "the Transcript panel's keys, menu and buttons, and a word's right-click in the timeline",
                        "trim.shows_": "a choice of three, in the monitors' headers and ⋯ menus and Timeline ▸ Trim",
                        "ofx.": "the Inspector's OpenFX section's own buttons, and its ⋯ menu ▸ OpenFX",
                        "timeline.super_": "Timeline ▸ Super tracks and a track header's right-click ▸ Super track",
                        "colour.solo_": "the S beside a range or a secondary in the Color tab, and its ⋯ menu ▸ Solo",
                        "editlist.": "the Edit list panel's keys, menu and buttons (its Add and Make sequence have icons)",
                        "assistant.": "the Assistant panel's own buttons and menu",
                        "gen.": "the Generate panel's buttons, its jobs list and the AI menu"}


def not_a_button(name):
    """Why an action has no button, or None if it should have one."""
    if name in NOT_BUTTONS:
        return NOT_BUTTONS[name]
    return next((why for p, why in NOT_BUTTONS_PREFIXES.items() if name.startswith(p)), None)


# A name under a button where neither the drawing's (shared with another action) nor the
# title (a sentence) will do in two short lines.
SHORT = {"transition.remove": TX.tr_later("Remove transition")}


def short(name):
    """A button's name for a tile or under a button: its drawing's name (as the sheets
    have it) where that is shorter than its action's title and no other action shares
    the drawing, else the title."""
    from editbrain_shell import actions as A
    if name in SHORT:
        return TX.tr(SHORT[name])
    a = A.ACTIONS.get(name)
    title = a.title if a else name
    d = ICONS.get(name)
    if d is None or TX.language() != TX.ENGLISH:  # a drawing's name is English: another language has the title
        return title
    words = d.replace("_s_", "'s_").replace("_", " ").replace("colour", "color")  # a drawing's name is kept; shown spelled as the rest is
    if name.startswith(("timeline.keep_tracks_", "timeline.recall_tracks_")):
        words += " " + name.rsplit("_", 1)[-1]
    elif sum(1 for v in ICONS.values() if v == d) > 1:
        return title
    return words[:1].upper() + words[1:] if len(words) < len(title) else title


def drawing(name, on=False):
    """An action's drawing (its svg's inside), or None; `on`, as its button is drawn on."""
    d = ICONS.get(name)
    if d is None:
        return None
    body = SVG.get(f"{d}_on") if on and f"{d}_on" in SVG else SVG[d]
    n = name.rsplit("_", 1)[-1]
    if name.startswith("timeline.recall_tracks_"):
        body = body.replace(">1</text>", f">{n}</text>")
    elif name.startswith("timeline.keep_tracks_"):
        body += f'<text x="17.4" y="21.5" font-size="7.5" fill="{{ink}}" stroke="none" font-family="Inter" font-weight="700">{n}</text>'
    return body


_cache = {}
_drawn_in = [None]  # the theme the kept icons are drawn in: another clears them
BUILTIN = "built-in"  # the folder save_builtin writes to, never read for icons
REMOVED = "removed"  # where Use the built-in icon puts a file when there is no trash
KINDS = (".svg", ".png")
_mine = {"files": None, "problems": {}}  # {drawing: path} of one's own, read once; {file: why}


def icons_dir():
    base = runtime.config_home()
    return os.path.join(base, "editbrain", "icons")


def mine():
    """One's own icon files: {drawing name: path}, read from the folder once (reload()
    reads it again)."""
    if _mine["files"] is None:
        files = {}
        d = icons_dir()
        from editbrain_shell import interface
        if os.path.isdir(d) and not interface.in_default():  # the default interface: the built-in icons
            for f in sorted(os.listdir(d)):
                stem, ext = os.path.splitext(f)
                if ext.lower() in KINDS and os.path.isfile(os.path.join(d, f)) and (stem not in files or ext.lower() == ".svg"):
                    files[stem] = os.path.join(d, f)
        _mine["files"] = files
    return _mine["files"]


def reload():
    """The folder read again and every icon drawn again (it changed)."""
    _mine["files"] = None
    _mine["problems"] = {}
    _cache.clear()


def problems():
    """{file: why it isn't used}: one's own icons that couldn't be read, drawn built in."""
    return dict(_mine["problems"])


def check_all(theme):
    """Every one of one's own files tried: problems() then says which can't be used."""
    for path in mine().values():
        _draw_own(path, 24, theme.colors[COLOURS["ink"]])
    return problems()


def unknown():
    """One's own files named as no drawing is: they do nothing."""
    names = set(SVG) | {f"{n}_on" for n in SVG}
    return sorted(p for n, p in mine().items() if n not in names)


def own_file(name, on=False):
    """The file of one's own drawn for action `name`, or None for the built-in drawing."""
    d = ICONS.get(name)
    if d is None:
        return None
    m = mine()
    return (on and m.get(f"{d}_on")) or m.get(d)


def _draw_own(path, px, ink):
    """One's own icon as a px-square image, or None (why kept in problems())."""
    try:
        if path.lower().endswith(".svg"):
            with open(path, encoding="utf-8") as f:
                text = f.read().replace("currentColor", ink)
            r = QtSvg.QSvgRenderer(QtCore.QByteArray(text.encode()))
            if not r.isValid():
                raise ValueError(TX.tr("not an SVG that can be drawn"))
            img = QtGui.QImage(px, px, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(QtCore.Qt.GlobalColor.transparent)
            p = QtGui.QPainter(img)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            r.render(p)
            p.end()
            return img
        img = QtGui.QImage(path)
        if img.isNull():
            raise ValueError(TX.tr("not a picture that can be read"))
        return img.scaled(px, px, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation)
    except (OSError, ValueError, UnicodeDecodeError) as ex:
        _mine["problems"][path] = str(ex)
        return None


def builtin_svg(drawing, theme):
    """A built-in drawing as a file of its own: the icon color as currentColor (so a
    copy follows the theme), its other colors as the theme has them now."""
    colours = {k: theme.colors[c] for k, c in COLOURS.items()}
    colours["ink"] = "currentColor"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" '
            f'stroke-linecap="round" stroke-linejoin="round">{SVG[drawing].format(**colours)}</svg>\n')


def save_builtin(theme):
    """Every built-in drawing into the folder's built-in/ to copy from; that folder."""
    out = os.path.join(icons_dir(), BUILTIN)
    os.makedirs(out, exist_ok=True)
    for d in sorted(SVG):
        with open(os.path.join(out, f"{d}.svg"), "w", encoding="utf-8") as f:
            f.write(builtin_svg(d, theme))
    return out


def svg(name, theme, ink=None, on=False):
    """An action's whole svg, in the theme's colors (`ink`: another color for its lines)."""
    body = drawing(name, on)
    if body is None:
        return None
    colours = {k: theme.colors[c] for k, c in COLOURS.items()}
    if ink:
        colours["ink"] = ink
    body = body.format(**colours)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colours["ink"]}" stroke-width="1.75" '
            f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


def pixmap(name, size, theme, ratio=1.0, ink=None, on=False):
    """An action's icon `size` points square (drawn at the screen's `ratio`), or None if it
    has none. Kept, so a bar of them repaints at once."""
    if _drawn_in[0] is not theme:
        _cache.clear()
        _drawn_in[0] = theme
    key = (name, size, ratio, ink, on)
    pm = _cache.get(key)
    own = own_file(name, on) if pm is None else None
    if own:
        px = round(size * ratio)
        img = _draw_own(own, px, ink or theme.colors[COLOURS["ink"]])
        if img is not None:
            pm = QtGui.QPixmap.fromImage(img)
            pm.setDevicePixelRatio(ratio)
            _cache[key] = pm
            return pm
    if pm is None:
        text = svg(name, theme, ink, on)
        if text is None:
            return None
        r = QtSvg.QSvgRenderer(QtCore.QByteArray(text.encode()))
        px = round(size * ratio)
        pm = QtGui.QPixmap(px, px)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r.render(p)
        p.end()
        pm.setDevicePixelRatio(ratio)
        if len(_cache) > 4000:
            _cache.clear()
        _cache[key] = pm
    return pm
