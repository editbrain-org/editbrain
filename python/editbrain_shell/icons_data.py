"""The icons' drawings, from the two signed-off sheets (24-point grid, 1.75 stroke):
each the inside of an <svg viewBox="0 0 24 24">, its colors named in braces
(icons.COLOURS). Made by hand there; kept here as data."""

SVG = {
    'mask_select': '<path d="M6 4l11 7-5 1.2L9.6 18z"/>',  # Mask tool: Select
    'mask_add_point': '<path d="M3 17c4-9 14-9 18 0"/><path d="M12 3v6M9 6h6"/>',  # Mask tool: Add point
    'mask_pen': '<path d="M5 19l2-6 8-8 4 4-8 8z"/><path d="M5 19l4.5-4.5"/><circle cx="11" cy="13" r="1.2"/>',  # Mask tool: Pen
    'mask_rectangle': '<rect x="4" y="6" width="16" height="12" rx="1"/><rect x="2.5" y="4.5" width="3" height="3" fill="{ink}"/><rect x="18.5" y="16.5" width="3" height="3" fill="{ink}"/>',  # Mask tool: Rectangle
    'mask_ellipse': '<ellipse cx="12" cy="12" rx="8.5" ry="6"/><rect x="2" y="10.5" width="3" height="3" fill="{ink}"/><rect x="19" y="10.5" width="3" height="3" fill="{ink}"/>',  # Mask tool: Ellipse
    'mask_auto': '<path d="M12 3.5l2 5.2 5.2 2-5.2 2L12 18l-2-5.3-5.2-2 5.2-2z"/><circle cx="18.5" cy="18.5" r="1.6" fill="{ink}"/>',  # Mask tool: Auto
    'mask_feather': '<circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="8.5" stroke-dasharray="1.8 2" opacity="0.7"/>',  # Mask tool: Feather
    'add_a_note': '<path d="M5 4h14v10l-5 6H5z"/><path d="M14 20v-6h5"/><path d="M8.5 8.5h7M8.5 12h3.5"/>',  # Add a note
    'add_edit': '<rect x="3" y="9" width="18" height="9" rx="1.2"/><path d="M12 5v16" stroke-dasharray="2.2 1.8"/><path d="M10 3h4l-2 2.5z" fill="{ink}"/>',  # Add edit
    'add_marker': '<path d="M12 3v18"/><path d="M12 4h7l-2 3 2 3h-7" fill="{marker}" stroke="{marker}"/>',  # Add marker
    'audio_mixer': '<path d="M7 4v16M17 4v16"/><rect x="4.5" y="13" width="5" height="3" rx="1" fill="{ink}"/><rect x="14.5" y="7" width="5" height="3" rx="1" fill="{ink}"/>',  # Audio Mixer
    'bars_and_tone': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M6.5 7.5v9M9.5 7.5v9M12.5 7.5v9M15.5 7.5v9" stroke-width="2.4" opacity="0.8"/><path d="M18 9.5v5"/>',  # Bars and tone
    'bin': '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/><path d="M8 13h8" opacity="0.6"/>',  # Bin
    'bin_frame_at_mark_in': '<path d="M6 4H3v16h3" stroke="{marks}"/><rect x="8" y="6.5" width="13" height="11" rx="1.2"/><path d="M8.5 16l3.5-3.5 2.5 2.5 2-2 4 4" opacity="0.6"/>',  # Bin frame at mark in
    'bypass_the_correction': '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="{ink}" opacity="0.5"/><path d="M4.5 4.5l15 15" stroke-width="2.2"/>',  # Bypass the correction
    'call_up_track_selection': '<rect x="2.5" y="4" width="11" height="4" rx="1"/><rect x="2.5" y="10" width="11" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="2.5" y="16" width="11" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><circle cx="18" cy="12" r="4"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="16" y="14.8" font-size="7.5">1</text>',  # Call up track selection
    'clear_in': '<path d="M10 4H6v16h4" stroke="{marks}"/><path d="M13.5 9.5l5 5M18.5 9.5l-5 5"/>',  # Clear in
    'clear_marks': '<path d="M7 4H4v16h3" stroke="{marks}"/><path d="M17 4h3v16h-3" stroke="{marks}"/><path d="M9.5 9.5l5 5"/><path d="M14.5 9.5l-5 5"/>',  # Clear marks
    'clear_out': '<path d="M14 4h4v16h-4" stroke="{marks}"/><path d="M5.5 9.5l5 5M10.5 9.5l-5 5"/>',  # Clear out
    'clips_off_on': '<rect x="3" y="6" width="18" height="12" rx="1.5" stroke-dasharray="2.5 2"/><path d="M12 8.5v3"/><path d="M9.4 9.8a3.6 3.6 0 1 0 5.2 0"/>',  # Clips off / on
    'close_zoom': '<circle cx="10.5" cy="10.5" r="7"/><path d="M16 16 21 21"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="7.6" y="13.4" font-size="8">C</text>',  # Close zoom
    'colour_clip': '<rect x="3" y="4" width="18" height="16" rx="2"/><rect x="6.5" y="7.5" width="11" height="9" rx="1" fill="{swatch}" stroke="none"/>',  # Color clip
    'colour_layout': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 12h18M12 4v8"/><circle cx="16.5" cy="16" r="2.3"/><path d="M16.5 13.7a2.3 2.3 0 0 1 0 4.6z" fill="{ink}" stroke="none"/>',  # Color layout
    'colour_tab': '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="{ink}" opacity="0.5"/>',  # Color tab
    'command_palette': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 9.5l3 2.5-3 2.5M12 15h5"/>',  # Command palette
    'copy_to_the_clip_s_other_uses': '<rect x="2.5" y="3" width="9" height="7.5" rx="1.2"/><circle cx="7" cy="6.75" r="2"/><rect x="12.5" y="13.5" width="9" height="7.5" rx="1.2"/><circle cx="17" cy="17.25" r="2" fill="{ink}" fill-opacity="0.5"/><path d="M7 12.5v2.5a2 2 0 0 0 2 2h1.5"/><path d="M9 15.5l1.5 1.5L9 18.5"/>',  # Copy to the clip's other uses
    'correct_the_whole_track': '<rect x="2.5" y="11" width="19" height="8" rx="1.2"/><path d="M9 11v8M15 11v8" opacity="0.45"/><circle cx="12" cy="5.5" r="3"/><path d="M12 2.5a3 3 0 0 1 0 6z" fill="{ink}" stroke="none"/>',  # Correct the whole track
    'correct_this_use': '<rect x="7" y="11" width="10" height="8" rx="1.2"/><path d="M2.5 15h4.5M17 15h4.5" opacity="0.45"/><circle cx="12" cy="5.5" r="3"/><path d="M12 2.5a3 3 0 0 1 0 6z" fill="{ink}" stroke="none"/>',  # Correct this use
    'countdown_leader': '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 1 8.5 8.5H12z" fill="{ink}" opacity="0.35" stroke="none"/><path d="M3.5 12h17M12 3.5v17" opacity="0.45"/><circle cx="12" cy="12" r="4.5"/>',  # Countdown leader
    'default_layout': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M10 10v10"/><path d="M13 15.5a2.5 2.5 0 1 0 .8-1.8M13.3 12.5v1.6h1.6" opacity="0.8"/>',  # Default layout
    'delete_tracks': '<rect x="2.5" y="5" width="13" height="5" rx="1.2"/><rect x="2.5" y="14" width="13" height="5" rx="1.2" stroke-dasharray="2 2" opacity="0.6"/><path d="M17 16.5h5"/>',  # Delete tracks
    'delivery_matte': '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M3.9 5.9h16.2v3H3.9zM3.9 15.1h16.2v3H3.9z" fill="{ink}" opacity="0.55" stroke="none"/>',  # Delivery matte
    'dip_to_black': '<rect x="2" y="5" width="6" height="8" rx="1.2"/><rect x="16" y="5" width="6" height="8" rx="1.2"/><path d="M8 9l4 5.5 4-5.5"/><rect x="9.5" y="15.5" width="5" height="5" rx="1" fill="#000"/>',  # Dip to black
    'dip_to_white': '<rect x="2" y="5" width="6" height="8" rx="1.2"/><rect x="16" y="5" width="6" height="8" rx="1.2"/><path d="M8 9l4 5.5 4-5.5"/><rect x="9.5" y="15.5" width="5" height="5" rx="1" fill="#f4f4f4"/>',  # Dip to white
    'dissolve': '<rect x="2" y="7" width="10" height="10" rx="1.2" opacity="0.55"/><rect x="12" y="7" width="10" height="10" rx="1.2" opacity="0.55"/><path d="M7 17 17 7"/><path d="M7 7l10 10"/><path d="M7 17h10L12 12z" fill="{ink}" stroke="none" opacity="0.35"/>',  # Dissolve
    'done_editing_the_title': '<rect x="3" y="3.5" width="14" height="12" rx="2"/><path d="M6.5 7h7M10 7v6"/><path d="M14 18.5l2.5 2.5 5-5.5"/>',  # Done editing the title
    'edit_title': '<rect x="3" y="3.5" width="14" height="12" rx="2"/><path d="M6.5 7h7M10 7v6"/><path d="M13.5 21l.9-3.4 5.6-5.6 2.5 2.5-5.6 5.6z"/>',  # Edit title
    'extract': '<rect x="2.5" y="14" width="7" height="6" rx="1.2"/><rect x="14.5" y="14" width="7" height="6" rx="1.2"/><path d="M12 11V3"/><path d="M9 6l3-3 3 3"/><path d="M10.5 17h3"/>',  # Extract
    'find_the_source_clip': '<rect x="3" y="3" width="18" height="6.5" rx="1.2"/><path d="M9 3v6.5M15 3v6.5" stroke="{marks}" opacity="0.7"/><rect x="8" y="15.5" width="8" height="5.5" rx="1.2"/><path d="M12 15v-3.5M10 13.5l2-2 2 2"/>',  # Find the source clip
    'full_screen_play': '<path d="M4 9V4h5"/><path d="M20 9V4h-5"/><path d="M4 15v5h5"/><path d="M20 15v5h-5"/><path d="M10 9.5v5l4-2.5z"/>',  # Full-screen play
    'full_screen_window': '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>',  # Full-screen window
    'gang_monitors': '<rect x="2" y="5" width="8" height="6.5" rx="1.2" stroke="{source}"/><rect x="14" y="5" width="8" height="6.5" rx="1.2" stroke="{record}"/><path d="M6 11.5v3.5M18 11.5v3.5"/><path d="M6 17.5h12"/><circle cx="6" cy="17.5" r="1.6" fill="{ink}"/><circle cx="18" cy="17.5" r="1.6" fill="{ink}"/>',  # Gang monitors
    'go_to_end': '<path d="M20 6v12"/><path d="M11.5 7v10l5.5-5z"/><path d="M4 7v10l5.5-5z"/>',  # Go to end
    'go_to_in': '<path d="M8 4H5v16h3" stroke="{marks}"/><path d="M20 12h-9"/><path d="M14 8.5 10.5 12l3.5 3.5"/>',  # Go to in
    'go_to_out': '<path d="M16 4h3v16h-3" stroke="{marks}"/><path d="M4 12h9"/><path d="M10 8.5l3.5 3.5-3.5 3.5"/>',  # Go to out
    'go_to_start': '<path d="M4 6v12"/><path d="M12.5 7v10L7 12z"/><path d="M20 7v10l-5.5-5z"/>',  # Go to start
    'sync_point_overwrite': '<rect x="3" y="13" width="18" height="7" rx="1.2"/><path d="M12 3v18" stroke="{overwrite}"/><path d="M9 7.5l3 3 3-3" stroke="{overwrite}"/><path d="M6.5 16.5h3M14.5 16.5h3"/>',  # Sync point overwrite
    'waveform_on_off': '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M5 15.5h2M7 13.5v4M9 12v7M11 14v3M13 11.5v8M15 13v5M17 14.5v2M19 15.5h-2" opacity="0.9"/><path d="M12 7v12" stroke="{marker}"/>',  # Waveform on / off
    'waveform_closer': '<path d="M3 12h2M5 9v6M7.5 6v12M10 9.5v5M12.5 7v10M15 10v4"/><circle cx="18" cy="17" r="3.2"/><path d="M18 15.6v2.8M16.6 17h2.8"/>',  # Waveform closer
    'waveform_wider': '<path d="M3 12h2M5 9v6M7.5 6v12M10 9.5v5M12.5 7v10M15 10v4"/><circle cx="18" cy="17" r="3.2"/><path d="M16.6 17h2.8"/>',  # Waveform wider
    'guides_on_off': '<rect x="3" y="5" width="18" height="14" rx="1.5"/><rect x="6" y="8" width="12" height="8" stroke-dasharray="1.8 1.8"/><path d="M12 10.5v3M10.5 12h3"/>',  # Guides on / off
    'help': '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.3a2.5 2.5 0 1 1 3.4 2.4c-.6.3-1 .8-1 1.5v.6"/><path d="M12 16.8h.01" stroke-width="2.4"/>',  # Help
    'import_a_look': '<path d="M12 3 20 7.5v9L12 21 4 16.5v-9z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/>',  # Import a look
    'ingest': '<path d="M12 3v11M8 10l4 4 4-4"/><path d="M4 14v4.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V14"/>',  # Ingest
    'join_through_edit': '<rect x="3" y="6" width="18" height="9" rx="1.2"/><path d="M12 6v9" stroke-dasharray="1.6 1.8" opacity="0.5"/><path d="M5 19.5h4.5M19 19.5h-4.5M7.5 17.5l2 2-2 2M16.5 17.5l-2 2 2 2"/>',  # Join through edit
    'keep_track_selection': '<rect x="2.5" y="4" width="11" height="4" rx="1"/><rect x="2.5" y="10" width="11" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="2.5" y="16" width="11" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><path d="M16.5 4h5v10l-2.5-2-2.5 2z"/>',  # Keep track selection
    'keyboard': '<rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M6 10h.01M9.5 10h.01M13 10h.01M16.5 10h.01M6 14h.01M18 14h.01M9 14h6" stroke-width="2"/>',  # Keyboard
    'larger_text': '<text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="1.5" y="19" font-size="16">A</text><path d="M18.5 14V5M15.5 8l3-3 3 3"/>',  # Larger text
    'let_go': '<rect x="4" y="4" width="16" height="16" rx="2" stroke-dasharray="2.5 2.2"/><path d="M9.5 9.5l5 5M14.5 9.5l-5 5"/>',  # Let go
    'lift': '<path d="M3 20v-6h5.5M21 20v-6h-5.5"/><rect x="8.5" y="14" width="7" height="6" stroke-dasharray="2 2"/><path d="M12 11V3"/><path d="M9 6l3-3 3 3"/>',  # Lift
    'load_into_its_monitor': '<rect x="9" y="3.5" width="12" height="9" rx="1.5"/><path d="M15 12.5v2.5M12.5 15h5"/><path d="M3 21l6-6M5 15h4v4"/>',  # Load into its monitor
    'lock_track': '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',  # Lock track
    'loop': '<path d="M17 4l3 3-3 3"/><path d="M20 7H9a5 5 0 0 0-5 5"/><path d="M7 20l-3-3 3-3"/><path d="M4 17h11a5 5 0 0 0 5-5"/>',  # Loop
    'mark_clip': '<path d="M7 4H4v16h3"/><path d="M17 4h3v16h-3"/><rect x="9" y="8" width="6" height="8" rx="1" fill="{marks}" stroke="none"/>',  # Mark clip
    'mark_in': '<path d="M10 4H6v16h4"/><path d="M14 8v8" stroke="{ink}"/>',  # Mark in
    'mark_out': '<path d="M14 4h4v16h-4"/><path d="M10 8v8" stroke="{ink}"/>',  # Mark out
    'match_frame': '<rect x="3" y="5" width="8" height="6" rx="1.2"/><rect x="13" y="13" width="8" height="6" rx="1.2"/><path d="M7 13v3a2 2 0 0 0 2 2h1"/><path d="M17 11V8a2 2 0 0 0-2-2h-1"/>',  # Match frame
    'medium_zoom': '<circle cx="10.5" cy="10.5" r="7"/><path d="M16 16 21 21"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="6.6" y="13.4" font-size="8">M</text>',  # Medium zoom
    'mute': '<path d="M4 9.5h3l5-4v13l-5-4H4z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>',  # Mute
    'nearest_edit_point': '<rect x="3" y="7" width="8" height="10" rx="1.2"/><rect x="13" y="7" width="8" height="10" rx="1.2"/><path d="M12 4v16" stroke="{trim}" stroke-width="2.6"/>',  # Nearest edit point
    'new_bin': '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/><path d="M12 10v6M9 13h6"/>',  # New bin
    'new_folder': '<path d="M6 4.5V4A1 1 0 0 1 7 3h3.5L12 4.5h7.5a1.5 1.5 0 0 1 1.5 1.5v9" opacity="0.5"/><path d="M3 8.5A1.5 1.5 0 0 1 4.5 7H8l1.5 1.5h7A1.5 1.5 0 0 1 18 10v8a1.5 1.5 0 0 1-1.5 1.5h-12A1.5 1.5 0 0 1 3 18z"/><path d="M10.5 11v5.5M7.75 13.75h5.5"/>',  # New folder
    'new_picture_track': '<rect x="2.5" y="8" width="13" height="8" rx="1.2"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="5.4" y="14.6" font-size="7">V</text><path d="M19 9v6M16 12h6"/>',  # New picture track
    'new_project': '<rect x="3" y="9" width="18" height="11" rx="1.5"/><path d="M3 9l.8-4.3L19.6 3l.9 4.4"/><path d="M12 12v5.5M9.25 14.75h5.5"/>',  # New project
    'new_sequence': '<rect x="3" y="4" width="11" height="4" rx="1"/><rect x="3" y="10" width="15" height="4" rx="1"/><path d="M19 15.5v6M16 18.5h6"/>',  # New sequence
    'new_sound_track': '<rect x="2.5" y="8" width="13" height="8" rx="1.2"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="5.6" y="14.6" font-size="7">A</text><path d="M19 9v6M16 12h6"/>',  # New sound track
    'new_title': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 8.5h8M12 8.5v8"/>',  # New title
    'new_track': '<rect x="3" y="6" width="18" height="5" rx="1.2"/><rect x="3" y="14" width="10" height="5" rx="1.2" stroke-dasharray="2 2"/><path d="M18 14v5M15.5 16.5h5"/>',  # New track
    'next_edit': '<rect x="3" y="11" width="8" height="9" rx="1.2"/><rect x="13" y="11" width="8" height="9" rx="1.2"/><path d="M12 9v12" stroke="{trim}"/><path d="M5 5h11M13.5 2.5 16 5l-2.5 2.5"/>',  # Next edit
    'next_take': '<path d="M5 7V6a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v7.5" opacity="0.6"/><rect x="3" y="8" width="10" height="8" rx="1.2"/><path d="M16 12h5.5M19.5 10l2 2-2 2"/>',  # Next take
    'only_this_one': '<rect x="5" y="3.5" width="14" height="4" rx="1" stroke-dasharray="2 2" opacity="0.55"/><rect x="5" y="10" width="14" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="5" y="16.5" width="14" height="4" rx="1" stroke-dasharray="2 2" opacity="0.55"/>',  # Only this one
    'open_project': '<path d="M3 18V6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h7.5A1.5 1.5 0 0 1 20 8.5V10"/><path d="M3 18l2.6-6.9A1.5 1.5 0 0 1 7 10h14a1 1 0 0 1 .95 1.3l-2.2 6.7a1.5 1.5 0 0 1-1.4 1H4a1 1 0 0 1-1-1z"/>',  # Open project
    'output': '<path d="M17 7V5.5A1.5 1.5 0 0 0 15.5 4h-11A1.5 1.5 0 0 0 3 5.5v8A1.5 1.5 0 0 0 4.5 15h11a1.5 1.5 0 0 0 1.5-1.5V12"/><path d="M7 19h6M10 15v4"/><path d="M9 9.5h12"/><path d="M18 6.5l3 3-3 3"/>',  # Output
    'fit_to_fill': '<rect x="3" y="13" width="18" height="7" rx="1.2"/><path d="M12 3v7" stroke="{overwrite}"/><path d="M9 7.5l3 3 3-3" stroke="{overwrite}"/><path d="M6 16.5h12M8 14.5l-2 2 2 2M16 14.5l2 2-2 2" stroke="{overwrite}"/>',  # Fit to fill
    'overwrite': '<rect x="3" y="13" width="18" height="7" rx="1.2"/><path d="M12 3v7" stroke="{overwrite}"/><path d="M9 7.5l3 3 3-3" stroke="{overwrite}"/><rect x="8.5" y="13" width="7" height="7" fill="{overwrite}" stroke="none" opacity="0.45"/>',  # Overwrite
    'play': '<path d="M8 5.2v13.6l11-6.8z"/>',  # Play
    'play_backwards': '<path d="M16 5.2v13.6L5 12z"/>',  # Play backwards
    'previous_edit': '<rect x="3" y="11" width="8" height="9" rx="1.2"/><rect x="13" y="11" width="8" height="9" rx="1.2"/><path d="M12 9v12" stroke="{trim}"/><path d="M19 5H8M10.5 2.5 8 5l2.5 2.5"/>',  # Previous edit
    'previous_take': '<g transform="matrix(-1 0 0 1 24 0)"><path d="M5 7V6a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v7.5" opacity="0.6"/><rect x="3" y="8" width="10" height="8" rx="1.2"/><path d="M16 12h5.5M19.5 10l2 2-2 2"/></g>',  # Previous take
    'projects': '<rect x="3" y="9" width="18" height="11" rx="1.5"/><path d="M3 9l.8-4.3L19.6 3l.9 4.4"/><path d="M8.5 4.2l2 4.3M14 3.6l2 4.6"/>',  # Projects
    'quick_transition': '<path d="M4 17 20 7"/><path d="M4 7l16 10" opacity="0.5"/><path d="M12 3v18" stroke-dasharray="2 2"/>',  # Quick transition
    'redo': '<path d="M15 14l5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',  # Redo
    'remove_transition': '<path d="M4 17 20 7M4 7l16 10" opacity="0.4"/><path d="M5 4.5l14 15" stroke-width="2.2"/>',  # Remove transition
    'render': '<rect x="3" y="3.5" width="18" height="12.5" rx="1.5"/><path d="M10 6.8v6l4.8-3z"/><path d="M3 20.5h18" opacity="0.4"/><path d="M3 20.5h11"/>',  # Render
    'render_again': '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 3.5V8h-4.5"/><path d="M10.5 9v6l5-3z"/>',  # Render again
    'reset_the_correction': '<path d="M5 12a7 7 0 1 0 2.1-5"/><path d="M6.5 3v4h4"/><path d="M12 9a3 3 0 0 1 0 6z" fill="{ink}" opacity="0.5" stroke="none"/><circle cx="12" cy="12" r="3"/>',  # Reset the correction
    'roll': '<path d="M8 5h3v14H8"/><path d="M16 5h-3v14h3"/><path d="M2.5 12H6M21.5 12H18" stroke="{ink}"/><path d="M4.5 10 2.5 12l2 2M19.5 10l2 2-2 2" stroke="{ink}"/>',  # Roll
    'save_layout_as': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M10 10v10"/><path d="M13.5 13h5v6l-2.5-1.6-2.5 1.6z"/>',  # Save layout as
    'save_now': '<path d="M5.5 3.5H16l4 4V19a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19V5a1.5 1.5 0 0 1 1.5-1.5z"/><path d="M8 3.5v4.5h7V3.5"/><rect x="7.5" y="13" width="9" height="7.5" rx="1"/>',  # Save now
    'scopes': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M6 16l3-5 2.5 3 3-7 3.5 9"/>',  # Scopes
    'select_after_the_playhead': '<g transform="matrix(-1 0 0 1 24 0)"><rect x="3" y="5" width="10" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="3" y="11" width="7" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="18" y="5" width="3" height="4" rx="1" opacity="0.45"/><path d="M15.5 3v14"/><path d="M13 20H5M7.5 17.5 5 20l2.5 2.5"/></g>',  # Select after the playhead
    'select_before_the_playhead': '<rect x="3" y="5" width="10" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="3" y="11" width="7" height="4" rx="1" fill="{ink}" fill-opacity="0.35"/><rect x="18" y="5" width="3" height="4" rx="1" opacity="0.45"/><path d="M15.5 3v14"/><path d="M13 20H5M7.5 17.5 5 20l2.5 2.5"/>',  # Select before the playhead
    'select_every_track': '<rect x="3" y="4" width="18" height="4" rx="1"/><rect x="3" y="10" width="18" height="4" rx="1"/><rect x="3" y="16" width="18" height="4" rx="1"/><rect x="3" y="4" width="5" height="16" rx="1" fill="{ink}" fill-opacity="0.45" stroke="none"/>',  # Select every track
    'sequence_settings': '<rect x="3" y="4" width="18" height="4" rx="1"/><rect x="3" y="10" width="11" height="4" rx="1"/><path d="M3 19h18"/><circle cx="15" cy="19" r="2.2" fill="{ink}"/>',  # Sequence settings
    'settings': '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',  # Settings
    'shorter_tracks': '<rect x="3" y="9.5" width="12" height="5" rx="1.2"/><path d="M19 3v6M19 15v6M16.5 6.5 19 9l2.5-2.5M16.5 17.5 19 15l2.5 2.5"/>',  # Shorter tracks
    'show_as_a_list': '<path d="M8.5 6H21M8.5 12H21M8.5 18H21"/><path d="M4 6h.01M4 12h.01M4 18h.01" stroke-width="2.8"/>',  # Show as a list
    'show_as_frames': '<rect x="3" y="4" width="8" height="7" rx="1.2"/><rect x="13" y="4" width="8" height="7" rx="1.2"/><rect x="3" y="13" width="8" height="7" rx="1.2"/><rect x="13" y="13" width="8" height="7" rx="1.2"/>',  # Show as frames
    'shuttle_back': '<path d="M11.5 6v12L3 12z"/><path d="M20.5 6v12L12 12z"/>',  # Shuttle back
    'shuttle_forward': '<path d="M12.5 6v12l8.5-6z"/><path d="M3.5 6v12l8.5-6z"/>',  # Shuttle forward
    'silence': '<rect x="3" y="7" width="18" height="10" rx="1.5"/><path d="M6 12h12" stroke-dasharray="0.1 3" stroke-width="2.2"/>',  # Silence
    'slide': '<rect x="8" y="8" width="8" height="8" rx="1.2"/><path d="M2 12h3.5M18.5 12H22"/><path d="M4 10 2 12l2 2M20 10l2 2-2 2"/>',  # Slide
    'slip': '<rect x="5" y="7" width="14" height="10" rx="1.5"/><path d="M8.5 12h7"/><path d="M10.5 10l-2 2 2 2M13.5 10l2 2-2 2"/>',  # Slip
    'smaller_text': '<text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="3" y="18" font-size="11">A</text><path d="M17.5 5v9M14.5 11l3 3 3-3"/>',  # Smaller text
    'snapping': '<path d="M7 4v6a5 5 0 0 0 10 0V4"/><path d="M7 4h3v6a2 2 0 0 0 4 0V4h3"/><path d="M5 20h14" opacity="0.45"/>',  # Snapping
    'solo': '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/>',  # Solo
    'splice_in': '<rect x="2.5" y="13" width="6" height="7" rx="1.2"/><rect x="15.5" y="13" width="6" height="7" rx="1.2"/><path d="M12 3v10" stroke="{splice}"/><path d="M9 10l3 3 3-3" stroke="{splice}"/><path d="M9 16.5h-.5M15 16.5h.5"/>',  # Splice in
    'stack': '<path d="M7 6V4.2A1.2 1.2 0 0 1 8.2 3h10.6A1.2 1.2 0 0 1 20 4.2v6.6A1.2 1.2 0 0 1 18.8 12H18" opacity="0.45"/><path d="M5 9.5V7.7A1.2 1.2 0 0 1 6.2 6.5h10.6A1.2 1.2 0 0 1 18 7.7v6.6a1.2 1.2 0 0 1-1.2 1.2H16" opacity="0.7"/><rect x="3" y="10" width="13" height="9" rx="1.2"/>',  # Stack
    'step_back': '<path d="M6 6v12"/><path d="M18 7v10l-8-5z"/>',  # Step back
    'step_forward': '<path d="M18 6v12"/><path d="M6 7v10l8-5z"/>',  # Step forward
    'stop': '<rect x="6" y="6" width="12" height="12" rx="2.5"/>',  # Stop
    'storyboard_overwrite': '<rect x="3" y="3" width="5" height="4" rx="0.8"/><rect x="9.5" y="3" width="5" height="4" rx="0.8"/><rect x="16" y="3" width="5" height="4" rx="0.8"/><path d="M12 9v5" stroke="{overwrite}"/><path d="M9.5 11.5 12 14l2.5-2.5" stroke="{overwrite}"/><rect x="3" y="16" width="18" height="5" rx="1"/><rect x="6" y="16" width="12" height="5" fill="{overwrite}" stroke="none" opacity="0.45"/>',  # Storyboard, overwrite
    'storyboard_splice': '<rect x="3" y="3" width="5" height="4" rx="0.8"/><rect x="9.5" y="3" width="5" height="4" rx="0.8"/><rect x="16" y="3" width="5" height="4" rx="0.8"/><path d="M12 9v5" stroke="{splice}"/><path d="M9.5 11.5 12 14l2.5-2.5" stroke="{splice}"/><rect x="3" y="16" width="18" height="5" rx="1"/><path d="M9 16v5M15 16v5"/>',  # Storyboard, splice
    'subclip': '<rect x="3" y="4" width="18" height="7" rx="1.2"/><path d="M9 2.5v10M15 2.5v10" stroke="{marks}"/><path d="M12 13v2" stroke-dasharray="1.5 1.5"/><rect x="8" y="15.5" width="8" height="5.5" rx="1.2"/>',  # Subclip
    'taller_tracks': '<rect x="3" y="6" width="12" height="12" rx="1.2"/><path d="M19 3.5v17M16.5 6 19 3.5 21.5 6M16.5 18 19 20.5l2.5-2.5"/>',  # Taller tracks
    'transition_box': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 8h18"/><path d="M7 17.5 17 11M7 11l10 6.5" opacity="0.7"/>',  # Transition box
    'trim_10_frames_earlier': '<path d="M14.5 4v16M18 4v16" stroke="{trim}"/><path d="M11.5 8H3.5M6 5.5 3.5 8 6 10.5"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="2.5" y="20" font-size="8">10</text>',  # Trim 10 frames earlier
    'trim_10_frames_later': '<path d="M6 4v16M9.5 4v16" stroke="{trim}"/><path d="M12.5 8h8M18 5.5l2.5 2.5-2.5 2.5"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="12.5" y="20" font-size="8">10</text>',  # Trim 10 frames later
    'trim_a_frame_earlier': '<path d="M14.5 4v16M18 4v16" stroke="{trim}"/><path d="M11.5 8H3.5M6 5.5 3.5 8 6 10.5"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="5" y="20" font-size="8">1</text>',  # Trim a frame earlier
    'trim_a_frame_later': '<path d="M6 4v16M9.5 4v16" stroke="{trim}"/><path d="M12.5 8h8M18 5.5l2.5 2.5-2.5 2.5"/><text fill="{ink}" stroke="none" font-family="Inter" font-weight="700" x="15" y="20" font-size="8">1</text>',  # Trim a frame later
    'trim_incoming': '<path d="M14 5h-3v14h3"/><path d="M8 12H2.5M4.5 10 2.5 12l2 2" stroke="{ink}"/><path d="M21 12h-4" stroke="{ink}" opacity="0.45"/>',  # Trim incoming [
    'trim_outgoing': '<path d="M10 5h3v14h-3"/><path d="M16 12h5.5M19.5 10l2 2-2 2" stroke="{ink}"/><path d="M3 12h4" stroke="{ink}" opacity="0.45"/>',  # Trim outgoing ]
    'undo': '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',  # Undo
    'unstack': '<rect x="8" y="3" width="8" height="6.5" rx="1.2" opacity="0.6"/><rect x="2.5" y="13" width="8" height="6.5" rx="1.2"/><rect x="13.5" y="13" width="8" height="6.5" rx="1.2"/><path d="M9 10.5 7 12.5M15 10.5l2 2" opacity="0.7"/>',  # Unstack
    'wipe_down': '<g transform="matrix(1 0 0 -1 0 24)"><rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M4 14h16v5.5A1.5 1.5 0 0 1 18.5 21h-13A1.5 1.5 0 0 1 4 19.5z" fill="{ink}" fill-opacity="0.35" stroke="none"/><path d="M4 14h16"/><path d="M12 11V6M10 8l2-2 2 2"/></g>',  # Wipe down
    'wipe_left': '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M14 5h5.5A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5H14z" fill="{ink}" fill-opacity="0.35" stroke="none"/><path d="M14 5v14"/><path d="M11 12H6M8 10l-2 2 2 2"/>',  # Wipe left
    'wipe_right': '<g transform="matrix(-1 0 0 1 24 0)"><rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M14 5h5.5A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5H14z" fill="{ink}" fill-opacity="0.35" stroke="none"/><path d="M14 5v14"/><path d="M11 12H6M8 10l-2 2 2 2"/></g>',  # Wipe right
    'wipe_up': '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M4 14h16v5.5A1.5 1.5 0 0 1 18.5 21h-13A1.5 1.5 0 0 1 4 19.5z" fill="{ink}" fill-opacity="0.35" stroke="none"/><path d="M4 14h16"/><path d="M12 11V6M10 8l2-2 2 2"/>',  # Wipe up
    'zoom_in': '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21"/><path d="M8 10.5h5M10.5 8v5"/>',  # Zoom in
    'zoom_out': '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21"/><path d="M8 10.5h5"/>',  # Zoom out
    'zoom_to_fit': '<path d="M3 6v12M21 6v12"/><path d="M6 12h12M8.5 9.5 6 12l2.5 2.5M15.5 9.5 18 12l-2.5 2.5"/>',  # Zoom to fit
}
