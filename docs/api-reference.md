# The Engine API: reference

Generated from `proto/editbrain/v1/*.proto` by `python/make_api_reference.py`: do not edit; change the protos' comments and run it. `docs/api.md` is the guide: how to talk to the engine, which connections every edit system makes, and which are optional. Times are flicks (1/705,600,000 s) unless a field says otherwise; media are named by key, `<library>#<media id>`.

- [The wire](#the-wire)
- [Commands](#commands)
- [Queries](#queries)
- [The state stream](#the-state-stream)
- [Other messages and enums](#other-messages-and-enums)

## The wire

Every message either way is a 4-byte little-endian length, then that many bytes of protobuf.

### `ClientMessage` <a id="clientmessage"></a>

What a client sends: one of these, framed as above.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `command` | [`Command`](#command) | 1 | from commands.proto; answered with a CommandReply |
| `query` | [`Query`](#query) | 2 | answered with a QueryReply |
| `subscribe` | [`Subscribe`](#subscribe) | 3 | first message only: this connection becomes a stream of Events |

One of `kind`: `command`, `query`, `subscribe`.

### `ServerMessage` <a id="servermessage"></a>

What the engine sends: a reply to each ClientMessage, with its id, or on a stream connection an Event.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `reply` | [`CommandReply`](#commandreply) | 1 | the answer to a Command |
| `query_reply` | [`QueryReply`](#queryreply) | 2 | the answer to a Query |
| `event` | [`Event`](#event) | 3 | on a stream connection only (stream.proto) |

One of `kind`: `reply`, `query_reply`, `event`.

## Commands

A `Command` changes state and is answered by one `CommandReply` with its id. The commands, in the order the `kind` oneof lists them:

### `Command` <a id="command"></a>

Every client, including the shipped UI, sends these. Nothing else changes engine state.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | Client-chosen id, echoed in the reply and in the state update it causes. |
| `transaction` | `uint64` | 2 | Commands sharing a transaction id undo as one step. 0 means its own transaction. |
| `play` | [`Play`](#play) | 10 | play forward at normal speed |
| `pause` | [`Pause`](#pause) | 11 | stop and hold the frame shown |
| `seek` | [`Seek`](#seek) | 12 | go to a time |
| `set_rate` | [`SetRate`](#setrate) | 13 | play at a speed (JKL) |
| `step` | [`Step`](#step) | 14 | step frames, parked |
| `begin` | [`BeginTransaction`](#begintransaction) | 20 | start a transaction or preview |
| `commit` | [`CommitTransaction`](#committransaction) | 21 | its edits made one undo step |
| `undo` | [`Undo`](#undo) | 22 | take back the last undo step |
| `redo` | [`Redo`](#redo) | 23 | make the last undone step again |
| `abort` | [`AbortTransaction`](#aborttransaction) | 24 | drop the open transaction or preview |
| `insert` | [`Insert`](#insert) | 31 | place media, moving what follows later |
| `overwrite` | [`Overwrite`](#overwrite) | 32 | place media over what is there |
| `lift` | [`Lift`](#lift) | 33 | remove a range, leaving filler |
| `cut` | [`Cut`](#cut) | 34 | remove a range, closing up |
| `open_project` | [`OpenProject`](#openproject) | 35 | open or create a project file |
| `close_project` | [`CloseProject`](#closeproject) | 36 | close the open project |
| `add_sequence` | [`AddSequence`](#addsequence) | 37 | a new sequence |
| `add_track` | [`AddTrack`](#addtrack) | 38 | a new track on a sequence |
| `apply_changes` | [`ApplyChanges`](#applychanges) | 39 | literal timeline changes |
| `set_property` | [`SetProperty`](#setproperty) | 53 | set or remove a property |
| `mark_version` | [`MarkVersion`](#markversion) | 54 | name this point in the history |
| `go_to_version` | [`GoToVersion`](#gotoversion) | 55 | undo or redo to a named point |
| `go_to_step` | [`GoToStep`](#gotostep) | 270 | undo or redo to one of your steps (GetSteps) |
| `set_color_management` | [`SetColorManagement`](#setcolormanagement) | 271 | the open project's color management: off, or ACES |
| `set_lut_purpose` | [`SetLutPurpose`](#setlutpurpose) | 272 | what a LUT file in a library is for: the picture it takes and gives |
| `set_viewing_lut` | [`SetViewingLut`](#setviewinglut) | 273 | the open project's viewing LUT: on the monitors alone |
| `set_correction_solo` | [`SetCorrectionSolo`](#setcorrectionsolo) | 274 | show, in place of the picture, what a range or a secondary of a correction takes |
| `scan_ofx` | [`ScanOfx`](#scanofx) | 275 | the OpenFX plugin folders looked through, in the background (GetOfx says when done) |
| `set_ofx` | [`SetOfx`](#setofx) | 276 | a picture item's OpenFX effects |
| `set_speaker_test` | [`SetSpeakerTest`](#setspeakertest) | 277 | noise on one speaker of the active monitor's output, to find which is which |
| `send_shot` | [`SendShot`](#sendshot) | 278 | a picture item's media, with handles, out to a compositing app as a shot |
| `take_shot` | [`TakeShot`](#takeshot) | 279 | a shot's result brought into the library, its item playing it |
| `set_shot_version` | [`SetShotVersion`](#setshotversion) | 280 | which of a shot's versions its item plays, or its original |
| `write_shot_script` | [`WriteShotScript`](#writeshotscript) | 281 | a version's script, as it was when its result was taken, written out for its app |
| `keep_shot_script` | [`KeepShotScript`](#keepshotscript) | 413 | a shot version's kept script replaced by the one that made it, found now |
| `edit_source` | [`EditSource`](#editsource) | 56 | insert or overwrite from a source clip through a patch |
| `insert_filler` | [`InsertFiller`](#insertfiller) | 57 | open filler on a track |
| `add_annotation` | [`AddAnnotation`](#addannotation) | 58 | a marker, comment or other annotation |
| `remove_annotation` | [`RemoveAnnotation`](#removeannotation) | 59 | remove an annotation |
| `slip` | [`Slip`](#slip) | 60 | set an audio item's slip against its picture |
| `open_session` | [`OpenSession`](#opensession) | 40 | play a sequence (control.proto) |
| `set_working_space` | [`SetWorkingSpace`](#setworkingspace) | 41 | the compositor's float format |
| `set_placement` | [`SetPlacement`](#setplacement) | 42 | a layer's fit, fill or 1:1 |
| `set_viewer` | [`SetViewer`](#setviewer) | 43 | where the picture is shown |
| `set_display_latency` | [`SetDisplayLatency`](#setdisplaylatency) | 44 | the display's delay, for sync |
| `evict_caches` | [`EvictCaches`](#evictcaches) | 45 | empty the frame and page caches |
| `set_mix` | [`SetMix`](#setmix) | 46 | a sound track's gain and pan |
| `shuttle` | [`Shuttle`](#shuttle) | 47 | shuttle faster either way |
| `scrub_to` | [`ScrubTo`](#scrubto) | 48 | show a frame with its sound |
| `seek_frame` | [`SeekFrame`](#seekframe) | 49 | go to a frame |
| `reset_stats` | [`ResetStats`](#resetstats) | 50 | zero the playback counters |
| `set_key_bindings` | [`SetKeyBindings`](#setkeybindings) | 51 | the engine's own key bindings |
| `set_sync_offset` | [`SetSyncOffset`](#setsyncoffset) | 52 | move the sound against the picture |
| `set_proxy` | [`SetProxy`](#setproxy) | 61 | which proxies play |
| `make_proxies` | [`MakeProxies`](#makeproxies) | 62 | queue proxies to make |
| `cancel_proxies` | [`CancelProxies`](#cancelproxies) | 63 | stop making proxies |
| `set_proxy_making` | [`SetProxyMaking`](#setproxymaking) | 64 | how proxies are made |
| `set_shuttle` | [`SetShuttle`](#setshuttle) | 65 | shuttle speeds and caps |
| `set_sound_joins` | [`SetSoundJoins`](#setsoundjoins) | 66 | the fade at each sound join |
| `set_sync_rules` | [`SetSyncRules`](#setsyncrules) | 67 | the sync rules on or off |
| `add_object` | [`AddObject`](#addobject) | 68 | a clip, bin, folder or other object |
| `remove_object` | [`RemoveObject`](#removeobject) | 69 | remove an object |
| `remove_sequence` | [`RemoveSequence`](#removesequence) | 157 | delete a sequence |
| `add_clip` | [`AddClip`](#addclip) | 70 | a clip from media files |
| `set_view` | [`SetView`](#setview) | 71 | one value of how a view was left |
| `put_file` | [`PutFile`](#putfile) | 72 | copy a file into the project |
| `add_multicam` | [`AddMulticam`](#addmulticam) | 73 | a multicam clip from clips |
| `switch_angle` | [`SwitchAngle`](#switchangle) | 74 | an item to another multicam angle |
| `set_marks` | [`SetMarks`](#setmarks) | 75 | mark in and out |
| `ingest` | [`Ingest`](#ingest) | 76 | bring media files in (control.proto) |
| `clear_ingested` | [`ClearIngested`](#clearingested) | 77 | forget finished ingest jobs |
| `trim` | [`Trim`](#trim) | 78 | trim edit points |
| `slip_content` | [`SlipContent`](#slipcontent) | 79 | slip items' content |
| `slide` | [`Slide`](#slide) | 80 | slide items between their neighbors |
| `play_loop` | [`PlayLoop`](#playloop) | 81 | play a range over and over |
| `set_monitor` | [`SetMonitor`](#setmonitor) | 82 | which monitor a session is |
| `set_preference` | [`SetPreference`](#setpreference) | 83 | a value kept on this machine |
| `key_input` | [`KeyInput`](#keyinput) | 84 | a key pressed or released, for the engine's bindings |
| `set_media_location` | [`SetMediaLocation`](#setmedialocation) | 85 | a named media folder on this machine |
| `move` | [`Move`](#move) | 86 | move items, keeping their ids |
| `save_project` | [`SaveProject`](#saveproject) | 87 | write everything to the file now |
| `save_project_as` | [`SaveProjectAs`](#saveprojectas) | 88 | a copy that becomes the open project |
| `copy_project` | [`CopyProject`](#copyproject) | 89 | a copy of a project file |
| `rename_project` | [`RenameProject`](#renameproject) | 90 | rename or move a project file |
| `trash_project` | [`TrashProject`](#trashproject) | 91 | a project file into the Trash |
| `set_project_folder` | [`SetProjectFolder`](#setprojectfolder) | 92 | a named folder of projects |
| `render` | [`Render`](#render) | 93 | queue a render |
| `cancel_render` | [`CancelRender`](#cancelrender) | 94 | stop a render |
| `clear_rendered` | [`ClearRendered`](#clearrendered) | 95 | forget finished renders |
| `set_output` | [`SetOutput`](#setoutput) | 96 | where renders go and how they run |
| `set_render_preset` | [`SetRenderPreset`](#setrenderpreset) | 97 | keep or remove a preset of one's own |
| `set_sequence_format` | [`SetSequenceFormat`](#setsequenceformat) | 98 | a sequence's size, rate, aspect and fit |
| `trash_media` | [`TrashMedia`](#trashmedia) | 99 | media files ingest made into the Trash |
| `set_transition` | [`SetTransition`](#settransition) | 100 | a transition at a cut, or none |
| `add_title` | [`AddTitle`](#addtitle) | 101 | a title clip, for a bin |
| `set_title` | [`SetTitle`](#settitle) | 102 | change titles: text, look, place |
| `set_monitor_guides` | [`SetMonitorGuides`](#setmonitorguides) | 103 | safe areas and aspect guides over a monitor |
| `set_title_editing` | [`SetTitleEditing`](#settitleediting) | 104 | a title's handles and text cursor over a monitor |
| `set_clip_colour` | [`SetClipColour`](#setclipcolour) | 105 | what clips' pictures were recorded as |
| `import_lut` | [`ImportLut`](#importlut) | 106 | copy a LUT file into a clip's library |
| `set_correction` | [`SetCorrection`](#setcorrection) | 107 | color correction of items or tracks |
| `set_scopes` | [`SetScopes`](#setscopes) | 108 | scopes of the record monitor's picture into windows |
| `add_edit` | [`AddEdit`](#addedit) | 109 | split the items at a time on tracks (Avid's Add Edit) |
| `join_edit` | [`JoinEdit`](#joinedit) | 110 | join through edits at a time back into one item |
| `remove_track` | [`RemoveTrack`](#removetrack) | 111 | a track and everything on it |
| `rename_track` | [`RenameTrack`](#renametrack) | 112 | a track's name |
| `set_channels` | [`SetChannels`](#setchannels) | 113 | sound channel roles by hand: mono, stereo pairs, 5.1 |
| `add_generated` | [`AddGenerated`](#addgenerated) | 114 | a generated clip: bars and tone, a countdown leader, silence, an adjustment layer |
| `set_gang` | [`SetGang`](#setgang) | 115 | gang the monitors: either playhead moves both |
| `cancel_ingest` | [`CancelIngest`](#cancelingest) | 116 | stop ingest jobs queued or running (control.proto) |
| `pause_ingest` | [`PauseIngest`](#pauseingest) | 117 | no ingest job starts until resumed; those running finish |
| `stop_engine` | [`StopEngine`](#stopengine) | 121 | the engine stops: its work canceled, the project closed |
| `remove_library` | [`RemoveLibrary`](#removelibrary) | 120 | an empty library's folder into the Trash, forgotten |
| `new_version` | [`NewVersion`](#newversion) | 119 | a copy of a sequence as a new version of it, same family |
| `relink_media` | [`RelinkMedia`](#relinkmedia) | 118 | the open project's clips and items on one media moved to another (control.proto) |
| `add_marker` | [`AddMarker`](#addmarker) | 122 | a marker on a clip or a sequence |
| `set_marker` | [`SetMarker`](#setmarker) | 123 | change a marker's color, name, note or place |
| `set_relative_sync` | [`SetRelativeSync`](#setrelativesync) | 124 | tie a Worker track to a Boss, or break the pair |
| `set_transform_editing` | [`SetTransformEditing`](#settransformediting) | 126 | a picture item's outline, handles and anchor over a monitor |
| `set_compositing` | [`SetCompositing`](#setcompositing) | 125 | items' Transform, opacity, blend mode and alpha; a clip's own Transform; a sequence's linear blending |
| `set_clip_alpha` | [`SetClipAlpha`](#setclipalpha) | 127 | how clips' alpha elements are read: straight, premultiplied, ignored, inverted |
| `set_monitor_waveform` | [`SetMonitorWaveform`](#setmonitorwaveform) | 128 | the sound's waveforms over the bottom of a monitor's picture |
| `take_changes` | [`TakeChanges`](#takechanges) | 129 | changes CompareSequences found, made in a version of one side |
| `transcribe` | [`Transcribe`](#transcribe) | 130 | transcribe media's speech in the background (control.proto) |
| `cancel_transcribe` | [`CancelTranscribe`](#canceltranscribe) | 131 | stop transcription queued or running |
| `find_faces` | [`FindFaces`](#findfaces) | 290 | find who is in picture files, in the background (control.proto) |
| `cancel_faces` | [`CancelFaces`](#cancelfaces) | 291 | stop finding faces queued or running |
| `set_person` | [`SetPerson`](#setperson) | 292 | name one of the project's people |
| `merge_people` | [`MergePeople`](#mergepeople) | 293 | two of the project's people are one |
| `edit_by_marks` | [`EditByMarks`](#editbymarks) | 300 | Splice-in, Overwrite or Fit to fill from the source by the marks |
| `remove_by_marks` | [`RemoveByMarks`](#removebymarks) | 301 | Lift or Extract the record marks' range from the selected tracks |
| `storyboard` | [`Storyboard`](#storyboard) | 302 | clips cut in one after another |
| `match_sequence` | [`MatchSequence`](#matchsequence) | 303 | a sequence takes a clip's size and rate |
| `new_sequence` | [`NewSequence`](#newsequence) | 304 | a sequence with its format and tracks, in a bin |
| `transition_at_cut` | [`TransitionAtCut`](#transitionatcut) | 305 | a transition on the cut nearest a time, with the defaults |
| `add_speed_key` | [`AddSpeedKey`](#addspeedkey) | 306 | a speed keyframe: a ramp begun or added to |
| `freeze_frame` | [`FreezeFrame`](#freezeframe) | 307 | the picture at a time held, cut in there |
| `set_key` | [`SetKey`](#setkey) | 308 | a keyframe of a setting at a time, added or changed |
| `move_keys` | [`MoveKeys`](#movekeys) | 309 | keyframes moved in time and value |
| `delete_keys` | [`DeleteKeys`](#deletekeys) | 310 | keyframes taken off |
| `set_key_interp` | [`SetKeyInterp`](#setkeyinterp) | 311 | how keyframes move: linear, hold, bezier, auto, ease in, ease out |
| `set_key_handle` | [`SetKeyHandle`](#setkeyhandle) | 312 | a bezier keyframe's slope, one side or both |
| `reduce_keys` | [`ReduceKeys`](#reducekeys) | 313 | fewer keyframes, the shape kept |
| `record_automation` | [`RecordAutomation`](#recordautomation) | 314 | a step of a mixer automation pass: a control held, moved, let go |
| `fix_words` | [`FixWords`](#fixwords) | 315 | a transcript's words taken out, typed over, brought back |
| `mark_suspect_words` | [`MarkSuspectWords`](#marksuspectwords) | 316 | the words likely not speech found, and pointed out |
| `set_word_speaker` | [`SetWordSpeaker`](#setwordspeaker) | 317 | who speaks a transcript's words |
| `rename_speaker` | [`RenameSpeaker`](#renamespeaker) | 318 | a transcript's speaker named |
| `undo_word_fix` | [`UndoWordFix`](#undowordfix) | 319 | the last transcript fix undone, or redone |
| `name_speakers_from_script` | [`NameSpeakersFromScript`](#namespeakersfromscript) | 415 | takes' speakers named as the script has them |
| `remove_pauses` | [`RemovePauses`](#removepauses) | 320 | the pauses between a sequence's words lifted or cut out |
| `load_script` | [`LoadScript`](#loadscript) | 321 | the project's script read from a file or pasted text |
| `add_scene_takes` | [`AddSceneTakes`](#addscenetakes) | 322 | clips made a scene's takes |
| `remove_scene_takes` | [`RemoveSceneTakes`](#removescenetakes) | 323 | takes taken off a scene |
| `line_up_takes` | [`LineUpTakes`](#lineuptakes) | 324 | a scene's takes lined up with its lines, in the background |
| `cancel_line_up` | [`CancelLineUp`](#cancellineup) | 325 | lining up stopped |
| `set_pass_note` | [`SetPassNote`](#setpassnote) | 326 | a note on a pass of a take |
| `add_selection` | [`AddSelection`](#addselection) | 327 | lines of a take's pass made a selection |
| `change_selection` | [`ChangeSelection`](#changeselection) | 328 | a selection trimmed to other words, or taken off the list |
| `splice_selections` | [`SpliceSelections`](#spliceselections) | 329 | a scene's selections spliced into a sequence, end to end |
| `set_character` | [`SetCharacter`](#setcharacter) | 330 | a character's actor, or Not a character |
| `fix_shot` | [`FixShot`](#fixshot) | 331 | a stretch of a take said by hand to be a kind of shot |
| `make_person_picture` | [`MakePersonPicture`](#makepersonpicture) | 332 | a person's bigger picture, cut from a frame |
| `name_voice` | [`NameVoice`](#namevoice) | 333 | a character's voice named in the takes' transcripts |
| `keep_shots_as_bin` | [`KeepShotsAsBin`](#keepshotsasbin) | 334 | takes FindShots found kept as a bin, marked round what matched |
| `cut_readings` | [`CutReadings`](#cutreadings) | 335 | readings FindReadings found cut in stacked, lined up by their sound |
| `name_scene` | [`NameScene`](#namescene) | 336 | pieces of a cut given a scene by hand, or back to their slates |
| `join_scenes` | [`JoinScenes`](#joinscenes) | 337 | scenes side by side in a cut made one |
| `split_scene` | [`SplitScene`](#splitscene) | 338 | a scene split at one of its pieces |
| `keep_scene_shots` | [`KeepSceneShots`](#keepsceneshots) | 339 | the shots a scene took in kept as their own scene |
| `move_scene` | [`MoveScene`](#movescene) | 340 | a scene moved in the cut as a block, with everything under it |
| `make_super_track` | [`MakeSuperTrack`](#makesupertrack) | 341 | tracks of a sequence kept together as a super track |
| `dissolve_super_track` | [`DissolveSuperTrack`](#dissolvesupertrack) | 342 | a super track's tracks ordinary tracks again |
| `name_super_track` | [`NameSuperTrack`](#namesupertrack) | 343 | a super track named |
| `collapse_super_track` | [`CollapseSuperTrack`](#collapsesupertrack) | 344 | a super track collapsed into one lane, or expanded |
| `set_track_selector` | [`SetTrackSelector`](#settrackselector) | 345 | a track's selector on or off, its lane's with it |
| `try_reading` | [`TryReading`](#tryreading) | 346 | a reading put in the cut in place of the cut's own, as a preview |
| `lay_out_shots` | [`LayOutShots`](#layoutshots) | 347 | takes FindShots found cut end to end into a new sequence |
| `run_sounds_over` | [`RunSoundsOver`](#runsoundsover) | 348 | sounds a scene's move cut at its edges extended back over the cut |
| `sync_pairs` | [`SyncPairs`](#syncpairs) | 349 | sound put to picture for chosen clips: each picture clip and the sound clip that runs with it a synced clip |
| `make_multicam` | [`MakeMulticam`](#makemulticam) | 350 | a multicam clip of chosen clips, each an angle, named and ordered by the engine |
| `match_frame` | [`MatchFrame`](#matchframe) | 351 | the clip under the active monitor's playhead loaded in the source monitor at that frame |
| `reverse_match_frame` | [`ReverseMatchFrame`](#reversematchframe) | 352 | the source monitor's frame found in the record monitor's sequence |
| `pin_to_plane` | [`PinToPlane`](#pintoplane) | 353 | a picture's corners keyframed onto a tracked plane |
| `apply_sync_report` | [`ApplySyncReport`](#applysyncreport) | 354 | what a sync report suggests: devices made and given to their clips, sync roles set |
| `sync_and_group` | [`SyncAndGroup`](#syncandgroup) | 355 | clips given devices and roles, placed by their sound and made multicam groups, one undo step |
| `fix_line` | [`FixLine`](#fixline) | 356 | takes of a line of the cut said anew in a voice, joined into it (control.proto) |
| `join_takes` | [`JoinTakes`](#jointakes) | 357 | a job's takes joined into their line again with other choices |
| `put_take_in` | [`PutTakeIn`](#puttakein) | 358 | a take put in the cut over its line, one undo step |
| `make_voice_over` | [`MakeVoiceOver`](#makevoiceover) | 359 | a script spoken in a voice onto a track |
| `put_voice_over_in` | [`PutVoiceOverIn`](#putvoiceoverin) | 414 | the chosen versions of a voice-over cut in, each on a VO track of its own |
| `say_again` | [`SayAgain`](#sayagain) | 360 | a voice-over sentence said again |
| `check_voice` | [`CheckVoice`](#checkvoice) | 361 | a stretch of sound looked at as a voice |
| `keep_voice` | [`KeepVoice`](#keepvoice) | 362 | a voice kept with the project |
| `design_voice` | [`DesignVoice`](#designvoice) | 363 | a new voice made from a description |
| `set_voice_consent` | [`SetVoiceConsent`](#setvoiceconsent) | 364 | whether a project voice's speaker agreed to its use |
| `remove_voice` | [`RemoveVoice`](#removevoice) | 365 | a voice taken off the project's voices |
| `cancel_dialogue` | [`CancelDialogue`](#canceldialogue) | 366 | stop dialogue jobs not finished |
| `write_synthetic_speech` | [`WriteSyntheticSpeech`](#writesyntheticspeech) | 367 | the list of a sequence's synthetic speech written as a CSV file |
| `generate` | [`Generate`](#generate) | 368 | a shot or a still made by a model here or a service, brought into the Generated bin (control.proto) |
| `cancel_generate` | [`CancelGenerate`](#cancelgenerate) | 369 | stop makes not finished |
| `make_title` | [`MakeTitle`](#maketitle) | 370 | a new Titler title with its file, in a bin and cut in when asked, one undo step (control.proto) |
| `cut_title_in` | [`CutTitleIn`](#cuttitlein) | 371 | a title clip cut in at the record playhead on a free picture track |
| `keep_title` | [`KeepTitle`](#keeptitle) | 372 | a title clip's document kept, its file following it |
| `sync_title_files` | [`SyncTitleFiles`](#synctitlefiles) | 373 | title clips and their files brought together |
| `import_title_file` | [`ImportTitleFile`](#importtitlefile) | 374 | a title file brought in as a title clip |
| `remove_title_file` | [`RemoveTitleFile`](#removetitlefile) | 375 | a title file taken out of the library |
| `save_title_preset` | [`SaveTitlePreset`](#savetitlepreset) | 376 | a title saved as a preset |
| `remove_title_preset` | [`RemoveTitlePreset`](#removetitlepreset) | 377 | a saved preset removed |
| `render_roll` | [`RenderRoll`](#renderroll) | 378 | a title written to a movie with its alpha |
| `cancel_render_roll` | [`CancelRenderRoll`](#cancelrenderroll) | 379 | stop roll renders not finished |
| `make_particles` | [`MakeParticles`](#makeparticles) | 380 | a new particle clip from a look, in a bin and cut in when asked, one undo step (control.proto) |
| `set_particles_look` | [`SetParticlesLook`](#setparticleslook) | 381 | a particle clip given another look |
| `set_particles_sprite` | [`SetParticlesSprite`](#setparticlessprite) | 382 | what a particle clip's particles are drawn as |
| `listen_particles` | [`ListenParticles`](#listenparticles) | 383 | the sound under a particle clip worked out and kept on it |
| `bake_particles` | [`BakeParticles`](#bakeparticles) | 384 | a particle clip written to media and brought into the Baked bin |
| `cancel_particles_job` | [`CancelParticlesJob`](#cancelparticlesjob) | 385 | stop particle jobs not finished |
| `save_particles_look` | [`SaveParticlesLook`](#saveparticleslook) | 386 | a particle clip's settings saved as a look |
| `remove_particles_look` | [`RemoveParticlesLook`](#removeparticleslook) | 387 | a saved look removed |
| `put_in_bin` | [`PutInBin`](#putinbin) | 388 | clips and sequences put in a bin, each once |
| `take_out_of_bin` | [`TakeOutOfBin`](#takeoutofbin) | 389 | clips and sequences taken out of a bin, kept in the project |
| `delete_from_bin` | [`DeleteFromBin`](#deletefrombin) | 390 | a bin's clips and sequences deleted from the project |
| `paste_settings` | [`PasteSettings`](#pastesettings) | 391 | one item's settings, as GetItemSettings gave them, put onto others |
| `delivery_matte` | [`DeliveryMatte`](#deliverymatte) | 392 | black bars outside a frame over a whole sequence, changed or taken off |
| `add_key` | [`AddKey`](#addkey) | 393 | a key added to a picture item, a chroma key's screen color found |
| `set_despill` | [`SetDespill`](#setdespill) | 394 | a keyed item's despill turned on or off, or its settings changed |
| `new_title` | [`NewTitle`](#newtitle) | 395 | a new text title in a bin, cut in at the record playhead |
| `check_files` | [`CheckFiles`](#checkfiles) | 396 | look whether a library's media is where the library keeps it |
| `gather_media` | [`GatherMedia`](#gathermedia) | 397 | the open project's media in other libraries played from its own library instead |
| `change_particles` | [`ChangeParticles`](#changeparticles) | 398 | a particle clip's settings changed as its controls set them |
| `refresh_generate_models` | [`RefreshGenerateModels`](#refreshgeneratemodels) | 399 | a service's model list read again from its documentation |
| `export_settings` | [`ExportSettings`](#exportsettings) | 400 | the engine's settings into a settings file |
| `import_settings` | [`ImportSettings`](#importsettings) | 401 | the engine's settings taken from a settings file |
| `make_subclip` | [`MakeSubclip`](#makesubclip) | 402 | a subclip of a clip between its marks |
| `set_properties` | [`SetProperties`](#setproperties) | 403 | several properties set as one undo step |
| `set_sync_point` | [`SetSyncPoint`](#setsyncpoint) | 404 | a sync point set against a reference track, or taken off |
| `sync_by_hand` | [`SyncByHand`](#syncbyhand) | 405 | a step of syncing a picture and its sound by eye and ear |
| `move_bins` | [`MoveBins`](#movebins) | 406 | bins and folders into a folder, to the top, or into the Trash |
| `attach` | [`Attach`](#attach) | 407 | pictures and documents attached to a clip |
| `new_generated` | [`NewGenerated`](#newgenerated) | 408 | a new color clip, bars, leader, silence or adjustment layer in a bin, cut in at the record playhead |
| `isolate` | [`Isolate`](#isolate) | 409 | a masked adjustment layer over a picture item: a second window to correct |
| `make_waveforms` | [`MakeWaveforms`](#makewaveforms) | 410 | make the waveforms files are missing, in the background |
| `set_track_color` | [`SetTrackColor`](#settrackcolor) | 411 | a track's color, its lane's tracks with it |
| `show_take_place` | [`ShowTakePlace`](#showtakeplace) | 412 | a take shown in the source monitor at about a place on its scene's page |
| `set_slates` | [`SetSlates`](#setslates) | 416 | how the open project's clip names are read as slates: scene, setup and take |
| `set_slate_from` | [`SetSlateFrom`](#setslatefrom) | 417 | takes' slates read from their names or from what their sound files say |
| `delete_transcript` | [`DeleteTranscript`](#deletetranscript) | 132 | delete media's transcripts |
| `edit_list` | [`EditList`](#editlist) | 133 | change the edit list (control.proto) |
| `make_sequence_from_edit_list` | [`MakeSequenceFromEditList`](#makesequencefromeditlist) | 134 | a sequence of the edit list's rows |
| `set_storage` | [`SetStorage`](#setstorage) | 135 | where ingest puts media on this machine, in order |
| `set_machine_name` | [`SetMachineName`](#setmachinename) | 136 | this machine's name, as library parts are named |
| `adopt_library` | [`AdoptLibrary`](#adoptlibrary) | 137 | a library the open project's own from now on |
| `delete_library` | [`DeleteLibrary`](#deletelibrary) | 138 | a library no project uses, with its media, into the Trash |
| `set_user_name` | [`SetUserName`](#setusername) | 139 | who you are, as projects' people lists and locks say |
| `free_project_lock` | [`FreeProjectLock`](#freeprojectlock) | 140 | a stale lock on a project not open here, taken away |
| `remove_person` | [`RemovePerson`](#removeperson) | 141 | someone off a project's people list |
| `hold` | [`Hold`](#hold) | 142 | a bin or sequence held by this engine: only it may change it |
| `let_go` | [`LetGo`](#letgo) | 143 | a bin or sequence this engine holds, free for anyone |
| `ask_for` | [`AskFor`](#askfor) | 144 | ask whoever holds a bin or sequence to give it up |
| `answer_ask` | [`AnswerAsk`](#answerask) | 145 | give up what someone asked for, or keep it |
| `set_idle_release` | [`SetIdleRelease`](#setidlerelease) | 146 | the open project's idle release, the same for everyone |
| `rename_library_folders` | [`RenameLibraryFolders`](#renamelibraryfolders) | 147 | a library's part folders named as parts are named now |
| `move_media` | [`MoveMedia`](#movemedia) | 148 | media into another library, every project using it relinked |
| `take_in_media` | [`TakeInMedia`](#takeinmedia) | 149 | files put in a library's folder by hand, taken in |
| `set_bin_view` | [`SetBinView`](#setbinview) | 150 | which bins you see in the open project (GetBinView) |
| `hide_from_others` | [`HideFromOthers`](#hidefromothers) | 151 | bins you made, hidden from everyone else |
| `set_location_proxy` | [`SetLocationProxy`](#setlocationproxy) | 152 | what plays from a media location, and what ingest makes there |
| `measure_location` | [`MeasureLocation`](#measurelocation) | 153 | how fast a media location reads, measured again or set |
| `index_words` | [`IndexWords`](#indexwords) | 154 | transcripts just changed, indexed again for SearchWords (and the scenes they are takes of lined up again) |
| `restore_backup` | [`RestoreBackup`](#restorebackup) | 155 | a project's backup from before bins, copied as a project of its own |
| `export_frames` | [`ExportFrames`](#exportframes) | 156 | frames of a sequence or a clip saved as pictures |
| `fast_track_ingest` | [`FastTrackIngest`](#fasttrackingest) | 158 | ingest at full speed, editing held, until it is done (control.proto) |
| `export_interchange` | [`ExportInterchange`](#exportinterchange) | 159 | a sequence written as OTIO or EDLs, for another edit system |
| `import_interchange` | [`ImportInterchange`](#importinterchange) | 160 | an OTIO or EDL made into a new sequence of the project's clips |
| `render_timeline` | [`RenderTimeline`](#rendertimeline) | 161 | a sequence's stretches rendered into the render cache, to play in place of what they cover |
| `delete_renders` | [`DeleteRenders`](#deleterenders) | 162 | a sequence's stretches' renders deleted from the render cache |
| `get_render_bar` | [`GetRenderBar`](#getrenderbar) | 163 | what of a sequence is rendered, rendering, or needs rendering |
| `render_items` | [`RenderItems`](#renderitems) | 164 | picture items rendered with their effects, kept with their alpha, to play in their place |
| `delete_unused_renders` | [`DeleteUnusedRenders`](#deleteunusedrenders) | 165 | the render cache cleaned up by its rules, or as asked |
| `get_render_cache` | [`GetRenderCache`](#getrendercache) | 166 | the render cache: what it holds, by sequence, and its rules |
| `measure_machine` | [`MeasureMachine`](#measuremachine) | 167 | System analytics: this machine's limits measured on the open project's footage |
| `get_analytics` | [`GetAnalytics`](#getanalytics) | 168 | System analytics: what this machine plays live, as measured |
| `begin_drag` | [`BeginDrag`](#begindrag) | 169 | a drag on a timeline taking hold: pieces of it, or clips from outside |
| `update_drag` | [`UpdateDrag`](#updatedrag) | 170 | where the drag lands as the pointer and keys say: the Proposal, made in the preview |
| `commit_drag` | [`CommitDrag`](#commitdrag) | 171 | let go: the drag's edit kept as one undo step, or nothing if refused |
| `cancel_drag` | [`CancelDrag`](#canceldrag) | 172 | the drag dropped: nothing changes |
| `into_sync` | [`IntoSync`](#intosync) | 173 | pieces out of sync with their linked ones put back: moved, or their content slipped |
| `add_device` | [`AddDevice`](#adddevice) | 174 | a camera or recorder: one clock (docs/sync-multicam-spec.md) |
| `set_device` | [`SetDevice`](#setdevice) | 175 | clips given a device |
| `set_sync_role` | [`SetSyncRole`](#setsyncrole) | 176 | clips or devices: self-synced, scratch, picture only, sound only |
| `slip_source` | [`SlipSource`](#slipsource) | 177 | a clip moved on the event clock by hand (every use follows), locked if asked |
| `lock_source` | [`LockSource`](#locksource) | 178 | clips kept as they are by a solve, or let go |
| `add_angle` | [`AddAngle`](#addangle) | 179 | a device added to a multicam group as an angle; no cut moves |
| `remove_angle` | [`RemoveAngle`](#removeangle) | 180 | an angle taken out of a group; its cuts stay, flagged |
| `set_event_range` | [`SetEventRange`](#seteventrange) | 181 | a group's event range trimmed or extended |
| `split_group` | [`SplitGroup`](#splitgroup) | 182 | a group split in two at a time; nothing on a timeline moves |
| `set_angle_order` | [`SetAngleOrder`](#setangleorder) | 183 | a group's angles in tile order |
| `set_audio_policy` | [`SetAudioPolicy`](#setaudiopolicy) | 184 | a group's audio rules: switching scope, reference sound, follow |
| `solve_sync` | [`SolveSync`](#solvesync) | 185 | every source placed on the event clock by its sound, with drift; one undo step |
| `build_groups` | [`BuildGroups`](#buildgroups) | 186 | sources on the event clock clustered into multicam groups, one an event |
| `cut_and_switch` | [`CutAndSwitch`](#cutandswitch) | 187 | a cut at a time and an angle from there, on the multicam pieces of a scope |
| `switch_range` | [`SwitchRange`](#switchrange) | 188 | every multicam piece in a range switched to an angle; other pieces skipped |
| `cut_multicam` | [`CutMulticam`](#cutmulticam) | 189 | the multicam pieces cut at a time, each side keeping its angle (a punch-in's edges) |
| `begin_live_pass` | [`BeginLivePass`](#beginlivepass) | 190 | a live pass: switches made as it plays, kept as a take |
| `record_switch` | [`RecordSwitch`](#recordswitch) | 191 | one live switch: cut and switch at once, moved back by the latency |
| `end_live_pass` | [`EndLivePass`](#endlivepass) | 192 | the pass kept as a take (one undo step) or dropped |
| `apply_take` | [`ApplyTake`](#applytake) | 193 | a take's switches made again, over its range or one given |
| `step_angle` | [`StepAngle`](#stepangle) | 194 | a preview of the next or previous angle with coverage under a piece |
| `open_multicam_grid` | [`OpenMulticamGrid`](#openmulticamgrid) | 195 | the source monitor shows a sequence's angles in tiles, ganged to the cut |
| `make_synced_clip` | [`MakeSyncedClip`](#makesyncedclip) | 196 | a synced clip made by hand: picture and sound lined up (Sync mode, Sync by marks) |
| `set_clip_audio` | [`SetClipAudio`](#setclipaudio) | 197 | which sound tracks play, for a clip's cuts from now or for pieces, no re-sync |
| `set_monitor_marks` | [`SetMonitorMarks`](#setmonitormarks) | 198 | marks the shell draws over a monitor's picture, while it is still |
| `set_ai_policy` | [`SetAIPolicy`](#setaipolicy) | 199 | the production's AI policy: none, this machine only, or this machine and services; locked by a password |
| `start_pass` | [`StartPass`](#startpass) | 200 | a background pass over a clip's frames (a tracker), held while playing |
| `stop_pass` | [`StopPass`](#stoppass) | 201 | a pass stopped; what it did so far kept |
| `set_speed` | [`SetSpeed`](#setspeed) | 202 | items' speed: faster, slower, backwards or a freeze (docs/speed-spec.md) |
| `add_insert` | [`AddInsert`](#addinsert) | 203 | an audio effect put on a sound item's or track's insert chain (docs/compositing-audio-spec.md) |
| `remove_insert` | [`RemoveInsert`](#removeinsert) | 204 | an insert taken off, its keyframes with it |
| `move_insert` | [`MoveInsert`](#moveinsert) | 205 | an insert moved along its chain |
| `set_insert` | [`SetInsert`](#setinsert) | 206 | an insert on or bypassed, its settings changed |
| `add_bus` | [`AddBus`](#addbus) | 207 | a submix bus on a sequence (docs/compositing-audio-spec.md) |
| `remove_bus` | [`RemoveBus`](#removebus) | 208 | a bus taken away, its tracks back to the master |
| `set_bus` | [`SetBus`](#setbus) | 209 | a bus's or the master's name, layout, fader, mute, solo |
| `set_route` | [`SetRoute`](#setroute) | 210 | the bus a sound track feeds |
| `set_fader` | [`SetFader`](#setfader) | 211 | a sound track's or a bus's fader |
| `set_panner` | [`SetPanner`](#setpanner) | 212 | a sound track's pan |
| `store_chain_snapshot` | [`StoreChainSnapshot`](#storechainsnapshot) | 213 | an insert chain kept as A or B, to compare |
| `recall_chain_snapshot` | [`RecallChainSnapshot`](#recallchainsnapshot) | 214 | an insert chain put back as it was kept |
| `learn_noise` | [`LearnNoise`](#learnnoise) | 215 | a noise reducer's floor learned from room tone |
| `set_chain_preset` | [`SetChainPreset`](#setchainpreset) | 216 | an insert chain kept as a preset (or one removed) |
| `apply_chain_preset` | [`ApplyChainPreset`](#applychainpreset) | 217 | a chain preset put on a chain |
| `make_captions` | [`MakeCaptions`](#makecaptions) | 218 | caption cues made from the transcript's words |
| `add_caption` | [`AddCaption`](#addcaption) | 219 | a caption cue put on a caption track |
| `set_caption` | [`SetCaption`](#setcaption) | 220 | a caption cue's text, speaker, style, place |
| `split_caption` | [`SplitCaption`](#splitcaption) | 221 | a caption cue cut in two |
| `join_captions` | [`JoinCaptions`](#joincaptions) | 222 | caption cues made one |
| `set_caption_style` | [`SetCaptionStyle`](#setcaptionstyle) | 223 | one of the project's caption styles set or taken away |
| `import_captions` | [`ImportCaptions`](#importcaptions) | 224 | a caption file (SRT, WebVTT, SBV, SCC) read onto a caption track |
| `export_captions` | [`ExportCaptions`](#exportcaptions) | 225 | a caption track written as a caption file |
| `conform_captions` | [`ConformCaptions`](#conformcaptions) | 226 | a caption track kept to its broadcast standard |
| `set_matte_stack` | [`SetMatteStack`](#setmattestack) | 227 | a picture item's whole matte stack |
| `add_matte_source` | [`AddMatteSource`](#addmattesource) | 228 | a source put in an item's matte stack |
| `remove_matte_source` | [`RemoveMatteSource`](#removemattesource) | 229 | a source taken out of it |
| `move_matte_source` | [`MoveMatteSource`](#movemattesource) | 230 | a source moved in it |
| `set_matte_source` | [`SetMatteSource`](#setmattesource) | 231 | one source's settings changed |
| `set_matte_view` | [`SetMatteView`](#setmatteview) | 232 | a monitor showing an item's matte |
| `begin_mask_edit` | [`BeginMaskEdit`](#beginmaskedit) | 233 | a mask drawn or changed: a session opened |
| `update_mask_edit` | [`UpdateMaskEdit`](#updatemaskedit) | 234 | a gesture's step in it |
| `commit_mask_edit` | [`CommitMaskEdit`](#commitmaskedit) | 235 | the session made one undo step |
| `cancel_mask_edit` | [`CancelMaskEdit`](#cancelmaskedit) | 236 | the session dropped, nothing changed |
| `set_mask_editing` | [`SetMaskEditing`](#setmaskediting) | 237 | a mask's points shown on a monitor |
| `segment_at` | [`SegmentAt`](#segmentat) | 238 | an automatic mask's clicks on one frame, and a quick look at its matte there |
| `freeze_matte_source` | [`FreezeMatteSource`](#freezemattesource) | 239 | an automatic mask written to a matte file, a media source in its place |
| `pick_key_colour` | [`PickKeyColour`](#pickkeycolour) | 240 | the eyedropper: a box of an item's picture before its key, averaged (and a chroma key's color set) |
| `set_reference_frame` | [`SetReferenceFrame`](#setreferenceframe) | 241 | a difference key's clean plate: the item's picture as the monitor shows it now |
| `begin_stroke` | [`BeginStroke`](#beginstroke) | 242 | a stroke painted on a monitor as a session: opened |
| `update_stroke` | [`UpdateStroke`](#updatestroke) | 243 | points added to the stroke being painted |
| `commit_stroke` | [`CommitStroke`](#commitstroke) | 244 | the stroke kept: one undo step |
| `cancel_stroke` | [`CancelStroke`](#cancelstroke) | 245 | the stroke dropped |
| `set_stroke` | [`SetStroke`](#setstroke) | 246 | one stroke's settings, frames, group or tracker changed |
| `remove_stroke` | [`RemoveStroke`](#removestroke) | 247 | a stroke taken away |
| `move_stroke` | [`MoveStroke`](#movestroke) | 248 | a stroke moved in the order they are painted |
| `set_paint` | [`SetPaint`](#setpaint) | 249 | an item's whole strokes and groups (for scripts) |
| `set_stroke_group` | [`SetStrokeGroup`](#setstrokegroup) | 250 | a group of strokes made or changed (its strokes, name, tracker) |
| `remove_stroke_group` | [`RemoveStrokeGroup`](#removestrokegroup) | 251 | a group undone (its strokes kept) |
| `set_stabilize` | [`SetStabilize`](#setstabilize) | 252 | an item's stabilization set (its track, mode, smoothness, framing) |
| `scan_plugins` | [`ScanPlugins`](#scanplugins) | 253 | the plugin folders looked through, in the background (GetPlugins says when done) |
| `set_plugin_folders` | [`SetPluginFolders`](#setpluginfolders) | 254 | the user's own folders scanned for plugins of a format |
| `reload_insert` | [`ReloadInsert`](#reloadinsert) | 255 | a plugin that stopped started again from its insert's settings and state |
| `set_insert_state` | [`SetInsertState`](#setinsertstate) | 256 | what a plugin insert holds beyond its settings put in (scripts) |
| `open_plugin_editor` | [`OpenPluginEditor`](#openplugineditor) | 257 | a plugin insert's own window opened (or brought up) |
| `close_plugin_editor` | [`ClosePluginEditor`](#closeplugineditor) | 258 | a plugin insert's own window closed |
| `close_session` | [`CloseSession`](#closesession) | 259 | the active monitor emptied (control.proto) |
| `set_drive_access` | [`SetDriveAccess`](#setdriveaccess) | 260 | which media drives this engine's media commands may read and write (a media tool job) |
| `move_library_part` | [`MoveLibraryPart`](#movelibrarypart) | 261 | a library part copied to another drive, checked, then found there |
| `get_moves` | [`GetMoves`](#getmoves) | 262 | the part moves running and done, and folders moves left behind |
| `stop_move` | [`StopMove`](#stopmove) | 263 | a part move stopped; started again it carries on where it was |
| `keep_footage` | [`KeepFootage`](#keepfootage) | 264 | footage kept from a library: whole clips, or what is used with handles |
| `make_library` | [`MakeLibrary`](#makelibrary) | 265 | a stock library, belonging to no project |
| `set_library_projects` | [`SetLibraryProjects`](#setlibraryprojects) | 266 | the projects a stock library is associated with |
| `set_project_owner` | [`SetProjectOwner`](#setprojectowner) | 267 | a project handed to another owner |
| `delete_left_behind` | [`DeleteLeftBehind`](#deleteleftbehind) | 268 | the folder a part move left behind, into the Trash |
| `ingest_into_bin` | [`IngestIntoBin`](#ingestintobin) | 269 | an ingest already queued: its clip put in a bin by the engine once it is in |
| `copy_project_out` | [`CopyProjectOut`](#copyprojectout) | 282 | the open project copied to another drive, with its media or without |
| `get_project_copies` | [`GetProjectCopies`](#getprojectcopies) | 283 | the project copies running and done |
| `stop_project_copy` | [`StopProjectCopy`](#stopprojectcopy) | 284 | a project copy stopped; started again it carries on where it was |
| `set_version_up` | [`SetVersionUp`](#setversionup) | 285 | the open project's choice to version up a sequence when it is first changed |
| `get_version_up` | [`GetVersionUp`](#getversionup) | 286 | that choice, its originals, and where the project was copied from |
| `read_project_back` | [`ReadProjectBack`](#readprojectback) | 287 | a travel copy of the open project read, to see what bringing it back would do |
| `get_project_back` | [`GetProjectBack`](#getprojectback) | 288 | how that read stands, and what it would bring |
| `bring_project_back` | [`BringProjectBack`](#bringprojectback) | 289 | what was made and changed in the travel copy brought into the open project |

One of `kind`: `play`, `pause`, `seek`, `set_rate`, `step`, `begin`, `commit`, `undo`, `redo`, `abort`, `insert`, `overwrite`, `lift`, `cut`, `open_project`, `close_project`, `add_sequence`, `add_track`, `apply_changes`, `set_property`, `mark_version`, `go_to_version`, `go_to_step`, `set_color_management`, `set_lut_purpose`, `set_viewing_lut`, `set_correction_solo`, `scan_ofx`, `set_ofx`, `set_speaker_test`, `send_shot`, `take_shot`, `set_shot_version`, `write_shot_script`, `keep_shot_script`, `edit_source`, `insert_filler`, `add_annotation`, `remove_annotation`, `slip`, `open_session`, `set_working_space`, `set_placement`, `set_viewer`, `set_display_latency`, `evict_caches`, `set_mix`, `shuttle`, `scrub_to`, `seek_frame`, `reset_stats`, `set_key_bindings`, `set_sync_offset`, `set_proxy`, `make_proxies`, `cancel_proxies`, `set_proxy_making`, `set_shuttle`, `set_sound_joins`, `set_sync_rules`, `add_object`, `remove_object`, `remove_sequence`, `add_clip`, `set_view`, `put_file`, `add_multicam`, `switch_angle`, `set_marks`, `ingest`, `clear_ingested`, `trim`, `slip_content`, `slide`, `play_loop`, `set_monitor`, `set_preference`, `key_input`, `set_media_location`, `move`, `save_project`, `save_project_as`, `copy_project`, `rename_project`, `trash_project`, `set_project_folder`, `render`, `cancel_render`, `clear_rendered`, `set_output`, `set_render_preset`, `set_sequence_format`, `trash_media`, `set_transition`, `add_title`, `set_title`, `set_monitor_guides`, `set_title_editing`, `set_clip_colour`, `import_lut`, `set_correction`, `set_scopes`, `add_edit`, `join_edit`, `remove_track`, `rename_track`, `set_channels`, `add_generated`, `set_gang`, `cancel_ingest`, `pause_ingest`, `stop_engine`, `remove_library`, `new_version`, `relink_media`, `add_marker`, `set_marker`, `set_relative_sync`, `set_transform_editing`, `set_compositing`, `set_clip_alpha`, `set_monitor_waveform`, `take_changes`, `transcribe`, `cancel_transcribe`, `find_faces`, `cancel_faces`, `set_person`, `merge_people`, `edit_by_marks`, `remove_by_marks`, `storyboard`, `match_sequence`, `new_sequence`, `transition_at_cut`, `add_speed_key`, `freeze_frame`, `set_key`, `move_keys`, `delete_keys`, `set_key_interp`, `set_key_handle`, `reduce_keys`, `record_automation`, `fix_words`, `mark_suspect_words`, `set_word_speaker`, `rename_speaker`, `undo_word_fix`, `name_speakers_from_script`, `remove_pauses`, `load_script`, `add_scene_takes`, `remove_scene_takes`, `line_up_takes`, `cancel_line_up`, `set_pass_note`, `add_selection`, `change_selection`, `splice_selections`, `set_character`, `fix_shot`, `make_person_picture`, `name_voice`, `keep_shots_as_bin`, `cut_readings`, `name_scene`, `join_scenes`, `split_scene`, `keep_scene_shots`, `move_scene`, `make_super_track`, `dissolve_super_track`, `name_super_track`, `collapse_super_track`, `set_track_selector`, `try_reading`, `lay_out_shots`, `run_sounds_over`, `sync_pairs`, `make_multicam`, `match_frame`, `reverse_match_frame`, `pin_to_plane`, `apply_sync_report`, `sync_and_group`, `fix_line`, `join_takes`, `put_take_in`, `make_voice_over`, `put_voice_over_in`, `say_again`, `check_voice`, `keep_voice`, `design_voice`, `set_voice_consent`, `remove_voice`, `cancel_dialogue`, `write_synthetic_speech`, `generate`, `cancel_generate`, `make_title`, `cut_title_in`, `keep_title`, `sync_title_files`, `import_title_file`, `remove_title_file`, `save_title_preset`, `remove_title_preset`, `render_roll`, `cancel_render_roll`, `make_particles`, `set_particles_look`, `set_particles_sprite`, `listen_particles`, `bake_particles`, `cancel_particles_job`, `save_particles_look`, `remove_particles_look`, `put_in_bin`, `take_out_of_bin`, `delete_from_bin`, `paste_settings`, `delivery_matte`, `add_key`, `set_despill`, `new_title`, `check_files`, `gather_media`, `change_particles`, `refresh_generate_models`, `export_settings`, `import_settings`, `make_subclip`, `set_properties`, `set_sync_point`, `sync_by_hand`, `move_bins`, `attach`, `new_generated`, `isolate`, `make_waveforms`, `set_track_color`, `show_take_place`, `set_slates`, `set_slate_from`, `delete_transcript`, `edit_list`, `make_sequence_from_edit_list`, `set_storage`, `set_machine_name`, `adopt_library`, `delete_library`, `set_user_name`, `free_project_lock`, `remove_person`, `hold`, `let_go`, `ask_for`, `answer_ask`, `set_idle_release`, `rename_library_folders`, `move_media`, `take_in_media`, `set_bin_view`, `hide_from_others`, `set_location_proxy`, `measure_location`, `index_words`, `restore_backup`, `export_frames`, `fast_track_ingest`, `export_interchange`, `import_interchange`, `render_timeline`, `delete_renders`, `get_render_bar`, `render_items`, `delete_unused_renders`, `get_render_cache`, `measure_machine`, `get_analytics`, `begin_drag`, `update_drag`, `commit_drag`, `cancel_drag`, `into_sync`, `add_device`, `set_device`, `set_sync_role`, `slip_source`, `lock_source`, `add_angle`, `remove_angle`, `set_event_range`, `split_group`, `set_angle_order`, `set_audio_policy`, `solve_sync`, `build_groups`, `cut_and_switch`, `switch_range`, `cut_multicam`, `begin_live_pass`, `record_switch`, `end_live_pass`, `apply_take`, `step_angle`, `open_multicam_grid`, `make_synced_clip`, `set_clip_audio`, `set_monitor_marks`, `set_ai_policy`, `start_pass`, `stop_pass`, `set_speed`, `add_insert`, `remove_insert`, `move_insert`, `set_insert`, `add_bus`, `remove_bus`, `set_bus`, `set_route`, `set_fader`, `set_panner`, `store_chain_snapshot`, `recall_chain_snapshot`, `learn_noise`, `set_chain_preset`, `apply_chain_preset`, `make_captions`, `add_caption`, `set_caption`, `split_caption`, `join_captions`, `set_caption_style`, `import_captions`, `export_captions`, `conform_captions`, `set_matte_stack`, `add_matte_source`, `remove_matte_source`, `move_matte_source`, `set_matte_source`, `set_matte_view`, `begin_mask_edit`, `update_mask_edit`, `commit_mask_edit`, `cancel_mask_edit`, `set_mask_editing`, `segment_at`, `freeze_matte_source`, `pick_key_colour`, `set_reference_frame`, `begin_stroke`, `update_stroke`, `commit_stroke`, `cancel_stroke`, `set_stroke`, `remove_stroke`, `move_stroke`, `set_paint`, `set_stroke_group`, `remove_stroke_group`, `set_stabilize`, `scan_plugins`, `set_plugin_folders`, `reload_insert`, `set_insert_state`, `open_plugin_editor`, `close_plugin_editor`, `close_session`, `set_drive_access`, `move_library_part`, `get_moves`, `stop_move`, `keep_footage`, `make_library`, `set_library_projects`, `set_project_owner`, `delete_left_behind`, `ingest_into_bin`, `copy_project_out`, `get_project_copies`, `stop_project_copy`, `set_version_up`, `get_version_up`, `read_project_back`, `get_project_back`, `bring_project_back`.

### `CommandReply` <a id="commandreply"></a>

The engine's answer to a Command, exactly one each, in the order sent.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the command's id |
| `ok` | `bool` | 2 | it was done |
| `error` | `string` | 3 | why not, when not ok |
| `state_version` | `uint64` | 4 | State version after the command applied. |
| `created` | `uint64` | 5 | The id of what the command created (a sequence, track or item), else 0. |
| `result_json` | `string` | 6 | More about what the command did, as JSON, for commands that say so. |
| `refused` | `bool` | 7 | A sync rule would not make the edit; nothing changed, and error says why and what else could be done. |
| `error_shown` | `string` | 8 | error in the engine's language (the preference "language"), for a person to read; error itself is English always, for a script. |

### `Play` <a id="play"></a>

Play forward at normal speed from where the session is (a session must be open: OpenSession). Parked past the last frame, it stays there.

*As a member:* play forward at normal speed

No fields.

### `Pause` <a id="pause"></a>

Stop, holding the frame shown.

*As a member:* stop and hold the frame shown

No fields.

### `Seek` <a id="seek"></a>

Go to the frame `to` falls in, seconds from the session's frame 0.

*As a member:* go to a time

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `to` | [`Time`](#time) | 1 | required |

### `SetRate` <a id="setrate"></a>

JKL shuttle. Negative is reverse; 1/1 is normal speed; 0 pauses.

*As a member:* play at a speed (JKL)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `num` | `int64` | 1 | times normal speed, as num / den; negative is reverse, 0 pauses |
| `den` | `int64` | 2 | positive |

### `Step` <a id="step"></a>

Step from the frame a seek or step parked on (else the frame shown), playing that frame's sound once and holding there.

*As a member:* step frames, parked

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `frames` | `int64` | 1 | how many; negative steps back |

### `BeginTransaction` <a id="begintransaction"></a>

Edits between begin and commit undo as one step.

With preview, the edits are tried rather than made: a playing session plays them as they come, but every other connection reads the project as committed and the state stream carries no project step until the commit, which is one undo step; abort drops them, leaving nothing. Status `preview` says one is open, who opened it and the changes it holds (over the project as committed), for an interface drawing it. The connection that opened it reads the project with the preview in it, and its edits join it; an edit, undo or redo from any other connection commits the preview first. Undo and redo wait for it to end. One preview or transaction is open at a time.

*As a member:* start a transaction or preview

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `label` | `string` | 1 | the undo step's name; empty for "edits" ("trim" for a preview) |
| `preview` | `bool` | 2 | try the edits as a preview (above) rather than make them |

### `CommitTransaction` <a id="committransaction"></a>

End the open transaction or preview: its edits become one undo step.

*As a member:* its edits made one undo step

No fields.

### `Undo` <a id="undo"></a>

Take back the last undo step. Waits for an open preview to end. One touching a bin or sequence someone else holds now is skipped: the latest step before it that touches none of the files of the steps after it is undone instead (moved past them first, so redo brings it back), never past a named version; refused when there is none. Replies result_json {"undid": label}, the label saying what was skipped and why ("trim (skipping \"rename\": Reels is Sam's)").

*As a member:* take back the last undo step

No fields.

### `Redo` <a id="redo"></a>

Make the last step undone again. Waits for an open preview to end.

*As a member:* make the last undone step again

No fields.

### `AbortTransaction` <a id="aborttransaction"></a>

Drop the open transaction, undoing its edits.

*As a member:* drop the open transaction or preview

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `reopen` | `bool` | 1 | With a preview open: drop its edits and open a new preview with the same label at once. What plays stays as it was until the next edit, so a client remaking a preview as the mouse moves (a drag) never shows the project as committed in between. |

### `Insert` <a id="insert"></a>

The edits. With the sync rules off (or literal set) each touches only the tracks it names. Insert and overwrite reply with the new item's id. The reply's result_json is {"warnings": [...], and with preview "changes": [...], "refused": "..."}. Place a range of a source at `at`, moving everything after it later.

*As a member:* place media, moving what follows later

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id |
| `at` | `int64` | 2 | flicks, sequence time |
| `what` | [`Placed`](#placed) | 3 | required |
| `label` | `string` | 4 | the undo step's name; empty for "insert" |
| `rules` | [`EditRules`](#editrules) | 5 | how sync is kept |

### `Overwrite` <a id="overwrite"></a>

Place a range of a source at `at`, replacing what is there.

*As a member:* place media over what is there

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id |
| `at` | `int64` | 2 | flicks, sequence time |
| `what` | [`Placed`](#placed) | 3 | required |
| `label` | `string` | 4 | the undo step's name; empty for "overwrite" |
| `rules` | [`EditRules`](#editrules) | 5 | how sync is kept |

### `Lift` <a id="lift"></a>

Remove [from, to) and leave a hole, on `track` or on each of `tracks`. With sound_from and sound_to, sound tracks remove exactly that instead (any sample). With `items`, each of them is lifted instead: its own stretch out of its own track, the whole one undo step.

*As a member:* remove a range, leaving filler

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id, when `tracks` is empty |
| `from` | `int64` | 2 | flicks, sequence time |
| `to` | `int64` | 3 | flicks, after `from` |
| `label` | `string` | 4 | the undo step's name; empty for "lift" |
| `rules` | [`EditRules`](#editrules) | 5 | how sync is kept |
| `tracks` | repeated `uint64` | 6 | track ids |
| `sound_from` | optional `int64` | 7 | flicks; with sound_to |
| `sound_to` | optional `int64` | 8 | flicks, after sound_from |
| `items` | repeated `uint64` | 9 | items to lift, in place of the tracks and the range |

### `Cut` <a id="cut"></a>

Remove [from, to) and close the hole, on `track` or on each of `tracks`. With sound_from and sound_to (on the sample grid), sound tracks are cut at sound_from by the same length and the piece after is slipped so its sound starts at sound_to: a join to the sample, under half a frame off the picture's cut. With `items`, each of them is cut out instead, its own stretch out of its own track and closed up (those at the same time together, the later first, so the rest stay where they were), the whole one undo step.

*As a member:* remove a range, closing up

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id, when `tracks` is empty |
| `from` | `int64` | 2 | flicks, sequence time |
| `to` | `int64` | 3 | flicks, after `from` |
| `label` | `string` | 4 | the undo step's name; empty for "cut" |
| `rules` | [`EditRules`](#editrules) | 5 | how sync is kept |
| `tracks` | repeated `uint64` | 6 | track ids |
| `sound_from` | optional `int64` | 7 | flicks on the sample grid; with sound_to |
| `sound_to` | optional `int64` | 8 | flicks on the sample grid: where the sound after the join starts |
| `items` | repeated `uint64` | 9 | items to cut out, in place of the tracks and the range |

### `OpenProject` <a id="openproject"></a>

Open the project file at path, creating it if missing. Edits are written as made. Refused while the open project has a transaction or preview open. Anyone may open a project, on any number of machines at once: this engine says it has it open (a lock in "MyFilm Bins/Locks", its heartbeat counted up every 30 s), and the user is added to its people (GetPeople). Each bin and sequence is changed only by whoever holds it (Hold); what the others write is read back as they write it, about every half second while stopped. An edit to a bin or sequence nobody holds takes it; one to something someone else holds is refused, naming them (Status.holds says who holds what). A backup from before bins (GetProjects' backup_of) is refused: see RestoreBackup.

*As a member:* open or create a project file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the project file; required |
| `take_over` | `bool` | 2 | no longer used: each bin and sequence is taken over with Hold |

### `CloseProject` <a id="closeproject"></a>

Close the open project: both monitors emptied, and everything opened for it let go of (its media, their peaks and sidecars, its libraries' catalogs, its renders), so their folders can be renamed or moved. A render queued for it, and proxies being made (the library's work), keep their files till they end. OpenProject of another project over it does the same first. Refused while a transaction or preview is open.

*As a member:* close the open project

No fields.

### `AddSequence` <a id="addsequence"></a>

Replies with the new sequence's id in CommandReply.created. A size, pixel aspect or fit given is part of the same undo step.

*As a member:* a new sequence

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | shown to the editor; need not be unique |
| `rate_num` | `int64` | 2 | frames a second as rate_num / rate_den: 24000/1001 for 23.976 |
| `rate_den` | `int64` | 3 | positive |
| `format` | [`SequenceFormat`](#sequenceformat) | 4 | optional; a rate set in it wins over rate_num / rate_den |

### `AddTrack` <a id="addtrack"></a>

A new empty track; replies with its id. Each track has a number among those of its kind (the 3 of V3), kept apart from its name: a source's tracks go to the same-numbered one by default, and a renamed track keeps its number. It goes below the first track of its kind with a higher number, else after the sequence's last track.

*As a member:* a new track on a sequence

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
| `kind` | [`TrackKind`](#trackkind) | 2 | required |
| `name` | `string` | 3 | empty: its label ("V3"); a label ("V3") with no number given numbers it so, if that is free |
| `number` | `uint32` | 4 | 0: the next above the highest of its kind; one taken is refused unless close_gaps |
| `close_gaps` | `bool` | 5 | numbers kept with no gaps: a number taken moves those from it up one (V3 becomes V4), one past the next is refused |
| `props_json` | `string` | 6 | properties it is made with, {key: value} (a caption track's "editbrain.language"), in the same undo step |

### `ApplyChanges` <a id="applychanges"></a>

Any literal changes, as the JSON list the timeline crate defines (what sync models and scripts send). All or nothing.

*As a member:* literal timeline changes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `label` | `string` | 1 | the undo step's name; empty for "changes" |
| `changes_json` | `string` | 2 | a JSON list of timeline changes |

### `SetProperty` <a id="setproperty"></a>

Set a property on any object to a JSON value, or remove it. One undo step, named "set <key>".

*As a member:* set or remove a property

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | any object's id: the project, a sequence, track, item, clip |
| `key` | `string` | 2 | named like "editbrain.fit"; a plugin's under its own prefix |
| `value_json` | `string` | 3 | any JSON; ignored with remove |
| `remove` | `bool` | 4 | take the property off |

### `MarkVersion` <a id="markversion"></a>

Name the current point in the history; go back or forward to a named one. Refused while a transaction is open.

*As a member:* name this point in the history

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | a name already marked moves here |

### `GoToVersion` <a id="gotoversion"></a>

Undoes or redoes to it. Refused for a name never marked, or one on a line of history since replaced (edits made after undoing past it).

*As a member:* undo or redo to a named point

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | a name MarkVersion gave |

### `GoToStep` <a id="gotostep"></a>

Undo or redo until the project is as it was after one of your steps, as pressing Undo or Redo that many times: the steps after it stay, for Redo, until a new edit is made. Refused while a transaction is open, and for a step there is none of. An undo on the way that is refused (someone else holds what its step wrote) stops there, saying so.

*As a member:* undo or redo to one of your steps (GetSteps)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `step` | `uint64` | 1 | a step's "n" (GetSteps); 0 is before your first |

### `SetColorManagement` <a id="setcolormanagement"></a>

How the open project's color is managed, the same for everyone in it: `mode` "off" (each sequence is composited in its own color: Rec. 709, or Rec. 2100 PQ or HLG) or "aces" (every sequence is composited in ACEScct: each picture is taken there from what it was recorded as, blends are worked out as scene light, and the monitors, picture files and renders go through the ACES output transform; a sequence's own color then says what it is delivered as). Nothing in any sequence is rewritten, so "off" gives back what was there. Timeline renders made the other way are not used. One undo step; the reply's result_json is GetColorManagement's answer.

*As a member:* the open project's color management: off, or ACES

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `mode` | `string` | 1 | "off" or "aces" |

### `SetLutPurpose` <a id="setlutpurpose"></a>

What a LUT file in a library is for, kept beside it: the picture it `takes` (a color space's id: "rec709", "acescct", a camera's log) and the one it `gives` ("rec709" or "acescct"). Both empty: nothing said, and it is taken as LUTs were before this was asked (a clip's input LUT takes its camera's code values to Rec. 709; a look takes Rec. 709 to Rec. 709). A look is applied through the picture it takes: one made for Rec. 709 in an ACES project by way of the output transform and back; one made for ACEScct is refused in a project that is not in ACES. An input LUT that gives ACEScct is an ACES project's picture as it is. `clip` 0: a LUT in the project's own library. What plays follows at once. Not an undo step; the reply's result_json is {"name", "takes", "gives"}.

*As a member:* what a LUT file in a library is for: the picture it takes and gives

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | whose picture's library the LUT is in; 0: the project's own |
| `name` | `string` | 2 | the LUT file's name in its luts folder |
| `takes` | `string` | 3 | a color space's id, or empty |
| `gives` | `string` | 4 | "rec709", "acescct", or empty |

### `SetViewingLut` <a id="setviewinglut"></a>

The open project's viewing LUT, the same for everyone in it: a LUT in the project's own library (ImportLut with no clip) that the monitors show every sequence through, and nothing else does (not renders, sub-masters, picture files or scopes). One made for Rec. 709 (SetLutPurpose; or with nothing said) takes the picture as a screen shows it, after an ACES project's output transform; one made for ACEScct takes an ACES project's picture in place of that transform, and is refused in any other project. Empty `name`: none. One undo step; the reply's result_json is GetColorManagement's answer. The preference "color.viewing_lut_off" (true) turns it off on this machine without unsetting it.

*As a member:* the open project's viewing LUT: on the monitors alone

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the LUT file's name in the project's library's luts folder; empty: none |

### `SetCorrectionSolo` <a id="setcorrectionsolo"></a>

Solo a part of a correction: the picture `target` (an item, or a track) is on shows, in place of itself, how much of each pixel that part takes: white all of it, black none, gray between. `part` is "shadows", "midtones" or "highlights" (the correction's three ranges), "secondary" (its secondary `secondary`, counted from 1; one switched off is shown all the same), or empty for nothing soloed. One part of one correction is soloed at a time. A way of looking, not part of the project: not an undo step, never saved, not in renders or exports, and gone when the project closes. Allowed while playing. GetCorrection's answer says what is soloed ("solo").

*As a member:* show, in place of the picture, what a range or a secondary of a correction takes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a picture item or a picture track |
| `part` | `string` | 2 | "shadows", "midtones", "highlights", "secondary", or empty for none |
| `secondary` | `uint32` | 3 | which secondary, from 1, when part is "secondary" |

### `ScanOfx` <a id="scanofx"></a>

Look through the OpenFX plugin folders (docs/ofx.md): OFX_PLUGIN_PATH's, the system's standard one, and the user's own (`folders`). Each plugin file is probed by editbrain-ofxhost in a process of its own, so one that crashes is listed as failed, with why, and skipped. It runs in the background: GetOfx says "scanning" until it is done, then what it found. Not an undo step.

*As a member:* the OpenFX plugin folders looked through, in the background (GetOfx says when done)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `all` | `bool` | 1 | probe every file again; else only those new or changed since the last scan |
| `folders` | repeated `string` | 2 | with set_folders: the user's own folders (whole paths), replacing those set before |
| `set_folders` | `bool` | 3 | set the user's own folders to `folders` before the scan |

### `SetOfx` <a id="setofx"></a>

A picture item's OpenFX effects (docs/ofx.md), replacing those it has: `effects_json` a list of {"plugin" (the plugin's identifier, as GetOfx lists it), "values" ({setting: value}: a number, true or false, text, or a list of numbers, as the setting's kind takes; a choice by its place from 0; settings not named keep the plugin's defaults), "off" (true keeps it but leaves it out)}, applied in that order to the item's finished picture: after its correction, effects, mask and Transform, before it lands on what is below. An empty list takes them all off. Refused: a plugin not on this machine or one the host cannot run, a generator, a setting the plugin has not or a value of the wrong shape, an adjustment layer. One undo step. A plugin's effect is in every render (an item render, a timeline render, an export, a picture file); playback shows it from the item's render, which the engine makes in the background. A plugin that takes a second picture is given what lies under the item (the tracks below, as they land), so its item is made only where the whole picture is: a timeline render, an export, a picture file, never an item render. The reply's result_json is GetOfx's answer for the item.

*As a member:* a picture item's OpenFX effects

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `effects_json` | `string` | 2 | the effects, as above |
| `label` | `string` | 3 | the undo step's name; empty for "OpenFX effects" |

### `SetSpeakerTest` <a id="setspeakertest"></a>

The speaker test: half-second bursts of noise (about -20 dBFS) on one channel of the active monitor's sound output, over whatever plays, playing or parked, until another channel is chosen or it is turned off. `channel` is "FL", "FR", "FC", "LFE", "BL", "BR", "SL" or "SR" (a stereo output has "FL" and "FR"), or empty for off. Refused: nothing loaded in that monitor (it has no output open), a channel the output has not. It ends when what plays is loaded again. Not an undo step. The reply's result_json is {"channel", "output" (the output's layout), "channels" (those it has)}.

*As a member:* noise on one speaker of the active monitor's output, to find which is which

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `channel` | `string` | 1 | the speaker by its channel's name, or empty for off |

### `SendShot` <a id="sendshot"></a>

A shot sent out to a compositing app (docs/shots.md). The item's own media is cut out, its frames copied and not encoded again, from `handles` frames before the item's first frame to as many after its last (fewer where the media ends), into the folder "<folder>/<name>": "plate/<name>_plate.mov" (picture only, its timecode the media's), "shot.json" (the shot's facts: frames, handles, rate, size, timecode, color tags, where the result is expected), an empty "result" folder, and for a target its script, reading the plate and writing the result: "<name>.nk" for "nuke", "<name>.comp" for "fusion". The plate's first frame is numbered 1001 in the script. With `plate` "exr" the plate is an OpenEXR image sequence instead ("plate/<name>_plate.1001.exr" and on: 16-bit half floats of the picture's own coded R'G'B', code 16 as 0 and 235 as 1, nothing made linear), decoded and written aside, and the result is expected as one, in a folder of its own in "result"; the scripts read and write sequences. The item is marked as a shot ("editbrain.shot"): one undo step, "send shot <name>". The plate is cut out aside: GetShots says "making" until it is there. A shot sent again is cut from its original with its handles as asked now, into the same folder; its versions are kept. Refused: a sound item, an adjustment layer, a title or generated picture, a still, a name that cannot be a file's, a plate that is neither "movie" nor "exr". The item's matte (its matte stack, or its one mask; not a track matte) goes too, as 16-bit gray PNG frames "matte/<name>_matte.1001.png" and on, one for each of the plate's, drawn on the plate's own picture, white where the item is kept; the scripts have a Read or a Loader of it, named Matte, joined to nothing. The reply's result_json is the shot as GetShots lists it.

*As a member:* a picture item's media, with handles, out to a compositing app as a shot

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item playing a clip's media |
| `handles` | optional `uint32` | 2 | frames kept before and after; unset for 8 |
| `target` | `string` | 3 | "nuke", "fusion", or empty for the plate and its sidecar alone |
| `folder` | `string` | 4 | where shots' folders go, whole; empty for "Shots" in the output folder (a shot sent again: where it is) |
| `name` | `string` | 5 | the shot's name; empty for "<clip>_<item id>" (a shot sent again: its name) |
| `plate` | `string` | 6 | "movie" or "exr" (an OpenEXR image sequence); empty for the "shots.plate" preference, else a movie |

### `TakeShot` <a id="takeshot"></a>

Bring a shot's result back: the movie at `path` (empty: the newest in the shot's result folder not yet taken) is ingested into the project's library, its clip (its "editbrain.shot_of" says which shot and version) put in a bin, and the shot's item plays it, frame for frame where the original was, its trims, effects and correction as they are: one undo step once it is in. A result is as long as the plate, handles and all, so the item trims out into them as before. The original and every version stay (SetShotVersion). The bin is the one the shot's newest version is in, so a shot's versions stay together; else `bin`; else the bin the original clip is in; else one named "Shots", made if there is none. From the second on, the versions in that bin are one stack named for the shot (the bin's view value "bin.stacks"), the newest on top. A result that is an image sequence (`path` its folder, or for a shot sent as "exr" the newest folder of OpenEXR files in its result folder) is first read into a movie aside, the files' values packed as the plate's are; the reply then says "reading": true with no "library" or "job", GetShots says "taking" until it is in (or "failed", with why), and the movie is removed once the library has it. The shot's script is kept with the version (WriteShotScript): the copy beside the result ("<result>.nk", which the Nuke script written by SendShot makes as a render starts, saved or not; "<result>.comp", which a running Fusion Studio is asked for now: its open composition that writes this result, saved or not, waited for 8 seconds at most), else the script as it stands in the shot's folder. The clip's "editbrain.shot_script" and the reply's "script" say which: "rendered", "open", "saved", "as_sent" (the script still as SendShot wrote it: no work in it; KeepShotScript puts it right once it is saved) or "none". Refused: no result there, a file with no picture, one not the plate's length, files that are not one numbered sequence, a result already on its way in. The reply's result_json is {"item", "file", "library", "job" (its ingest), "version", "bin" (null: "Shots"), "script"}.

*As a member:* a shot's result brought into the library, its item playing it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a shot's item |
| `path` | `string` | 2 | the result, whole; empty for the newest in its result folder |
| `bin` | `uint64` | 3 | the bin a first version goes in; 0 for the original clip's |

### `SetShotVersion` <a id="setshotversion"></a>

Which of a shot's versions its item plays: 0 the original, 1 the first result taken, and on. The item keeps its place, length and everything set on it. One undo step. The reply's result_json is the shot as GetShots lists it.

*As a member:* which of a shot's versions its item plays, or its original

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a shot's item |
| `version` | `uint32` | 2 | 0 for the original |

### `WriteShotScript` <a id="writeshotscript"></a>

A shot version's script written out again. When a result is taken, the shot's script as it stands then (the Nuke script or Fusion composition in the shot's folder, as the artist left it) is copied into the project (PutFile) and its version's clip says so: "editbrain.shot_script" {"file" (the id GetFile takes), "name", "app" ("nuke" or "fusion")}. So each version keeps the script that made it, whatever becomes of the shot's folder. This writes that script out versioned up, for the app to open: as the shot's next version's script, "<folder>/<shot>_v<next>.<nk or comp>" (`folder` empty: the shot's own folder, made again if it is gone), every "<shot>_vNNN" in its text naming that version, so the result it writes is a new one. A file of that name already there is that version's work begun: it is left, and "begun" says so. Nothing in the project changes: not an undo step. Refused: a clip that is no shot's version, a version taken with no script in its folder. The reply's result_json is {"clip", "path", "app", "name", "version", "begun"}.

*As a member:* a version's script, as it was when its result was taken, written out for its app

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a shot version's clip |
| `folder` | `string` | 2 | where to write it, whole; empty for the shot's folder |

### `KeepShotScript` <a id="keepshotscript"></a>

The script kept with a shot's version put right. A render does not save the script it renders, so a result taken before the artist saved has the shot's script as it was sent, with none of the work ("state": "as_sent" in its "editbrain.shot_script"). This keeps another in its place: the copy beside the result (as TakeShot finds it), else the script in the shot's folder as it stands now (the one written for its target, or a version's script saved since), else the file `path` names. One undo step. The next version's script, if WriteShotScript wrote it from the one kept before and nobody has changed it, is removed, so it is written again from this one. Refused: a clip that is no shot's version, no script to keep, one still as it was sent. The reply's result_json is {"clip", "from" (the file kept), "name", "app", "state" ("rendered", "open" or "saved"), "cleared" (the next version's script removed, or null)}.

*As a member:* a shot version's kept script replaced by the one that made it, found now

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a shot version's clip |
| `path` | `string` | 2 | the script to keep, whole; empty for the one found |

### `EditSource` <a id="editsource"></a>

Insert or overwrite a range of a source clip's tracks into a sequence through a patch, as one edit. edit_json is the timeline crate's SourceEdit: {"kind": "insert"|"overwrite", "sequence", "media", "tracks": ["V1", "A1", ...], "source_in", "dur", "at", "patch": {"A1": track id, ...} (0: to none), "precision": "coarse"|"fine" (else the project's editbrain.audio_precision), "props": {...}, "sound_props": {...} (for the new items on sound tracks, over props), "unpatched": "leave_out"|"add"|"ask"|"refuse", "from_sequence": a sequence to cut from instead of a clip or media} With from_sequence, the range is in that sequence's own time and "tracks" name its tracks: its pieces inside the range come in as items of their own, trimmed at the range's edges, each keeping its levels, effects and origin (never nested); a transition comes along where both its sides do, or at an edge left whole. Unpatched source tracks go where they went last in that sequence, else to the same-numbered track; one with none of those is handled as "unpatched" says (else the project's editbrain.unpatched): left out (the default), tracks of its kind added up to its number as part of the edit, or the edit refused naming it ("ask" and "refuse", for an interface to ask and send it again). The reply's result_json is {"placed": [{"source_track", "track", "item"}], "left_out": [{"source_track", "reason"}]}.

*As a member:* insert or overwrite from a source clip through a patch

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `edit_json` | `string` | 1 | the SourceEdit, as above |
| `label` | `string` | 2 | the undo step's name; empty for "insert from source" or "overwrite from source" |
| `rules` | [`EditRules`](#editrules) | 3 | how sync is kept |

### `InsertFiller` <a id="insertfiller"></a>

Push everything on the track from `at` on later by `dur`, splitting an item that spans `at`: filler opens there. What a sync lock does to tracks an insert misses.

*As a member:* open filler on a track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id |
| `at` | `int64` | 2 | flicks, sequence time |
| `dur` | `int64` | 3 | flicks, positive |
| `label` | `string` | 4 | the undo step's name; empty for "insert filler" |

### `AddAnnotation` <a id="addannotation"></a>

A point (dur 0) or range on any object, with a kind and its own data: a marker, a comment, a transcript word, a sync point. On a track, times are track times and move with the track's edits. Replies with the new annotation's id.

*As a member:* a marker, comment or other annotation

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | any object's id: a track, an item, a clip |
| `kind` | `string` | 2 | its kind, such as "marker"; any name |
| `start` | `int64` | 3 | flicks in the target's time |
| `dur` | `int64` | 4 | flicks; 0 for a point |
| `props_json` | `string` | 5 | its own data; empty for none |
| `label` | `string` | 6 | the undo step's name; empty for "add <kind>" |
| `replaces` | `uint64` | 7 | An annotation this one takes the place of: taken off in the same undo step (a note's text changed). |

### `RemoveAnnotation` <a id="removeannotation"></a>

Remove an annotation, or several. One undo step.

*As a member:* remove an annotation

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the annotation's id |
| `label` | `string` | 2 | the undo step's name; empty for "remove annotation" |
| `ids` | repeated `uint64` | 3 | in place of id: each of these, all one undo step |

### `Slip` <a id="slip"></a>

Set how far an audio item's sound is moved against its picture, in samples: less than a frame either way. What a sample-accurate join uses to keep the piece after it in step.

*As a member:* set an audio item's slip against its picture

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | an audio item's id |
| `samples` | `int64` | 2 | the slip it has from now on, not added to what it had |
| `label` | `string` | 3 | the undo step's name; empty for "slip" |

### `OpenSession` <a id="opensession"></a>

Replace the session: sequence rate, canvas, video layers bottom first, audio tracks. The active monitor's session goes; status, stream and playback follow the new one.

*As a member:* play a sequence (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `rate_num` | `int64` | 1 | frame rate of a session of layers, num/den; each layer must be at it |
| `rate_den` | `int64` | 2 | denominator, positive |
| `width` | `uint32` | 3 | Canvas size in pixels. A session of layers needs both; for a sequence or clip, 0 x 0 means 1920x1080, and a sequence with a size of its own plays at that whatever is asked. |
| `height` | `uint32` | 4 | as width |
| `layers` | repeated [`VideoLayer`](#videolayer) | 5 | bottom first |
| `audio` | repeated [`AudioTrack`](#audiotrack) | 6 | sound tracks of a session of layers |
| `decode` | [`DecodeSettings`](#decodesettings) | 7 | unset: defaults |
| `sequence` | `uint64` | 8 | Play this sequence of the open project instead of layers and audio, following its edits as they are made. The rate comes from the sequence; width and height 0 mean 1920x1080. A video track's editbrain.fit property ("fit", "fill", "1:1") places it; an audio track's editbrain.gain and editbrain.pan mix it. |
| `clip` | `uint64` | 9 | Play this clip of the open project instead, as the source monitor does: all of its tracks from its first frame, at its picture's rate, placed and mixed as a cut of it would be. It does not follow edits. |
| `start_at` | `int64` | 10 | Where it opens, flicks in its own time: parked on the frame there (kept within it), as a seek would, so that frame is the first decoded (Match frame opens a clip where it is to show). 0, its first frame. |

### `SetWorkingSpace` <a id="setworkingspace"></a>

The compositor's working space, at once.

*As a member:* the compositor's float format

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `space` | [`WorkingSpace`](#workingspace) | 1 | unspecified: this machine's saved default |
| `save_as_default` | `bool` | 2 | also write it to the engine settings file |

### `SetPlacement` <a id="setplacement"></a>

Place a layer of a session of layers. Refused for a sequence's layers: their track's or item's editbrain.fit property places them.

*As a member:* a layer's fit, fill or 1:1

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `layer` | `uint32` | 1 | index, bottom first |
| `fit` | [`Fit`](#fit) | 2 | unspecified: fit |

### `SetViewer` <a id="setviewer"></a>

Open, resize or close the engine's preview window. Where the picture is shown: the engine's own window (open), or a window the client owns (window), each presented into with the engine's own swapchain, so the picture is paced to the vsync of the screen the window is on. The engine's own window is refused when it runs --headless, and shows the record monitor only.

*As a member:* where the picture is shown

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `open` | `bool` | 1 | open the engine's own window (with window 0); false closes it or lets a client's go |
| `width` | `uint32` | 2 | the engine's own window, pixels; 0 keeps the current size |
| `height` | `uint32` | 3 | as width |
| `window` | `uint64` | 4 | A client's window to present into instead (its X11 id: Qt's winId()). The engine follows its size and lets it go if it goes (ViewerStatus window_lost). The client should not paint it. Answered at once, before the engine has made its surface on the window (which can take a few hundred ms, holding no other command up): ViewerStatus window says once it is presenting, and window_lost if it could not. 0 with open false lets it go. |
| `full_screen` | `bool` | 5 | The engine's own window borderless and full screen, or back to a window. |
| `screen` | `string` | 6 | The screen to show it on, by name (ViewerStatus screens); empty for where it is. |
| `monitor` | [`MonitorRole`](#monitorrole) | 7 | The monitor whose picture this is: the active one if unset. The engine's own window shows the record monitor only; a client window can show either. |
| `window_stays` | `bool` | 8 | Letting a client's window go (window 0, open false): the client keeps the window (hides it while a drag resizes it, say), so the engine answers at once and lets its swapchain go meanwhile (ViewerStatus says so once it has). Otherwise it answers once the swapchain is gone, and the window may then be destroyed (destroyed under one, it costs the GPU device). |

### `SetDisplayLatency` <a id="setdisplaylatency"></a>

Samples the picture is held back (or forward, if negative) relative to the DAC. Takes effect at once and is kept for later sessions.

*As a member:* the display's delay, for sync

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `samples` | `int64` | 1 | 48 kHz samples |
| `save_as_default` | `bool` | 2 | also write it to the engine settings file |

### `EvictCaches` <a id="evictcaches"></a>

Drop the session's media from the OS page cache and every decoded frame from RAM.

*As a member:* empty the frame and page caches

No fields.

### `SetMix` <a id="setmix"></a>

Gain and pan of an audio track of a session of layers, at once. A sequence's tracks are mixed by their editbrain.gain and editbrain.pan properties instead.

*As a member:* a sound track's gain and pan

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint32` | 1 | index into OpenSession's audio; refused past the last |
| `gain` | `float` | 2 | linear, 1 unchanged |
| `pan` | `float` | 3 | -1 left .. 1 right, constant power |

### `Shuttle` <a id="shuttle"></a>

J, K and L: direction 1 steps up the forward speeds, -1 the reverse, 0 pauses.

*As a member:* shuttle faster either way

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `direction` | `int32` | 1 | its sign counts: 1 faster forward, -1 faster back, 0 pause |

### `ScrubTo` <a id="scrubto"></a>

Show this frame and play its audio once (arrow keys, audible scrub).

*As a member:* show a frame with its sound

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `frame` | `int64` | 1 | frames of the session's rate; held at the timeline's ends |

### `SeekFrame` <a id="seekframe"></a>

Show this frame, silently.

*As a member:* go to a frame

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `frame` | `int64` | 1 | frames of the session's rate; held at the timeline's ends |

### `ResetStats` <a id="resetstats"></a>

Zero the pacer and render counters and maxima, to measure one stretch of work.

*As a member:* zero the playback counters

No fields.

### `SetKeyBindings` <a id="setkeybindings"></a>

Change the engine's own window's keys, at once.

*As a member:* the engine's own key bindings

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `bindings` | repeated [`KeyBinding`](#keybinding) | 1 | each replaces that key's binding; KEY_ACTION_NONE removes it |
| `replace_all` | `bool` | 2 | start from no bindings rather than the current ones |
| `reset_to_defaults` | `bool` | 3 | start from J, K, L, space and arrows |
| `save_as_default` | `bool` | 4 | also write the result to the engine settings file |

### `SetSyncOffset` <a id="setsyncoffset"></a>

Offset for gear downstream that delays the picture or the sound, in 48 kHz samples, up to 10 seconds either way: positive holds the sound back, negative the picture. Both are delay lines, so starts, stops and seeks reach the far end together, only later. Adds to the display latency.

*As a member:* move the sound against the picture

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `samples` | `int64` | 1 | 48 kHz samples; more than 10 seconds either way is refused |
| `save_as_default` | `bool` | 2 | also write it to the engine settings file |

### `SetProxy` <a id="setproxy"></a>

How layers choose between originals and proxies; unset fields keep their setting.

*As a member:* which proxies play

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `mode` | optional `string` | 1 | "auto" (the default): the smallest proxy covering the layer's pixels on screen, and originals once parked for rest_ms; but when the originals somewhere on the timeline would take more of this machine than its budget (decoding, and copying frames to the GPU: Status.proxy_budget), the heaviest layers play from proxies there and everywhere else, parked too, until it fits. "proxies": proxies wherever made, the smallest covering the layer, else the biggest; parked too. "originals" (or "off"): originals. A kind ("half", "quarter-sq": size[-profile], LB by default): that kind wherever it is made. Where a frame has no proxy made, the original shows; an original whose file is missing plays from the biggest proxy made. Export and pixel reads use originals whatever the mode. |
| `rest_ms` | optional `int32` | 2 | auto: parked this long, show originals; negative: never |
| `shown_width` | optional `uint32` | 3 | The size the canvas is shown at, which sets each layer's size on screen. 0 x 0: the viewer's size, or the canvas's own when there is no viewer. |
| `shown_height` | optional `uint32` | 4 | as shown_width |
| `show_originals` | optional `bool` | 5 | Parked, show originals in place of proxies whatever the mode, till turned off. |
| `toggle_originals` | `bool` | 6 | flip show_originals (the SHOW_ORIGINALS key) |
| `save_as_default` | `bool` | 7 | keep the mode as this machine's default |
| `copy_mb_s` | optional `double` | 8 | Copying frames to the GPU, MB/s, as auto's budget assumes it; the engine measures it while playing. 0 forgets the measurement. |

### `MakeProxies` <a id="makeproxies"></a>

Make proxies in the background: the chunks under the playhead first, held still while the picture moves (playing, shuttling). Chunks join open clips as they are made.

*As a member:* queue proxies to make

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>" |
| `specs` | repeated `string` | 2 | kinds, "half", "quarter-sq"; none: half |
| `advised` | `bool` | 3 | Also make what GetProxyAdvice advises for the session's layers. |
| `sequence` | `uint64` | 4 | Also the picture media of a sequence (its items, through their clips) or of a bin's clips. With no specs, the size forced if one is (SetProxy), else half.<br><br>a sequence of the open project; 0: none |
| `bin` | `uint64` | 5 | a bin of the open project; 0: none |
| `missing` | `bool` | 6 | Only media whose proxy of each kind isn't made whole yet (Make missing proxies). |
| `project` | `bool` | 7 | Also the open project's picture files, as GetProjectMedia lists them: every file of its own library and the files it uses of others (the Project media tab's Make). |

### `CancelProxies` <a id="cancelproxies"></a>

Drop queued proxy making for these media (all if none), stopping the chunk being made.

*As a member:* stop making proxies

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library id>#<media id>"; none: all |

### `SetProxyMaking` <a id="setproxymaking"></a>

How the proxy maker works; unset fields keep their setting.

*As a member:* how proxies are made

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `pause_while_playing` | optional `bool` | 1 | default true |
| `threads` | optional `uint32` | 2 | FFmpeg threads, default 4 |

### `SetShuttle` <a id="setshuttle"></a>

Fast shuttle shows every Nth frame at Nx: the frame rate's pictures a second at any speed. A cap lowers that for sessions with big layers (say 12 a second from 2160 tall), trading smoothness for slack.

*As a member:* shuttle speeds and caps

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `set_caps` | `bool` | 1 | replace the caps with `caps` (none: no cap) |
| `caps` | repeated [`ShuttleCap`](#shuttlecap) | 2 | with set_caps; one per height |
| `proxies` | optional `bool` | 3 | Shuttling faster than 1x in auto, show the biggest proxy made even where it does not cover the layer on screen. Default on. |
| `save_as_default` | `bool` | 4 | also write the result to the engine settings file |

### `SetSoundJoins` <a id="setsoundjoins"></a>

How sequences' sound sounds where items join. Unset fields keep their setting.

*As a member:* the fade at each sound join

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `fade_ms` | optional `double` | 1 | A crossfade this long (0 to 100 ms; default 3) centered on every join, reaching into the material either side, so a cut never ticks. Lengths and sync are unchanged; a join between continuous material stays exact; next to a gap it is a fade in or out; a file's own first and last samples are never faded. 0: straight cuts. |
| `save_as_default` | `bool` | 2 | also write it to the engine settings file |

### `SetSyncRules` <a id="setsyncrules"></a>

The sync rules on or off for every client (on unless saved otherwise). A sequence's editbrain.sync_rules property (true or false) overrides it for that sequence, and an edit's literal for that edit. Off is for an interface whose editing keeps sync its own way and clashes with them.

*As a member:* the sync rules on or off

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `enabled` | `bool` | 1 | on or off |
| `save_as_default` | `bool` | 2 | kept in the engine's settings for its next start |

### `AddObject` <a id="addobject"></a>

A project object of any kind, with its data in its properties: a clip ("editbrain.clip"), a bin ("editbrain.bin"), a folder ("editbrain.folder"), or a kind of a plugin's own. Undoable and streamed like any edit; kinds the engine does not know are kept as they are. Replies with the new object's id. See docs/engine.md, Containers.

*As a member:* a clip, bin, folder or other object

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kind` | `string` | 1 | required |
| `props_json` | `string` | 2 | its data; empty for none |
| `label` | `string` | 3 | the undo step's name; empty for "add <kind>" |

### `RemoveObject` <a id="removeobject"></a>

Refused while an annotation is on it or an item plays it.

*As a member:* remove an object

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the object's id |
| `label` | `string` | 2 | the undo step's name; empty for "remove object" |

### `RemoveSequence` <a id="removesequence"></a>

Delete a sequence: its items, tracks and markers, it out of every bin, as one undo step. Refused while another sequence plays it as an item, naming that sequence.

*As a member:* delete a sequence

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
| `label` | `string` | 2 | the undo step's name; empty for "delete <its name>" |

### `AddClip` <a id="addclip"></a>

A clip made from media files: each file's picture and sound channels become the clip's tracks (V1, V2... for pictures, A1, A2... for sound, in the order given), so separately recorded sound can join the picture in one clip. props_json adds any other properties. Replies with the clip's id.

*As a member:* a clip from media files

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | shown in bins |
| `media` | repeated `string` | 2 | media keys, "<library>#<media id>", picture first |
| `props_json` | `string` | 3 | empty for none |
| `label` | `string` | 4 | the undo step's name |

### `SetView` <a id="setview"></a>

One value of the view: how a bin, timeline or panel was left (its view, sizes, columns, sort, scroll, selection, where its panel was). Kept in the project file and sent on the state stream, but not an edit: no undo, no project version. target is any object's id, or any number an interface chooses for its own state (a layout).

*As a member:* one value of how a view was left

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | an object's id, or a number of the interface's own |
| `key` | `string` | 2 | named like a property ("editbrain.mark_in", "shell.layout") |
| `value_json` | `string` | 3 | any JSON; ignored with remove |
| `remove` | `bool` | 4 | forget the value |

### `PutFile` <a id="putfile"></a>

Copy a file into the project, such as an image attached to a clip, so the project travels complete. Replies with its id; GetFile reads it back. Files are never removed by undo.

*As a member:* copy a file into the project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | its file name, kept with it |
| `data` | `bytes` | 2 | its bytes |

### `AddMulticam` <a id="addmulticam"></a>

A multicam clip made from existing clips, each one angle, lined up by `sync`, and listed in the bins its first angle's clip is in, right after it. Each clip is an angle of its own (one sharing a device with an earlier angle is given its own), and the alignment asked for is what is kept: only the clip the others are placed against keeps its place on the event clock. Replies with the multicam's id. Items play its tracks (V1, A1...) like a clip's, each from the angle its editbrain.angle property names, the first angle without one; an angle that starts after the others shows nothing (is silent) until it starts.

*As a member:* a multicam clip from clips

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | shown in bins |
| `angles` | repeated [`MulticamAngle`](#multicamangle) | 2 | in order: A, B, C... unless named |
| `sync` | [`MulticamSync`](#multicamsync) | 3 | timecode unless set |
| `props_json` | `string` | 4 | empty for none |
| `label` | `string` | 5 | the undo step's name |
| `line_up` | `bool` | 6 | SOUND: the engine matches the angles by their sound itself (as SolveSync does with "all", and "locks" and "place" false, on a thread of its own, answered when it is done); the angles' `mark` and `rate` are not read. One that matches nothing is refused, by name, with why. |

### `SwitchAngle` <a id="switchangle"></a>

Switch an item that plays a multicam to another angle: from `at` on when `at` falls inside it (the item is split there), else all of it. One edit; replies with the id of the item now playing the angle.

*As a member:* an item to another multicam angle

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | an item playing a multicam |
| `angle` | `string` | 2 | the angle's name |
| `at` | optional `int64` | 3 | flicks, sequence time |
| `label` | `string` | 4 | the undo step's name; empty for "switch to angle <angle>" |

### `SetMarks` <a id="setmarks"></a>

Mark in and out on a clip (or a sequence, or any object): times in its own time, flicks. Kept with it in the project and sent to subscribers as view values (editbrain.mark_in, editbrain.mark_out), never an undo step of their own: marks changed inside a transaction go with its edits, put back by undo and changed again by redo (an edit that uses the marks and clears them). A time not given is left as it was; clear_in and clear_out remove a mark.

*As a member:* mark in and out

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | any object's id |
| `in` | optional `int64` | 2 | flicks |
| `out` | optional `int64` | 3 | flicks |
| `clear_in` | `bool` | 4 | remove the mark in |
| `clear_out` | `bool` | 5 | remove the mark out |

### `Ingest` <a id="ingest"></a>

Ingest files, or every file under folders, into a library (made if missing): each is probed, transcoded to the house format if it needs it, validated, indexed and given its waveform peaks, by the engine's ingest workers at the lowest priority. Replies with the jobs as JSON, [{"library", "library_id", "job", "source", "state", "note", "seconds", "media", "key"}]: a file already in the catalog as it stands. Progress is in status `ingest`, so on the state stream. With no library: the open project's own, made the first time in a media location as <location>/<project name> (`location` names which, needed only when there are several) and kept in the project's view ("editbrain.library" on the project, id 1). Empty library: the open project's own library, this machine's part of it with room on its drive (SetStorage), else a new part on the next storage destination with room, each named <project>_<library id, first 6>_<machine>, then _part2 and on. A copy that would leave less free than its drive keeps is not begun (state full) and is moved into the next part (moved). Refused when no destination has room. On shared storage a part is written only by the machine it names: a library part another machine writes, named here, means this machine's own part of that library (made beside it, or on the storage table, the first time). A file already in another part of the library (the same name and contents, ingested on another machine say) comes back as that part's job, done ("already in <part>, ingested on <machine>"), unless `again`, which ingests it into this machine's part.

*As a member:* bring media files in (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | a library part by id or folder; a folder not there yet is made; empty: the project's own |
| `paths` | repeated `string` | 2 | files, or folders taken whole |
| `location` | `string` | 3 | the media location for the project's library's first part, by name; empty: the first storage destination with room |
| `again` | `bool` | 4 | Files the library has already (done, rejected or failed) are ingested again: one done is replaced under its media id, so clips go on pointing at it, its proxies, waveform and thumbnails made again; one that fails leaves what is there. Without it, those files are not ingested again and their jobs come back done as they are. |
| `transcribe` | optional `bool` | 5 | Transcribe each file's speech once it is in (Transcribe); unset: as the preference "ingest.transcribe" says (on unless set false). |
| `faces` | optional `bool` | 9 | Find the faces in each picture file once it is in (FindFaces); unset: as the preference "faces.on_ingest" says (on unless set false). |
| `bin` | `string` | 6 | Each file, once in, becomes a clip in the open project's bin of this name (the first bin of that name, made if there is none; as Render's bin), one undo step each, named after the file. It waits for an open transaction or preview of the user's. Empty: no clip is made. A clip that can't be made is said in the job's note. |
| `clip_props_json` | `string` | 7 | With bin: properties put on each clip made, a JSON object ({"gen.prompt": "..."}). |
| `copy` | `bool` | 8 | A file that could be used where it is (its picture and sound already what the engine plays) is copied into the library as it is instead, with nothing encoded: for footage on a card or a drive that will go away. Without it such a file is indexed in place. |
| `bin_id` | `uint64` | 10 | As `bin`, for a bin by its id: each file, once in (one the library has already, at once), becomes a clip named after the file in that bin, one undo step each ("ingest into <bin>"). While someone else holds the bin, the clips go into a new bin of this engine's own instead, named "<bin> ingest <hour:minute>" and held by it, the same one for the rest of that ingest, and the job's note says so. A file that does not go in makes no clip. |
| `resume` | `bool` | 11 | ingest paused is resumed with it (as PauseIngest false) |
| `there` | `string` | 12 | What is done with files the library has already: "" as `again` says; "again" as `again` true; "use" as `again` false; "ask": when it has some of them, nothing is ingested and result_json is {"ask": "there", "there": [their files]}, for the client to ask and send the command again with "use" or "again" (with none of them there it is ingested at once). |
| `waiting` | `bool` | 13 | Carry on: the jobs left waiting when an ingest stopped part way (an engine stopped) are started, in every library that has some; `library` and `paths` are not read. result_json {"waiting": how many were waiting}. |
| `retry` | repeated [`IngestJobRef`](#ingestjobref) | 14 | Try again: the files of these jobs (failed or canceled) are ingested again, each into its library; one whose file is in the library is replaced only if it goes through this time (as `again`). `library` and `paths` are not read; result_json is the new jobs. |

### `ClearIngested` <a id="clearingested"></a>

Forget finished ingest jobs, so status lists only what is still to do: every finished job (and finished transcription), or only those named (a failed file's row in its bin taken away). A job named that is not finished is left as it is.

*As a member:* forget finished ingest jobs

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `jobs` | repeated [`IngestJobRef`](#ingestjobref) | 1 | these jobs only; none: every finished one |

### `Trim` <a id="trim"></a>

Trim each point's side by `by`, as one edit. With the sync rules on, the sides must change their tracks' length alike, and other locked tracks take or give up filler. With `overwrite`, an overwrite trim: only the item on each point's side changes, covering what is beside it when lengthened and leaving filler when shortened; nothing after it moves and no length changes (a roll is a roll).

With `as_far_as_it_goes` (here and in SlipContent and Slide), where all of `by` would be refused (the end of media, an item trimmed to nothing, a sync lock with media in the way), the most of it in whole frames that is not is made instead; result_json says how far (`by`) and why it stopped (`stopped`). Refused only if not a frame is.

*As a member:* trim edit points

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `points` | repeated [`TrimPoint`](#trimpoint) | 1 | at least one |
| `by` | `int64` | 2 | flicks, later if positive |
| `label` | `string` | 3 | the undo step's name; empty for "trim" |
| `rules` | [`EditRules`](#editrules) | 4 | how sync is kept |
| `overwrite` | `bool` | 5 | an overwrite trim (above) |
| `as_far_as_it_goes` | `bool` | 6 | make the most of `by` that can be made (above) |
| `asymmetric` | `bool` | 7 | An asymmetric trim (Avid's): `by` is told for the first point; points on the other side of their cut (out against in) move the opposite way, so every track changes length alike; rolls move with the first point. The first point must be out or in. Without it, sides that change their tracks' length differently are refused. |
| `lanes` | `bool` | 8 | The points are a cut of collapsed super tracks, trimmed as one lane (docs/super-tracks.md): where the trim shortens by more than the piece beside the cut has on one of the lane's tracks (a cut only some of them have is in the way) and the preference `timeline.super_partial_cut` is "trim" (it is unless set "stop"), the stretch is taken out of every track of the lane instead, so the clip beyond that cut is trimmed too and the tracks keep their timing. Else the trim is made as any other. |

### `SlipContent` <a id="slipcontent"></a>

Show `by` later of the source in each item, where it is (a slip).

*As a member:* slip items' content

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `items` | repeated `uint64` | 1 | item ids, at least one |
| `by` | `int64` | 2 | flicks; positive shows later source |
| `label` | `string` | 3 | the undo step's name; empty for "slip" |
| `rules` | [`EditRules`](#editrules) | 4 | how sync is kept |
| `as_far_as_it_goes` | `bool` | 5 | as in Trim |

### `Slide` <a id="slide"></a>

Move each item by `by` between its neighbors, which get longer and shorter to suit. Items in a row on a track with nothing between them move as one: only what is before the first and after the last gives and takes.

*As a member:* slide items between their neighbors

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `items` | repeated `uint64` | 1 | item ids, at least one |
| `by` | `int64` | 2 | flicks, later if positive |
| `label` | `string` | 3 | the undo step's name; empty for "slide" |
| `rules` | [`EditRules`](#editrules) | 4 | how sync is kept |
| `as_far_as_it_goes` | `bool` | 5 | as in Trim |

### `PlayLoop` <a id="playloop"></a>

Play frames [from, to) over and over at normal speed, from `from` (with keep_place, from where it is if that is inside), as a trim's loop does, until another transport command. The sound joins the end to the start with no gap. With `once` they are played one time instead, from `from`, and it holds on `to`.

*As a member:* play a range over and over

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `from` | `int64` | 1 | frame, the session's rate |
| `to` | `int64` | 2 | frame after the last one played |
| `keep_place` | `bool` | 3 | start from where it is, when that is inside |
| `once` | `bool` | 4 | play them once from `from` and hold on `to`: an audition with its pre-roll and post-roll |

### `SetMonitor` <a id="setmonitor"></a>

Make a monitor active. The one that was active stops where it is, keeping its session, position and window; only one plays at a time.

*As a member:* which monitor a session is

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | MONITOR_ACTIVE changes nothing |

### `SetPreference` <a id="setpreference"></a>

A named value kept on this machine, for any interface or plugin: a layout, a panel's settings. Any JSON, under a key named like a property ("shell.layout"); kept in $XDG_CONFIG_HOME/editbrain/preferences.json across runs and projects, sent to subscribers (PreferenceUpdate, topic "preferences"), never undone.

*As a member:* a value kept on this machine

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `key` | `string` | 1 | named like a property: "shell.layout" |
| `value_json` | `string` | 2 | any JSON; ignored with remove |
| `remove` | `bool` | 3 | forget it |

### `KeyInput` <a id="keyinput"></a>

A key of a client's own window, pressed or let go, for a transport action: the engine plays it as it plays its own window's keys, keys held together included (hold STOP, tap a shuttle key: a frame; keep it down until it repeats: slow play until either is let go). The client's key map says which action; `key` names the key, the same name on press and release; send the window system's repeats with `repeat`.

*As a member:* a key pressed or released, for the engine's bindings

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `action` | [`KeyAction`](#keyaction) | 1 | on press; ignored on release |
| `key` | `string` | 2 | any name, the same on press and release, as KeyBinding names keys |
| `pressed` | `bool` | 3 | false: let go |
| `repeat` | `bool` | 4 | the window system's auto-repeat of a key held down |

### `SetMediaLocation` <a id="setmedialocation"></a>

A named folder media lives in on this machine: catalogs keep paths inside it as the name and the rest, so moving media to another drive means setting its new folder here. An empty path removes the location. Kept in the engine's settings. A `read_only` location is only read from (media another program or an archive keeps, played where it lies): ingest never fills it, and no library, project, render or exported file is written anywhere inside it. Set again with the same path, it says whether the location is read-only from then on. With `read_only` not given, a location there already stays as it is, and a new one is read-only when its folder is on a network share and holds no library: a share of someone's media is not gone through for libraries at every listing, until it is said to be one the engine writes to.

*As a member:* a named media folder on this machine

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the name catalogs keep |
| `path` | `string` | 2 | a folder, whole path; empty removes the location |
| `read_only` | optional `bool` | 3 | only read from: nothing is written inside it |

### `Move` <a id="move"></a>

Move items by `by` flicks (a whole number of frames for picture), as one edit, keeping their ids. The items are `items`, or everything on `tracks` that ends after `from` (what is under that point and all after it). Each goes from its track to the one `to_tracks` names for it, of the same kind in the same sequence, or stays on its own. The reply's result_json has "by", how far they moved.

*As a member:* move items, keeping their ids

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `items` | repeated `uint64` | 1 | item ids |
| `tracks` | repeated `uint64` | 2 | track ids: everything on them ending after `from` moves too |
| `from` | `int64` | 3 | flicks, sequence time; with `tracks` |
| `by` | `int64` | 4 | flicks, later if positive |
| `to_tracks` | map<`uint64`, `uint64`> | 5 | track id to the track id its items go to |
| `mode` | [`MoveMode`](#movemode) | 6 | safe unless set |
| `label` | `string` | 7 | the undo step's name; empty for "move" |
| `rules` | [`EditRules`](#editrules) | 8 | how sync is kept |
| `copy` | `bool` | 9 | copies of the items go, and they stay (new ids, linked among themselves as they are) |

### `SaveProject` <a id="saveproject"></a>

Save now: every edit so far into the open project's file, its log folded in and synced, so the file alone holds the project. No edit waits for it; it is for peace of mind, before a drive is taken away or the file copied by other means.

*As a member:* write everything to the file now

No fields.

### `SaveProjectAs` <a id="saveprojectas"></a>

A copy of the open project at `path` (which must not exist), which then becomes the open project; the original stays as it was. Undo, versions and views come too.

*As a member:* a copy that becomes the open project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | whole, from /, in a folder that exists |

### `CopyProject` <a id="copyproject"></a>

A copy of a project file (the open one, as it stands, or a closed one) at `to`, which must not exist; the open project stays open.

*As a member:* a copy of a project file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `from` | `string` | 1 | a project file, whole path |
| `to` | `string` | 2 | whole path in a folder that exists |

### `RenameProject` <a id="renameproject"></a>

Rename or move a project file; the open one is closed, moved and opened again. Refused if `to` exists or is on another drive (copy it there instead).

*As a member:* rename or move a project file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `from` | `string` | 1 | a project file, whole path |
| `to` | `string` | 2 | whole path in a folder that exists |

### `TrashProject` <a id="trashproject"></a>

A project file into the Trash (refused for the open project). Its media is left alone unless with_media: then the copies ingest made of the files it uses go too, with their proxies, waveforms and thumbnails, leaving their libraries, and the project file last. Never an original used in place, nor the original a copy was made from; not a file another project uses unless listed in `shared`; a render's own file (its clip made by Render.bin) only with trash_renders. A manifest of every file moved, and where from, is put in the Trash with them. With dry_run nothing is done: result_json says what would be: {"path", "name", "sequences", "clips", "bins", "files": [{"key", "path", "bytes", "in_place", "source", "rendered", "others": [{"name", "path", "sequences", "bins"}], "action": "trash", "keep original", "keep shared", "keep render" or "missing"}], "bytes"}; done, the same with "manifest", where that went. Without with_media: {"path", "trashed": where in the Trash the file and its folder went}.

*As a member:* a project file into the Trash

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | a project file, whole path |
| `with_media` | `bool` | 2 | its media too, as above |
| `name` | `string` | 3 | with_media: the project's name, typed, or it is refused |
| `shared` | repeated `string` | 4 | media keys other projects use too, to go anyway |
| `trash_renders` | `bool` | 5 | with_media: renders' own files go too; else they stay |
| `dry_run` | `bool` | 6 | only say what would be done |

### `SetProjectFolder` <a id="setprojectfolder"></a>

A named folder projects are kept in on this machine; an empty path removes it. Saved in the engine's settings. GetProjects lists the projects in them.

*As a member:* a named folder of projects

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | letters, digits, '-', '_' and '.' |
| `path` | `string` | 2 | a folder, whole path; empty removes the name |

### `Render` <a id="render"></a>

Render a sequence to a file through a preset, in the engine's render queue. The sequence is taken as it is now: later edits do not change the job. Frames [from, to) of it; both 0 for its marks if it has both, else the whole sequence. The file is `path`, or "<sequence> <preset>.<ext>" in the output folder, numbered rather than overwriting. Replies with the job's id in CommandReply.created; its progress is in status `renders`, so on the state stream. Picture is rendered from the originals, never proxies, at the sequence's size (or its first picture's, if it has none) and placed on the file's frame: `width` and `height` if given, else the preset's size, else the sequence's. A frame of another shape is reframed: "crop" (the default) fills it and crops, `offset` moving the crop from the left or top (-1) through the center (0) to the right or bottom (1); "fit" fits inside with black bars; "blur" fits inside over a blurred fill of the picture. Files are tagged Rec. 709. With `bin`, the finished file is ingested into the project's own library and its clip put in that bin, made first if the project has none of that name: one undo step, "render into <bin>". It is skipped, with a note on the job, if another project is open by then.

*As a member:* queue a render

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id; required |
| `from` | `int64` | 2 | frame of the sequence's rate |
| `to` | `int64` | 3 | frame after the last; both 0 as above |
| `preset` | `string` | 4 | a name GetRenderPresets lists |
| `path` | `string` | 5 | whole, in a folder that exists; empty for the output folder |
| `width` | `uint32` | 6 | Even, 2 to 16384 pixels a side; both or neither. |
| `height` | `uint32` | 7 | with width |
| `reframe` | `string` | 8 | "crop" (or empty), "fit" or "blur" |
| `offset` | `float` | 9 | for crop: -1 to 1 |
| `bin` | `string` | 10 | a bin's name for the finished file ("Renders"); empty for none |
| `as_heard` | `bool` | 11 | leave out the tracks playback leaves out (muted, or by a solo); else every track, as cut |
| `captions` | `string` | 12 | Caption tracks (docs/compositing-audio-spec.md): left out unless "burn:<track id>" (that track drawn onto the picture, in its style, within the safe area) or "embed:<track id>" (written beside the file as an SCC of the same name, timed from the render's start). |
| `only_tracks` | repeated `uint64` | 13 | only these of its tracks, picture and sound; empty for every track |
| `sub_master` | [`SubMaster`](#submaster) | 14 | the render is a sub-master (below); unset for a plain render |
| `unagreed_voices` | `string` | 15 | Synthetic speech in the sequence in a voice whose speaker is not marked as agreeing (GetSyntheticSpeech's "unagreed"): "go" renders anyway. Empty, where there is some: nothing is queued and the reply's result_json is {"ask": "unagreed_voices", "voices": [{"clip", "name", "voice"}], "text": what to ask, "choices": ["go"]}. A sub-master is not asked about. |

### `CancelRender` <a id="cancelrender"></a>

Stop a queued or running render; its unfinished file is removed.

*As a member:* stop a render

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | the id Render replied with; refused once it has finished |

### `ClearRendered` <a id="clearrendered"></a>

Forget finished, failed and canceled renders.

*As a member:* forget finished renders

No fields.

### `SetOutput` <a id="setoutput"></a>

Where renders go by default on this machine, and how they run: in the background (lowest priority, held still while the picture moves) or taking over (full speed, never held; editing goes on). Saved in the engine's settings. An unset field is left.

*As a member:* where renders go and how they run

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `folder` | optional `string` | 1 | a folder, whole path; empty for none set, the default: ~/Videos (~/Movies on macOS; home if none) |
| `takeover` | optional `bool` | 2 | true takes over, false runs in the background |

### `SetRenderPreset` <a id="setrenderpreset"></a>

A preset of one's own (json as GetRenderPresets lists one), kept on this machine; remove takes it away. The built-in presets cannot be changed: save a copy under another name.

*As a member:* keep or remove a preset of one's own

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | its name, which wins over one in the json |
| `json` | `string` | 2 | needs ext, format and audio.codec; ignored with remove |
| `remove` | `bool` | 3 | take it away |

### `SetSequenceFormat` <a id="setsequenceformat"></a>

One undo step.

*As a member:* a sequence's size, rate, aspect and fit

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
| `format` | [`SequenceFormat`](#sequenceformat) | 2 | what to change |
| `name` | `string` | 3 | The sequence named this too, in the same undo step ("Sequence settings"); with no format, only renamed. Empty: its name stays. |

### `TrashMedia` <a id="trashmedia"></a>

Media files into the Trash: the copies ingest made, with their proxies, waveforms and thumbnails, which leave their libraries (ingest a file again to have it back). All or nothing: refused for an original used in place (the file manager can delete that), a file cut into a sequence of any project GetProjects lists (naming them), and one only in bins unless bins_ok (their clips go offline). result_json: [{"key", "path", "bytes", "in_place", "source", "sequences": [{"name", "path", "sequences"}], "bins": [{"name", "path", "bins"}], "refused": why or null, "trashed": where it went}]; with dry_run nothing is done and none is refused, each saying why it would be.

*As a member:* media files ingest made into the Trash

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keys` | repeated `string` | 1 | media keys, "<library id>#<media id>" |
| `bins_ok` | `bool` | 2 | files held in bins go too, their clips offline |
| `dry_run` | `bool` | 3 | only say what would be done |

### `SetTransition` <a id="settransition"></a>

Put a transition on the edit nearest `at` on each track named, replacing any there, or take it off. An edit is a cut, where one item ends and the next starts with no gap, or an item's start or end with nothing against it: there the item comes in from or goes out to nothing (what is below it, black on the bottom picture track, silence on sound), inside its own length, so no handles are needed and `align` is not used. One undo step. At a cut the transition plays as long as the media's handles and the items' lengths allow: reply result_json is GetTransitions' rows for the edits it set, so a shortened one can be said. Picture and sound tracks alike; on sound, dissolves only.

*As a member:* a transition at a cut, or none

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `tracks` | repeated `uint64` | 1 | the tracks, each with something on it |
| `at` | `int64` | 2 | flicks: the edit nearest it on each track |
| `kind` | `string` | 3 | "dissolve" (the default), "dip_black", "dip_white", "wipe_left", "wipe_right", "wipe_up", "wipe_down"; a sound track takes only "dissolve" |
| `frames` | `int64` | 4 | its length in the sequence's frames; required unless remove |
| `align` | `string` | 5 | "centre" on the cut (the default), "start" at it, "end" at it |
| `remove` | `bool` | 6 | take the transitions off those cuts instead |
| `label` | `string` | 7 | the undo step's name; empty for "transition" |
| `curve` | `string` | 8 | a sound dissolve's: "equal_power" (the default) or "linear"; picture keeps none |

### `AddTitle` <a id="addtitle"></a>

A title clip: text the engine draws over the tracks below, cut in, trimmed, moved and dissolved like any clip (its one track, V1, plays it). Its title is `title_json` as GetTitle describes it, any of its fields (the rest are the defaults). `length` is how long a bin gives it as, cut in without marks. Replies with the clip's id. With a "matte" in its title it is a delivery matte instead: bars outside a frame of another aspect, rendered (unlike a monitor's guides), cut in over the whole sequence. With a "fill" it is a generated picture: the whole frame one color or a gradient (a color clip: black, any color, a ramp), at the sequence's size wherever it is cut in.

*As a member:* a title clip, for a bin

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | shown in bins |
| `title_json` | `string` | 2 | empty: the default title |
| `length` | `int64` | 3 | flicks; 0: 5 seconds |
| `rate_num` | `int64` | 4 | the frame rate its length is in; 0: 24000/1001 |
| `rate_den` | `int64` | 5 | 0: 24000/1001 |
| `props_json` | `string` | 6 | the clip's other properties (its bin...); empty for none |
| `label` | `string` | 7 | the undo step's name; empty for "new title" |
| `cut_in` | `bool` | 8 | Also cut in at the record playhead, as CutTitleIn cuts a title in: the one undo step, or part of the preview it is sent in (a title preset tried over the cut). result_json is then CutTitleIn's {"track", "at", "dur"}. |

### `SetTitle` <a id="settitle"></a>

Change titles: each target a title clip or an item cut in from one. An item keeps its own copy of its clip's title, made when it was cut in, so changing it changes that use only; changing the clip changes what is cut in from it after. `changes_json` is the fields to change, nested as GetTitle gives them: {"text": "Hello", "transform": {"rotation": 10}}. One undo step. Refused while a monitor plays. The reply's result_json is GetTitle's answer for the first target.

*As a member:* change titles: text, look, place

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `targets` | repeated `uint64` | 1 | title clips or items |
| `changes_json` | `string` | 2 | the fields to change |
| `label` | `string` | 3 | the undo step's name; empty for "title" |

### `SetMonitorGuides` <a id="setmonitorguides"></a>

Guides over a monitor's picture: drawn in its window after the picture, never into the canvas, a render or ReadPixels. Kept on this machine for that monitor.

*As a member:* safe areas and aspect guides over a monitor

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | MONITOR_ACTIVE: the active one |
| `safe` | `string` | 2 | "" none, "93/90" action and title safe (HD and beyond), "90/80" (as for SD) |
| `centre` | `bool` | 3 | a cross at the middle |
| `aspect` | `string` | 4 | a frame of this aspect, centered: "" none, "2.39", "1.85", "4:3", "9:16", "4:5", "1:1" |
| `mask` | `string` | 5 | outside the aspect's frame: "" as it is, "dim", "solid" (black) |

### `SetTitleEditing` <a id="settitleediting"></a>

Edit a title on a monitor's picture: its block's frame with a handle at each corner, its anchor, and a text cursor (and a selection) drawn over it while the picture is still, never into the canvas or a render. Changes to it (SetTitle, undo) redraw them. Ending it (target 0) or playing hides them; the interface ends it on play.

*As a member:* a title's handles and text cursor over a monitor

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | MONITOR_ACTIVE: the active one |
| `target` | `uint64` | 2 | a title item or title clip; 0 ends editing |
| `cursor` | `int32` | 3 | the character the cursor is before (0 to the text's length); -1: none |
| `selection_from` | `int32` | 4 | the selection's other end; the same as cursor: none |

### `SetClipColour` <a id="setclipcolour"></a>

Say what clips' pictures were recorded as, when not what their files' tags (and cameras) say: `input` is a color space's id ("slog3-sgamut3cine", "rec2100-hlg"; see GetClipColour's "spaces"), "lut:" and the name of a LUT file in the clip's library (ImportLut), or "auto" for what the file says. The picture is converted from it to the sequence's Rec. 709 wherever it is cut in, monitors and renders alike; a subclip follows its clip. Title clips are refused. One undo step; the reply's result_json is GetClipColour's answer for the first clip.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clips with a picture |
| `input` | `string` | 2 | a space's id, "lut:NAME" or "auto" |
| `label` | `string` | 3 | the undo step's name; empty for "color" |
| `lut_file` | `string` | 4 | A LUT file copied into each clip's library first (as ImportLut copies one: the same LUT has one name in a library, a name another LUT has there a numbered one) and made each clip's input, `input` not used. One undo step for all the clips. |
| `gives` | `string` | 5 | What picture the LUT gives, kept with it in each clip's library (SetLutPurpose), with what it takes: the clip's camera's log, when it is one. "rec709" or "acescct"; empty: nothing kept. |
| `also` | repeated [`SetClipColour`](#setclipcolour) | 6 | More clips set to other inputs in the same undo step (only `clips` and `input` of each are read): what a list of clips, each given its camera's space, sets. |

### `ImportLut` <a id="importlut"></a>

Copy a LUT file (.cube or .3dl) into the library of `clip`'s picture, in its luts folder, so the project keeps it wherever it moves; with no clip, into the open project's own library (an adjustment layer's look, the viewing LUT). The same LUT again is the file already there; another of the same name is numbered. `takes` and `gives` say what it is for, as SetLutPurpose does; both empty leaves what is said of a file already there. The reply's result_json is {"name": its name there}, for SetClipColour's "lut:NAME" and a correction's look. Not an undo step.

*As a member:* copy a LUT file into a clip's library

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the LUT file to copy |
| `clip` | `uint64` | 2 | whose picture's library to copy it into; 0: the project's own |
| `takes` | `string` | 3 | the picture it takes, as SetLutPurpose's |
| `gives` | `string` | 4 | the picture it gives, as SetLutPurpose's |
| `viewing` | `bool` | 5 | With no clip: the LUT copied in is made the project's viewing LUT (SetViewingLut), which is an undo step. |
| `look_of` | repeated `uint64` | 6 | Picture items or picture tracks whose correction takes the LUT copied in as its look (SetCorrection's "look"): one undo step, "Color look". The LUT goes into the library `clip` names, which is the library those corrections' looks are read from. |

### `SetCorrection` <a id="setcorrection"></a>

Correct the color of picture items or tracks: an item's correction is that use's only, a track's an adjustment for everything on it, applied after each item's own. `correction_json` names the controls to set, the rest kept (or reset to their defaults with `replace`): "lift", "gamma", "gain", "offset" as [red, green, blue] (defaults 0, 0, 1, 0; lift -1 to 1 raises black leaving white, gamma -2 to 2 bends the middle, above 0 brighter, gain 0 to 4 scales from black, offset -1 to 1 adds), "contrast" (0 to 4, default 1) about "pivot" (0 to 1, default 0.435, mid gray), "saturation" (0 to 4, default 1), "temperature" and "tint" (-1 to 1, warmer and towards magenta above 0), "look" (a LUT file in the library's luts folder by name, ImportLut; null for none) and "bypass" (true plays the picture as it is, keeping the controls); an item's "inside" (one of its shape matte sources by id, 0 for none: its controls kept to that window, which then cuts nothing of the picture itself) and "outside" (the controls outside the window, no look of their own; null for none); "curves" ({name: [[x, y], ...]}, each point 0 to 1, up to 32 a curve, null or [] for none: "master", "red", "green", "blue" map a value to a value; "hue_hue", "hue_saturation" and "hue_luma" are read at the pixel's hue (0 to 1 once round, red near 0.29) and "luma_saturation" at its brightness, 0.5 changing nothing); "ranges" ({"shadows", "shadows_soft", "highlights", "highlights_soft"}: the brightness where shadows give way to midtones and midtones to highlights, and the stretch each fade takes) with "shadows", "midtones" and "highlights" (each range's own basic controls; null for none); and "secondaries" (a list of up to 4, replacing the list: each {"hue", "hue_width", "hue_soft" in degrees, "saturation" and "luma" as [from, to] with "saturation_soft" and "luma_soft", "invert", "off", and "controls", its basic controls, applied where those ranges pick the picture as it came to the correction). A correction is applied in the order: basic controls, curves, ranges, secondaries, look. Values are the working space's R'G'B', 0 black and 1 white. Allowed while playing; a run of them in a preview (BeginTransaction) is one undo step. The reply's result_json is GetCorrection's answer for the first target.

*As a member:* color correction of items or tracks

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `targets` | repeated `uint64` | 1 | picture items or picture tracks |
| `correction_json` | `string` | 2 | the controls to set, as above |
| `replace` | `bool` | 3 | reset the controls not named to their defaults; {} resets all |
| `label` | `string` | 4 | the undo step's name; empty for "correction" |

### `SetScopes` <a id="setscopes"></a>

Present scopes of the record monitor's picture, as composited (corrections and all), into windows the client owns, by X11 id, the way SetViewer presents a monitor: each window shows one scope, drawn to its size, updated as the picture changes (at most 30 times a second). The list replaces the last; empty lets go of every window. Answered once windows no longer in the list have lost their swapchains, so the client may destroy them then. Status `scopes` says what is shown.

*As a member:* scopes of the record monitor's picture into windows

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `windows` | repeated [`ScopeWindow`](#scopewindow) | 1 | the windows and their scopes; none: no scopes |
| `values` | `string` | 2 | What is measured in an ACES project: "" or "shown", the picture as the monitors show it (through the output transform); "working", the values it is worked on as (ACEScct). Any other project's picture is measured as it is composited either way. |

### `AddEdit` <a id="addedit"></a>

Avid's Add Edit: split the item that `at` falls inside on each of `tracks` into two, as one undo step; both halves play on as before (a through edit, marked "through" on the right half in GetTimeline). Refused when no track has an item `at` falls inside (one exactly at a cut is not split again).

*As a member:* split the items at a time on tracks (Avid's Add Edit)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `tracks` | repeated `uint64` | 1 | track ids |
| `at` | `int64` | 2 | flicks, sequence time |
| `label` | `string` | 3 | the undo step's name; empty for "add edit" |

### `JoinEdit` <a id="joinedit"></a>

Join the through edits at `at` on `tracks` back into one item each, as one undo step: where the item ending at `at` and the one starting there play on from each other (the same source, in point, slip and properties, and no transition between). Tracks with none are left; refused when no track has one. With `points`, the through edits at each of them are joined instead, the whole one undo step.

*As a member:* join through edits at a time back into one item

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `tracks` | repeated `uint64` | 1 | track ids |
| `at` | `int64` | 2 | flicks, sequence time: where the through edit is |
| `label` | `string` | 3 | the undo step's name; empty for "join edit" |
| `points` | repeated [`EditAt`](#editat) | 4 | through edits at several times, in place of tracks and at |

### `RemoveTrack` <a id="removetrack"></a>

Remove a track with its items and the annotations on it, as one undo step. The other tracks keep their numbers (V1, V3) unless close_gaps; a track still named by its label is renamed with a new number, a name of the user's own stays. Muting and soloing a track are view values on the sequence ("editbrain.muted", "editbrain.soloed": lists of track ids, SetView), kept in the project and not undone: playback leaves muted tracks out, and while any track of a kind is soloed, the others of that kind; a render does so when asked (as_heard). With `tracks`, each of them is removed, the whole one undo step named `label`.

*As a member:* a track and everything on it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
| `track` | `uint64` | 2 | the track's id |
| `close_gaps` | `bool` | 3 | those of its kind numbered above it move down one (V3 becomes V2), as Avid does |
| `tracks` | repeated `uint64` | 4 | several tracks' ids, in place of track |
| `label` | `string` | 5 | with tracks: the undo step's name; empty for "remove tracks" |

### `RenameTrack` <a id="renametrack"></a>

Rename a track (not to nothing).

*As a member:* a track's name

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
| `track` | `uint64` | 2 | the track's id |
| `name` | `string` | 3 | its new name, trimmed; not empty |

### `SetChannels` <a id="setchannels"></a>

Say how sound channels play, by hand, over what the files' tags say: `layout` gives roles in order, repeating ("mono": none, each by its own and its track's pan; "stereo": FL, FR; "5.1": FL, FR, FC, LFE, BL, BR), or "auto" for the file's again. On clips (in a bin), their sound tracks A1, A2... in order, each clip from its first; on sequence items, the sound items in order of their tracks (top first), then their starts: each sets `editbrain.role` on the item ("auto" removes it). A role pans and levels a channel as the mixer plays it (see the project property editbrain.role_mix), unless an item has its own editbrain.pan. A subclip sets its clip's; multicam and title clips are refused. Clips and items may not be mixed in one; picture items are left out. One undo step; the reply's result_json is [{"id", "role"}] for items, [{"id", "roles": [role per sound track]}] for clips (a role null for none).

*As a member:* sound channel roles by hand: mono, stereo pairs, 5.1

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `targets` | repeated `uint64` | 1 | clips, or sound items |
| `layout` | `string` | 2 | "mono", "stereo", "5.1" or "auto" |
| `label` | `string` | 3 | the undo step's name; empty for "channels" |

### `AddGenerated` <a id="addgenerated"></a>

A generated clip for a bin, made by the engine with no media file, cut in like any clip. `kind`: "bars" (SMPTE color bars on V1 and 1 kHz tone at -20 dBFS on each sound track), "leader" (a countdown from 8: 8 to 3 a second each, the 2 for one frame with a 1 kHz 2-pop of one frame on each sound track, then black; 8 seconds), or "silence" (sound tracks only). `channels` sound tracks (A1, A2...; 0: 2 for bars and silence, 2 for a leader too), a pair as stereo (roles FL, FR); `length` flicks (0: 8 seconds for a leader, else 60 seconds of bars or 5 of silence) at `rate`. GetClips says its "generated": "bars", "leader" or "silence". Replies with the clip's id.

*As a member:* a generated clip: bars and tone, a countdown leader, silence, an adjustment layer

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kind` | `string` | 1 | "bars", "leader", "silence" or "adjustment" (an adjustment layer: a picture track only, its item's correction, effects, mask, opacity and blend done to what is below it) |
| `name` | `string` | 2 | shown in bins |
| `channels` | `uint32` | 3 | sound tracks; 0 for 2 |
| `length` | `int64` | 4 | flicks; 0 for its usual length |
| `rate_num` | `int64` | 5 | its frame rate; 0 for 24000/1001 |
| `rate_den` | `int64` | 6 | as rate_num |
| `props_json` | `string` | 7 | the clip's other properties (its bin...); empty for none |
| `label` | `string` | 8 | the undo step's name; empty for "new <kind>" |

### `SetGang` <a id="setgang"></a>

Gang the monitors (Avid's Gang), or let them go: then every move of the active monitor's playhead (play, J K L, step, seek, scrub) moves the other's by the same time from where each was, playing in step with it, unheard; the one made active is heard. Both need a session. Let go by itself when either opens another (OpenSession). MonitorState.ganged says which.

*As a member:* gang the monitors: either playhead moves both

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `on` | `bool` | 1 | gang them (true) or let them go (false) |

### `CancelIngest` <a id="cancelingest"></a>

Stop ingest jobs not finished: one queued leaves the queue at once, one running is stopped part way (FFmpeg killed) with nothing kept of it; each is then "cancelled" in status. One ingesting again keeps the media it was to replace.

*As a member:* stop ingest jobs queued or running (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | a library by id or folder; empty: every library |
| `jobs` | repeated `int64` | 2 | its jobs' ids; none: all of them |
| `of` | repeated [`IngestJobRef`](#ingestjobref) | 3 | in place of library and jobs: these jobs, of whichever libraries |

### `PauseIngest` <a id="pauseingest"></a>

Pause ingest, or resume it: paused, the files ingesting finish and no other starts, in any library, until resumed (status ingest_paused says so). Not kept past the engine's life. Proxy making is apart from it and goes on.

*As a member:* no ingest job starts until resumed; those running finish

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `paused` | `bool` | 1 | true pauses, false resumes |

### `StopEngine` <a id="stopengine"></a>

Stop the engine: ingest, proxies and renders not finished are canceled (each FFmpeg stopped, no part file kept), an open transaction or preview is dropped, the project is closed with every change already saved, and the process exits just after replying. result_json: {"cancelled": {"ingest": n, "renders": n}}. Clients see the socket close.

*As a member:* the engine stops: its work canceled, the project closed

No fields.

### `RemoveLibrary` <a id="removelibrary"></a>

An empty library (no media files left in it: deleted with TrashMedia) taken away: its folder, with what is left of its catalog, waveforms and proxies, into the desktop Trash, and this machine no longer lists it. Refused while it holds any file or an ingest into it is queued or running. A project whose own library it was makes a new one the next time it ingests. result_json: {"trashed": where it went}.

*As a member:* an empty library's folder into the Trash, forgotten

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | its id (or folder) |

### `NewVersion` <a id="newversion"></a>

A new version of a sequence: a copy with its tracks, items, transitions, links and the markers on them, under new ids; each item keeps its origin (editbrain.origin, the item it was first placed as) and the copy is of the sequence's family (editbrain.family) with editbrain.parent {sequence, at}: the one it was made from and the history step that made it. One undo step; the reply's created is its id (the first's, of several). Without `bin` or `new_bin` it is put in no bin. With no name it is named with the next version number no sequence has: "Reel 2" gives "Reel 2 v2", "Reel 2 v2" gives "Reel 2 v3". result_json {"made": the new versions' ids, in order, "names": their names, "bin": the bin they were put in (0: none)}.

*As a member:* a copy of a sequence as a new version of it, same family

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence to make a version of |
| `name` | `string` | 2 | the new version's name; need not be unique; empty: the next version number |
| `sequences` | repeated `uint64` | 5 | In place of `sequence`: a version of each of these, each named with the next version number, as one undo step ("Duplicate 3 sequences", or "Duplicate <name>" for one). |
| `bin` | `uint64` | 6 | The bin each new version is listed in, after the sequence it was made of (at the end when the bin does not list that), in the same undo step. |
| `new_bin` | `string` | 7 | In place of `bin`: a new bin of this name is made in the same undo step, the new versions its contents. |
| `label` | `string` | 8 | the undo step's name; empty: "new version <name>", or as said for several |
| `at` | `uint64` | 3 | Make it of the sequence as it was after this history step (GetProject's head then; the "at" of a version's editbrain.parent), not as it is: a three-way merge's base, or "what did I change since". Its parent is then the sequence at that step. 0: now. |
| `as_of` | `string` | 4 | Or as it was at a named version (MarkVersion). |

### `RelinkMedia` <a id="relinkmedia"></a>

Move the open project from one media to another: every clip track playing `from` plays `to` (and so every item cut from those clips), and every item placed straight from `from` plays `to`, the same channels and times, as one undo step. Refused when `to` is not in its library. The reply's result_json is {"clips": n, "items": n}, how many of each changed. The Media tab gathers a project's media into its own library with it.

*As a member:* the open project's clips and items on one media moved to another (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `from` | `string` | 1 | a media key, "<library>#<media id>" |
| `to` | `string` | 2 | the media key to play instead |
| `label` | `string` | 3 | the undo step's name; empty: "Relink media" |

### `AddMarker` <a id="addmarker"></a>

A marker, one undo step; replies with its id. On a clip it belongs to the clip, not one use of it: every item playing that part shows it, in any sequence, and trimming never moves or removes it (trimmed past, it is only out of sight). One put on a subclip, or on an item, is kept on the clip it plays, at the clip's time there. On a sequence it sits above the tracks and keeps sync like a locked track: an insert pushes it on, a cut pulls it back, a stretch cut out takes it away. GetMarkers lists them; RemoveAnnotation removes one.

*As a member:* a marker on a clip or a sequence

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a clip or subclip, an item, or a sequence |
| `at` | `int64` | 2 | flicks: a clip's own time, or sequence time for an item or a sequence |
| `colour` | `string` | 3 | red (the default), green, blue, cyan, magenta, yellow, white, black |
| `name` | `string` | 4 | a short name; empty for none |
| `note` | `string` | 5 | a longer note; empty for none |
| `label` | `string` | 6 | the undo step's name; empty for "add marker" |

### `SetMarker` <a id="setmarker"></a>

Change what is given of a marker, one undo step.

*As a member:* change a marker's color, name, note or place

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the marker's id |
| `colour` | optional `string` | 2 | as AddMarker's |
| `name` | optional `string` | 3 | a short name |
| `note` | optional `string` | 4 | a longer note |
| `at` | optional `int64` | 5 | flicks, in the time it is kept in: its clip's own (GetMarkers "source"), or its sequence's |
| `label` | `string` | 6 | the undo step's name; empty for "change marker" |

### `SetRelativeSync` <a id="setrelativesync"></a>

The relative sync pair (Boss and Worker), one undo step. The Boss is a point on an item, kept in the item's source time (it moves with the picture, and is found again after a split); the Worker is a point on a track, with any other tracks that slide with it. After every edit the sync rules slide the Worker's tracks whole to keep the Worker as far from its Boss as it was when tied (music hitting the same spot while the action is cut), even before the sequence's start or past its end; they are never cut, and an edit on them is refused. One pair to a sequence; when the Boss's item goes, the pair breaks (said in the edit's warnings). GetMarkers' "pair" shows it.

*As a member:* tie a Worker track to a Boss, or break the pair

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `boss_item` | `uint64` | 1 | the item the Boss is on |
| `boss_at` | `int64` | 2 | flicks, sequence time inside that item |
| `worker_track` | `uint64` | 3 | the Worker's track |
| `worker_at` | `int64` | 4 | flicks, sequence time |
| `with_tracks` | repeated `uint64` | 5 | more tracks sliding with it (a stereo pair's other) |
| `break_in` | `uint64` | 6 | a sequence: break its pair instead (the other fields unused) |
| `label` | `string` | 7 | the undo step's name; empty for "relative sync" or "break relative sync" |

### `SetTransformEditing` <a id="settransformediting"></a>

Show a picture item's Transform on a monitor's picture: the outline of what is left of it once cropped, a handle at each corner, a crop mark at the middle of each edge and its anchor, drawn while the picture is still, never into the canvas or a render. Changes to it (SetCompositing, undo) redraw them; GetCompositing's "corners" and "anchor_at" say where they are. Ending it (target 0) or playing hides them; the interface ends it on play.

*As a member:* a picture item's outline, handles and anchor over a monitor

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | MONITOR_ACTIVE: the active one |
| `target` | `uint64` | 2 | a picture item; 0 ends it |

### `SetCompositing` <a id="setcompositing"></a>

Where picture items go and how they land on what is below: their Transform and compositing. A clip as a target takes its own Transform, kept on the clip: only "position", "scale", "rotation", "anchor", "flip" and "crop", its position and anchor in its own frame's pixels (GetCompositing's "canvas" for it), so they are the same share of the picture in a sequence of any size. Its picture is moved so everywhere it is used, the source monitor too, under each item's own Transform, which goes on top as ever (the crops both of the picture, the item's off what the clip's leaves; a corner pin lands the moved picture). A subclip follows its clip unless it has its own; a multicam piece plays under its angle's clip's. Refused for a clip: a setting only a cut has, keyframes (key_at), a clip with no picture, one that is drawn (a title, a color) and a group. Its undo step is "Source transform". `compositing_json` names the settings to set, the rest kept (or reset to their defaults with `replace`): "position" [x, y] in sequence pixels from where the picture is placed (default [0, 0]); "scale" a factor or [x, y] factors (0.001 to 100, default 1); "rotation" degrees clockwise (default 0); "anchor" [x, y], the point it scales and turns about, in pixels from the placed picture's center; "flip" [horizontal, vertical] (default [false, false]); "crop" [left, right, top, bottom], fractions of the picture cut off before it moves (default 0s); "opacity" 0 to 1 (default 1), applied after the blend; "blend" a mode: normal, dissolve, darken, multiply, colour_burn, linear_burn, darker_colour, lighten, screen, colour_dodge, add, lighter_colour, overlay, soft_light, hard_light, vivid_light, linear_light, pin_light, hard_mix, difference, exclusion, subtract, divide, hue, saturation, colour, luminosity (default normal; the W3C compositing spec's math, Photoshop's for the rest); "alpha" use, ignore or invert (default use). Its frame, in sequence pixels whatever its scale (not on titles yet): "corner_radius" (default 0); "border" true or false, its "border_width" (default 4), "border_colour" [r, g, b] 0 to 1 (default white), "border_opacity" (default 1) and "border_place" outside, centre or inside the picture's edge (default outside); "shadow" true or false, its "shadow_colour" (default black), "shadow_opacity" (default 0.6), "shadow_distance" (default 10) at "shadow_angle" degrees clockwise from the right (default 45, down and right; it stays put as the picture turns) and "shadow_softness" (default 12). The shadow and border land as Normal whatever the blend mode, which is the picture's; opacity fades all. Its effects, done after its correction and before its Transform, in order: "effects" a list (at most 8, the whole list set at once) of {"effect": "blur" (its "radius" in pixels, a Gaussian's deviation, 0 to 250, default 10; "direction" both, horizontal or vertical), "sharpen" ("amount" 0 to 5, default 1; "radius" 0.1 to 50, default 1.5), "vignette" ("amount" -1 darker to 1 lighter, default -0.5; "size" 0 to 1 of the way out it starts, default 0.5; "feather" 0 to 1, default 0.5; "roundness" 0 the frame's shape to 1 a circle, default 0) or "mosaic" ("size" of a cell in pixels, 2 to 500, default 24), "on" true or false (default true)}; sizes in sequence pixels before the Transform scales it. Its mask, after the Transform, moving with the picture: "mask_shape" none, rectangle or ellipse (default none); "mask_centre" [x, y] and "mask_size" [width, height] as shares of the picture (default the middle half); "mask_feather" pixels (default 20); "mask_invert" true or false. Its track matte: "matte_track" a picture track of its sequence, not its own (0 none, the default), whose picture drawn alone keeps it where "matte" says: "alpha" (where it has a picture, the default), "alpha_inverted", "luma" (by its brightness, transparent as black) or "luma_inverted"; a track something takes its matte from is not shown itself, and a sequence has at most four. A picture track as a target takes only "matte_shown": true shows it as well while it is a matte. A sequence as a target takes only "linear": true blends its layers in linear light, false (the default) on the working space's gamma-encoded values, as editors expect. Allowed while playing; a run of them in a preview (BeginTransaction) is one undo step. The reply's result_json is GetCompositing's answer for the first target.

*As a member:* items' Transform, opacity, blend mode and alpha; a clip's own Transform; a sequence's linear blending

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `targets` | repeated `uint64` | 1 | picture items, picture tracks, sequences, or clips |
| `compositing_json` | `string` | 2 | the settings to set, as above |
| `replace` | `bool` | 3 | reset the settings not named to their defaults; {} resets all |
| `label` | `string` | 4 | the undo step's name; empty for "Transform" |
| `key_at` | optional `int64` | 5 | A sequence time (flicks): each picture item among the targets that plays then gets, for every setting named in compositing_json that has keyframes on it (an effect's too), a key there at its new value, in the same undo step. Not given: a setting with keyframes is set under them and plays as they say. |
| `also` | repeated [`SetCompositing`](#setcompositing) | 6 | More targets given other settings in the same undo step (`targets`, `compositing_json`, `replace` and `key_at` of each are read): a pair set by one half on several items, each keeping its own other half. |
| `flip` | `string` | 7 | "horizontal" or "vertical": each picture item among the targets is flipped that way from how it is (mirrored left to right, or turned upside down; again puts it back), with what compositing_json sets. |
| `add_effect` | `string` | 8 | An effect of this kind (GetEffectKinds) put at the end of each picture item's effects, at its defaults. Refused, and nothing changed, when an item has as many effects as it can take. |
| `no_mask` | `bool` | 9 | Each picture item's whole mask taken off: every source of its matte stack, and the one mask's settings back to their defaults. |

### `SetClipAlpha` <a id="setclipalpha"></a>

How clips' alpha elements are read: their shots' own transparency, made lossless beside their pictures at ingest. `read` "straight" (the default), "premultiplied" (their color already multiplied by their alpha) or "ignore" (solid); `invert` "on" or "off" (clear where solid). Either empty leaves it as it is. A subclip follows its clip; an item's own alpha mode (SetCompositing "alpha") applies on top. Clips with no alpha element are refused. One undo step; the reply's result_json is GetClips' "alpha", "alpha_read" and "alpha_invert" for the first clip.

*As a member:* how clips' alpha elements are read: straight, premultiplied, ignored, inverted

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clips whose pictures have alpha elements |
| `read` | `string` | 2 | "straight", "premultiplied", "ignore", or empty |
| `invert` | `string` | 3 | "on", "off", or empty |
| `label` | `string` | 4 | the undo step's name; empty for "alpha" |

### `SetMonitorWaveform` <a id="setmonitorwaveform"></a>

The sound's waveforms over the bottom of a monitor's picture: one lane per sound track of the clip it plays (the source monitor's clip; a sequence shows none so far), each scrolling past a playhead fixed at the middle. Drawn in its window after the picture, never into the canvas, a render or ReadPixels. Kept on this machine for that monitor; MonitorState.waveform_json says how it is.

*As a member:* the sound's waveforms over the bottom of a monitor's picture

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | MONITOR_ACTIVE: the active one |
| `on` | `bool` | 2 | shown (true) or not |
| `seconds` | `double` | 3 | the time across the picture's width, 0.5 to 600; 0 keeps it (8 to begin with) |
| `height` | `double` | 4 | the share of the picture's height the lanes take, 0.1 to 0.6; 0 keeps it (0.3 to begin with) |

### `TakeChanges` <a id="takechanges"></a>

Take changes CompareSequences found between `into` and `from` into `into` (a version of side a, made for it: the sequences compared stay as they were). Changes are named by their key, found again before each is made (every edit moves what follows); a key not found is passed over. Each is made literally, as `from` has it (an edit `from` already made, never refused for sync): what is moved, added, in another's place or trimmed is cut out where it is and spliced in from `from` on its own tracks (keeping its origin, levels and links), a shot taken out is cut out, a slip a slip, a shifted track gets filler put in or taken out, and sound, transitions, off and finishing are `from`'s properties set on the pieces. After, pieces out of sync are flagged (editbrain.out_of_sync) and flags mended are cleared. One undo step. result_json: {"warnings": [...]}.

*As a member:* changes CompareSequences found, made in a version of one side

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `into` | repeated `uint64` | 1 | the result: a sequence, or reels in order |
| `from` | repeated `uint64` | 2 | the side taken from, in the same order |
| `changes` | repeated `string` | 3 | the changes' keys (CompareSequences' "key") |
| `label` | `string` | 4 | the undo step's name; empty for "take changes" |
| `rules` | [`EditRules`](#editrules) | 5 | only trim_hides_markers is read: a take is literal |
| `make_of` | repeated `uint64` | 6 | In place of `into`: the result made first, in the same undo step, a new version of each of these (side a's sequence, or its reels in order), named with the next version number as NewVersion names one, and the changes taken into those. result_json then has "made": their ids, in order. |
| `bin` | `uint64` | 7 | with make_of: the bin each new version is listed in, after the one it was made of; 0: none |

### `Transcribe` <a id="transcribe"></a>

Transcribe media's speech in the background, one file at a time, with whisper in the tools venv (python/transcribe.py; the tools folder is the preference "transcribe.tools", else $EDITBRAIN_TOOLS, else "tools" in the test-media location). Each transcript goes into its library, transcripts/<media id>.json, where word tips, the Transcript panel and cutting by text read it. Progress is in status transcribing. A file with a transcript already is not transcribed again unless `again`: then its transcript is replaced once the new one is made, the fixes made to it (words taken out or typed over) lost. Transcribing also finds who speaks each word (speaker diarization, SpeechBrain in the tools venv): "speakers" and each word's "speaker" in the transcript. With `speakers`, a file with a transcript already has only its speakers found (again), without hearing the words again: its words and fixes kept, the names given to its speakers lost; a file without one is transcribed. The reply's result_json is the jobs, [{"key", "state", "note"}].

*As a member:* transcribe media's speech in the background (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>"; none: every file with sound in the open project's libraries with no transcript yet |
| `again` | `bool` | 2 | transcribe those with a transcript again, their fixes lost |
| `speakers` | `bool` | 3 | find who speaks in those with a transcript, their words and fixes kept |

### `CancelTranscribe` <a id="canceltranscribe"></a>

Stop transcription not finished: these media (all if none). One queued leaves the queue; the one running stops, its old transcript (if any) left as it was.

*As a member:* stop transcription queued or running

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>"; none: all |

### `FindFaces` <a id="findfaces"></a>

Find who is in picture files, in the background, on this machine: python/faces_worker.py in its own venv (scripts/faces_setup.sh; $EDITBRAIN_FACES, else "editbrain/faces" in the data folder) reads two frames a second and describes each face; several files at once (the preference "faces.workers"), none started while the picture moves. A file's faces go into its library, faces/<media id>.json, read once whichever project uses it. Each face is then given one of the open project's people (the view value "editbrain.people" of target 0x7EA000000001: {"people": [{"id", "name", "n", "face": {"media", "i"}, "media": [key], "centroid"}], "next", "given": [key]}): the nearest if alike enough, else a new one, "Person N"; people who come out alike are made one. With no project open the faces wait in the library, and are given a project's people when one that uses the library opens. Sound-only files are left out. A file read already is not read again unless `again`. Progress is in status faces; what is still to read is kept (the preference "faces.waiting") and carried on with when the engine starts again (not by the library worker's engine, --library-only: what it has to do is worked out from the library each time). With neither media nor libraries: the open project's libraries. The reply's result_json is {"queued": n, "libraries": [library]}.

*As a member:* find who is in picture files, in the background (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>" |
| `libraries` | repeated `string` | 2 | library parts by id or folder: every picture file of each not read yet |
| `again` | `bool` | 3 | read those read already again |
| `workers` | optional `uint32` | 4 | Files read at once from now on, 1 to 16, in place of the preference "faces.workers" (the library worker's own count); unset: as the preference says. |

### `CancelFaces` <a id="cancelfaces"></a>

Stop finding faces not finished: these media (all if none). One queued leaves the queue; one being read stops, nothing kept of it. The reply's result_json is {"cancelled": n}.

*As a member:* stop finding faces queued or running

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys; none: all |

### `SetPerson` <a id="setperson"></a>

Name one of the open project's people (FindFaces). Not an edit: no undo step.

*As a member:* name one of the project's people

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `int64` | 1 | the person's id |
| `name` | `string` | 2 | their name; empty leaves it as it is |

### `MergePeople` <a id="mergepeople"></a>

Two of the open project's people are one: `gone`'s faces are `keep`'s, in the people and in every file `gone` was seen in. Not an edit: no undo step.

*As a member:* two of the project's people are one

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keep` | `int64` | 1 | the id of the person who stays |
| `gone` | `int64` | 2 | the id of the person who is taken off the list |

### `EditByMarks` <a id="editbymarks"></a>

Splice-in ("insert"), Overwrite ("overwrite") or Fit to fill ("fit") of the source into the record sequence by their marks: one undo step ("Splice-in", "Overwrite", "Fit to fill") that also clears the record marks (undone, they come back), the record monitor then active at the end of the new material when it has the sequence.

What is cut from is `source` (a clip, or a sequence: its pieces come in as items of their own, never nested), else the source monitor's clip, else its sequence; what is cut into is `sequence`, else the record monitor's. The playheads are the monitors' while they have those loaded (else the start).

Where it goes, from any three marks (flicks), Avid's way: the length is the record in to out when both are set (with all four marks the source out is not used), else the source in to out, in whole frames of the sequence. A source in not set is backtimed from the source out when the record marks give the length, else it is the source playhead; a record in not set is backtimed from the record out, else it is the record playhead. With no out at all it is refused, or (the preference "shell.unmarked_edit" set "playhead") the source runs to its end. `at` (a drop on the timeline) is the record in unless both record marks are set. Fit to fill needs all four marks and a clip: the source's in to out plays over the record's in to out at the speed that fits.

A sync point overwrite ("sync") is placed by the two playheads instead: the source playhead's frame lands on the record playhead's. Each end of what is overwritten is the record mark there, else the source mark there carried across by that sync, else the edit on that side of the record playhead on the tracks whose selectors are on; where the source has not that much, it goes as far as the source does and result_json says "short": true. Refused when nothing says an end, or the source reaches none of it.

Which tracks: each of the source's tracks that is on (the sequence's view value "timeline.source_off" lists those off) goes to the record track it is patched to (the view value "timeline.patch", {source track: record track id, 0 for none}; else where EditSource would put it) if that track's selector is on (the view value "timeline.tracks_off" lists those off) and it is not locked. One patched to a locked track goes to the next track of its kind that is on and not locked; `dropped`, so does one patched to a track whose selector is off. With `track` (a record track dropped on) the source's first track of its kind goes there. A source track with no record track is handled as `unpatched` says, else the preference "shell.unpatched": left out ("leave_out", the default), or tracks added for it ("add").

The first clip into an empty sequence of another size or rate: the sequence is matched to it first (a step of its own) or kept, as `match_first` says, else the preference "shell.match_first_clip".

A source sequence of another frame rate goes only into an empty sequence, which takes the source's rate (and its size, if it has one) first: with no `match_first` stated nothing changes and result_json is {"ask": "match_rate", "source", "sequence" (each format as said), "text", "choices": {"match": label}}; sent again with `match_first` "match" it is matched and cut. Into a sequence with items it is refused, saying both rates.

Where a preference says "ask" and the command states no choice, nothing changes and the reply's result_json says what to ask: {"ask": "unpatched", "tracks": [source track], "text", "choices": {choice: label}} or {"ask": "match_first", "clip", "sequence" (each format as said), "text", "choices"}; the command is sent again with the choice. Otherwise result_json is {"sequence", "source_in", "dur", "at", "end", "tracks", "patch", "unpatched", "matched" (the sequence's new format as said, or null), "source" (EditSource's result)}, and for a fit "speed": [num, den], "source_length" and "record_length".

*As a member:* Splice-in, Overwrite or Fit to fill from the source by the marks

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kind` | `string` | 1 | "insert", "overwrite", "fit" or "sync" |
| `sequence` | `uint64` | 2 | cut into; 0: the record monitor's sequence |
| `source` | `uint64` | 3 | a clip or a sequence cut from; 0: the source monitor's |
| `at` | optional `int64` | 4 | flicks: dropped here, the record in unless both record marks are set |
| `track` | `uint64` | 5 | a record track dropped on; 0: none |
| `dropped` | `bool` | 6 | dragged onto the timeline: it lands on tracks that are on, whatever the patch says |
| `unpatched` | `string` | 7 | "add" or "leave_out"; empty: as the preference says |
| `match_first` | `string` | 8 | "match" or "keep"; empty: as the preference says |

### `RemoveByMarks` <a id="removebymarks"></a>

Lift (a hole left) or Extract (`close`: closed up, what follows moving earlier) of the record marks' range, on the tracks of the sequence whose selectors are on (the view value "timeline.tracks_off" lists those off): one undo step ("Lift" or "Extract") that also clears the record marks, the record monitor then active at the in when it has the sequence. The sync rules keep the other locked tracks in step, or refuse. Refused without both marks, or with no track on. result_json {"sequence", "from", "to", "tracks"}.

*As a member:* Lift or Extract the record marks' range from the selected tracks

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `close` | `bool` | 1 | Extract; else Lift |
| `sequence` | `uint64` | 2 | 0: the record monitor's sequence |

### `Storyboard` <a id="storyboard"></a>

Clips into a sequence one after another, in the order given, each from its in to its out in whole frames of the sequence, the first at `at` (else the record mark in, else the record playhead), through the patch, the selectors and the locks as EditByMarks places them: one undo step that also clears the record marks (unless keep_marks), the record monitor then active at the end when it has the sequence. `unpatched` and `match_first` (for the first clip) as EditByMarks, with the same replies to ask. result_json {"sequence", "at", "end", "clips": how many, "unpatched", "matched"}.

*As a member:* clips cut in one after another

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kind` | `string` | 1 | "insert" or "overwrite" |
| `sequence` | `uint64` | 2 | 0: the record monitor's sequence |
| `clips` | repeated [`StoryboardClip`](#storyboardclip) | 3 | in order |
| `at` | optional `int64` | 4 | flicks |
| `dropped` | `bool` | 5 | dragged onto the timeline: on the tracks that are on, whatever the patch says |
| `unpatched` | `string` | 6 | "add" or "leave_out"; empty: as the preference says |
| `match_first` | `string` | 7 | "match" or "keep"; empty: as the preference says |
| `label` | `string` | 8 | the undo step's name; empty: "Storyboard splice-in of 3 clips" |
| `keep_marks` | `bool` | 9 | the record marks are left as they are |

### `MatchSequence` <a id="matchsequence"></a>

A sequence takes the size (made even) and the rate of a clip's picture, one undo step; the rate only while the sequence is empty (else refused, nothing changed). With `first`, the rule for the first clip into an empty sequence instead: nothing if the clip has no picture, the sequence has items or the formats agree; else matched or kept as `choice` says, else the preference "shell.match_first_clip" ("ask", "match", "keep"); told to ask, nothing changes and result_json is EditByMarks's {"ask": "match_first", ...}. result_json {"matched": the format as said} when matched, else {}.

*As a member:* a sequence takes a clip's size and rate

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `clip` | `uint64` | 2 | the clip whose picture it takes |
| `first` | `bool` | 3 | apply the first-clip rule |
| `choice` | `string` | 4 | with first: "match" or "keep"; empty: as the preference says |

### `NewSequence` <a id="newsequence"></a>

A new sequence, named, with its format and its tracks, put at the end of a bin: one undo step ("New sequence <name>"). Replies with its id in CommandReply.created; result_json {"sequence", "name", "format" (as said), "bin"}. It is loaded in no monitor.

*As a member:* a sequence with its format and tracks, in a bin

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | empty: "Untitled sequence", numbered if a sequence has that name (GetNewSequenceName) |
| `rate_num` | `int64` | 2 | frames a second as rate_num / rate_den |
| `rate_den` | `int64` | 3 | positive |
| `format` | [`SequenceFormat`](#sequenceformat) | 4 | optional: its size, fit and color |
| `tracks` | repeated `string` | 5 | by label, "V1", "A1"...; none: V1, A1 and A2 |
| `bin` | `uint64` | 6 | the bin it goes in; 0: none |

### `TransitionAtCut` <a id="transitionatcut"></a>

A transition on the edit nearest `at` on the tracks of the sequence whose selectors are on (a cut, or an item's start or end with nothing against it; the earlier of two as near), on each of those tracks with an edit there, as one undo step: picture tracks get `kind`, sound tracks a dissolve (none for another kind); or `remove` takes those there off. Its length, alignment and a sound dissolve's curve are the defaults: the preference "transitions.defaults" ({"kind", "align", "picture": length, "sound": length, "curve"}, a length {"seconds": n} or {"frames": n}) over a dissolve centered on the cut, 1 s on picture, 6 frames on sound, equal power (GetTransitionDefaults). result_json {"sequence", "rate", "at", "kind", "picture": rows, "sound": rows}, the rows as SetTransition's.

*As a member:* a transition on the cut nearest a time, with the defaults

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `at` | optional `int64` | 2 | flicks; unset: the record playhead |
| `kind` | `string` | 3 | empty: the default kind |
| `remove` | `bool` | 4 | take the transitions there off |

### `AddSpeedKey` <a id="addspeedkey"></a>

A speed keyframe at `at` on each of the items that plays there, at the speed it plays at there: a speed ramp begun or added to (the item's "speed" keyframes, percent, at clip times). One undo step ("Add a speed keyframe"). Refused on an item played backwards or frozen. result_json {"sequence", "at", "keys": [{"item", "at" (clip time), "percent"}]}.

*As a member:* a speed keyframe: a ramp begun or added to

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `at` | optional `int64` | 2 | flicks, sequence time; unset: the record playhead |
| `items` | repeated `uint64` | 3 | None: the picture at `at` on the top picture track whose selector is on, and the pieces placed with it on the other tracks that are on. |

### `FreezeFrame` <a id="freezeframe"></a>

A freeze frame: the frame of a clip's picture playing at `at`, held, cut in at `at` (on the sequence's frame grid) on its track, over what follows or spliced in. Silent. One undo step ("Freeze frame"). result_json {"sequence", "at", "dur", "source_in", "track", "how", "seconds", "source" (EditSource's result)}.

*As a member:* the picture at a time held, cut in there

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `at` | optional `int64` | 2 | flicks; unset: the record playhead |
| `item` | `uint64` | 3 | the picture item; 0: what plays at `at` on the top picture track whose selector is on |
| `seconds` | optional `double` | 4 | how long; unset: the preference "speed.freeze_hold", else 2 |
| `how` | `string` | 5 | "overwrite" or "insert"; empty: the preference "speed.freeze_how", else "overwrite" |

### `SetKey` <a id="setkey"></a>

A keyframe of one setting (docs/engine.md, Keyframes), added or changed: `setting` of `target` (an item, whose keys are at times in its clip; a track, in its sequence's time; a clip, in its own) given a key at `at`. A key already at that time is changed and keeps how it moves; a new one takes the way of the key before it (a bezier one's as auto; linear with none before). With no `value` the key takes the value the setting has there: where its keys put it, or as it is set when it has none yet (a speed's first key: the speed the item plays at, as AddSpeedKey's, refused on an item played backwards or frozen). One undo step, named `label`. result_json {"target", "setting", "at" (the key's own time), "value", "added" (false: one there was changed), "key" (as kept), "keys": {"<target>": its keys now, as editbrain.keys holds them}}.

*As a member:* a keyframe of a setting at a time, added or changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | "opacity", "level", "effect.0.radius", ... (a name editbrain.keys takes) |
| `at` | `int64` | 3 | flicks: the key's own time, or with sequence_time the sequence's |
| `sequence_time` | `bool` | 4 | `at` is a time of the sequence: an item's key goes where its clip is then, at its speed. Refused when the item is not at that time. |
| `value` | repeated `double` | 5 | one number for each part; none: the value it has there |
| `interp` | `string` | 6 | "linear", "hold", "bezier", "auto", "ease_in" or "ease_out"; empty: as above |
| `slope_in` | repeated `double` | 7 | a bezier key's slope arriving, value a second, one for each part |
| `slope_out` | repeated `double` | 8 | and leaving |
| `label` | `string` | 9 | the undo step's name; empty: "Add keyframe" or "Change keyframe" |
| `also` | repeated [`KeyOf`](#keyof) | 10 | The same key (its time, value and way of moving) on these settings too, the whole one undo step ("Add keyframes" with no label). result_json then has "also": what each of them answered, in order. |

### `MoveKeys` <a id="movekeys"></a>

Keyframes moved: every key named `dt` later, and each move's keys `dv` up (those of its `parts`), kept inside `lo` to `hi`. A key moved onto another of its setting's takes its place. One undo step ("Move keyframes", or `label`); a drag sends it again and again in a preview, each from where the keys were. result_json {"keys": {"<target>": its keys as editbrain.keys holds them}, "moved": [{"target", "setting", "from", "to"}]}.

*As a member:* keyframes moved in time and value

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `moves` | repeated [`KeyMove`](#keymove) | 1 | the keys, by what they are on and their setting |
| `dt` | `int64` | 2 | flicks later (negative: earlier) |
| `label` | `string` | 3 | the undo step's name; empty: "Move keyframes" |

### `DeleteKeys` <a id="deletekeys"></a>

Keyframes taken off: those named, every key of a setting, or all an item, track or clip has. A setting with none left goes back to as it is set. One undo step ("Delete keyframe", "Delete keyframes" for several, or `label`); nothing there to delete changes nothing. result_json {"deleted": how many, "keys": {"<target>": its keys now}}.

*As a member:* keyframes taken off

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keys` | repeated [`KeyPick`](#keypick) | 1 | what to delete |
| `label` | `string` | 2 | the undo step's name |

### `SetKeyInterp` <a id="setkeyinterp"></a>

How keyframes move the value either side of them: "linear", "hold" (the value stays until the next key), "bezier" (smooth, by the key's own slopes: those it moves with now until SetKeyHandle sets them), "auto" (smooth, its slopes from its neighbors), "ease_in" (arrived at slowly) or "ease_out" (left slowly). Any but bezier lets a key's own slopes go. One undo step, named after the way ("Linear", "Hold", "Bezier", "Auto Bezier", "Ease in", "Ease out") or `label`. result_json {"changed": how many, "keys": {"<target>": its keys now}}.

*As a member:* how keyframes move: linear, hold, bezier, auto, ease in, ease out

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keys` | repeated [`KeyPick`](#keypick) | 1 | the keys |
| `interp` | `string` | 2 | the way |
| `label` | `string` | 3 | the undo step's name |

### `SetKeyHandle` <a id="setkeyhandle"></a>

A keyframe's handle: its slope for one part arriving ("in") or leaving ("out") set, both sides alike with `both`. The key becomes a bezier one; its other slopes stay as it moves now. One undo step ("Bezier handle", or `label`); a drag sends it again and again in a preview. result_json {"keys": {"<target>": its keys now}}.

*As a member:* a bezier keyframe's slope, one side or both

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | the setting |
| `at` | `int64` | 3 | the key, by its own time |
| `part` | `uint32` | 4 | which of its numbers (0 the first) |
| `side` | `string` | 5 | "in" or "out" |
| `slope` | `double` | 6 | value a second |
| `both` | `bool` | 7 | the other side the same: a smooth key |
| `label` | `string` | 8 | the undo step's name |

### `ReduceKeys` <a id="reducekeys"></a>

Reduce keyframes: fewer keys, the shape kept. A key goes when the line between its neighbors passes near enough: a level within 0.75 dB at full level, more the quieter it is (6 dB by -60), a pan or a place within 3% of its travel, anything else within 1% of the range its keys cover, and a line as near as 50 ms on a slope counts as on it; then keys nearer than an eighth of a second go where the line without them fits at twice that. `strength` halves ("light") or doubles ("heavy") what is allowed. A kept key stays as it was. One undo step ("Reduce keyframes"); nothing to take away changes nothing. result_json {"before", "after" (how many keys), "strength", "keys": {"<target>": its keys now}}.

*As a member:* fewer keyframes, the shape kept

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `spans` | repeated [`KeySpan`](#keyspan) | 1 | what to reduce |
| `strength` | `string` | 2 | "light", "medium" or "heavy"; empty: the preference "audio.automation_reduce", else "medium" |

### `RecordAutomation` <a id="recordautomation"></a>

Mixer automation recorded (docs/audio-engine.md, Automation): a sound track's level, pan and place written as its own keyframes from a control's moves, by the track's mode (the sequence's view value "editbrain.automation", {"<track id>": "off", "read", "touch", "latch" or "write"}; "read" when absent). A pass is a run of steps: "touch"    controls held, each with its value. While the record monitor plays, a track in Touch, Latch or Write begins to write there; stopped, a track that has keyframes takes one key at the playhead when let go. A control that would not write (its track Off, on Read while playing, or stopped with no keyframes) is left out and named in "refused". "values"   where controls are now, as they move. A control not held writes only on a track in Write while it plays: there, whatever is played over is replaced by the last value given, held or not. "release"  controls let go (none named: every one held). Touch ends its stretch and glides back to the keys in a quarter second; Latch writes on until the pass ends; stopped, the pass is made. "end"      the pass made. While it plays the engine takes each writing control's value at its own record playhead frame by frame, sets the keys so far in a preview (so they are heard and drawn; a key 150 ms ahead of the playhead carries the control's value into what plays next), and makes the pass itself when playback stops: each stretch ended, what was recorded reduced as ReduceKeys does (after averaging over 100 ms), the keys played over replaced, the whole one undo step ("Automation" and the tracks' names). With In and Out marked on the sequence, writing stays between them: a control held before the In begins there, a stretch that reaches the Out ends there. With `at` given the times are the client's (a script recording with nothing playing): each step happens at that time, and "end" makes the pass. result_json: GetAutomation's answer, and "refused": [{"track", "setting", "why"}], "outside": "before_in" or "past_out" when the time is not between the marks (else null).

*As a member:* a step of a mixer automation pass: a control held, moved, let go

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `step` | `string` | 2 | "touch", "values", "release" or "end" |
| `controls` | repeated [`AutomationControl`](#automationcontrol) | 3 | the controls the step is about |
| `at` | optional `int64` | 4 | flicks, sequence time; unset: the record playhead |

### `FixWords` <a id="fixwords"></a>

Fix words of transcripts: taken out (noise, or words never said), typed over (what the transcriber heard is kept, to bring back), brought back, said to be suspect or not, or given to a speaker. A word taken out or typed over is no longer suspect unless the fix says so. A fix is kept in the take's transcript in its library, so every project using the take sees it. All of a command's words are one step of the fixes' own undo (UndoWordFix; GetWordFixes lists the steps), apart from any project's; it cannot be part of a transaction. The files are written on a thread of the engine's and the command answered when they are, the transcripts indexed again for SearchWords. Refused whole ("it has no transcript", a word or speaker not there), nothing changed. result_json {"label": the step's name, null when nothing was to change, "words": how many changed}.

*As a member:* a transcript's words taken out, typed over, brought back

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `words` | repeated [`WordFix`](#wordfix) | 1 | the fixes, in any number of transcripts |
| `label` | `string` | 2 | the undo step's name; empty: "Fix N words" |

### `MarkSuspectWords` <a id="marksuspectwords"></a>

Find the words likely not speech and point them out (each word's "suspect" says why): ones the transcriber was unsure of (under 35%), ones in a stretch 30 dB under the clip's loud speech or never over -60 dB (words made up where nothing was said), and runs said over and over (one word five times, a phrase of up to four words three times). Words taken out or typed over are left alone. Of the transcripts of `media`, or of the words a clip or a sequence shows (GetWords: only those are marked). One step of the fixes' undo, "Find suspect words"; answered as FixWords is. result_json {"label" (null: none found, or dry_run), "words": [{"media", "index", "why"}]}.

*As a member:* the words likely not speech found, and pointed out

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys: every word of their transcripts, or |
| `clip` | `uint64` | 2 | the words a clip shows, or |
| `sequence` | `uint64` | 3 | those a sequence shows |
| `dry_run` | `bool` | 4 | found and answered only: nothing is marked |

### `SetWordSpeaker` <a id="setwordspeaker"></a>

Say who speaks words, where the transcriber got it wrong: all by the speaker called `name` (case aside) in each word's transcript, one added there if it has none of that name. One step of the fixes' undo, "Spoken by <name>"; answered as FixWords is. result_json {"label", "words": how many, "name"}.

*As a member:* who speaks a transcript's words

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `words` | repeated [`WordRef`](#wordref) | 1 | the words |
| `name` | `string` | 2 | the speaker's name; required |

### `RenameSpeaker` <a id="renamespeaker"></a>

Name a speaker of a transcript (they come as Speaker 1, Speaker 2…, per file): kept in the take's transcript, so every project using it has the name. One step of the fixes' undo, "Rename <old> to <name>" (none when it is the name already); answered as FixWords is. Refused without a name, or with no such speaker. result_json {"label", "was": the name before, "name"}.

*As a member:* a transcript's speaker named

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | the media key |
| `index` | `int32` | 2 | the speaker, numbered among the transcript's speakers |
| `name` | `string` | 3 | the name; required |

### `UndoWordFix` <a id="undowordfix"></a>

Undo the last transcript fix (FixWords, MarkSuspectWords, SetWordSpeaker, RenameSpeaker, NameSpeakersFromScript by any client, in any transcript), or redo the one last undone. The steps are kept while the engine runs; a new fix forgets those undone. Answered as FixWords is. result_json {"label": the step's name, null when there was none}.

*As a member:* the last transcript fix undone, or redone

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `redo` | `bool` | 1 | redo the fix last undone |

### `NameSpeakersFromScript` <a id="namespeakersfromscript"></a>

The speakers of takes lined up with the script named as the script has them, in the takes' transcripts. Every word of a line a take says is spoken by that line's character. A voice not named yet ("Speaker 2"), or named by the script before, takes the name of the character most of its lined-up words belong to, and its words of no line (an aside, a slate) stay with it; two voices that come to one character become one speaker. Where one voice was heard for two characters, each line's words go to its own character, so the two come apart. A word whose speaker was said by hand (SetWordSpeaker, FixWords), and the name of a voice named by hand (RenameSpeaker, NameVoice), are never changed. A take not lined up as it now is, or whose transcript is away, is left out. One step of the fixes' undo for all of it, "Name speakers from the script" (none when nothing was to change); answered as FixWords is. The engine does this by itself for each take as it is lined up and whenever its speakers change, unless the preference transcript.speakers_from_script is false; its own naming is no undo step. result_json {"label", "takes": [{"media", "words": how many changed speaker, "named": the speakers named or added}], "words"}.

*As a member:* takes' speakers named as the script has them

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key; empty: every scene of the script |
| `clips` | repeated `uint64` | 2 | these takes of it; none: all of them |
| `dry_run` | `bool` | 3 | only what would change |

### `RemovePauses` <a id="removepauses"></a>

Take pauses out of a sequence, as by hand one after another: for each, in at the padded end of the word before and out at the padded start of the word after (as GetWords marks round a word: the preferences transcript.pad_in and transcript.pad_out), then Lift (a hole left) or with `close` a cut that closes it, on the tracks whose selectors are on; from the last back, so the earlier ones stay where they are. One undo step, "Lift pauses" or "Delete pauses", that also clears the sequence's marks. The pauses are GetPauses': each named by the word it comes before. Refused with no pause as long as `least`, when the padding fills them all, or with no track on. result_json {"sequence", "pauses": how many were taken out, "flicks": their length together, "spans": [[from, to]], "tracks"}.

*As a member:* the pauses between a sequence's words lifted or cut out

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `rows` | repeated `int32` | 2 | the pauses, each by the word it comes before (GetWords' rows); none: every pause |
| `close` | `bool` | 3 | closed up, what follows moving earlier; else a hole is left |
| `least` | optional `int64` | 4 | flicks: with no rows, the pauses at least this long; unset: 0.4 s |

### `LoadScript` <a id="loadscript"></a>

The project's script (the Page's) read from a file or from pasted text, and kept in the project: an object of kind "editbrain.script" with its scenes as read ("editbrain.script_scenes": {"title", "kind": "fountain" | "fdx" | "pdf" | "text", "scenes": [{"number", "heading", "pages", "lines": [{"kind": "heading" | "action" | "character" | "dialogue" | "parenthetical" | "transition" | "note", "text", "page", "who" (who says a dialogue or parenthetical line), "dual"}]}]}), the file itself ("editbrain.script_file", a file of the project) and where it came from ("editbrain.script_source": {"name", "kind"}). A file is read by what it is: Fountain (.fountain, .spmd), Final Draft (.fdx), a PDF laid out as a screenplay (its words by poppler's pdftotext where installed, else by the Qt worker python/pdf_words.py; a scanned page from its picture by tesseract where installed), or text (.txt, and pasted text: laid out with spaces as a script is, else Fountain). Over a script already there it is a new draft ("New draft of the script": the scenes are the file's) or more of it ("Add to the script": the file's scenes added, a scene of a number already there taking that scene's place, each scene keeping the file it came from in "from"): more of it when the script has numbered scenes the file has not, or as `how` says. Each scene keeps its takes either way. One undo step ("Load the script" the first time). The file is read on a thread of its own and the command answered when the script is in; it is no part of a transaction. result_json {"script": its id, "title", "kind", "scenes": how many were read, "total": how many the script has now, "added": whether they were added, "scanned": pages read from their pictures, "label": the undo step}; with dry_run {"read": the script as read} and nothing changes. Refused, saying why, when it cannot be read or no script is found in it.

*As a member:* the project's script read from a file or pasted text

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the file, or |
| `text` | `string` | 2 | pasted or typed text |
| `how` | `string` | 3 | over a script already there: "add" or "replace"; empty: as the scenes' numbers say |
| `dry_run` | `bool` | 4 | only read: nothing is kept |
| `pdf_tool` | `string` | 5 | what reads a PDF's words: "poppler" or "qt"; empty: poppler's pdftotext where installed, else Qt |
| `no_ocr` | `bool` | 6 | a PDF's scanned pages are not read from their pictures |

### `AddSceneTakes` <a id="addscenetakes"></a>

Clips made a scene's takes (the Page's): added to the scene's bin, a bin never shown as one ("editbrain.scene_of" names the script, "editbrain.scene" the scene), made the first time and kept by the script ("editbrain.scene_bins": {scene: bin}). A scene is named by its number, else "#n", the nth scene (GetScript's "key"). Those its takes already, and anything not a clip or a multicam clip, are left out. One undo step ("Add 2 takes to scene 36"); none when nothing is added. The takes added are lined up by the engine at once, in the background, as LineUpTakes would (status line_up). result_json {"added": [clip ids], "refused": [{"clip", "why"}], "bin"}.

*As a member:* clips made a scene's takes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `clips` | repeated `uint64` | 2 | the clips |

### `RemoveSceneTakes` <a id="removescenetakes"></a>

Takes taken off a scene: one undo step ("Remove 1 take from scene 36"); the clips themselves, and their bins, are untouched. result_json {"removed": [clip ids]}.

*As a member:* takes taken off a scene

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `clips` | repeated `uint64` | 2 | the takes |

### `LineUpTakes` <a id="lineuptakes"></a>

A scene's takes lined up with its lines, in the background: each take's words (its transcript's, GetWords') matched to the scene's dialogue and split into passes where it goes back over the page; GetSceneTakes reads them back, status says how far it has got (line_up), CancelLineUp stops it. What is worked out is kept with the scene (a view value of its bin, "page.passes": {clip: {"sig", "passes"}}; no undo step) and made again only when the take's words or the scene's dialogue change, or with `again`. A take with no transcript is left out. The engine does this by itself whenever what a line-up is made from changes (takes added, a take's transcript made, fixed or come from elsewhere, a new draft of the script, an undo or redo, the project opened after a better way of lining up), so it is asked only to line takes up again afresh (`again`) or to take up at once what a cancel left. result_json {"scene", "takes": how many are being lined up}.

*As a member:* a scene's takes lined up with its lines, in the background

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `clips` | repeated `uint64` | 2 | these takes; none: all of the scene's |
| `again` | `bool` | 3 | those lined up already too |

### `CancelLineUp` <a id="cancellineup"></a>

Stop lining takes up, the run going or about to start: what was done stays, those not yet worked out are left, and the engine does not take them up by itself until something that scene's line-up is made from changes again (LineUpTakes takes them up at once). result_json {"cancelled": how many takes were left}.

*As a member:* lining up stopped

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | this scene's; empty: every scene's |

### `SetPassNote` <a id="setpassnote"></a>

A note on a pass of a take ("false start", "good from Jane's line 2"), kept with the scene ("editbrain.pass_notes" of its bin: {clip: {pass number: note}}): one undo step. An empty note takes it off.

*As a member:* a note on a pass of a take

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `clip` | `uint64` | 2 | the take |
| `pass` | `uint32` | 3 | the pass, from 1 |
| `note` | `string` | 4 | empty: no note |

### `AddSelection` <a id="addselection"></a>

Lines of a take's pass made a selection: from line `first_line` to `last_line` (the scene's line numbers, as GetScript lists them) as the pass says them, from the first of their words to the last. Kept with the scene, in order (a view value of its bin, "page.selections": [{"clip", "name", "n": the pass, "a", "b": the lines, "first", "last": the take's words, GetWords' rows}]; no undo step). Refused when the take is not lined up or says none of those lines. result_json {"selection", "index"}.

*As a member:* lines of a take's pass made a selection

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `clip` | `uint64` | 2 | the take |
| `pass` | optional `uint32` | 3 | the pass, from 1; unset: the one that says most of the lines |
| `first_line` | `uint32` | 4 | the first line |
| `last_line` | `uint32` | 5 | the last line |
| `add` | `bool` | 6 | added to the list; else it becomes the list |

### `ChangeSelection` <a id="changeselection"></a>

A selection trimmed to other words of its take, or taken off the list. result_json {"selections": the list now}.

*As a member:* a selection trimmed to other words, or taken off the list

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `index` | `uint32` | 2 | its place in the list, from 0 |
| `first` | optional `uint32` | 3 | its first word (GetWords' row), never after its last |
| `last` | optional `uint32` | 4 | its last word, never before its first |
| `remove` | `bool` | 5 | taken off the list |

### `SpliceSelections` <a id="spliceselections"></a>

Every selection of a scene, in order, spliced into a sequence end to end, each from the padded in of its first word to the padded out of its last (as GetWords marks round words), through the patch, the selectors and the locks as Storyboard places clips: one undo step ("Splice in 3 selections"), the record marks left as they are, the record monitor then at the end. `unpatched` and `match_first` as EditByMarks, with the same replies to ask. result_json as Storyboard's.

*As a member:* a scene's selections spliced into a sequence, end to end

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `sequence` | `uint64` | 2 | 0: the record monitor's sequence |
| `at` | optional `int64` | 3 | flicks; unset: the record playhead, or with `index` the sequence's mark in when it has one (the record marks are then cleared with the edit, as EditByMarks clears them) |
| `unpatched` | `string` | 4 | "add" or "leave_out"; empty: as the preference says |
| `match_first` | `string` | 5 | "match" or "keep"; empty: as the preference says |
| `index` | optional `uint32` | 6 | only this one of the scene's selections, by its place in the list from 0 ("Splice in 1 selection") |
| `kind` | `string` | 7 | "insert" (when empty) or "overwrite" ("Overwrite 2 selections") |
| `show` | `bool` | 8 | With `index`: the selection's take is loaded in the source monitor first, marked round the selection and parked on its in, so the person sees what was cut in. |

### `SetCharacter` <a id="setcharacter"></a>

What the Characters panel keeps with the open project's people (FindFaces; SetPerson names one): each of `ids` given an actor, or marked Not a character (left out of every shot and search, and of GetCharacters unless it asks for everyone) or a character again. What is not given is left as it is. Refused when one of them is not a person. Not an edit: no undo step. result_json {"changed": how many people}.

*As a member:* a character's actor, or Not a character

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ids` | repeated `int64` | 1 | the people's ids |
| `actor` | optional `string` | 2 | who plays them; empty for no one |
| `hidden` | optional `bool` | 3 | Not a character |
| `fewer_takes` | optional `uint32` | 4 | In place of ids: every character seen in fewer than this many takes (the quick way down to the main cast, who are in many takes where crew and extras are in a few). |
| `only` | `bool` | 5 | With hidden false: the main cast kept. These are characters, and every other character is marked Not a character. |
| `dry_run` | `bool` | 6 | nothing is kept: only how many would change |
| `name` | optional `string` | 7 | With one id: the person's name too (as SetPerson names them), in the same change. |
| `rule_share` | optional `double` | 8 | By themselves, in place of everything above: the project's rule for who is a character and who an occasional face (a bit player, crew caught in a shot). A character is seen at least rule_share percent as often as the most seen person (0 to 100; 5 unless set), and in at least rule_takes takes (1 or more; 5 unless set; counted once twice that many takes have been read for faces: before then how often decides alone). Someone named, or marked a character (hidden false), is one whatever the rule says; someone marked Not a character is not. An occasional face is left out of every list, shot and search. Kept with the project's people, the same for everyone in it. The answer has "characters" and "were" (how many there are with the rule and were before it) and "rule" as GetCharacters gives it; with dry_run nothing is kept. |
| `rule_takes` | optional `uint32` | 9 | the takes of the rule above |

### `FixShot` <a id="fixshot"></a>

A stretch of a take said by hand to be another kind of shot than its faces say: kept with the open project's people ("fixed": {media: [[from, to, shot]]}) and never overwritten by a later FindFaces; FindShots, GetTakeShots and the rest read the stretch as said. A size said in place of a size said before for that stretch, how many in place of how many. Not an edit: no undo step.

*As a member:* a stretch of a take said by hand to be a kind of shot

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | the take's picture file, a media key |
| `from` | `double` | 2 | the stretch's start, seconds into the file, as GetTakeShots gives it (within a quarter second) |
| `to` | `double` | 3 | its end |
| `shot` | `string` | 4 | a size ("ecu", "cu", "mcu", "medium", "wide") or how many ("single", "two", "three", "group", "none") |

### `MakePersonPicture` <a id="makepersonpicture"></a>

A person's bigger picture made, on a thread of its own, and kept in this machine's cache (made again whenever wanted): of the faces found as theirs in up to 24 of their takes, the clear ones nearest a close-up are tried (the best of each of up to 6 takes), each cut from its frame with ffmpeg, head and a little round it, 256 pixels a side, and the best lit kept (sharp, neither nearly all dark nor all bright). GetPersonPicture reads it. Answered when it is made: result_json {"made": whether one could be (false: none of their takes' faces or files is there)}.

*As a member:* a person's bigger picture, cut from a frame

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `int64` | 1 | the person's id |

### `NameVoice` <a id="namevoice"></a>

A character's voice named: in each take where an unnamed speaker ("Speaker 2") talks mostly (70% of it or more) while the character alone is in the shot, that speaker is named as the character is (RenameSpeaker: kept in the take's transcript, a step of the transcript fixes' undo each). Worked out on a thread of its own from the faces found and the transcripts; answered when the transcripts are written. A person still called "Person N" names no voice. result_json {"takes": [[media key, speaker index]], "named": how many were named}.

*As a member:* a character's voice named in the takes' transcripts

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `int64` | 1 | the character's id |
| `dry_run` | `bool` | 2 | only which takes' speakers would be named |

### `KeepShotsAsBin` <a id="keepshotsasbin"></a>

Takes FindShots found kept as an ordinary bin: each whole take with its marks round its first match and a cyan marker at every match not marked already (the first too, so it is easy to get back to), named by what matched ("Jane · Close-up · 0:12 for 28 s"). One undo step ("Keep <name> as a bin"); replies with the bin's id.

*As a member:* takes FindShots found kept as a bin, marked round what matched

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the bin's name; empty: "Found" |
| `takes` | repeated [`FoundTake`](#foundtake) | 2 | the takes, as FindShots answered them |

### `CutReadings` <a id="cutreadings"></a>

Readings FindReadings found cut in stacked on tracks of their own above the cut, the first lowest: picture tracks above, sound tracks after, the cut untouched. A track with nothing on it, not locked and above every track of its kind with something where the reading goes, is used before a new one is made. Each is lined up with the cut's reading of the marked words by its sound (the whole line's loudness compared every 2 ms, a little either side, moved up to 0.6 s from where its words put it; with no clear match, or `waveforms` false, by its first word), runs from `head` frames before its first word to `tail` frames after its last (less where the take or the sequence starts too soon, or the take ends), the sound placed to the sample, its picture moved with it to the nearest frame. A reading plays the tracks of its take that the cut uses of the marked take there. The sound is read and compared on a thread of its own; answered when the readings are in. One undo step ("Cut 2 performances in, stacked"). result_json {"placed": [{"name", "tracks": the tracks it went on, "by": "waveform" or "words", "match": how well its sound matched, 0 to 1, "slip": flicks its sound was moved later from where its words put it, "head", "tail": frames}]}. With `dry_run` nothing is cut in: the same answer, without tracks, says where each reading's sound would put it.

*As a member:* readings FindReadings found cut in stacked, lined up by their sound

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `readings` | repeated [`CutReading`](#cutreading) | 2 | the readings chosen, the best first |
| `what` | `string` | 3 | "both" (when empty), "picture" or "sound" |
| `waveforms` | optional `bool` | 4 | lined up by their sound (unset: yes); false: by their first word |
| `head` | optional `uint32` | 5 | frames before the first word; unset: 3 |
| `tail` | optional `uint32` | 6 | frames after the last word; unset: 3 |
| `marked_json` | `string` | 7 | The marked words as FindReadings answered them ("marked"), so readings found before the marks moved are still placed against the words they were found for; empty: the words between the sequence's marks now. |
| `dry_run` | `bool` | 8 | only how each reading lines up |

### `NameScene` <a id="namescene"></a>

Scenes in a cut (GetScenes says how a sequence's pieces group into scenes). Grouping by hand is kept in the sequence's properties `editbrain.scenes` ({item id: scene name}) and `editbrain.scenes_kept` ([item ids] kept out of the scene around them).

Pieces of the lowest picture track given a scene by hand: one undo step ("Group as scene <name>"; with `scene`, "Rename scene <its name>"). With an empty name they go back to the scene their takes' slates say (none, without a slate) and are no longer kept out of the scene around them ("Back to the slates").

*As a member:* pieces of a cut given a scene by hand, or back to their slates

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `items` | repeated `uint64` | 2 | the pieces (item ids), when `scene` is empty |
| `scene` | `string` | 3 | a scene's key (GetScenes): all its pieces |
| `name` | `string` | 4 | the scene's name; empty: back to what the slates say |

### `JoinScenes` <a id="joinscenes"></a>

Scenes of a cut made one, with every picture piece between them: named for the first ("A20–B20" for scenes named alike, letters before one number). A piece in no scene named with a scene beside it becomes part of that scene. One undo step ("Join scenes <a> and <b>", or "Join with scene <a>").

*As a member:* scenes side by side in a cut made one

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `scenes` | repeated `string` | 2 | the scenes' keys (GetScenes) |
| `items` | repeated `uint64` | 3 | pieces (item ids) joined in: each with its scene, if it is in one |

### `SplitScene` <a id="splitscene"></a>

A scene split at one of its pieces: a new scene from that piece to the scene's end, named after it ("12 (2)"). One undo step ("Split scene <name>"). Refused at the scene's first piece.

*As a member:* a scene split at one of its pieces

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `item` | `uint64` | 2 | the piece (item id) the new scene starts at |

### `KeepSceneShots` <a id="keepsceneshots"></a>

The shots of another scene that a scene took in (GetScenes' "borrowed") kept as their own scene: one undo step ("Keep as their own scene"). Refused when it took none in.

*As a member:* the shots a scene took in kept as their own scene

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `scene` | `string` | 2 | the scene's key (GetScenes) |

### `MoveScene` <a id="movescene"></a>

A scene (or a run of pieces in no scene) moved to another place in the cut, as a block: its takes with everything under them on every picture and sound track that is not locked, its overlapping sound and picture (lead-ins and run-outs) with it; the other units close up and make room. One undo step ("Move scene <name>", or "Move pieces"). An overlap that lands on something has no room: unless every such one has an answer, nothing changes and result_json is {"moved": false, "ask": [each overlap as GetScenes' plan gives it, the clashes]}; else {"moved": true, "label", "unit" (its place among the units now)}. Refused when that is where it is.

With `cut_through` the scene (named by `scene`) is cut out whole instead: an edit is added at its first and last picture cut on every track with something across it, and everything between is moved to `at`, a time in the cut as it is outside the scene, the rest closing up and making room. One undo step ("Move scene <name>"). Sound that ran over those cuts (a split edit) is cut there too, and result_json says which: {"moved": true, "label", "by" (how far it moved), "cut": [{"track", "label", "item", "edge" ("in": it led the scene's first picture; "out": it ran past its last), "by" (how far it ran over), "at" (where it was cut), "now" (where its cut part meets the cut now)}], "sounds" (what follows, as asked or as the preference `flow.scene_sounds` says: "ask", "point" or "extend")}; with "extend" they are let run over again at once (RunSoundsOver, an undo step of its own) and "ran_over" is its answer (with "refused", why, if that could not be done: the scene is moved all the same).

*As a member:* a scene moved in the cut as a block, with everything under it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `unit` | optional `uint32` | 2 | the unit moved, by its place in GetScenes' units |
| `scene` | `string` | 3 | or the scene's key |
| `to` | `uint32` | 4 | its place among the other units, 0 first |
| `answers` | repeated [`SceneAnswer`](#sceneanswer) | 5 | where the overlaps with no room go |
| `cut_through` | `bool` | 6 | cut out whole and moved to `at` (above) |
| `at` | optional `int64` | 7 | with cut_through: where it goes, flicks in the cut as it is |
| `sounds` | `string` | 8 | with cut_through: "ask", "point" or "extend"; empty: as the preference says |

### `MakeSuperTrack` <a id="makesupertrack"></a>

Super tracks (docs/super-tracks.md): two or more of a sequence's tracks kept together and, collapsed, shown as one lane whose edits are made to every one of them. The sequence keeps them in its property `editbrain.super_tracks` ([{"id", "name", "tracks"}]); which are collapsed is each person's view (`timeline.super_collapsed`). GetSuperTracks reads them.

A super track made of `tracks` (two or more, picture and sound alike; with none named, the tracks whose selectors are on): each leaves the super track it was in, and one left with a single track is dissolved. One undo step. It is collapsed for the asker unless `collapsed` is false. Replies with its id; result_json {"id", "tracks", "off" (the selectors off now: a lane's go together), "label"}. With `by_kind` the tracks are grouped by what they are instead: Picture (every picture track), Music (sound tracks named Music, MX or Score) and Dialogue (the other sound tracks), those of two or more, one undo step ("Group the tracks"), none collapsed; result_json {"made": [{"id", "name", "tracks"}], "label"}.

*As a member:* tracks of a sequence kept together as a super track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `tracks` | repeated `uint64` | 2 | track ids; empty: those whose selectors are on |
| `name` | `string` | 3 | its name; empty: it is called by its tracks' names |
| `by_kind` | `bool` | 4 | Picture, Dialogue and Music made of the tracks there are |
| `collapsed` | optional `bool` | 5 | false: left expanded |

### `DissolveSuperTrack` <a id="dissolvesupertrack"></a>

A super track dissolved: its tracks are ordinary tracks again, everything on them as it was. One undo step. Named by its id, by one of its tracks, or with neither the super track of the top track whose selector is on.

*As a member:* a super track's tracks ordinary tracks again

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `track` | `uint64` | 2 | a track of it |
| `group` | `uint64` | 3 | or its id |

### `NameSuperTrack` <a id="namesupertrack"></a>

A super track named; an empty name shows its tracks' own. One undo step.

*As a member:* a super track named

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `track` | `uint64` | 2 | a track of it |
| `group` | `uint64` | 3 | or its id |
| `name` | `string` | 4 | its name |

### `CollapseSuperTrack` <a id="collapsesupertrack"></a>

A super track collapsed into one lane, or expanded into its tracks: the asker's view of the sequence, not an undo step. Collapsed, its tracks' selectors are made as its top track's is. result_json {"id", "collapsed", "off" (the selectors off now)}.

*As a member:* a super track collapsed into one lane, or expanded

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `track` | `uint64` | 2 | a track of it |
| `group` | `uint64` | 3 | or its id |
| `collapsed` | optional `bool` | 4 | not given: the other of what it is |

### `SetTrackSelector` <a id="settrackselector"></a>

A track's selector turned on or off (the sequence's view value `timeline.tracks_off`): the tracks edits by the marks go to. The selectors of a collapsed super track go together, as its top track's goes. result_json {"off" (the selectors off now), "tracks" (those turned)}.

*As a member:* a track's selector on or off, its lane's with it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the track's |
| `track` | `uint64` | 2 | the track |
| `on` | optional `bool` | 3 | not given: the other of what it is |

### `TryReading` <a id="tryreading"></a>

A reading FindReadings found put in the cut in place of the cut's own reading of the marked words, as a preview (BeginTransaction with preview: the record monitor plays it, Commit keeps it as one undo step "Try <take>", Abort drops it): the cut's own stretch, mark in to mark out, is taken out of every picture and sound track that is not locked and room as long as the reading opened there, so the cut ripples by the change; the reading is cut over that room onto the tracks the cut's reading used, picture, sound or both, lined up with it by its sound as CutReadings lines one up (its picture on a frame). Sent again while its preview is open, the preview is begun again and the reading put in anew: `start_later` and `end_later` move its start and its end, and `slip`, as answered before, saves comparing the sound again. A reading that would be shorter than a frame, or start before its take does, changes nothing ("tried" false). Answered once the reading's sound is compared; result_json {"tried", "name", "at" (where it is in the cut), "dur", "source_in", "slip", "match", "change" (how much longer the cut is for it, flicks), "label"}.

*As a member:* a reading put in the cut in place of the cut's own, as a preview

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `reading` | [`CutReading`](#cutreading) | 2 | the reading, as FindReadings answered it |
| `what` | `string` | 3 | "both" (when empty), "picture" or "sound" |
| `marked_json` | `string` | 4 | the marked words as FindReadings answered them; empty: those between the marks now |
| `waveforms` | optional `bool` | 5 | lined up by its sound (unset: yes); false: by its first word |
| `slip` | optional `int64` | 6 | how far its sound was moved to line up, as answered before: not compared again |
| `start_later` | `int32` | 7 | frames its start is moved later (earlier if negative) |
| `end_later` | `int32` | 8 | frames its end is moved later |

### `LayOutShots` <a id="layoutshots"></a>

Takes FindShots found laid out to look through: a new sequence of the first take's size and rate (tracks V1, A1 and A2, at the end of `bin`), the takes cut into it end to end, each from its first match's start to its end and left marked there (a take with no match: by its own marks). One undo step ("Lay out <name> in a sequence"); replies with the sequence's id, result_json {"sequence", "name", "format", "rate", "bin", "clips", "end" (where the last ends), "label"}. A source track with no record track is asked about as Storyboard asks ("ask": "unpatched"), nothing changed.

*As a member:* takes FindShots found cut end to end into a new sequence

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the sequence's name; empty: "Untitled sequence" |
| `takes` | repeated [`FoundTake`](#foundtake) | 2 | the takes, in order, as FindShots answered them |
| `bin` | `uint64` | 3 | the bin the sequence goes in; 0: none |
| `unpatched` | `string` | 4 | "add" or "leave_out"; empty: as the preference says |

### `RunSoundsOver` <a id="runsoundsover"></a>

Sounds that a scene's move cut at its edges (MoveScene with cut_through, its "cut") let run over again: each extended back over the cut by as much as it ran before, onto the scene now beside it, where its track has nothing there. One undo step ("Let them run over again"). result_json {"extended": [the tracks' labels], "kept": [those with no room, left cut]}.

*As a member:* sounds a scene's move cut at its edges extended back over the cut

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `sounds` | repeated [`CutSound`](#cutsound) | 2 | the sounds, as MoveScene answered them |

### `SyncPairs` <a id="syncpairs"></a>

Sound put to picture for chosen clips (docs/sync-multicam-spec.md, "Sync and Multicam on chosen clips"): the clips with picture and the clips of sound alone among `clips` are told apart by their tracks, each picture clip is paired with the sound clip that runs with it for longest, and each pair is made a synced clip beside the picture's (MakeSyncedClip), all one undo step. `how` "sound": every clip is matched to the others by its sound first (as SolveSync with "all", and "locks" and "place" false; on a thread of its own, answered when it is done; one at a time). "timecode": by when each clip starts as the sync report (IngestCheck) says it, a picture's timecode read as the time of day it shows, a sound file's by its time reference, and its length (a clip with neither pairs with nothing); the clips are looked at on that thread too. "marks": two clips, one with picture and one without, lined up by each one's mark in. Refused, nothing made, when there is no clip with picture or none of sound alone, and when no pair runs together. Replies with the first synced clip's id; result_json {"made": [the synced clips' ids], "names": [their names], "left": [the name of each picture clip no sound was found for]}.

*As a member:* sound put to picture for chosen clips: each picture clip and the sound clip that runs with it a synced clip

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the chosen clips, in the order chosen |
| `how` | `string` | 2 | "sound" (empty: the same), "timecode" or "marks" |
| `label` | `string` | 3 | the undo step's name; empty for "Sync by waveform", "Sync by timecode" or MakeSyncedClip's own |
| `check` | `bool` | 4 | Nothing matched or made: answered at once, refused as the command would be before any sound is read (what is chosen can't be paired). For a client that asks first and then waits for the matching. |

### `MakeMulticam` <a id="makemulticam"></a>

A multicam clip of chosen clips (AddMulticam with the angles worked out): each clip an angle of its own, those with picture first in the order given and those of sound alone after, each angle named for its clip (a name used already gets " 2", " 3"), the multicam named for what the picture clips' names start with alike (three letters or more, else the first's) and " (mc)". `how` "sound": lined up by their sound (as AddMulticam's line_up: on a thread of its own, answered when it is done); "timecode", "in", "out": as AddMulticam's TIMECODE, IN_POINTS and OUT_POINTS. Fewer than two clips, or none with picture, is refused. One undo step. Replies with the multicam's id; result_json {"name", "angles": [their names, in order]}.

*As a member:* a multicam clip of chosen clips, each an angle, named and ordered by the engine

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the chosen clips, in the order chosen; one named twice is taken once |
| `how` | `string` | 2 | "sound" (empty: the same), "timecode", "in" or "out" |
| `name` | `string` | 3 | the multicam's; empty for the one worked out |
| `label` | `string` | 4 | the undo step's name; empty for "Multicam by waveform", "by timecode", "by in marks", "by out marks" |
| `check` | `bool` | 5 | nothing matched or made: answered at once, refused as the command would be before any sound is read |

### `MatchFrame` <a id="matchframe"></a>

Match frame: the clip under the active monitor's playhead (GetPlaying: on the topmost track whose selector is on) loaded in the source monitor at the frame that plays there, marked in at it (its mark out kept, unless before it), the source monitor made active; a multicam piece: the clip of the angle it plays. From the source monitor on a subclip: the clip it was made from, at the same frame. Refused with nothing under the playhead, and on a clip that is no subclip. result_json {"clip", "time", "frame"}.

*As a member:* the clip under the active monitor's playhead loaded in the source monitor at that frame

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | A sequence item to match in place of the one under the active monitor's playhead (a card of the cut's): the clip it plays at `at`. |
| `at` | optional `int64` | 2 | with `item`: the sequence time (flicks); not given: the item's start |

### `ReverseMatchFrame` <a id="reversematchframe"></a>

Reverse match frame: the source monitor's frame found in the record monitor's sequence, on the tracks whose selectors are on; the record monitor is made active and its playhead put at the next place the frame plays after the playhead (round to the first), so sent again it goes on to the next. A subclip's frame is found wherever its clip plays it; a multicam piece plays its angle's clip. Refused when it plays nowhere there. result_json {"frame" (where the playhead went), "frames" (every place)}.

No fields.

### `PinToPlane` <a id="pintoplane"></a>

A picture pinned to a tracked plane (docs/tracking-particles-spec.md): the item's corners ("corners" keyframes, eight numbers a key) set to the plane's on every frame the plane is tracked that the item plays, in place of any it had, one undo step. `track` is a track.plane on the clip of the shot under `item`: the highest picture item below it that plays a file, where the two overlap. Refused when the plane is not tracked over the item's frames. result_json {"item", "keys" (how many frames)}.

*As a member:* a picture's corners keyframed onto a tracked plane

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the plane: a track.plane annotation on the shot's clip |
| `item` | `uint64` | 2 | The picture to pin; 0: the item on the picture track above the record monitor's shot (GetShot) at the playhead, the nearest track first. |
| `label` | `string` | 3 | the undo step's name; empty for "Pin to <the plane's name>" |

### `ApplySyncReport` <a id="applysyncreport"></a>

What a sync report (IngestCheck's answer, as it came or edited: a device's clips moved, a role changed) suggests, done as one undo step: a device made for each of its "devices" whose clips have none yet (named, a camera or a recorder, with the serial, reel and folder that identify it) and those clips given it; each clip of its "roles" given its sync role. result_json {"devices": {the report's device key: the device's id}}.

*As a member:* what a sync report suggests: devices made and given to their clips, sync roles set

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `report_json` | `string` | 1 | the report: {"clips", "devices", "roles"} |
| `skip_devices` | `bool` | 2 | make no devices |
| `skip_roles` | `bool` | 3 | set no roles |
| `label` | `string` | 4 | the undo step's name; empty for "Apply the sync report" |

### `SyncAndGroup` <a id="syncandgroup"></a>

The Sync panel's four steps in one (docs/sync-multicam-spec.md, "The Sync panel"): the clips looked at (IngestCheck), given devices and roles as the report suggests (ApplySyncReport), placed on the event clock by their sound (SolveSync) and made multicam groups (BuildGroups), all one undo step, on the solve's thread and answered when it is done; anything refused on the way, nothing is changed. result_json {"report", "devices", "solved" (SolveSync's reply), "groups": [ids]}.

*As a member:* clips given devices and roles, placed by their sound and made multicam groups, one undo step

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the clips; none: every clip |
| `report_json` | `string` | 2 | a sync report of them to go by; empty: made here |
| `name` | `string` | 3 | the groups' name, as BuildGroups' |
| `max_gap` | `double` | 4 | seconds, as BuildGroups'; 0 for 300 |
| `label` | `string` | 5 | the undo step's name; empty for "Sync by waveform and group" |

### `FixLine` <a id="fixline"></a>

Takes of a line said anew: the line said at `at` in the sequence (GetDialogueLine) made to say `text` (the whole line as it should be). Each take is spoken in the voice, heard back (whisper) and its words placed, then joined into the line: cut in the quiet between words, crossfaded, brought to the line's loudness, room tone under it. The job's result: {"line", "plan", "voice", "takes": [{"seed", "path" (the line with the take joined in, a 48 kHz WAV), "take" (the take alone), "heard", "match" (the share of the words it said, 0 to 1), "missing" (words it left out), "change" (seconds longer than the line), "engine", "read"?}], best heard first}. With put_in, the best is then put in as PutTakeIn does, and the result has "put" too.

*As a member:* takes of a line of the cut said anew in a voice, joined into it (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `at` | `int64` | 2 | flicks: the line said there, or nearest |
| `text` | `string` | 3 | the line as it should be |
| `voice_json` | `string` | 4 | as above; empty for the line's own take |
| `takes` | `uint32` | 5 | how many; 0 for 3 |
| `seed` | `int64` | 6 | the first take's seed, the rest counting on; 0 for 1, or one past the job's last |
| `made_by` | `string` | 7 | "here" (or empty), or a service of GetVoices' "engines" ("elevenlabs", "fal_chatterbox") |
| `read` | `string` | 8 | a recording of the line read by anyone: turned into the voice (its timing and delivery kept) as the one take |
| `room_tone` | optional `bool` | 9 | room tone from the take under the new words; unset: yes |
| `loudness` | optional `bool` | 10 | the new words brought to the line's loudness; unset: yes |
| `fit` | `bool` | 11 | the new words made as long as those they replace (15% faster or slower at most); a replacement only |
| `job` | `uint64` | 12 | an earlier FixLine's job: more takes of its line, added to its takes (sequence, at and text not read) |
| `put_in` | `bool` | 13 | put the best take in when they are made |

### `JoinTakes` <a id="jointakes"></a>

A job's takes joined into their line again with other choices. The job's takes' "path" and "change" are then the new ones.

*As a member:* a job's takes joined into their line again with other choices

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a FixLine's job |
| `room_tone` | optional `bool` | 2 | as FixLine's |
| `loudness` | optional `bool` | 3 | as FixLine's |
| `fit` | `bool` | 4 | as FixLine's |

### `PutTakeIn` <a id="puttakein"></a>

A take put in the cut: the fixed line ingested into the Dialogue bin ("Fix: <its words>", its clip's "synth.recipe" saying what made it: engine, voice, words, seed), laid on the sound track named Synth (added if missing) over the line, the original keyed silent under it (level keys, a 10 ms ramp either side) and an annotation of kind "synthetic-speech" over the new words. The edit is one undo step, "Fix a line"; the ingest is a step of its own before it. The job's result gains "put": {"clip", "item", "track", "annotation"}.

*As a member:* a take put in the cut over its line, one undo step

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a FixLine's job |
| `take` | `int64` | 2 | the take's seed; 0 for the best heard |

### `MakeVoiceOver` <a id="makevoiceover"></a>

A temporary voice-over: `script` spoken in the voice onto the sequence from `at` (put on a frame), a clip a paragraph (a blank line between paragraphs), one after another, on the sound track named VO (added if missing) or `track`, a marker on each clip at each sentence with its words. Each paragraph is brought to the target loudness. The clips come into the Dialogue bin; the edit is one undo step, "Temp voice-over". The job's result: {"clips", "items", "track", "paragraphs": [{"path", "seconds", "loudness", "sentences": [{"text", "start", "end", "seed", "match"}]}]}. `pace` says each sentence faster or slower than it is spoken, its pitch kept (0.5 to 2 times as fast); it is kept with the clips, and SayAgain says a sentence at it. With `versions` of 2 or more (6 at most) the script is said that many times, each another reading of it (its own seed), and nothing is cut in: every version's clips come into the Dialogue bin, named for their version, and the job's result is {"waiting": true, "versions": [{"version" (from 1), "seed", "seconds", "hear" (one file of the whole version, to hear it by), "clips", "paragraphs"}]}. PutVoiceOverIn cuts the chosen ones in.

*As a member:* a script spoken in a voice onto a track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `at` | `int64` | 2 | flicks |
| `script` | `string` | 3 | the words to say |
| `voice_json` | `string` | 4 | as above: a project voice, a built-in one or a file |
| `track` | `uint64` | 5 | a sound track's id; 0 for the one named VO |
| `sentence_pause_ms` | optional `uint32` | 6 | between sentences; unset: 350 |
| `paragraph_pause_ms` | optional `uint32` | 7 | between paragraphs; unset: 700 |
| `target_lufs` | optional `double` | 8 | each paragraph's loudness; unset: -23 |
| `seed` | `int64` | 9 | 0 for 1 |
| `pace` | optional `double` | 10 | times as fast as spoken, the pitch kept; unset: 1 |
| `versions` | `uint32` | 11 | how many readings to make and hold for choosing; 0 or 1: one, cut in |

### `PutVoiceOverIn` <a id="putvoiceoverin"></a>

The chosen versions of a voice-over made in several (MakeVoiceOver's `versions`) cut in from where it was asked for (or `at`), one undo step, "Temp voice-over". The first chosen goes on the track named VO (or the track MakeVoiceOver named) and sounds; each one after it goes on a track of its own under that name ("VO 2", "VO 3": added if missing), turned off ("editbrain.off"), so one reading is heard and the others lie beside it to turn on in its place. A marker on each clip at each sentence. The versions not chosen stay in the Dialogue bin. Refused: a job that is not a voice-over's or is not done, one that made a single voice-over, no version chosen, a version it did not make or one chosen twice, another project open. The reply's result_json is {"versions": [{"version", "clips", "items", "track", "off"}]}.

*As a member:* the chosen versions of a voice-over cut in, each on a VO track of its own

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a MakeVoiceOver's job |
| `versions` | repeated `uint32` | 2 | the versions to cut in (from 1), the first the one that sounds |
| `at` | optional `int64` | 3 | flicks; unset: where MakeVoiceOver was asked to put it |

### `SayAgain` <a id="sayagain"></a>

A voice-over sentence said again, with another seed or new words: its paragraph made anew (the rest as it was) as a clip in the Dialogue bin, put in the old one's place on its track, its markers with it. One undo step, "Say it again". The sentence is the one nearest `source` among the clip's (a marker of GetMarkers on a voice-over clip gives item, clip and source). The job's result: {"clip", "item", "change", "match"}.

*As a member:* a voice-over sentence said again

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `item` | `uint64` | 2 | the voice-over paragraph's item |
| `clip` | `uint64` | 3 | its clip |
| `source` | `int64` | 4 | flicks in the clip's own time: the sentence's marker |
| `text` | `string` | 5 | new words; empty for its own |
| `seed` | optional `int64` | 6 | unset: one the sentence has not had |

### `CheckVoice` <a id="checkvoice"></a>

A stretch of sound looked at as a voice: cut out as a 24 kHz WAV and checked for what makes a poor one (under 3 seconds refused; clipped, quiet or short said). Nothing is kept yet. `path`: a recording, all of it. `clip`: a clip between its marks. `sequence`: a sequence between its marks, the first sound item there. None of the three: the monitor in use's (the source monitor's clip, else the record monitor's sequence). The job's result: {"path", "seconds", "warnings": [...], "name" (what it could be called), "kind" ("file", "take" or as given), "about"}: KeepVoice with the job and a name keeps it.

*As a member:* a stretch of sound looked at as a voice

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | a sound or picture file |
| `clip` | `uint64` | 2 | or a clip, between its marks |
| `sequence` | `uint64` | 3 | or a sequence, between its marks |
| `kind` | `string` | 4 | "recorded" for a recording of one's own voice; empty: "file" for a path, "take" for marks |

### `KeepVoice` <a id="keepvoice"></a>

A voice kept with the project: its reference sound ingested into the Voices bin as a clip named "Voice: <name>" with "voice.name", "voice.kind" ("take", "file", "recorded", "designed"), "voice.consent" (its speaker agreed to its use), "voice.about" and "voice.seconds" on it. From a CheckVoice's job, a DesignVoice's job (`version` of its versions) or a file as it is (`path`). The job's result: {"clip"}.

*As a member:* a voice kept with the project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a CheckVoice's or a DesignVoice's job |
| `version` | `uint32` | 2 | of a DesignVoice's versions, from 1; 0 for the first |
| `path` | `string` | 3 | or a reference file, kept as it is |
| `name` | `string` | 4 | the voice's name; required |
| `kind` | `string` | 5 | with `path`: how it was made; empty for "file" |
| `consent` | `bool` | 6 | its speaker agreed to their voice being used (a designed voice is no one's: kept as agreed) |
| `about` | `string` | 7 | with `path`: where it is from |
| `seconds` | `double` | 8 | with `path`: its length, if known |

### `DesignVoice` <a id="designvoice"></a>

A new voice made from a description, no one's recording behind it: `versions` of it, each reading a passage. The job's result: {"versions": [{"path", "seconds", "instruct"}]}; KeepVoice with the job and a version keeps one. Held by the AI policy as a model on this machine.

*As a member:* a new voice made from a description

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `description` | `string` | 1 | who is speaking: age, man or woman, how the voice sounds |
| `accent` | `string` | 2 | "english", "american", "australian", or empty: as described |
| `versions` | `uint32` | 3 | how many; 0 for 3 |
| `seed` | `int64` | 4 | 0 for 1 |

### `SetVoiceConsent` <a id="setvoiceconsent"></a>

Whether a project voice's speaker agreed to their voice being used ("voice.consent" on its clip): one undo step.

*As a member:* whether a project voice's speaker agreed to its use

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a voice of GetVoices |
| `agreed` | `bool` | 2 | agreed, or taken back |

### `RemoveVoice` <a id="removevoice"></a>

A voice taken off the project's voices: its clip stays in its bin, no longer a voice (the "voice." properties removed), one undo step, "Remove a voice".

*As a member:* a voice taken off the project's voices

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a voice of GetVoices |

### `CancelDialogue` <a id="canceldialogue"></a>

Stop dialogue jobs not finished: one queued leaves the queue; the one running stops, nothing of it put in the project. The reply's result_json is {"cancelled": n}.

*As a member:* stop dialogue jobs not finished

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | the job; 0 for all |

### `WriteSyntheticSpeech` <a id="writesyntheticspeech"></a>

The list of a sequence's synthetic speech (GetSyntheticSpeech's rows) written as a CSV file: Track, In, Out, What, Voice, Agreed (yes or no), Says, Replaced, Made by. The reply's result_json is {"path", "rows": how many}.

*As a member:* the list of a sequence's synthetic speech written as a CSV file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `path` | `string` | 2 | the file, whole; ".csv" is added to a name without it |

### `Generate` <a id="generate"></a>

A shot or a still made. Answered at once with {"job": id, "name": the shot's name} in the reply's result_json; the job runs on a thread of its own (status generating says how far it is, GetGenerateJobs what it made). One at a time is made on this machine, with editing waiting: the preference "gen.making" says what is made ({"id", "label", "workflow", "by", "pid", "started", "about_s", "state"}) from before ComfyUI starts until the shot is in its bin and ComfyUI has stopped, playback is stopped and stays stopped, and the decoded frames are let go. A service's are made side by side, editing going on.

The shot is named `title` (versioned up, "_v002", if a clip has that name), else "<shot>_Gen_v001" after the shot it is made from (the clip a video is taken from, or the clip in the cut at the frame or the piece taken), else a shot id, "Gen_7F3A9C": never its prompt. It is made as near the sequence's format as the model makes and delivered at the sequence's size and rate exactly (`sequence`, else the record monitor's, else the project's first; with none it is kept as made). Its working files are removed once the library has it.

A service's shot is paid for: `agreed_usd` is the price QuoteGenerate gave, and one now higher, or one that would pass the month's limit, is refused with nothing sent. Footage of the project going to a service (a frame, a piece of video) is asked about first: with `offsite` empty and the preference "gen.ask_offsite" not false, nothing is made and the reply's result_json is {"ask": "offsite", "text": what to ask, "choices": {"send": "Send it", "always": "Send, and don't ask again"}}; "always" also sets the preference false.

*As a member:* a shot or a still made by a model here or a service, brought into the Generated bin (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `model` | `string` | 1 | one of GetGenerators' models: this machine's ("wan22_5b") or a service's ("fal_veo31") |
| `prompt` | `string` | 2 | what to make, in words; needed unless the model's "needs_prompt" is false |
| `seconds` | optional `double` | 3 | how long; unset for the model's shortest (a still, and a model given a video, take none) |
| `seed` | optional `int64` | 4 | unset for a new throw |
| `sequence` | `uint64` | 5 | the sequence it is made for; 0 for the record monitor's, else the project's first |
| `title` | `string` | 6 | the shot's name; empty as above |
| `sound` | `string` | 7 | for a model that makes sound: "no_music" (or empty), "music" or "silent" |
| `agreed_usd` | optional `double` | 8 | a service's: the price agreed to |
| `from_frame` | `bool` | 9 | Start from a frame: the record monitor's as it stands, unless `image` or `start_frame_file` gives one. A service's model "from a frame" always does. |
| `image` | `string` | 10 | a picture file on this machine to start from |
| `start_frame_file` | `uint64` | 11 | a made clip's kept frame (its "gen.started_from"'s "file"): made again from it |
| `started_from_json` | `string` | 12 | with start_frame_file: where that frame came from ({"sequence", "name", "frame", "timecode"}) |
| `video_where` | `string` | 13 | A model given a video: "record" (the record monitor's sequence between its marks, rendered) or "source" (the source monitor's clip between its marks); empty for the active monitor's, or the other's when only that one has marks. Sent without sound. |
| `video_from_json` | `string` | 14 | a made clip's "gen.video_from" ({"sequence" or "clip", "in_s", "out_s"}): made again from the same piece |
| `cut_in` | `bool` | 15 | when it is in: overwritten at the record playhead on V2 (made if there is none), picture only, one undo step |
| `width` | `uint32` | 16 | this machine's models: a size to ask for instead of the sequence's nearest; both or neither |
| `height` | `uint32` | 17 | with width |
| `offsite` | `string` | 18 | "send" or "always": footage may go to the service (above) |
| `by` | `string` | 19 | who asks, for "gen.making" ("the Generate panel", an assistant's name); empty for "editbrain" |
| `inside` | [`GenerateInside`](#generateinside) | 20 | made inside a tracked plane (below); the model is then "fal_wan_vace_inside" |

### `CancelGenerate` <a id="cancelgenerate"></a>

Stop makes not finished. A make on this machine ends, ComfyUI stopped; a service's request is canceled if the service has not started it (then it is not charged), else it is made and paid for. The reply's result_json is {"cancelled": how many were told}.

*As a member:* stop makes not finished

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a Generate's job; 0 for every one not finished |

### `MakeTitle` <a id="maketitle"></a>

A new Titler title (docs/titler-spec.md): a title clip with its document, its own file in the project's library (titles/<name>.ebtitle in the media folder of this machine's part, else of the first part that is here; none while the project has no library), put at the end of a bin and cut in when asked, all one undo step named "New title <name>". The document is `doc_json`, else preset `preset`'s with `values_json` filled in, else one line of text. Its scripts are run first, over its duration_frames (else 240) at 24 frames a second, except those held. Answered once the file is written: not inside a transaction or a preview of the asker's (another connection's preview is committed first, as before any edit; its transaction is waited out). The reply's created is the clip; result_json is {"clip", "name", "cut" (whether it was cut in), "file" (its file's path, or null), "script_errors": [{"where", "message", "line", "text"}]}.

*As a member:* a new Titler title with its file, in a bin and cut in when asked, one undo step (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the clip's name; empty: the preset's title, else "Title N", the first no clip has |
| `doc_json` | `string` | 2 | its document |
| `preset` | `string` | 3 | with no document: the preset it is made from (GetTitlePresets) |
| `values_json` | `string` | 4 | the preset's fields filled, {field: value} |
| `content` | `string` | 5 | with neither: the line's words (else the name) |
| `bin` | `uint64` | 6 | the bin it is put at the end of; 0: none |
| `cut_in` | `bool` | 7 | cut in at the record playhead (CutTitleIn); left in the bin when the record monitor has no sequence or plays |
| `length` | `int64` | 8 | how long it is cut in for without marks, flicks; 0: 5 seconds |
| `hold_scripts` | `bool` | 9 | its scripts held as from elsewhere (a title something other than the person wrote): none runs until the person runs it |

### `CutTitleIn` <a id="cuttitlein"></a>

A title clip cut in at the record playhead for its length (whole frames of the sequence), over what is there: on the lowest picture track above the first with nothing in that stretch, a track added if none is free. One undo step, or part of the transaction or preview it is sent in. The reply's result_json is {"track", "at", "dur"}.

*As a member:* a title clip cut in at the record playhead on a free picture track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the title clip |

### `KeepTitle` <a id="keeptitle"></a>

A title clip's document kept: set on the clip when it differs (as SetProperty does; with a clip that has no file yet, the document and its new file are one undo step named "Title edit"), then the clip and its file brought together as SyncTitleFiles does. Answered once the file is written: not inside a transaction. The reply's result_json is {"file": what happened, as SyncTitleFiles says it}.

*As a member:* a title clip's document kept, its file following it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the title clip |
| `doc_json` | `string` | 2 | its document as it is now |

### `SyncTitleFiles` <a id="synctitlefiles"></a>

Title clips and their files brought together. A clip's file follows it: where the file is as this machine left it, or is not there, the clip's document is written ("written"). A file changed elsewhere (another project using it, another machine, a text editor) since this machine last wrote or read it is taken into the clip, as one undo step, its scripts held ("taken"); if the clip changed here too, the clip's is kept and the file's saved beside it as "<name> (changed elsewhere).ebtitle" ("both"). A clip with no file is given one ("attached", its reference one undo step). What this machine last wrote or read is kept outside the project (title_files.json in the configuration folder), so an undo never looks like a change made elsewhere. Answered once the files are read and written: not inside a transaction. The reply's result_json is {what: how many}, what being "written", "taken", "both", "same", "attached", "" (no file and no library, or its part is not here) or "failed: <why>". The engine does this by itself after an undo, a redo or a move through the history (Undo, Redo, GoToVersion, GoToStep), for the titles the move changed among those it has brought together with their files since the project was opened: a title's file follows an undo with nothing asked.

*As a member:* title clips and their files brought together

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the clips; those that are not Titler titles are passed over |

### `ImportTitleFile` <a id="importtitlefile"></a>

A title file (.ebtitle) brought into the project as a title clip pointing at it: the file stays where it is if it is in a library part's media folder here, else it is copied into the project's library's titles folder. Its scripts are held. One undo step named "New title <the file's name>". Answered once the file is read: not inside a transaction. The reply's created is the clip; result_json is {"clip", "name", "file"}.

*As a member:* a title file brought in as a title clip

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the file |
| `bin` | `uint64` | 2 | the bin the clip is put at the end of; 0: none |

### `RemoveTitleFile` <a id="removetitlefile"></a>

A title file taken out of the library, into the trash. Refused while a title clip of the open project points at it. Answered once it is gone: not inside a transaction. The reply's result_json is {"removed": the path it had}.

*As a member:* a title file taken out of the library

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the library, as GetTitleFiles names it |
| `part` | `string` | 2 | the part it is in |
| `path` | `string` | 3 | its path in the part's media folder, "titles/<name>.ebtitle" |

### `SaveTitlePreset` <a id="savetitlepreset"></a>

A title saved as a preset: a .ebtitle file in the title_presets folder of the configuration folder, listed after the built-in ones (GetTitlePresets), its fields, if it has any, kept. The document is `doc_json`, else title clip `clip`'s. A preset of that name is replaced. The reply's result_json is {"name" ("saved:<name>"), "title", "path"}.

*As a member:* a title saved as a preset

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | its name, made fit for a file (CheckFileName's rule); empty: "My title" |
| `doc_json` | `string` | 2 | the title's document |
| `clip` | `uint64` | 3 | with no document: the title clip whose document it is |
| `group` | `string` | 4 | the group it is listed under; empty: "Saved" |

### `RemoveTitlePreset` <a id="removetitlepreset"></a>

A saved preset removed (its file deleted). A built-in one is refused. The reply's result_json is {"removed": its name}.

*As a member:* a saved preset removed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | "saved:<name>", as GetTitlePresets lists it |

### `RenderRoll` <a id="renderroll"></a>

A title written to a movie with its alpha (ProRes 4444), each frame drawn by the engine: a roll or crawl until its last has gone, or `frames` of any title. Answered at once, result_json {"job", "path", "frames"}; the job is told in status (rolls) and by GetRollJobs. With `bin` the movie is made in a working folder, ingested into the project's library and that bin as a clip named `name`, cut in when asked, and the working folder removed; else it is written to `path`.

*As a member:* a title written to a movie with its alpha

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the title clip |
| `doc_json` | `string` | 2 | a document to draw instead of the clip's (the clip then gives only its name) |
| `path` | `string` | 3 | the movie's path; empty with no bin: "<name> roll.mov" in the output folder |
| `width` | `uint32` | 4 | the frame, pixels; 0: the record monitor's sequence's, else 1920 x 1080 |
| `height` | `uint32` | 5 | with width |
| `rate_num` | `int32` | 6 | frames a second; 0: the record monitor's sequence's, else 24 |
| `rate_den` | `int32` | 7 | with rate_num |
| `frames` | `int64` | 8 | how many frames; 0: until its last roll has gone |
| `bin` | `string` | 9 | bring it into this bin (by name, made if there is none) |
| `name` | `string` | 10 | the movie's name without ".mov"; empty: "<the title's name> roll" |
| `cut_in` | `bool` | 11 | with bin: cut in at the record playhead as CutTitleIn does, one undo step |

### `CancelRenderRoll` <a id="cancelrenderroll"></a>

Stop roll renders not finished (the part written is deleted). The reply's result_json is {"cancelled": how many were told}.

*As a member:* stop roll renders not finished

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a RenderRoll's job; 0 for every one not finished |

### `MakeParticles` <a id="makeparticles"></a>

A new particle clip (docs/tracking-particles-spec.md): a clip that plays no file, its particles worked out by the engine at every frame from the document on it (the clip property "editbrain.particles"), so it plays, scrubs and renders like any clip. One undo step, "New particles <name>". The reply's object_id is the clip; result_json is {"clip", "name", "cut" (whether it was cut in)}.

*As a member:* a new particle clip from a look, in a bin and cut in when asked, one undo step (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `look` | `string` | 1 | a look GetParticlesLooks lists ("snow", "mine:<name>"); empty: "snow" |
| `name` | `string` | 2 | the clip's name; empty: the look's title |
| `seconds` | `double` | 3 | how long it is; 0: ten seconds |
| `bin` | `uint64` | 4 | the bin it goes in; 0: none |
| `cut_in` | `bool` | 5 | cut in at the record playhead as CutTitleIn does, where the record monitor has a sequence and is still |
| `rate_num` | `int32` | 6 | the frames a second its length is counted in; 0: the record monitor's sequence's, else 24 |
| `rate_den` | `int32` | 7 | with rate_num |

### `SetParticlesLook` <a id="setparticleslook"></a>

A particle clip given another look: its settings become the look's, its length and seed kept, where its particles come from kept if that is a point, a line or a tracked point, its bursts kept for a muzzle flash. One undo step, as setting the clip's "editbrain.particles" is; result_json is the clip's document.

*As a member:* a particle clip given another look

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the particle clip |
| `look` | `string` | 2 | a look GetParticlesLooks lists |

### `SetParticlesSprite` <a id="setparticlessprite"></a>

What a particle clip's particles are drawn as. `kind` "dot" (soft dots: no sprite), a built-in picture ("puff", "star", "flake", "leaf", "ring"), "file" (`path`, a PNG with alpha) or "clip" (`path`, a movie: its first frames, made into PNG files in this machine's data folder once and played per particle). The sprite's spin and tint are kept; particles smaller than a hundredth of the frame are made larger, to be seen. One undo step, as setting "editbrain.particles" is; result_json is the clip's document. Not inside a transaction: it is answered once a thread has made a clip's frames.

*As a member:* what a particle clip's particles are drawn as

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the particle clip |
| `kind` | `string` | 2 | as above |
| `path` | `string` | 3 | for "file" and "clip" |
| `size` | `uint32` | 4 | for "clip": each frame's width in pixels; 0: 128 |
| `frames` | `uint32` | 5 | for "clip": at most this many frames; 0: 48 |

### `ListenParticles` <a id="listenparticles"></a>

The sound under a particle clip worked out frame by frame and kept on the clip ("sound" of its document: {"source", "frames": a row for each of the clip's own frames, [level, bass, mids, highs, beat, sixteen bands], each 0 to 1}), so playing, scrubbing and rendering show the same. The stretch of the sequence under the item is rendered to sound in a working folder (removed after), then listened to on a thread of its own. Answered at once, result_json {"job"}; the job is told in status (particles) and by GetParticlesJobs. Kept as one undo step, as setting "editbrain.particles" is.

*As a member:* the sound under a particle clip worked out and kept on it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | the particle clip's item in the record monitor's sequence; 0: the one under the record playhead (the topmost) |
| `source` | `string` | 2 | "heard" (the mix as heard: muted tracks left out; the default) or "all" (every track) |

### `BakeParticles` <a id="bakeparticles"></a>

A particle clip's item written to media, every frame drawn by the engine at the record monitor's sequence's size and rate, and brought into the bin "Baked" as a clip that keeps its recipe ("bake.recipe": the document; "bake.from": the particle clip). `form` "prores": ProRes 4444 with its alpha, one file, made in a working folder that is removed once it is in the library. "dnxhr": DNxHR HQ over black and a DNxHR matte beside it ("<name> matte.mov"), for another editor, left in `folder` (else the output folder) with the recipe as "<name>.recipe.json", both brought in. With `folder` a ProRes bake is left there too, its recipe beside it. Named "<the clip's name> baked", with a number after it if a baked clip or a file there has that name. With no `form` nothing is done and result_json is {"ask": "form", "text", "choices": [[form, what it is]] in the order to offer them}. Else answered at once, result_json {"job", "name"}; the job is told in status (particles) and by GetParticlesJobs.

*As a member:* a particle clip written to media and brought into the Baked bin

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | the particle clip's item in the record monitor's sequence; 0: the one under the record playhead (the topmost) |
| `form` | `string` | 2 | "prores" or "dnxhr" |
| `folder` | `string` | 3 | where the files are left; empty as above |
| `cut_in` | `bool` | 4 | ProRes only: the baked clip overwritten into the cut in the item's place, an item that glows (blend "add") given the Add blend, in the undo step "Bake to media" that puts the recipe on the clip. An item cut out of the sequence meanwhile is left. |

### `CancelParticlesJob` <a id="cancelparticlesjob"></a>

Stop particle jobs not finished (ListenParticles, BakeParticles): what was being written is deleted. The reply's result_json is {"cancelled": how many were told}.

*As a member:* stop particle jobs not finished

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | a job; 0 for every one not finished |

### `SaveParticlesLook` <a id="saveparticleslook"></a>

A particle clip's settings saved as a look of the person's own: how it looks, not where or when (its sound, bursts, length and performed controls are left out, a tracked emitter becomes a point in the middle). A file named `name` through the file-name rule in the configuration folder's particle_looks; one of that name is written over. result_json is {"name": "mine:<name>", "title", "path"}.

*As a member:* a particle clip's settings saved as a look

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | what to call it; empty: "My look" |
| `clip` | `uint64` | 2 | the particle clip whose document is kept |
| `doc_json` | `string` | 3 | a document to keep instead of a clip's |

### `RemoveParticlesLook` <a id="removeparticleslook"></a>

A saved look's file deleted (clips made with it keep their particles). result_json is {"removed": the name}.

*As a member:* a saved look removed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | "mine:<name>", as GetParticlesLooks lists it |

### `PutInBin` <a id="putinbin"></a>

Clips and sequences put in a bin, each once: those it holds already stay where they are. With `media`, a clip is made of each file first ("Make <n> clips"). One undo step. result_json {"bin", "added": the ids that went in, "made": the clips made of `media`, in its order}.

*As a member:* clips and sequences put in a bin, each once

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `bin` | `uint64` | 1 | the bin |
| `ids` | repeated `uint64` | 2 | clips and sequences, in the order they are listed |
| `after` | `uint64` | 3 | one in the bin they are listed after; 0, or one it does not hold: at the end |
| `media` | repeated [`BinMedia`](#binmedia) | 4 | files of a library: a clip made of each, listed after `ids` |

### `TakeOutOfBin` <a id="takeoutofbin"></a>

Clips and sequences taken out of a bin: they stay in the project and in any other bin. One undo step. result_json {"bin", "taken_out": the ids that were in it}.

*As a member:* clips and sequences taken out of a bin, kept in the project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `bin` | `uint64` | 1 | the bin |
| `ids` | repeated `uint64` | 2 | what is taken out; one it does not hold is passed over |

### `DeleteFromBin` <a id="deletefrombin"></a>

A bin's clips and sequences deleted from the project: one that another bin lists too is only taken out of this one. A sequence goes with its items; a clip a sequence left in the project plays is refused, by name, and nothing is deleted. One undo step ("Delete 2 clips and 1 sequence", or "Take out of the bin" when nothing is deleted). result_json {"deleted": ids, "taken_out": ids only taken out, "clips": how many clips deleted, "sequences": how many sequences, "what": "2 clips and 1 sequence", "had": the bin's list before}.

*As a member:* a bin's clips and sequences deleted from the project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `bin` | `uint64` | 1 | the bin they are deleted from |
| `ids` | repeated `uint64` | 2 | the clips and sequences |
| `dry_run` | `bool` | 3 | only what would be deleted and what only taken out; nothing changes |

### `PasteSettings` <a id="pastesettings"></a>

One item's settings, as GetItemSettings gave them, put onto other items: a picture's groups onto the picture items, the sound's onto the sound items, one undo step ("Paste settings"). A color correction's look LUT that is not in an item's library is left off, and said. result_json {"changed": how many items, "groups": those pasted, "notes": [what to know]}.

*As a member:* one item's settings, as GetItemSettings gave them, put onto others

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `settings_json` | `string` | 1 | GetItemSettings' "groups" |
| `groups` | repeated `string` | 2 | which of them: "transform", "mask", "frame", "effects", "compositing", "correction", "sound"; none: all it holds |
| `items` | repeated `uint64` | 3 | the items pasted onto |

### `DeliveryMatte` <a id="deliverymatte"></a>

A delivery matte on a sequence: black bars outside a frame of `aspect`, a title cut in over the whole sequence on a new picture track above the rest (rendered, as a monitor's guides never are). With one there already its aspect changes ("Delivery matte 2.39"); an empty aspect takes it off ("Remove delivery matte"). One undo step. result_json {"sequence", "item" (the matte's; 0 once taken off), "clip" (the title made; 0 when none was), "aspect", "made": whether it was cut in new}.

*As a member:* black bars outside a frame over a whole sequence, changed or taken off

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `aspect` | `string` | 2 | "2.39", "1.85", "4:3", "9:16", "4:5" or "1:1"; empty takes the matte off |
| `bin` | `uint64` | 3 | the bin the matte's title clip is listed in; 0: none |

### `AddKey` <a id="addkey"></a>

A key added to a picture item's matte stack (AddMatteSource with kind "key"), one undo step ("Add a chroma key"). A chroma key's screen color is then found from the picture the active monitor shows: of eight boxes round the canvas's edges, the strongest green or blue, set as PickKeyColour sets it (an undo step of its own, "Pick the screen's color"); with none that reads as a screen the key keeps its default color, and when the picture could not be read (the item not showing) "note" says why. Reply created the key's id; result_json {"source", "colour" (null when none was found), "box" (canvas pixels), "note"}.

*As a member:* a key added to a picture item, a chroma key's screen color found

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `keyer` | `string` | 2 | "chroma", "luma" or "difference" |

### `SetDespill` <a id="setdespill"></a>

A keyed item's despill (the effect "despill" among its effects): turned on or off, one added for the key's color's strongest channel when it has none and is turned on; and its settings changed. One undo step ("Despill on", "Despill off", or `label`). result_json {"on", "added": whether one was added, "despill": the effect as it is (null with none)}.

*As a member:* a keyed item's despill turned on or off, or its settings changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item with a key |
| `source` | `uint32` | 2 | the key whose color a new despill takes; 0: its first key |
| `on` | optional `bool` | 3 | on or off; unset with no fields: the other of what it is |
| `fields_json` | `string` | 4 | the despill's settings to change ({"amount", "method", "channel"}); with these and `on` unset, on and off stay |
| `label` | `string` | 5 | the undo step's name; empty for "Despill on" or "Despill off" ("Despill" with only fields) |

### `NewTitle` <a id="newtitle"></a>

A new text title, named "Title <n>" (the first number no clip has), listed in a bin and cut in at the record monitor's playhead for 5 seconds on the picture track above the highest with picture there (a track added if there is none), one undo step ("New title <name>"). With no sequence in the record monitor, or with cut_in off, it is only made and listed. Reply created the clip; result_json {"clip", "name", "item" (0 when not cut in), "track", "at", "dur"}.

*As a member:* a new text title in a bin, cut in at the record playhead

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `text` | optional `string` | 1 | its text; unset: the default title's |
| `bin` | `uint64` | 2 | the bin it is listed in; 0: none |
| `cut_in` | `bool` | 3 | cut it in at the record playhead |

### `CheckFiles` <a id="checkfiles"></a>

Look whether the media of a library is where the library keeps it, on a thread of its own: each folder the media is in listed once, a wait after each as long as it took (so whatever else reads the same storage gets its turn), none while the picture moves. One check at a time: asked while one is going, nothing starts. Status says how far it has got (`file_check`); GetFileCheck what it found, which is kept on this machine. Reply result_json {"started", "stopping"}.

*As a member:* look whether a library's media is where the library keeps it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `libraries` | repeated `string` | 1 | a library's parts, each by id or folder: checked as one library, the first one's |
| `stop` | `bool` | 2 | stop the check that is going |

### `GatherMedia` <a id="gathermedia"></a>

The open project's media gathered into its own library: each file it plays from another library is played from its own instead. One its library has already (ingested from the same file) is relinked to at once; one it lacks is ingested into it (Ingest, as the preferences say) and relinked by the engine once it is in (GetGather follows those); one whose source is gone, or whose library is not on this machine, stays where it is and is named. Each relink is an undo step ("Gather media"); the other library is left as it is. Refused for a project with no library yet. The catalogs are read on a thread of their own; answered once what can be relinked is and the rest is queued: result_json {"files": how many the project plays from other libraries, "relinked": how many play from its own now, "ingesting": [{"key", "source", "library", "job"}], "missing": [a name each], "jobs": the ingest's jobs as Ingest answers them}; a dry run's {"files", "relink": [{"key", "to"}], "ingest": [{"key", "source"}], "missing"}.

*As a member:* the open project's media in other libraries played from its own library instead

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `dry_run` | `bool` | 1 | only what would be relinked, ingested and left; nothing changes |
| `resume` | `bool` | 2 | ingest paused is resumed when files are to be ingested (as Ingest's resume) |

### `ChangeParticles` <a id="changeparticles"></a>

A particle clip's settings changed as its controls set them, the rules that turn a control's value into the clip's document applied by the engine; one undo step, as setting "editbrain.particles" is. changes_json, any of: "from" (where the particles come from: "point", "line"...; "track" binds the emitter to the tracked point `track` of the shot under the particle clip, with the map from the particle clip's frames to the shot's file frames), "track" (the tracked point's id), "where" ([x, y]; a line gets its other end the first time), a number by its name ("rate", "life", "speed", "direction", "spread", "gravity", "wind", "size", "opacity"; one kept as a range keeps its width, the value its middle), "kind" ("sim": simulated, starting with a floor at 0.85, a bounce of 0.4 and friction of 0.2; else not), "sim" ({"floor": a number or null for none, "bounce", "repel", "attract": on or off}), "spin" and "tint" (a sprite's), "react" ({name: value}), "colour", "shape", "blend", "next_seed" (another throw), "burst" (how many, on the frame the record monitor shows; 0: 120), "take" ({control: {frame: value}}: a performed take, each control's keys replaced over the frames it covered), "lane" ({control: {frame: value} or null}: a control's keys drawn, or cleared). result_json {"clip", "doc": the document as kept}.

*As a member:* a particle clip's settings changed as its controls set them

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the particle clip; 0: the one under the record playhead (or `item`'s) |
| `item` | `uint64` | 2 | its item in the record monitor's sequence, for what needs the cut (a tracked point, a burst); 0: the topmost under the record playhead |
| `changes_json` | `string` | 3 | as above |

### `RefreshGenerateModels` <a id="refreshgeneratemodels"></a>

Higgsfield's model list read again from its documentation by the generation worker, for models added since the list editbrain came with: kept in editbrain's data folder, and what GetGenerators answers from then on. It reads the service's public pages (no key is used) on a thread of its own, and is answered when it has: result_json {"workflows": how many the list holds now}.

*As a member:* a service's model list read again from its documentation

No fields.

### `ExportSettings` <a id="exportsettings"></a>

Settings in a file (.ebsettings), to carry to another machine or keep: JSON {"format": "editbrain settings", "version": 1, "made" (when, local time), "machine" (its name), "engine": {name: value} for each engine setting GetSettingsTable lists that is not this machine's own, "preferences": {key: value} for each preference the engine reads that is set and not this machine's own, "render_presets": the presets of one's own as GetRenderPresets lists them}. An interface adds its own parts to the same file under names of its own (the shell: its preferences in "preferences", "themes", "icons"); the engine leaves what it does not know as it is. The file is written on a thread of its own and the command answered when it is: result_json {"path", "data": the file's contents}.

*As a member:* the engine's settings into a settings file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the file to write; empty: none is written, and "data" is the answer |

### `ImportSettings` <a id="importsettings"></a>

A settings file's engine part put in place: the sections named replace this machine's, the rest stay. First the engine's settings as they are go into a backup file ("before import <date> <time>.ebsettings" in settings-backups, in the configuration folder), so importing that puts them back. Then each preference is set as SetPreference sets it, each engine setting by its own command (kept as this machine's default), each render preset as SetRenderPreset. A media location's proxy choice is taken only for a location this machine has. What this machine keeps as its own, and what the engine does not know (an interface's own parts), is never set. The file is read on a thread of its own and the command answered when it is done: result_json {"sections": {section: {"preferences": [keys], "engine": [names], "render_presets": true or false}} for what the file holds of the engine's, "order": the sections in the order offered, "made", "machine", "taken": the sections put in place, "backup": the backup's path, "problems": [[what, why]] for what could not be set}. With dry_run nothing changes and no backup is made. Refused: a file that is not a settings file, or one from a newer editbrain.

*As a member:* the engine's settings taken from a settings file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the settings file |
| `json` | `string` | 2 | a settings file's contents, in place of `path` |
| `sections` | repeated `string` | 3 | the sections to take; none: every one the file holds. One the engine's part has nothing in is passed over |
| `dry_run` | `bool` | 4 | only say what the file holds |
| `name` | `string` | 5 | with `json`: what a refusal calls the file; empty: "what was given" |

### `MakeSubclip` <a id="makesubclip"></a>

A subclip: a clip that plays part of another, from the clip's mark in to its mark out (an end not marked is the clip's own), named "<clip>.Sub.<nn>", numbered by how many subclips the clip has. A subclip of a subclip plays the first clip. Listed in `bin` after the clip if the bin holds it, else at its end. One undo step ("Subclip of <clip>"); replies with the subclip's id. Refused when the out is not after the in. result_json {"clip": the subclip, "name", "of": the clip it plays, "range": [in, length] in that clip's time, flicks}.

*As a member:* a subclip of a clip between its marks

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the clip, or a subclip; 0: the source monitor's |
| `bin` | `uint64` | 2 | the bin it is listed in; 0: none |

### `SetProperties` <a id="setproperties"></a>

Several properties set, each as SetProperty sets one, as one undo step (inside a transaction or a preview: part of it): a level on each chosen item, a lock on each track. Refused whole if one of them is. With `path`, one member inside a property that is a map of maps is set instead (a clip's "editbrain.source_levels", path ["A1", "gain"]), the rest of the map as it is; a member taken off leaves no empty map behind it, and the property goes with its last member. A property already at its value is left as it is, and when nothing changes there is no undo step.

*As a member:* several properties set as one undo step

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sets` | repeated [`PropertySet`](#propertyset) | 1 | what to set, in order |
| `label` | `string` | 2 | the undo step's name; empty for "set properties" |

### `SetSyncPoint` <a id="setsyncpoint"></a>

A sync point (docs/engine.md, Sync rules): time `at` on `track` tied to the same time on a reference track, so the track stays in line with it through edits. Kept as two "editbrain.sync_point" annotations, one on each track, the point's "against" naming the reference's. One undo step; replies with the point's annotation id. With `remove` (a point's annotation id) that point is taken off instead, its reference's annotation with it.

*As a member:* a sync point set against a reference track, or taken off

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track the point is on |
| `at` | `int64` | 2 | flicks, sequence time |
| `reference` | `uint64` | 3 | the track it is held against; 0: the first picture track of the track's sequence |
| `remove` | `uint64` | 4 | a point's annotation id: taken off, and nothing set |
| `label` | `string` | 5 | the undo step's name; empty for "set sync point" or "remove sync point" |

### `SyncByHand` <a id="syncbyhand"></a>

Picture and sound synced by eye and ear, one clip after another (docs/engine.md, Synced clips by hand), in a sequence of the engine's own, "Sync mode", at the picture's rate. A step: "picture"  `clip`, one with picture: all of it goes into the sequence from its start, its own sound with it as scratch on the first sound tracks; what was there is cleared, and a sequence at another rate is replaced. One undo step. "sound"    `clip`, one with sound: it goes below the scratch, its mark in lined up with the sequence's mark in (the picture's sync point), as much of it as fits under the picture; a sound placed before goes. Refused with no picture, or either mark missing. One undo step. "slip"     the placed sound moved against the picture: `frames` later (earlier if negative), `quarters` of a frame likewise, to the sample. One undo step. "make"     a synced clip of the picture and the sound as they are lined up (MakeSyncedClip), and the sequence cleared for the next picture. Replies with the clip's id. "clear"    the sequence emptied and its marks cleared. "end"      the sequence removed: Sync mode is over. result_json: {"sequence" (0 with none), "rate": [num, den], "picture", "picture_length", "scratch" (how many sound tracks the picture's own sound has), "sound", "offset" (the sound's clip time at the picture's time 0, with a sound placed), "at" (after "sound": the sequence's mark in), "made", "name" (after "make": the synced clip's)}.

*As a member:* a step of syncing a picture and its sound by eye and ear

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `step` | `string` | 1 | "picture", "sound", "slip", "make", "clear" or "end" |
| `clip` | `uint64` | 2 | the clip of a "picture" or "sound" step |
| `frames` | `sint32` | 3 | "slip": whole frames |
| `quarters` | `sint32` | 4 | "slip": quarters of a frame |

### `MoveBins` <a id="movebins"></a>

Bins and folders moved in the Bins tree, one undo step: into `folder`, to the top (0), or with `trash` into the project's Trash (the folder marked editbrain.trash, made named "Trash" when the project has none; a folder's bins go with it, and undo brings them back). A folder into itself or into one inside it is refused, by name; the Trash itself is never moved, and one already there is passed over. The step is named "Move into <folder>" ("the top"), "Delete <name>" for one into the Trash or "Delete" for several. result_json {"moved": the ids moved, "folder": where they are now (the Trash's id), "inside": how many bins and folders are inside the folders moved}.

*As a member:* bins and folders into a folder, to the top, or into the Trash

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ids` | repeated `uint64` | 1 | bins (editbrain.bin) and folders (editbrain.bin_folder) |
| `folder` | `uint64` | 2 | the folder they go into; 0: the top |
| `trash` | `bool` | 3 | into the Trash, `folder` not used |

### `Attach` <a id="attach"></a>

Pictures and documents attached to a clip (its notes' drawer in a bin), one undo step ("Attach 2 to <clip>"): one with `data` is a picture kept in the project (as PutFile keeps a file; refused over 64 MB, to link as a document instead), an annotation "editbrain.image" {"file", "name": the file's name without its extension}; one with a `url` alone is a document linked where it is, "editbrain.document" {"url", "name": the file's name, or for a web link its host and last part}. result_json {"added": the annotations' ids, in order}.

*As a member:* pictures and documents attached to a clip

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the clip |
| `items` | repeated [`Attachment`](#attachment) | 2 | what is attached, in order |

### `NewGenerated` <a id="newgenerated"></a>

A new generated clip, listed in a bin and (with cut_in, and a sequence in the record monitor) cut in over what is there at the record monitor's playhead: one undo step. `kind`: "color"       a color clip (AddTitle with a "fill"): `fill_json` {"kind": "solid" | "linear" | "radial", "stops": [{"colour": "#rrggbb", "at": 0 to 1}], "angle", "centre", "radius"}, what it leaves out as GetTitle's fill has it; empty: black. With no name it is named after its color ("Black", "White", "Gray", "Slate", else "#rrggbb"; a gradient "Gradient"), numbered past the names clips have. Cut in for 5 seconds on the picture track the source's V1 is patched to (else the sequence's first, one added if it has none). The step is "New color <name>". "bars", "leader", "silence", "adjustment"   as AddGenerated makes them, at the record monitor's sequence's rate. Cut in for its whole length, each of its tracks where `patch_json` says (else the track of the same name, one added if the sequence has none). An adjustment layer goes on the first picture track above the one V1 is patched to (else the first) with nothing on it for its length, a new one above them all if none is free. The step is "New bars and tone", "New countdown leader", "New silence" or "New adjustment layer". Reply created the clip; result_json {"clip", "name", "items": the items cut in (none when it was only made), "at", "dur"}.

*As a member:* a new color clip, bars, leader, silence or adjustment layer in a bin, cut in at the record playhead

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kind` | `string` | 1 | "color", "bars", "leader", "silence" or "adjustment" |
| `fill_json` | `string` | 2 | a color clip's fill, as above |
| `name` | `string` | 3 | shown in bins; empty: named as above |
| `bin` | `uint64` | 4 | the bin it is listed in; 0: none |
| `cut_in` | `bool` | 5 | cut it in at the record playhead |
| `patch_json` | `string` | 6 | {"V1": track id, "A1": ...}: where the source's tracks are patched; empty: each to the track of its name |

### `Isolate` <a id="isolate"></a>

A second window to correct: an adjustment layer named "Window" cut in over picture item `item` for the whole of it, on the first picture track above the item's with nothing there (a new one if none is free), with an ellipse in the middle as its mask (centre [0.5, 0.5], size [0.4, 0.5], feathered 40 pixels). Its correction is done to what is below it inside the ellipse, on top of the item's own. One undo step, "Isolate". Reply created the layer's item; result_json {"item", "source" (the ellipse's id in its matte stack), "clip", "track"}.

*As a member:* a masked adjustment layer over a picture item: a second window to correct

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |

### `MakeWaveforms` <a id="makewaveforms"></a>

Make the waveforms (sound peaks) files are missing, in the background, one file at a time, held while the picture moves: for files whose peaks ingest didn't make (taken in by hand, a failed run). Files with peaks already, or no sound, are left out. A file whose library went away while it waited (moved, its drive unplugged) fails, said as the library being away, and nothing is made where it was; ask again once it is back. Answers {"queued": n}; Status.waveforms says how far.

*As a member:* make the waveforms files are missing, in the background

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>" |
| `project` | `bool` | 2 | Also the open project's files with sound, as GetProjectMedia lists them (every file of its own library and the files it uses of others). |
| `cancel` | `bool` | 3 | Drop what is queued instead (the file being made is finished); answers {"cancelled": n}. |

### `SetTrackColor` <a id="settrackcolor"></a>

A track's color (its property `editbrain.color`) set or taken off, one undo step. The tracks of a collapsed super track are colored together: the one lane is one color. result_json {"tracks" (those colored)}.

*As a member:* a track's color, its lane's tracks with it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the track's |
| `track` | `uint64` | 2 | the track |
| `color` | `string` | 3 | a color's name or "#rrggbb"; empty: the color taken off |

### `ShowTakePlace` <a id="showtakeplace"></a>

A take shown at about the place in it that a place on its scene's page comes to: the take is loaded in the source monitor, which becomes the active one, parked there. The place is anywhere down the scene's lines, action and headings too: `place` is a line's number (the scene's, as GetScript lists them) plus how far down that line, so 12.5 is half way down line 12. A line the pass says is where the pass says it. Anywhere else is worked out from the lines the pass says either side: between the end of the one before and the start of the one after, as far along as the place is through the words written between them (action, a speech not said and a parenthetical count by their words; a heading, a character's name, a transition and a note take no time). Before the first line a pass says, or after its last, the place is reckoned at the pace the pass says its lines, no further than the pass before or after it, or the take's ends. Refused when the take is not lined up with the scene, or says none of its lines. Nothing in the project changes: no undo step. result_json {"clip", "name", "pass", "at" (flicks, the clip's time), "after": the line said before the place (null: none), "before": the line said after it (null: none; both the place's own line when the pass says it), "said": whether the pass says that line}.

*As a member:* a take shown in the source monitor at about a place on its scene's page

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `clip` | `uint64` | 2 | the take |
| `pass` | optional `uint32` | 3 | the pass, from 1; unset: the one that says the lines nearest either side of the place (of those as near, the last) |
| `place` | `double` | 4 | a line's number plus how far down it, 0 to 1 |
| `find_only` | `bool` | 5 | answered only: the source monitor is left as it is |

### `SetSlates` <a id="setslates"></a>

How the open project's clip names are read as slates, for the Page's setups, scenes, performances and the sync map. A project setting, the same for everyone working in it (the project's property editbrain.slates); a project that has not set it goes by each machine's preference slates.default ("us" unless set). One undo step.

- "us": the setup is the scene and a letter: "36A-4b" is scene 36, setup 36A, take 4; with an episode, "3-12G_2" is scene 3-12, setup 3-12G, take 2. - "uk": slates are numbered on their own: "2A_4_1" is scene 2A, slate 4, take 1, its setup "2A_4". A name that is not three parts is read as "us". - "pattern": the production's own, in `pattern`, written with {scene}, {setup} (a setup's letters), {slate} (a slate's number), {take} and {any} (anything, not kept), the rest standing for itself: "{scene}_{slate}_{take}", "S{scene} T{take}". It needs {take}, and {scene} or {slate}. A name it does not fit is read as "us".

Whatever the style, what follows the slate in brackets ("(synced)") is not read. result_json {"style", "pattern"} as now set.

*As a member:* how the open project's clip names are read as slates: scene, setup and take

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `style` | `string` | 1 | "us", "uk" or "pattern"; empty: the project's own taken off, the machine's default again |
| `pattern` | `string` | 2 | for "pattern" |

### `SetSlateFrom` <a id="setslatefrom"></a>

Which of its name and its sound file a take's slate is read from, for clips whose two disagree (GetSlateDifferences). `from` "sound": the Page puts the take in the setup and gives it the take the recorder was told, as its sound file says now (kept on the clip, the property editbrain.slate_from, so it holds with the file away); a clip whose file says nothing is left as it is. "name": its name, as before, and it is not listed as differing again. Empty: the choice taken off. One undo step. result_json {"set": [the clips changed]}.

*As a member:* takes' slates read from their names or from what their sound files say

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the clips |
| `from` | `string` | 2 | "name", "sound", or empty |

### `DeleteTranscript` <a id="deletetranscript"></a>

Delete media's transcripts from their libraries, fixes and all: word tips, the Transcript panel and cutting by text then have nothing for them. Refused for one being transcribed (CancelTranscribe it first). The reply's result_json is {"deleted": n}.

*As a member:* delete media's transcripts

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>" |

### `EditList` <a id="editlist"></a>

A change to the open project's edit list, as one step of its own undo (apart from the project's). The reply's result_json is GetEditList's answer, with "added": the ids of rows added.

*As a member:* change the edit list (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `add` | [`EditListAdd`](#editlistadd) | 1 | a row from words or marks |
| `remove` | [`EditListRows`](#editlistrows) | 2 | rows out of the list |
| `move` | [`EditListMove`](#editlistmove) | 3 | rows to another place |
| `insert` | [`EditListInsert`](#editlistinsert) | 4 | rows (as GetEditList gives them) put in: a paste |
| `cut_words` | [`EditListCutWords`](#editlistcutwords) | 5 | words cut out of a row: trimmed or split |
| `tracks` | [`EditListTracks`](#editlisttracks) | 6 | the tracks a row brings |
| `clear` | `bool` | 7 | every row out |
| `undo` | `bool` | 8 | the last change taken back |
| `redo` | `bool` | 9 | the change last undone made again |

One of `op`: `add`, `remove`, `move`, `insert`, `cut_words`, `tracks`, `clear`, `undo`, `redo`.

### `MakeSequenceFromEditList` <a id="makesequencefromeditlist"></a>

A new sequence of the edit list's rows end to end, in order, one undo step: each row its source's tracks (or those chosen), a clip's as its items, a sequence's pieces as items of their own (never the sequence nested), cut on frames. Tracks are added for every source track brought; the sequence takes the first row's rate and goes into bin `bin` if given. The list stays as it is. The reply's created is the sequence.

*As a member:* a sequence of the edit list's rows

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the new sequence's |
| `bin` | `uint64` | 2 | the bin it goes into; 0: none |

### `SetStorage` <a id="setstorage"></a>

The storage table: where ingest puts media on this machine, in order. Ingest fills the project's library part on the first destination with room (its drive's free space above what is kept free), then makes a new part on the next. Replaces the whole table; empty goes back to every media location by name, keeping 20 GB free on each. Kept in the settings (`storage <name> = <GB>`).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `destinations` | repeated [`StorageDestination`](#storagedestination) | 1 | in the order they fill |

### `SetMachineName` <a id="setmachinename"></a>

This machine's name, as the library parts it makes from now on are named (<project>_<id>_<machine>); parts made before keep theirs. First made from the computer's name. Refused if a file name couldn't hold it, or it holds _. Kept on this machine (machine.json beside the settings).

*As a member:* this machine's name, as library parts are named

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | as the folders will say it: fit for a file name, without _ |

### `AdoptLibrary` <a id="adoptlibrary"></a>

Make a library (every part of it) the open project's own: the one it ingests into from now on, its catalog saying it is the open project's. For a library whose project is gone, or one brought from another machine. Media already cut or binned is played from wherever it is, as before; the library the project had is left as it is. Refused with no project open, while a part is not there, or when the library is another project's own and that project is found (GetLibraries uses). result_json: {"library": its id, "was": the library the project had, or null}.

*As a member:* a library the open project's own from now on

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | its id (or a part's id, or folder) |

### `DeleteLibrary` <a id="deletelibrary"></a>

A library no project uses taken away with its media: every part's folder (the copies ingest made, its catalog, waveforms, proxies, thumbnails, transcripts) into the desktop Trash, and this machine no longer lists it. Originals used in place stay where they are. Refused while any project GetProjects lists uses its media or has it as its own, while a part is not there, or while an ingest into it is queued or running. result_json: {"parts": [{"path", "files", "bytes"}], "in_place" (originals that stay), "trashed": [where each part went] (empty on a dry run)}.

*As a member:* a library no project uses, with its media, into the Trash

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | its id (or a part's id, or folder) |
| `dry_run` | `bool` | 2 | only say what would go |
| `password` | `string` | 3 | the production's password (or recovery code) of a project it belongs to, when you aren't its owner |

### `SetUserName` <a id="setusername"></a>

Who you are, as projects' people lists and locks say it: first your full name as the system has it, else your login. Kept with this machine (machine.json). Refused empty, past 64 letters, or with a control character.

*As a member:* who you are, as projects' people lists and locks say

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | as others will read it ("Sam") |

### `FreeProjectLock` <a id="freeprojectlock"></a>

Take away the locks an engine left in a project once it has stopped: on this machine, its process is gone; from another, its heartbeat has not changed for 2 minutes by this machine's clock (GetPeople and Status.holds say it is stale). Every bin and sequence it held is free again. Refused while it may still be running.

*As a member:* a stale lock on a project not open here, taken away

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the project file; empty: the open one |
| `machine_id` | `string` | 2 | the engine's machine, as GetPeople gives it; empty: every stale engine |
| `pid` | `uint32` | 3 | the engine's process, as GetPeople gives it |

### `RemovePerson` <a id="removeperson"></a>

Take someone off a project's people list (GetPeople). Refused while they hold its lock. They are added again the next time they open it for editing.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the project file; empty: the open one |
| `machine_id` | `string` | 2 | as GetPeople gives it |
| `user` | `string` | 3 | as GetPeople gives it |

### `Hold` <a id="hold"></a>

Hold a bin or sequence of the open project, as opening a bin or a sequence in the timeline does: only this engine may change it until LetGo, closing the project, or idle release. Refused, naming who holds it ("open on Edit 2 (Sam) since 14:02"), while someone else does, unless take_over and their engine has stopped (Status.holds says stale).

*As a member:* a bin or sequence held by this engine: only it may change it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | a bin or a sequence |
| `take_over` | `bool` | 2 | take it from an engine that has stopped |

### `LetGo` <a id="letgo"></a>

Let go of a bin or sequence this engine holds (its bin closed, the sequence out of the timeline): free for anyone. Nothing when it isn't held here.

*As a member:* a bin or sequence this engine holds, free for anyone

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | a bin or a sequence |

### `AskFor` <a id="askfor"></a>

Ask whoever holds a bin or sequence to give it up: they see it in Status.asks, with Give it and Keep it (AnswerAsk). Given, it is this engine's at once. With no answer after 3 minutes and their machine idle for 1, theirs gives it up by itself. The answer shows in Status.asks (mine) until the next AskFor or LetGo of it.

*As a member:* ask whoever holds a bin or sequence to give it up

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | a bin or a sequence someone else holds |

### `AnswerAsk` <a id="answerask"></a>

Answer an ask for something this engine holds (Status.asks).

*As a member:* give up what someone asked for, or keep it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the bin or sequence asked for |
| `machine_id` | `string` | 2 | who asked, as Status.asks gives it |
| `pid` | `uint32` | 3 | as Status.asks gives it |
| `give` | `bool` | 4 | true: let go of it for them; false: keep it |

### `SetIdleRelease` <a id="setidlerelease"></a>

Idle release for the open project: when nobody has sent this engine a command for `minutes`, it lets go of every bin and sequence it holds (they stay open, and the next change takes each back if it is still free). A project setting, the same for every engine working in it, kept in the project (not in exported settings); for now anyone may change it, and every engine shows who did (Status.idle_release.by). On at 30 minutes until set.

*As a member:* the open project's idle release, the same for everyone

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `on` | `bool` | 1 | give up locks when idle |
| `minutes` | `uint32` | 2 | after how long with no command: 1 to 1440 |

### `RenameLibraryFolders` <a id="renamelibraryfolders"></a>

A library's part folders renamed to match how parts are named now: <project>_<library id, first 6>_<machine>, then _part2 and on, the project being the one the library was made for (else its folders' own name). After a project is renamed, or for a library from before parts were named so. Only parts this machine writes are renamed; another machine's are left for it ("later"), and so is one not there ("offline"). The engine finds parts by id, so nothing that uses them changes. Refused while anything plays or an ingest into it runs. result_json: {"parts": [{"from", "to", "state": "renamed", "same", "later" or "offline", "note"}]}.

*As a member:* a library's part folders named as parts are named now

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | its id (or a part's id, or folder) |
| `dry_run` | `bool` | 2 | say what would be renamed, renaming nothing |

### `MoveMedia` <a id="movemedia"></a>

Media into another library, done properly: each file (and its alpha element) into this machine's own part of that library under a media id of its own, with its proxies, waveform, thumbnails and transcript (its word fixes too); every project found using it (GetProjects) relinked to it, the open one as one undo step, the rest in their files; then it leaves the library it was in, which keeps a note of where it went, so a project not found now is relinked as it next opens. A file used in place stays where it is. Files are linked where both libraries are on one drive, else copied. All or nothing: refused for media being ingested or transcribed, in a part another machine writes, already in that library, or used by a project someone has open elsewhere (naming who). result_json: {"moved": [{"from", "to"}], "projects": [{"name", "path", "open", "clips", "items"}], "refused": [why...]}; with dry_run nothing is done and "moved" says what would be, "to" empty.

*As a member:* media into another library, every project using it relinked

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keys` | repeated `string` | 1 | media keys, "<library>#<media id>" |
| `library` | `string` | 2 | where they go: a library's id (or a part's, or folder); empty: the open project's own |
| `dry_run` | `bool` | 3 | only say what would be done |

### `TakeInMedia` <a id="takeinmedia"></a>

Files put in a library's media folder by hand (from another library's, say) are never played from there unasked: a missing file is never looked for in another library's folder. This lists them and takes them in. A file whose library can be read (the same name, size and frame index there) is cataloged here under a new media id with its proxies, waveform, thumbnails and transcript (word fixes too); if its file is no longer in that library (moved, not copied), every project found using it is relinked to it and it leaves that library, as MoveMedia does. Any other file is ingested where it is. Refused for parts another machine writes, and (for a moved file) while a project using it is open elsewhere. result_json: {"files": [{"path", "bytes", "from": its media key there or "", "from_library": that library's folder name, "moved": its file gone from there, "to": its key here once taken in, "job": the ingest job, or null, "refused": why or null}], "projects": [{"name", "path", "open", "clips", "items"}]}; with dry_run nothing is done (the Media tab asks it of the chosen library).

*As a member:* files put in a library's folder by hand, taken in

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | a library's id (or a part's, or folder); empty: the open project's own |
| `paths` | repeated `string` | 2 | the files to take in; empty: every one found |
| `dry_run` | `bool` | 3 | only list them and say what would be done |

### `SetBinView` <a id="setbinview"></a>

Your view of the open project's bins (GetBinView), kept in the project under your name (SetUserName) so it follows you to every machine; never an undo step. Fields left out are kept as they are. Hiding is only a view: a hidden bin's clips still play in sequences, and anything that names it (match frame, Find in bin) still reaches it.

*As a member:* which bins you see in the open project (GetBinView)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `not_mine` | optional `bool` | 1 | hide bins someone else made (a bin from before bins recorded who made them is everyone's) |
| `show_all` | optional `bool` | 2 | every bin shown, hidden ones too (GetBinView still says why each would be hidden) |
| `hide` | repeated `uint64` | 3 | bins or folders hidden from your view (a folder: everything in it) |
| `unhide` | repeated `uint64` | 4 | bins or folders no longer hidden from your view |

### `HideFromOthers` <a id="hidefromothers"></a>

Bins you made hidden from everyone else (or shown again with on = false), one undo step. It isn't private: anyone who shows all bins sees it and works in it as usual, with the usual locking. Refused for a bin someone else made, or one from before bins recorded who made them.

*As a member:* bins you made, hidden from everyone else

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ids` | repeated `uint64` | 1 | bins |
| `on` | `bool` | 2 | true hides them from others; false shows them to others again |

### `SetLocationProxy` <a id="setlocationproxy"></a>

For one media location on this machine (SetMediaLocation): what plays from it in place of this machine's choice (SetProxy), say quarter for a shared or cloud location while local drives stay on Auto; and a proxy kind made of everything ingested into it, by the machine ingesting, so others read only the small files. Kept in this machine's settings (Status.location_proxy, Status.location_ingest_proxy). Unset fields stay.

*As a member:* what plays from a media location, and what ingest makes there

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `location` | `string` | 1 | a media location's name; required |
| `mode` | optional `string` | 2 | "" for this machine's choice, or a mode as SetProxy names them ("auto", "proxies", "originals", "quarter"...). |
| `ingest` | optional `string` | 3 | A proxy kind ("quarter", "half-sq") made at ingest; "" for none. |

### `MeasureLocation` <a id="measurelocation"></a>

How fast a media location reads on this machine (Status.location_read_mb_s). Auto measures each location its clips are in once, the first time they play here; this measures again, in the background (Status.location_measuring), or sets a speed known, say a link's. Auto then puts the originals of a location too slow for them on proxies, and GetRenderReads says how long a render will spend reading.

*As a member:* how fast a media location reads, measured again or set

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `location` | `string` | 1 | a media location's name; required |
| `file` | `string` | 2 | a file in it to read; empty: its biggest of the first few hundred |
| `mb_s` | `double` | 3 | set this speed instead of measuring; 0 measures |

### `IndexWords` <a id="indexwords"></a>

The transcripts of these media changed (a file written by hand; the engine's own fixes, FixWords and the commands beside it, are indexed as they are made): indexed again for SearchWords now, waiting up to a few seconds for it, and the scenes they are takes of lined up again where their words changed. The engine looks for changes itself as a project opens, after transcribing, and every few minutes.

*As a member:* transcripts just changed, indexed again for SearchWords (and the scenes they are takes of lined up again)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys |

### `RestoreBackup` <a id="restorebackup"></a>

A backup (GetProjects' `backup_of`: the copy of a project in one file kept as it was split into bins, "MyFilm (before bins)") copied to `to` as a project of its own, which OpenProject then opens (and splits, keeping no backup of itself) under its own id. Refused for a file that is not a backup, or if `to` exists. A backup itself is never opened: OpenProject refuses it.

*As a member:* a project's backup from before bins, copied as a project of its own

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `from` | `string` | 1 | the backup's file, whole path |
| `to` | `string` | 2 | whole path in a folder that exists |
| `open` | `bool` | 3 | the copy opened once it is made, as OpenProject opens it |

### `ExportFrames` <a id="exportframes"></a>

Frames of a sequence (or of a clip, as the source monitor plays it) saved as pictures, each its own file, as a job in the render queue (its id the reply; it shows with the renders, runs as they do, and is canceled as they are). Each is the picture as a render makes it, at the sequence's size (its first picture's for a clip), in full R'G'B'. Files are named "<name> <timecode>.<ext>", numbered past any there.

*As a member:* frames of a sequence or a clip saved as pictures

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | a sequence's id, or |
| `clip` | `uint64` | 2 | a clip's |
| `frames` | repeated `int64` | 3 | frames of its rate |
| `markers` | `bool` | 4 | every marker's frame as well (a sequence's, a clip's) |
| `marks` | `bool` | 5 | its marked in and out as well |
| `folder` | `string` | 6 | whole, a folder that is there; empty for the output folder |
| `format` | `string` | 7 | "png" (8-bit, the default), "tiff" (16-bit) or "jpeg" |
| `name` | `string` | 8 | the files' name before the timecode; empty for the sequence's or clip's |
| `width` | `uint32` | 9 | A size other than its own: even, 2 to 16384 pixels a side, both or neither; the picture fitted in it. |
| `height` | `uint32` | 10 | with width |

### `FastTrackIngest` <a id="fasttrackingest"></a>

Fast-track ingest, "I'm not editing": while on, camera files are decoded on the graphics card (FFmpeg's CUDA hwaccel, done again on the processor if that fails), the transcodes run at normal priority and more of them at once while the processor has cores idle, and transcription, proxy making and new thumbnails wait until they are done; the shell holds playback and the timeline, saying why. It goes off when asked, or by itself once the ingest it was on for is done (nothing queued or running), and everything is as it was. A job already running when it goes on carries on as it started. Status ingest_fast_track says whether it is on. Not kept past the engine's life. Ingest otherwise stays gentle: the lowest priority, two at a time, decoded on the processor.

*As a member:* ingest at full speed, editing held, until it is done (control.proto)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `on` | `bool` | 1 | true fast-tracks, false goes back to normal |

### `ExportInterchange` <a id="exportinterchange"></a>

A sequence written for another edit system (Resolve, Avid, Premiere, Pro Tools...): "otio" (OpenTimelineIO's JSON: every track, transitions, markers, each clip's file and timecode, and what only editbrain reads under metadata.editbrain), "edl" (CMX 3600: one list for each picture track, the first four sound tracks with V1's) or "xml" (Final Cut Pro 7 XML, Premiere's: every track, transitions, markers, linked clips, each sound clip's level and pan) or "aaf" (for Pro Tools, Media Composer and Resolve: every track, dissolves, markers, picture referred to by file, reel and timecode, and sound carried as media with handles, each clip's level and pan with its track's mixed in, as Audio Gain and Audio Pan), "fcpxml" (Final Cut Pro's FCPXML 1.9, which Resolve reads too: the first picture track as the spine, every other track connected to it in a lane, dissolves on the first picture track, markers), or "ale" (an Avid Log Exchange table of the clips the cut uses, each once: name, tape, start, end and duration of the whole clip, its tracks, rate and file's name; sent beside an EDL). Source times are written from midnight, each clip's start timecode included. The reply's result_json is {"files": [paths written], "format", "sequence", "report": {"notes": [{"what", "count", "examples"}]}}: what the format could not carry.

*As a member:* a sequence written as OTIO or EDLs, for another edit system

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `format` | `string` | 2 | "otio", "edl", "xml" (Final Cut Pro 7 XML), "fcpxml", "aaf" or "ale"; empty: by the path's extension |
| `path` | `string` | 3 | the file, whole; with several EDLs, each named "<name> V2.edl" beside it |
| `start_timecode` | `string` | 4 | the record timecode of the sequence's first frame; empty for 01:00:00:00 |
| `drop_frame` | `bool` | 5 | timecode counted drop-frame (29.97 and 59.94 only; EDL, AAF) |
| `tracks` | repeated `string` | 6 | track labels to write ("V1", "A2"); none for all |
| `sound` | `string` | 7 | AAF's sound: "embed" (inside the AAF, one file to send; the default), "beside" (WAV files in a folder "<name> sound" next to it) or "link" (none carried: sound referred to by its files, as picture is) |
| `handles` | `double` | 8 | AAF: seconds of media either side of each sound clip; 0 for 2 |
| `unagreed_voices` | `string` | 9 | As Render's: "go" writes it with synthetic speech in voices not marked as agreed; empty, where there is some, writes nothing and answers {"ask": "unagreed_voices", ...}. |

### `ImportInterchange` <a id="importinterchange"></a>

A cut from another edit system (OTIO, EDL, FCP 7 XML, FCPXML or AAF; an .fcpxmld bundle by its folder) made into a new sequence, one undo step: each clip in it found among the project's clips (by editbrain's own note in a file it wrote, else the file's path, its file name, the clip's name or its reel); picture and sound of one clip at one place cut in linked; a clip found nowhere left out with a red marker "Missing: <name>" where it was. The reply's `created` is the sequence, and its result_json {"sequence", "placed", "missing": [{"name", "path", "reel", "track", "at"}], "format", "report": as ExportInterchange's}.

*As a member:* an OTIO or EDL made into a new sequence of the project's clips

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the file |
| `format` | `string` | 2 | "otio", "edl", "xml", "fcpxml" or "aaf"; empty: by its extension (an .xml holding FCPXML is read as that) |
| `rate_num` | `int64` | 3 | an EDL's frame rate (it carries none), e.g. 24000/1001 |
| `rate_den` | `int64` | 4 | with rate_num |
| `name` | `string` | 5 | the new sequence's name; empty for the file's own |
| `bin` | `uint64` | 6 | a bin to put it in; 0 for none |

### `RenderTimeline` <a id="rendertimeline"></a>

Timeline renders (the render cache): a sequence's picture, stretch by stretch, flattened into media that plays in place of what it covers, so what can't play live (many layers, heavy effects) plays. Stretches are cut at every edit point; each is named by everything that makes its pixels, so an edit makes its render stale (never shown) and undo, or a ripple that moves it, keeps it. Rendered from originals as Output renders, DNxHR HQX 10-bit at the canvas's size, in the project's library's render folders; in the render queue (status renders, `timeline` true), held still while the picture moves. Sound is never rendered.

RenderTimeline queues the stretches of [from, to) not rendered yet ("needing": those the render bar says will or may drop frames; else all). The reply's result_json is {"queued": n stretches, "rendered": n already rendered, "jobs": [ids]}. Refused, naming the library, while a library the sequence plays from can't be found: still being looked for (waited for some seconds first while the picture is still), or in none of this machine's media locations.

*As a member:* a sequence's stretches rendered into the render cache, to play in place of what they cover

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `from` | `int64` | 2 | flicks from its start |
| `to` | `int64` | 3 | flicks; 0 for its end |
| `needing` | `bool` | 4 | only the stretches that need it (yellow and red on the render bar) |

### `DeleteRenders` <a id="deleterenders"></a>

The renders of a sequence's stretches in [from, to) deleted (they play live again). The reply's result_json is {"deleted": n, "bytes": n freed}.

*As a member:* a sequence's stretches' renders deleted from the render cache

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `from` | `int64` | 2 | flicks |
| `to` | `int64` | 3 | flicks; 0 for its end |

### `GetRenderBar` <a id="getrenderbar"></a>

The render bar of a sequence: its stretches that are rendered, rendering or queued, or would drop frames played live. The reply's result_json is {"stretches": [{"from", "to" (flicks), "state": "rendered", "rendering", "queued", "may" (may drop frames) or "will" (will drop frames), "why"}], "version": status renders_version}; stretches that play live and are not rendered are left out.

*As a member:* what of a sequence is rendered, rendering, or needs rendering

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |

### `RenderItems` <a id="renderitems"></a>

Item renders: each item's picture with its correction, effects, Transform, mask, frame and keyframes (its opacity too) drawn alone on a transparent canvas and kept with its alpha (DNxHR HQX premultiplied, an FFV1 16-bit gray alpha element beside it), in chunks of 96 of its clip's own frames on a grid from the clip's first, so trimming or moving the item keeps them. Played in its place, landing by its blend mode, in its track matte; a transition on it stays live. Items that can't be (a title or still, a clip at another rate, an adjustment layer, a track matte's picture, a clip whose OpenFX effects take what lies under it as a second picture) are skipped. The reply's result_json is {"queued": chunks, "rendered": chunks already rendered, "skipped": items, "jobs": [ids]}.

*As a member:* picture items rendered with their effects, kept with their alpha, to play in their place

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `items` | repeated `uint64` | 2 | its picture items |

### `DeleteUnusedRenders` <a id="deleteunusedrenders"></a>

The render cache's keeping (Settings ▸ Render cache). Each sequence claims the renders its cut uses (project, sequence, editor), renewed as it plays; a claim not opened for renders.lapse_days (30) lapses unless the sequence keeps its renders (its "editbrain.keep_renders"). A render is claimed (never deleted by itself), recent (let go of by a claim, or made, within renders.recent_days, 14: undo history or a just-changed cut) or unclaimed. A clean-up deletes the unclaimed, then while over the cap (renders.cap_pct of the drive, 10) the recent oldest first; claimed never. Run while still every few minutes, when a project opens, and by this command; more than renders.ask_gb (50) waits for a yes (status renders_ask). Deleted renders are marked first and removed ten minutes later. Rendering stops below renders.stop_pct (10) free on the drive. The reply's result_json is {"deleted", "bytes", "asked" (nothing deleted: confirm), "would", "lines"}.

*As a member:* the render cache cleaned up by its rules, or as asked

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `confirm` | `bool` | 1 | yes to a clean-up over renders.ask_gb |
| `recent` | `bool` | 2 | everything unclaimed and recent, not only what the rules say |
| `claim` | `string` | 3 | one claim's renders (its file, as GetRenderCache's rows say), whatever their state |

### `GetRenderCache` <a id="getrendercache"></a>

The render cache as Settings ▸ Render cache shows it. The reply's result_json is {"dirs", "used", "cap", "drive_size", "drive_free" (bytes), "claimed", "recent", "unclaimed" (bytes), "rows": [{"claim", "project", "sequence", "name", "editor", "machine", "opened" (unix seconds), "kept", "claimed", "recent" (bytes), "mine", "this_project", "lapsed"}], "low_space", "rules": {"cap_pct", "recent_days", "lapse_days", "stop_pct", "ask_gb"}, "ask": a clean-up waiting for a yes, or null}.

*As a member:* the render cache: what it holds, by sequence, and its rules

No fields.

### `MeasureMachine` <a id="measuremachine"></a>

System analytics (Settings ▸ System analytics ▸ Measure this machine): where this machine's limits are. Each kind of picture in the open project (originals and the proxies made of them) is decoded on every decode thread at once for a few seconds; the GPU composites layers off screen, plain and with a blur; every media location the project reads from is read again. Runs in a thread of its own (status analytics says its progress), kept beside the engine's settings (analytics.json), used by the render bar, and refined when playback drops frames where it said they would not. The reply's result_json is {"started", "kinds"}, {"stopping"}, or {"forgot"}.

*As a member:* System analytics: this machine's limits measured on the open project's footage

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `stop` | `bool` | 1 | the measurement under way stopped |
| `forget` | `bool` | 2 | the results forgotten: the render bar back to rough figures |

### `GetAnalytics` <a id="getanalytics"></a>

What System analytics measured. The reply's result_json is {"results": {"at" (unix seconds), "threads", "gpu_name", "kinds": {key: {"label", "fps", "file_bytes", "frame_bytes", "refined"}}, "gpu": {"canvas", "layer_ms", "effect_ms"}, "locations": {name: [MB/s, where]}, "copy_mb_s", "machine" (processor, threads, memory, GPU and its video memory; on Apple silicon its share of the unified memory), "gpu_memory" (bytes), "reference": [{"what", "codec", "width", "height", "fps"}] the pictures the engine cuts as they are (DNxHR HQX, ProRes 422 HQ) decoded at HD and UHD whatever the project holds} or null, "lines": what it says in plain words at the open sequence's rate, "measuring": progress or "", "failed": the last measurement's failure or "", "fps", "other_machine": the machine the results (or the speeds measured while playing, let go at start) were made on when not this one, else "", "this_machine"}.

*As a member:* System analytics: what this machine plays live, as measured

No fields.

### `BeginDrag` <a id="begindrag"></a>

Dragging on a timeline, worked out by the engine so every interface drags alike (the drag-and-drop plan; docs/engine.md, Dragging). The pointer decides where: the track under it takes the piece taken hold of (for clips, their first track of its kind), the others keep their places beside it; the patch, the track selectors and the sequence's marks never enter. Two modes: overwrite (what is under is replaced; a move leaves a gap where it was) and insert (room opens where it lands, on its tracks and every sync-locked one; a move closes up where it was). Each update makes the edit in the engine's preview (the monitor plays it, GetTimeline preview reads it), refused before the drop if it can't be made (a locked track), its reason said. One drag at a time; beginning one drops any other.

BeginDrag's result_json: {"drag", "dur" (flicks, how much it covers), "pieces": [{"item", "track", "start", "dur"} or {"clip", "tracks", "source_in", "dur"}]}.

*As a member:* a drag on a timeline taking hold: pieces of it, or clips from outside

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence dragged on |
| `items` | repeated `uint64` | 2 | the sequence's pieces moved (or copied, with duplicate) |
| `clips` | repeated [`DragClip`](#dragclip) | 3 | or clips or sequences from outside, laid end to end |
| `grab` | `int64` | 4 | Where the pointer took hold, flicks: in sequence time for items; for clips, how far into them (0: the head follows the pointer). |
| `grab_track` | `uint64` | 5 | items: the track the pointer took hold on |
| `duplicate` | `bool` | 6 | items: copies go, the pieces stay |

### `UpdateDrag` <a id="updatedrag"></a>

Where the pointer is and the keys. The result_json is the Proposal: {"valid", "reason" (why not, one line), "mode", "label" (the undo step's name), "by" (flicks in time), "track_step", "at" (where the head lands), "dur", "items": [{"item" or "clip" and "source_track", "track" (a track id, or "new video 1"), "start", "dur"}], "ripple" (track ids an insert moves along), "new_tracks": [{"kind", "number", "name"}], "snap": {"at", "to" ("edge", "marker", "playhead", "start", "end", "where it was"), "edge" ("head", "tail")} or null, "warnings", "sync_breaks": [{"item", "track", "offset"}], "placed" (clips: where each source track went)}.

*As a member:* where the drag lands as the pointer and keys say: the Proposal, made in the preview

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `drag` | `uint64` | 1 | as BeginDrag replied |
| `at` | `int64` | 2 | flicks under the pointer |
| `track` | `uint64` | 3 | the track under the pointer; 0 for none |
| `beyond` | `int32` | 4 | Past the last track of beyond_kind ("video": above the top one, "audio": below the bottom one) by this many tracks' room: new tracks made for what goes there. |
| `beyond_kind` | `string` | 5 | "video" or "audio", with beyond |
| `mode` | `string` | 6 | "overwrite" (the default) or "insert" |
| `hold_time` | `bool` | 7 | items stay where they are in time, moving only across tracks |
| `snap` | `bool` | 8 | snap the dragged heads and tails to edges within snap_reach |
| `snap_reach` | `int64` | 9 | flicks: how near an edge must be to catch |
| `playhead` | `int64` | 10 | flicks: snapped to as well, with has_playhead |
| `has_playhead` | `bool` | 11 | playhead is set |

### `CommitDrag` <a id="commitdrag"></a>

The result_json: {"committed", "label", "reason" (why not), "proposal"}. Clips dropped into an empty sequence whose first clip has another size or frame rate: the sequence is matched to it first or kept, as `match_first` (else the preference "shell.match_first_clip") says, and the drop made again where it was let go ("matched": the format as said); told to ask, nothing is kept, the drag stays under way and the answer is {"committed": false, "ask": "match_first", "clip", "sequence", "text", "choices"}: send it again with the choice, or CancelDrag. A sequence of another frame rate dropped into an empty one is asked about the same way, as EditByMarks asks ({"committed": false, "ask": "match_rate", ...}): sent again with `match_first` "match", the empty sequence takes its rate and size and the drop is made.

*As a member:* let go: the drag's edit kept as one undo step, or nothing if refused

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `drag` | `uint64` | 1 | as BeginDrag replied |
| `match_first` | `string` | 2 | "match" or "keep"; empty: as the preference says |

### `CancelDrag` <a id="canceldrag"></a>

The drag under way dropped, its preview taken back: nothing changes. The result_json: {"cancelled"} (false with none under way).

*As a member:* the drag dropped: nothing changes

No fields.

### `IntoSync` <a id="intosync"></a>

Pieces out of sync with their linked pieces (flagged editbrain.out_of_sync, by flicks: GetTimeline's item props) put back in sync, one undo step: moved by the offset into line (Move by overwrite), or with `slip` their content slipped by it, where they are. Each is put back only while still out (fixing one fixes its partner too); those in sync are left. The result_json: {"fixed": [ids], "skipped": [ids]}.

*As a member:* pieces out of sync with their linked ones put back: moved, or their content slipped

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `items` | repeated `uint64` | 1 | item ids |
| `slip` | `bool` | 2 | slip their content instead of moving them |
| `label` | `string` | 3 | the undo step's name; empty for "move into sync" or "slip into sync" |

### `AddDevice` <a id="adddevice"></a>

A device: one clock, a camera or a recorder, known by its name, serial, reel or the folder it was ingested from. Replies with its id.

*As a member:* a camera or recorder: one clock (docs/sync-multicam-spec.md)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | shown in the sync map and as the angle's name |
| `kind` | `string` | 2 | "camera" or "recorder" |
| `serial` | `string` | 3 | the camera's serial number, if known |
| `reel` | `string` | 4 | its reel or card name, if known |
| `folder` | `string` | 5 | the folder its files were ingested from, if that is how it is known |
| `label` | `string` | 6 | the undo step's name; empty for "new device <name>" |

### `SetDevice` <a id="setdevice"></a>

Clips given device `device` (0 takes their device away).

*As a member:* clips given a device

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clip ids |
| `device` | `uint64` | 2 | a device's id; 0 takes the clips' device away |
| `label` | `string` | 3 | the undo step's name; empty for "set device" |

### `SetSyncRole` <a id="setsyncrole"></a>

Clips' or devices' sync role: "self" (production sound on the file: nothing to sync), "scratch" (reference sound, matched to a recorder), "picture" (no sound), "sound" (a recorder's file); "" takes a clip's own away, so its device's applies.

*As a member:* clips or devices: self-synced, scratch, picture only, sound only

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `targets` | repeated `uint64` | 1 | clip or device ids |
| `role` | `string` | 2 | self, scratch, picture or sound; "" for none of its own |
| `label` | `string` | 3 | the undo step's name; empty for "set sync role" |

### `SlipSource` <a id="slipsource"></a>

A clip moved `delta` flicks later on the event clock by hand (method "manual"): every use of it, in every group and timeline, follows. `lock` keeps it there through a solve.

*As a member:* a clip moved on the event clock by hand (every use follows), locked if asked

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip with a place on the event clock |
| `delta` | `int64` | 2 | flicks: later on the event clock if positive |
| `lock` | `bool` | 3 | keep it there through a solve |
| `label` | `string` | 4 | the undo step's name; empty for "slip source" |

### `LockSource` <a id="locksource"></a>

Clips locked (kept as they are by a solve) or let go.

*As a member:* clips kept as they are by a solve, or let go

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clips with a place on the event clock |
| `locked` | `bool` | 2 | true to lock, false to let go |
| `label` | `string` | 3 | the undo step's name; empty for "lock source" or "unlock source" |

### `AddAngle` <a id="addangle"></a>

Device `device` added to multicam group `group` as an angle (named `name`, else after the device), last in the tile order. The group's origin stays, so no cut moves.

*As a member:* a device added to a multicam group as an angle; no cut moves

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `group` | `uint64` | 1 | a multicam group's id |
| `device` | `uint64` | 2 | a device's id |
| `name` | `string` | 3 | the angle's name; empty for the device's |
| `label` | `string` | 4 | the undo step's name; empty for "add angle" |

### `RemoveAngle` <a id="removeangle"></a>

Angle `angle` taken out of group `group`. Items playing it stay where they are and say they have lost their angle (they play nothing until switched).

*As a member:* an angle taken out of a group; its cuts stay, flagged

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `group` | `uint64` | 1 | a multicam group's id |
| `angle` | `string` | 2 | the angle's name |
| `label` | `string` | 3 | the undo step's name; empty for "remove angle <angle>" |

### `SetEventRange` <a id="seteventrange"></a>

A group's event range set to [start, end], flicks of group time.

*As a member:* a group's event range trimmed or extended

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `group` | `uint64` | 1 | a multicam group's id |
| `start` | `int64` | 2 | flicks of group time |
| `end` | `int64` | 3 | flicks of group time, after start |
| `label` | `string` | 4 | the undo step's name; empty for "set event range" |

### `SplitGroup` <a id="splitgroup"></a>

Group `group` split at group time `at`: a new group from there (replied), items playing the old one from `at` on moved onto it at the same moment.

*As a member:* a group split in two at a time; nothing on a timeline moves

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `group` | `uint64` | 1 | a multicam group's id |
| `at` | `int64` | 2 | flicks of group time, inside its event range |
| `label` | `string` | 3 | the undo step's name; empty for "split group" |

### `SetAngleOrder` <a id="setangleorder"></a>

A group's angles put in this order (the grid's tiles), every angle once.

*As a member:* a group's angles in tile order

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `group` | `uint64` | 1 | a multicam group's id |
| `angles` | repeated `string` | 2 | every angle's name once, in tile order |
| `label` | `string` | 3 | the undo step's name; empty for "set angle order" |

### `SetAudioPolicy` <a id="setaudiopolicy"></a>

A group's audio policy: {"scope": "video" | "audio" | "both", "reference": an angle's name whose sound is the group's, "follow": true for sound following picture}.

*As a member:* a group's audio rules: switching scope, reference sound, follow

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `group` | `uint64` | 1 | a multicam group's id |
| `policy_json` | `string` | 2 | a JSON object: scope, reference, follow |
| `label` | `string` | 3 | the undo step's name; empty for "set audio policy" |

### `SolveSync` <a id="solvesync"></a>

Place sources on the event clock by their sound (docs/sync-multicam-spec.md "Sync solver"; docs/engine.md "Solving sync"): each source's loudest clean channel matched against the master recorder (the longest sound file unless named) and against what is placed already, around its timecode where that can be trusted, with drift fitted along the overlap; every overlapping pair matched and the offsets solved together. Ambiguous matches are flagged and not written; locked sources kept; self-synced clips skipped (matched like the rest with "all"); picture with no sound placed by trusted timecode. One undo step (none with "place" false: only the reply). Replies (result_json) {"master", "event_clock", "matches", "clips": [{"id", "name", "placed", "method", "offset", "rate", "ppm", "confidence", "against", "windows", "residual_ms", "drift_over_clip_frames", "timecode_differs_ms", "ambiguous", "why"}]}.

*As a member:* every source placed on the event clock by its sound, with drift; one undo step

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the sources; none: every clip |
| `options_json` | `string` | 2 | {"master": a clip id, "window": seconds searched around a timecode estimate (3), "all": true to match self-synced clips too (cameras with their own sound, for a multicam of them), "locks": false to match locked sources afresh, "place": false to write nothing}; empty for none |
| `label` | `string` | 3 | the undo step's name; empty for "solve sync" |

### `BuildGroups` <a id="buildgroups"></a>

Cluster the sources on the event clock into events (a gap longer than `max_gap` seconds starts another; gaps within an event are kept), each a multicam group of its devices (cameras first, then recorders), its origin the event's start. Clips with no device get one each. One undo step. Replies (result_json) {"groups": [ids]}.

*As a member:* sources on the event clock clustered into multicam groups, one an event

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clips with places on the event clock; none: every one |
| `name` | `string` | 2 | the groups' name ("Event 1", "Event 2"... with more than one); empty for "Event" |
| `max_gap` | `double` | 3 | seconds; 0 for 300 |
| `label` | `string` | 4 | the undo step's name; empty for "build groups" |

### `CutAndSwitch` <a id="cutandswitch"></a>

Cut at `at` and switch to `angle` from there on every multicam piece of the scope's tracks under it; at a piece's start, a switch with no cut. One undo step.

*As a member:* a cut at a time and an angle from there, on the multicam pieces of a scope

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `at` | `int64` | 2 | flicks, sequence time |
| `angle` | `string` | 3 | the angle's name |
| `scope` | `string` | 4 | video, audio or both; empty for video |
| `label` | `string` | 5 | the undo step's name; empty for "cut and switch to <angle>" |

### `SwitchRange` <a id="switchrange"></a>

Every multicam piece of the scope's tracks from `from` to `to` switched to `angle`, cut at the ends where they fall inside pieces; pieces playing no multicam are skipped.

*As a member:* every multicam piece in a range switched to an angle; other pieces skipped

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `from` | `int64` | 2 | flicks, sequence time |
| `to` | `int64` | 3 | flicks, after from |
| `angle` | `string` | 4 | the angle's name |
| `scope` | `string` | 5 | video, audio or both; empty for video |
| `label` | `string` | 6 | the undo step's name; empty for "switch range to <angle>" |

### `CutMulticam` <a id="cutmulticam"></a>

The multicam pieces of the scope's tracks cut at `at`, each side keeping its angle.

*As a member:* the multicam pieces cut at a time, each side keeping its angle (a punch-in's edges)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `at` | `int64` | 2 | flicks, sequence time |
| `scope` | `string` | 3 | video, audio or both; empty for video |
| `label` | `string` | 4 | the undo step's name; empty for "cut multicam" |

### `BeginLivePass` <a id="beginlivepass"></a>

Start a live pass on `sequence`: a transaction in which each RecordSwitch shows its angle at once from there on (the next switch taking over where it falls). With a punch-in, only switches inside it count and nothing outside it changes. Replies (result_json) {"take" (its name), "from", "punch", "latency_frames"}. One pass at a time.

*As a member:* a live pass: switches made as it plays, kept as a take

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `from` | optional `int64` | 2 | flicks where the pass starts; unset: the record playhead |
| `punch_in` | optional `int64` | 3 | flicks; with punch_out, only this range changes |
| `punch_out` | optional `int64` | 4 | flicks, after punch_in |
| `scope` | `string` | 5 | video, audio or both; empty for video |
| `label` | `string` | 6 | the take's name; empty for "Take N" |

### `RecordSwitch` <a id="recordswitch"></a>

One live switch: at `time` (unset: the record playhead, when it plays the pass's sequence), moved back by the latency offset (the preference multicam.latency_frames) onto the sequence's frames. Replies {"at", "applied", "why"}. With `sequence` and no pass under way, one is begun on it first as BeginLivePass does (its `scope` this one's), and the reply has "pass": what BeginLivePass answers.

*As a member:* one live switch: cut and switch at once, moved back by the latency

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `time` | optional `int64` | 1 | flicks, sequence time, as pressed |
| `angle` | `string` | 2 | the angle's name |
| `scope` | `string` | 3 | video, audio or both; empty for the pass's |
| `sequence` | `uint64` | 4 | the sequence a pass is begun on when none is under way; 0: none is begun |

### `EndLivePass` <a id="endlivepass"></a>

End the live pass. What it showed while playing is undone; `keep` then lays the take down exactly (each angle from its switch until the next, from its start, or its punch-in, to where it stopped, or its punch-out) and keeps it as a take (an editbrain.mc_take object: its sequence, scope, start, stop, punch-in and events), one undo step, replying with the take's id.

*As a member:* the pass kept as a take (one undo step) or dropped

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keep` | `bool` | 1 | keep the take; false drops the pass |
| `at` | optional `int64` | 2 | flicks where it stopped; unset: the record playhead, else the sequence's end |

### `ApplyTake` <a id="applytake"></a>

A take laid down again on its sequence (one undo step): each angle from its switch until the next, over the take's range, or from `from` to `to` within it.

*As a member:* a take's switches made again, over its range or one given

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `take` | `uint64` | 1 | the take's id |
| `from` | optional `int64` | 2 | flicks; only switches from here |
| `to` | optional `int64` | 3 | flicks; only switches before here |
| `label` | `string` | 4 | the undo step's name; empty for "apply <take>" |
| `sequence` | `uint64` | 5 | where to lay it down: another cut of the same group; 0 for the take's own sequence |

### `StepAngle` <a id="stepangle"></a>

Open a preview of the piece `item` switched to the next (`delta` 1) or previous (-1) angle in tile order that has something under it (skipping angles with no coverage there); Commit keeps it, Abort goes back. Replies {"preview", "from", "skipped"}.

*As a member:* a preview of the next or previous angle with coverage under a piece

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a piece playing a multicam |
| `delta` | `int32` | 2 | 1 for the next angle, -1 for the previous |

### `OpenMulticamGrid` <a id="openmulticamgrid"></a>

The multicam grid: the source monitor plays every angle of the groups sequence `sequence` plays, each in its tile, on the sequence's own frames, ganged to the record monitor at no offset (the record monitor must have the sequence open). The tile of the angle the cut plays is outlined as it plays. Reply json: as MulticamGridQuery's.

*As a member:* the source monitor shows a sequence's angles in tiles, ganged to the cut

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0 for the one the record monitor plays |
| `layout` | `uint32` | 2 | tiles a page: 1, 4, 9 or 16 (0 for 9) |
| `page` | `uint32` | 3 | which page of tiles, from 0 |
| `close` | `bool` | 4 | the grid closed instead: the source monitor let go of it |
| `clip` | `uint64` | 5 | A multicam group the source monitor holds, shown there with every angle in its tile instead of one: in the group's own time, with its sound, not ganged, the tile of its default angle (the one an edit from the source cuts in) outlined. Marks and edits stay the group's. `sequence` is ignored. |

### `MakeSyncedClip` <a id="makesyncedclip"></a>

A synced clip made by hand: a new clip beside `picture` in its bins, its picture tracks, then `sound`'s sound tracks lined up so the sound's clip time `offset` falls at the picture's clip time 0 (A1 on), then the picture's own sound as scratch tracks (labeled "scratch ..."). Both sources go on the event clock so, by hand and locked (the picture where it already is, else at its start timecode). One undo step. Replies with the new clip's id. With `by_marks`, `offset` is worked out from each clip's mark in.

*As a member:* a synced clip made by hand: picture and sound lined up (Sync mode, Sync by marks)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `picture` | `uint64` | 1 | the clip with the picture |
| `sound` | `uint64` | 2 | the clip with the sound |
| `offset` | `int64` | 3 | flicks: the sound's clip time at the picture's clip time 0 |
| `by_marks` | `bool` | 4 | line them up by each clip's mark in instead of `offset` |
| `name` | `string` | 5 | the new clip's; empty for the picture's name and " (synced)" |
| `label` | `string` | 6 | the undo step's name; empty for "Sync <name>" |
| `event_at` | `int64` | 7 | flicks: where the picture's time 0 goes on the event clock; 0 for its start timecode |

### `SetClipAudio` <a id="setclipaudio"></a>

Which sound tracks play, one undo step, sync untouched: a clip's cuts from now on start with the sound tracks not in `play` turned off (editbrain.off; a synced clip's scratch tracks start so); a piece (an item) is turned off unless its source track is in `play`.

*As a member:* which sound tracks play, for a clip's cuts from now or for pieces, no re-sync

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `targets` | repeated `uint64` | 1 | clips and sound items |
| `play` | repeated `string` | 2 | the source tracks that play ("A1", "A2") |
| `label` | `string` | 3 | the undo step's name; empty for "sound tracks that play" |

### `SetMonitorMarks` <a id="setmonitormarks"></a>

Marks the shell draws over a monitor's picture (the Titler's handles, say), in canvas pixels, sized in screen pixels, never into the canvas; shown only while the picture is still. marks_json: [{"line": [[x, y], [x, y]], "width": px} | {"square": [x, y], "size": px} | {"fill": [[x, y], ...]}, each with "colour": [r, g, b, a] (0 to 1) and optionally "frames": [first, end) the frames shown over]; "[]" or "" clears them.

*As a member:* marks the shell draws over a monitor's picture, while it is still

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | MONITOR_ACTIVE: the active one |
| `marks_json` | `string` | 2 | the marks, as above; "[]" or "" clears them |

### `SetAIPolicy` <a id="setaipolicy"></a>

The production's AI policy (docs/ai-policy.md), kept in the project file as one of its settings (beside the history, so no edit, undo or version reaches it) so it travels with it to every machine: which synthetic generation it allows ("none"; "local", models on this machine only; "services", this machine and services, the Assistant among them), and whether it is locked behind a password. Only this changes it, and it is not an undo step. Locked, changing it needs `unlock`, its password or the recovery code given when it was locked. A project without one is "services", unlocked; Status ai_policy_json says it. result_json {"level", "locked", "recovery"}: "recovery" (a new code, shown once) only when `lock` locks it.

*As a member:* the production's AI policy: none, this machine only, or this machine and services; locked by a password

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `level` | `string` | 1 | "none", "local" or "services"; empty: as it is |
| `unlock` | `string` | 2 | its password or recovery code, when it is locked |
| `lock` | `string` | 3 | a new password to lock it with; empty: unlocked after, unless keep_locked |
| `keep_locked` | `bool` | 4 | locked as it was (same password and recovery code), the level changed |

### `StartPass` <a id="startpass"></a>

Run a pass (docs/tracking-particles-spec.md): a background job over a clip's frames, one by one from `from_frame` towards `to_frame` (backwards if to is the smaller), in a worker process, writing a track annotation on the clip (kind "track.point" or "track.plane", `track`, or a new one named `name`). Held while a monitor plays. When it ends or is stopped, what it worked out is written into the track as one undo step (replacing the samples it covers); Status passes says how far it has got and Track what it has so far. A pass leaves checkpoints as it goes; a new run on the same track starts from the nearest one. Its recipe (kind, params, range) is kept on the track. With no `path`, the clip's picture file is found (a subclip's: its clip's). Reply created: the pass's id; result_json {"clip", "track", "from", "to"} as it was started.

*As a member:* a background pass over a clip's frames (a tracker), held while playing

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kind` | `string` | 1 | "point" (a point tracker), "learned" (the learned point tracker: BootsTAPIR), "plane" (a planar tracker), "solve" (the 3D camera: COLMAP, a track.camera), "segment" (an automatic mask followed through the shot: SAM 2.1; params {"item", "source", "seed" the frame of clicks to go from (the newest), "model", "memory_gb"}; it goes from the seed to the clicks either side, inside from..to, and writes into the source, not a track), "constant" (a test: the point in params, every frame) |
| `clip` | `uint64` | 2 | the clip the track belongs to |
| `track` | `uint64` | 3 | its track annotation; 0: a new one |
| `name` | `string` | 4 | a new track's name; empty: "Point n" |
| `path` | `string` | 5 | the clip's picture file (the client finds it from the clip) |
| `from_frame` | `int64` | 6 | the file's frame it starts on |
| `to_frame` | `int64` | 7 | the frame it ends on (inclusive) |
| `params_json` | `string` | 8 | the kind's own: {"x", "y"} where to start, {"pattern", "search"} box sizes... |
| `item` | `uint64` | 9 | A sequence item in place of `clip` and `path`: the clip it plays (a multicam piece: its angle's) and that clip's picture file. A "stabilize" pass on an item takes the item's stabilize track and model when `track` and params "model" are not given, and sets the item to use the pass's track, on (SetStabilize, an undo step "Stabilize"). |
| `range` | `string` | 10 | With `item`, the frames in place of from_frame and to_frame: "item" (the file frames the item plays, at its speed; a "stabilize" pass: twelve more either side where the file has them, so the smoothing has room at its cuts), "clip" (every frame of the file), "marks" (those the item plays between the record monitor's marks). Empty: as given. |
| `correct_json` | `string` | 11 | A point track put right by hand on from_frame: [x, y], shares of the picture. The track's sample there is set to it, sure (an undo step), and the pass goes on from it over what was tracked after; params' "x" and "y" are taken from it when not given. With to_frame the same as from_frame the sample is set and no pass is run (reply created 0). |

### `StopPass` <a id="stoppass"></a>

Stop a pass: what it worked out so far is written into its track.

*As a member:* a pass stopped; what it did so far kept

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the pass |

### `SetSpeed` <a id="setspeed"></a>

Items' speed (docs/speed-spec.md): their picture and sound played faster, slower, backwards or held on one frame, keeping their length (more or less of the clip plays) or what they play (they grow or shrink). One undo step; refused, with nothing changed, if an item would run past its media.

*As a member:* items' speed: faster, slower, backwards or a freeze (docs/speed-spec.md)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `items` | repeated `uint64` | 1 | the items, picture and sound alike (linked ones are not added) |
| `num` | `int64` | 2 | the rate as a fraction: clip time for each second of the item; |
| `den` | `int64` | 3 | 1/2 is 50%, 2/1 200%, -1/1 backwards, 0/1 a freeze; 1/1 takes the speed off |
| `keep_content` | `bool` | 4 | keep what plays (the item grows or shrinks), not its length |
| `ripple` | `bool` | 5 | with keep_content: what follows on its track moves with its end (else overwritten, or filler left) |
| `frames` | `string` | 6 | how frames between the clip's are made: "nearest", "blend", "flow", "flow_large"; empty: as it was |
| `sound` | `string` | 7 | a sound item at this speed: "left_out" (the default), "varispeed", "pitch_kept"; empty: as it was |
| `label` | `string` | 8 | the undo step's name; empty for "speed" |

### `AddInsert` <a id="addinsert"></a>

Put an audio effect on an insert chain (docs/compositing-audio-spec.md): a sound item's (its clip's sound, in its own time, before its level and fades) or a sound track's (its mix, after its items are joined, before its fader). At most 8 a chain. One undo step; reply result_json {"id": the insert's id, kept from now on}.

*As a member:* an audio effect put on a sound item's or track's insert chain (docs/compositing-audio-spec.md)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound item, a sound track, or a sequence (with bus) |
| `kind` | `string` | 2 | the effect (GetEffectKinds: "parametric_eq", "denoise", ...) |
| `position` | `int64` | 3 | where in the chain, 0 first; past the end or negative: last |
| `params_json` | `string` | 4 | its settings to start, {setting: number}; the rest at their defaults |
| `label` | `string` | 5 | the undo step's name; empty for "add insert" |
| `bus` | `string` | 6 | with target a sequence: the bus's chain ("master" or a bus's id) |
| `replace` | `string` | 7 | An insert of the chain, by its id: it is taken off (its keyframes with it) and the new one goes where it was, the same undo step. `position` is not looked at. |

### `RemoveInsert` <a id="removeinsert"></a>

Take an insert off its chain, and its keyframes ("insert.<id>.*") with it. One undo step.

*As a member:* an insert taken off, its keyframes with it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on |
| `insert` | `string` | 2 | its id |
| `label` | `string` | 3 | the undo step's name; empty for "remove insert" |
| `bus` | `string` | 4 | with target a sequence: the bus's chain ("master" or a bus's id) |

### `MoveInsert` <a id="moveinsert"></a>

Move an insert along its chain. One undo step.

*As a member:* an insert moved along its chain

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on |
| `insert` | `string` | 2 | its id |
| `position` | `int64` | 3 | its place in the chain as it is without it, 0 first; past the end or negative: last |
| `label` | `string` | 4 | the undo step's name; empty for "move insert" |
| `bus` | `string` | 5 | with target a sequence: the bus's chain ("master" or a bus's id) |

### `SetInsert` <a id="setinsert"></a>

Turn an insert on or bypass it, and change its settings. A setting with keyframes follows them ("insert.<id>.<setting>" in the owner's editbrain.keys: in the clip's time on an item, the sequence's on a track), whatever is set here. One undo step.

*As a member:* an insert on or bypassed, its settings changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on |
| `insert` | `string` | 2 | its id |
| `set_on` | `bool` | 3 | change on/bypassed, to `on` |
| `on` | `bool` | 4 | with set_on: true on, false bypassed |
| `params_json` | `string` | 5 | settings to change, {setting: number} (clamped to their ranges); others kept |
| `replace` | `bool` | 6 | the settings not given go back to their defaults |
| `label` | `string` | 7 | the undo step's name; empty for "insert settings" |
| `bus` | `string` | 8 | with target a sequence: the bus's chain ("master" or a bus's id) |

### `AddBus` <a id="addbus"></a>

A submix bus on a sequence (docs/compositing-audio-spec.md): tracks routed to it (SetRoute) are summed in its layout, through its inserts and fader, into the master. At most 15. One undo step; reply result_json {"id"}.

*As a member:* a submix bus on a sequence (docs/compositing-audio-spec.md)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `name` | `string` | 2 | empty: "Bus n" |
| `layout` | `string` | 3 | "mono", "stereo" (the default), "5.1" or "7.1" |
| `label` | `string` | 4 | the undo step's name; empty for "add bus" |

### `RemoveBus` <a id="removebus"></a>

Take a bus away: its tracks go back to the master. One undo step.

*As a member:* a bus taken away, its tracks back to the master

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `bus` | `string` | 2 | its id |
| `label` | `string` | 3 | the undo step's name; empty for "remove bus" |

### `SetBus` <a id="setbus"></a>

Change a bus or the master. One undo step.

*As a member:* a bus's or the master's name, layout, fader, mute, solo

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `bus` | `string` | 2 | its id, or "master" |
| `name` | `string` | 3 | a new name; empty: kept (the master's is Master) |
| `layout` | `string` | 4 | "mono", "stereo", "5.1", "7.1"; empty: kept |
| `set_gain` | `bool` | 5 | change its fader, to gain |
| `gain` | `double` | 6 | with set_gain: 0 to 16 (1 is 0 dB) |
| `set_mute` | `bool` | 7 | change mute, to mute (not the master) |
| `mute` | `bool` | 8 | with set_mute |
| `set_solo` | `bool` | 9 | change solo, to solo (not the master): a soloed bus leaves out the other buses and the tracks fed straight to the master |
| `solo` | `bool` | 10 | with set_solo |
| `label` | `string` | 11 | the undo step's name; empty for "bus" |

### `SetRoute` <a id="setroute"></a>

The bus a sound track feeds. One undo step.

*As a member:* the bus a sound track feeds

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a sound track |
| `bus` | `string` | 2 | a bus's id; empty or "master": the master |
| `label` | `string` | 3 | the undo step's name; empty for "route" |

### `SetFader` <a id="setfader"></a>

A fader: a sound track's gain (its editbrain.gain), or a bus's. One undo step.

*As a member:* a sound track's or a bus's fader

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound track, or a sequence (with bus) |
| `bus` | `string` | 2 | with target a sequence: "master" or a bus's id |
| `gain` | `double` | 3 | 0 to 16 (1 is 0 dB) |
| `label` | `string` | 4 | the undo step's name; empty for "fader" |

### `SetPanner` <a id="setpanner"></a>

A sound track's pan (its editbrain.pan): -1 left to 1 right. One undo step.

*As a member:* a sound track's pan

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a sound track |
| `pan` | `double` | 2 | -1 to 1 |
| `label` | `string` | 3 | the undo step's name; empty for "pan" |

### `StoreChainSnapshot` <a id="storechainsnapshot"></a>

Keep an insert chain as it is now in a slot ("a" or "b"), to compare two settings: RecallChainSnapshot puts it back. Kept with the chain's owner. One undo step.

*As a member:* an insert chain kept as A or B, to compare

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 2 | with target a sequence: "master" or a bus's id |
| `slot` | `string` | 3 | "a" or "b" |
| `label` | `string` | 4 | the undo step's name; empty for "store A" or "store B" |

### `RecallChainSnapshot` <a id="recallchainsnapshot"></a>

Put an insert chain back as StoreChainSnapshot kept it (its inserts' keyframes are kept by id, so an insert in both keeps them). One undo step.

*As a member:* an insert chain put back as it was kept

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 2 | with target a sequence: "master" or a bus's id |
| `slot` | `string` | 3 | "a" or "b" |
| `label` | `string` | 4 | the undo step's name; empty for "recall A" or "recall B" |

### `LearnNoise` <a id="learnnoise"></a>

Learn a noise reducer's floor (a "denoise" insert) from room tone: the sound its chain takes in over [from, to) (noise alone, a second or more), kept with the insert, which is set to use it ("mode" Learned) in place of the floor it tracks. On a sound item or track. One undo step; reply result_json {"bins", "seconds"}.

*As a member:* a noise reducer's floor learned from room tone

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track the insert is on |
| `insert` | `string` | 2 | the denoise insert's id |
| `from` | `int64` | 3 | flicks, sequence time |
| `to` | `int64` | 4 | flicks, sequence time |
| `label` | `string` | 5 | the undo step's name; empty for "learn noise" |

### `SetChainPreset` <a id="setchainpreset"></a>

Keep an insert chain as a chain preset (kinds and settings, not keyframes), in the presets folder beside the engine's settings (audio_chains); `remove` takes away one of the user's. Not an undo step.

*As a member:* an insert chain kept as a preset (or one removed)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the preset's name (one of the user's of the same name is replaced) |
| `target` | `uint64` | 2 | the chain kept: a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |
| `remove` | `bool` | 4 | take preset `name` away instead |

### `ApplyChainPreset` <a id="applychainpreset"></a>

Put a chain preset on a chain, in place of the inserts there (their keyframes go with them). One undo step.

*As a member:* a chain preset put on a chain

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | GetChainPresets' name |
| `target` | `uint64` | 2 | a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |
| `label` | `string` | 4 | the undo step's name; empty for the preset's name |

### `MakeCaptions` <a id="makecaptions"></a>

Captions from the transcript (docs/compositing-audio-spec.md): the words said over [from, to) on the sequence's timeline made into cues by the rules (a cue ends at a sentence's end when it can, at a speaker change, a pause or a picture edit, and keeps within the lines, characters, seconds and reading speed given), on a caption track, replacing the cues there over their time. One undo step (a new track another before it). Reply result_json {"track", "cues", "report": [what couldn't keep to the rules]}.

*As a member:* caption cues made from the transcript's words

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `track` | `uint64` | 2 | a caption track; 0: a new one |
| `from` | `int64` | 3 | flicks, sequence time |
| `to` | `int64` | 4 | flicks; 0: the end |
| `rules_json` | `string` | 5 | {"standard": "us_broadcast" (the default) \| "uk_broadcast" \| "streaming", and to change its rules "max_seconds", "min_seconds", "max_chars", "max_lines", "max_cps", "speaker": "dash" \| "name" \| "none", "break_at_cuts" true} |
| `language` | `string` | 6 | a new track's language (BCP 47) |
| `purpose` | `string` | 7 | a new track's purpose: "captions" (the default), "subtitles", "forced" |
| `label` | `string` | 8 | the undo step's name; empty for "make captions" |

### `AddCaption` <a id="addcaption"></a>

A caption cue on a caption track (on its frame grid, over nothing). One undo step; reply result_json {"item"}.

*As a member:* a caption cue put on a caption track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a caption track |
| `start` | `int64` | 2 | flicks |
| `dur` | `int64` | 3 | flicks |
| `text` | `string` | 4 | its lines, split by "\n" |
| `speaker` | `string` | 5 | who says it; empty: nobody named |
| `sound` | `bool` | 6 | it describes a sound ("[door slams]") |
| `label` | `string` | 7 | the undo step's name; empty for "add caption" |

### `SetCaption` <a id="setcaption"></a>

A caption cue changed: fields_json any of {"text", "speaker" ("" none), "style" (a style's id, "" the track's), "position" ([x, y], fractions of the frame; null its style's place), "sound", "italic"}. Its time changes as any item's (Trim, Move). One undo step.

*As a member:* a caption cue's text, speaker, style, place

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a caption cue |
| `fields_json` | `string` | 2 | as above |
| `label` | `string` | 3 | the undo step's name; empty for "caption" |

### `SplitCaption` <a id="splitcaption"></a>

A caption cue cut in two at `at`, its words shared by time. One undo step; reply result_json {"item": the second's id}.

*As a member:* a caption cue cut in two

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a caption cue |
| `at` | `int64` | 2 | flicks, within it (to its frame) |
| `label` | `string` | 3 | the undo step's name; empty for "split caption" |

### `JoinCaptions` <a id="joincaptions"></a>

Caption cues on one track made one, from the first's start to the last's end, their words joined. One undo step; reply result_json {"item"}.

*As a member:* caption cues made one

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `items` | repeated `uint64` | 1 | two or more caption cues of one track |
| `label` | `string` | 2 | the undo step's name; empty for "join captions" |

### `SetCaptionStyle` <a id="setcaptionstyle"></a>

One of the project's caption styles set (what it doesn't say is the default's) or taken away: style_json {"id", "name", "font", "size" (a fraction of the frame's height), "colour", "outline", "shadow", "box", "box_colour", "box_opacity", "align", "margin" (from the foot, a fraction of the height; within the title-safe area, 0.1 or more, for broadcast)}: how captions look. How they read (lines, characters, speed, times) is the track's broadcast standard (ConformCaptions). Kept with the project, not undone.

*As a member:* one of the project's caption styles set or taken away

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `style_json` | `string` | 1 | as above |
| `remove` | `bool` | 2 | take style "id" away (the default can't be) |

### `ImportCaptions` <a id="importcaptions"></a>

A caption file read onto a caption track, replacing the cues there over its time. One undo step; reply result_json {"track", "cues"}.

*As a member:* a caption file (SRT, WebVTT, SBV, SCC) read onto a caption track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `path` | `string` | 2 | an .srt, .vtt, .sbv or .scc file |
| `format` | `string` | 3 | "srt", "vtt", "sbv", "scc"; empty: by its name |
| `track` | `uint64` | 4 | a caption track; 0: a new one |
| `offset` | `int64` | 5 | flicks added to every cue's time (a file timed from 01:00:00:00 on a sequence from 0: minus an hour) |
| `language` | `string` | 6 | a new track's language |
| `purpose` | `string` | 7 | a new track's purpose |
| `label` | `string` | 8 | the undo step's name; empty for "import captions" |

### `ExportCaptions` <a id="exportcaptions"></a>

A caption track written as a caption file: SRT, WebVTT, SBV, SCC (608: 32 columns, 4 rows kept, cues re-broken where longer and said in the report) or TTML (IMSC1). Reply result_json {"path", "cues", "report"}.

*As a member:* a caption track written as a caption file

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a caption track |
| `path` | `string` | 2 | the file written |
| `format` | `string` | 3 | "srt", "vtt", "sbv", "scc", "ttml"; empty: by its name |
| `offset` | `int64` | 4 | flicks added to every cue's time |
| `strip_styling` | `bool` | 5 | without italics and places |
| `speakers` | `bool` | 6 | each cue's speaker named at its start (VTT: a <v> voice) |

### `ConformCaptions` <a id="conformcaptions"></a>

A caption track kept to its broadcast standard (US broadcast: FCC, CEA-608 - 32 characters, 2 lines; UK broadcast: Ofcom - 37 characters, 180 words a minute; streaming - 42 characters, 20 a second; each with least and most times on screen, two frames between cues, and starts and ends put on shot changes within 12 frames): lines broken again (never ending on an article, a short preposition or conjunction, or a title split from its name), a cue too long for two lines split, short cues held longer, gaps opened, as far as can be without losing words. One undo step; reply result_json {"standard", "cues", "changed", "report" (what still breaks it)}.

*As a member:* a caption track kept to its broadcast standard

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a caption track |
| `standard` | `string` | 2 | "us_broadcast", "uk_broadcast", "streaming"; empty: the track's (US broadcast when none) |
| `label` | `string` | 3 | the undo step's name; empty for "conform to <standard>" |

### `SetMatteStack` <a id="setmattestack"></a>

A picture item's matte stack (docs/compositing-audio-spec.md, "Mattes"): what of its picture is kept, up to 8 sources combined in order, each a rectangle or ellipse on the picture (moving with it) or a track matte (another picture track of its sequence, read on the canvas; one a stack). stack_json {"sources": [{"id" (1 up; given if left out), "kind": "rectangle" | "ellipse" | "track", "centre" [x, y] and "size" [w, h] as shares of the picture (a shape's), "track" its id and "mode" alpha | alpha_inverted | luma | luma_inverted (a track's), "combine" intersect | union | subtract | replace, "invert", "feather" sequence pixels (a shape's), "opacity" 0 to 1}]}; the stack starts keeping all, each source taking it its opacity's share of the way to what its combine makes. Empty: no stack (the item keeps all, or its one mask). An item's one mask (SetCompositing's mask_*) goes into its stack as its first source. A source's numbers have keyframes "matte.<id>.centre", ".size", ".feather", ".opacity". One undo step; reply result_json the stack as kept.

*As a member:* a picture item's whole matte stack

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `stack_json` | `string` | 2 | as above |
| `label` | `string` | 3 | the undo step's name; empty for "Matte" |

### `AddMatteSource` <a id="addmattesource"></a>

A source put in a picture item's matte stack (its one mask taken in first): source_json one source as SetMatteStack has them (what it doesn't say: an ellipse in the middle, half the picture, intersecting, feathered 20 pixels). One undo step; reply created its id, result_json the stack.

*As a member:* a source put in an item's matte stack

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `source_json` | `string` | 2 | one source, as above |
| `at` | `int32` | 3 | its place in the stack, 0 first; -1 last |
| `label` | `string` | 4 | the undo step's name; empty for "Add matte source" |

### `RemoveMatteSource` <a id="removemattesource"></a>

A source taken out of a picture item's matte stack. One undo step.

*As a member:* a source taken out of it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `id` | `uint32` | 2 | the source's id |
| `label` | `string` | 3 | the undo step's name; empty for "Remove matte source" |

### `MoveMatteSource` <a id="movemattesource"></a>

A source moved to place `to` (0 first) in a picture item's matte stack. One undo step.

*As a member:* a source moved in it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `id` | `uint32` | 2 | the source's id |
| `to` | `uint32` | 3 | its new place, 0 first (past the end: last) |
| `label` | `string` | 4 | the undo step's name; empty for "Move matte source" |

### `SetMatteSource` <a id="setmattesource"></a>

One source of a picture item's matte stack changed: fields_json the settings to change, as SetMatteStack names them. One undo step.

*As a member:* one source's settings changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `id` | `uint32` | 2 | the source's id |
| `fields_json` | `string` | 3 | the settings to change, as SetMatteStack names them |
| `label` | `string` | 4 | the undo step's name; empty for "Matte source" |

### `SetMatteView` <a id="setmatteview"></a>

A monitor shows a picture item's matte (the layer of its track): "matte" black and white over the whole frame, what it keeps white; "matte_overlay" over its picture, what it doesn't keep tinted red; "composite" (or item 0) as it lands. On the monitor only, never in a render or a still; kept while the monitor plays what it plays.

*As a member:* a monitor showing an item's matte

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | the active one if unset |
| `item` | `uint64` | 2 | a picture item (its track's layer is shown so); 0 for none |
| `show` | `string` | 3 | "composite", "matte" or "matte_overlay" |

### `BeginMaskEdit` <a id="beginmaskedit"></a>

A mask drawn or changed on a monitor's picture as a session (docs/compositing-audio- spec.md, step 5): its gestures (UpdateMaskEdit) are played as they come (a preview: no undo step each) and its points, handles and feather drawn over the monitor; CommitMaskEdit makes it one undo step, CancelMaskEdit drops it. One at a time. Keyframes: with auto_key what a gesture changes is keyed at the playhead's time in the item's clip; otherwise a keyed setting has all its keys moved by the change (its whole curve). The result_json: {"edit", "item", "source" (as GetMatte gives it), "keyed", "at"}; the reply id the edit's.

*As a member:* a mask drawn or changed: a session opened

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item playing on the monitor |
| `source` | `uint32` | 2 | its matte source's id; 0 for a new one of kind |
| `kind` | `string` | 3 | a new source: "spline" (the default), "polygon", "rectangle" or "ellipse" |
| `monitor` | [`MonitorRole`](#monitorrole) | 4 | the monitor drawn on; the active one if unset |
| `auto_key` | `bool` | 5 | key what changes at the playhead |
| `label` | `string` | 6 | the undo step's name; empty for "Draw mask" or "Edit mask" |

### `UpdateMaskEdit` <a id="updatemaskedit"></a>

One step of a gesture, the pointer at x, y on the monitor's canvas (sequence pixels, the item's Transform taken back by the engine). A gesture's steps share its gesture and index; begin marks the press (where it is measured from). Gestures: "add_point" (into the nearest edge within 12 pixels, else after the last point; held and moved, it pulls the new point's handles out), "move_point" (index), "move_handle" (index, which "in" or "out"; a smooth point's other handle kept in line), "drag_edge" (index: the edge leaving that point), "move_whole", "rotate" and "scale" (about the center), "resize" (a rectangle's or ellipse's corner), "box" (a rectangle or ellipse from the press to the pointer), "feather" (the pointer's distance from the edge: outside the outer feather, inside the inner; with index, that point's own), "set_feather" (index a point: its own feather, value pixels; index -1: which "inner", "outer" or "" both halves of value), "roundness" (value pixels), "toggle_smooth" (index), "remove_point" (index). The result_json as BeginMaskEdit's, with "index": the point added (-1 none). Each reply (and CommitMaskEdit's, and SetMaskEditing's) has "drawn": where the mask is on the monitor's canvas, for finding what the pointer is over: {"item", "source", "kind", "keyed" (it has keyframes), "centre", "points", "in" and "out" (handles' ends, null for none), "smooth", "edges" (a polyline an edge), "corners" (a rectangle's or ellipse's box), "outline"}.

*As a member:* a gesture's step in it

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `edit` | `uint64` | 1 | as BeginMaskEdit replied (0: the one under way) |
| `gesture` | `string` | 2 | as above: add_point, move_point, move_handle, ... |
| `index` | `int32` | 3 | a point (or edge) by its place round the shape |
| `which` | `string` | 4 | move_handle: "in" or "out"; set_feather: "inner", "outer" or "" |
| `x` | `double` | 5 | the pointer on the canvas, sequence pixels |
| `y` | `double` | 6 | and down |
| `begin` | `bool` | 7 | the press: the gesture starts here |
| `value` | `double` | 8 | set_feather, roundness |

### `CommitMaskEdit` <a id="commitmaskedit"></a>

The result_json: {"committed", "source", "label"}; the reply id the source's.

*As a member:* the session made one undo step

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `edit` | `uint64` | 1 | as BeginMaskEdit replied (0: the one under way) |

### `CancelMaskEdit` <a id="cancelmaskedit"></a>

The result_json: {"cancelled"} (false with none under way).

*As a member:* the session dropped, nothing changed

No fields.

### `SetMaskEditing` <a id="setmaskediting"></a>

A mask's outline, feather, points and handles shown over a monitor without a session (the mask tools pointing at it); item 0 shows none. A session shows its own. An automatic mask shows its clicks on the frame shown (green on the object, orange not); its "drawn" gives that file "frame", its "clicks" on the canvas [x, y, 1 or 0] and "picture" (where the picture's top left, top right and bottom left are on the canvas).

*As a member:* a mask's points shown on a monitor

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | the active one if unset |
| `item` | `uint64` | 2 | a picture item; 0 for none |
| `source` | `uint32` | 3 | its shape source's id |
| `onion` | `bool` | 4 | its outline at its keyframes either side of the playhead too, dimmed |

### `SegmentAt` <a id="segmentat"></a>

An automatic mask's clicks on one frame (docs/compositing-audio-spec.md, step 6): the frame's clicks replaced by `clicks_json` (none: the frame's taken away), one undo step, and the model asked for that frame's matte at once (in the background: GetMatte's "pending" lists the frames asked for until their mattes are made; the picture then plays them). The clicks are kept with the source in the clip file's frames, so a trim keeps them; StartPass with kind "segment" follows the object from them through the shot. Refused when the production's AI policy is "none". With `source` 0 the item is given an automatic mask first (as AddMatteSource adds one of kind "auto", last in its stack) and the clicks are its first: the one undo step. Reply result_json: {"frame", "pending", "source"}.

*As a member:* an automatic mask's clicks on one frame, and a quick look at its matte there

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `source` | `uint32` | 2 | its auto source's id; 0: a new automatic mask, made with these clicks |
| `frame` | `int64` | 3 | the clip file's frame |
| `clicks_json` | `string` | 4 | [[x, y, 1 in or 0 out], ...], x and y shares of the picture |
| `path` | `string` | 5 | the clip's picture file (the client finds it from the clip) |
| `params_json` | `string` | 6 | {"model": "small" \| "base_plus", "memory_gb"}; empty for the small model in 4 GB |
| `label` | `string` | 7 | the undo step's name; empty for "Automatic mask" |

### `FreezeMatteSource` <a id="freezemattesource"></a>

An automatic mask frozen: its mattes, as they play (refined and steadied), written to one matte file (FFV1 gray, in mattes/frozen of the library holding its media) over the frames it has done, on a thread of its own; then (one undo step) the source becomes a media source reading that file, so the model is never needed to play it. Reply result_json: {"freezing": true, "frames"}; GetMatte's "freezing" lists the sources still going.

*As a member:* an automatic mask written to a matte file, a media source in its place

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `source` | `uint32` | 2 | its auto source's id |
| `label` | `string` | 3 | the undo step's name; empty for "Freeze automatic mask" |

### `PickKeyColour` <a id="pickkeycolour"></a>

The eyedropper (docs/compositing-audio-spec.md, step 7): the average color of a box of a picture item's picture as its keys pull from it (after its correction and effects, before a despill), on the active monitor at the frame it shows: parked, from the original (waited for, up to 5 s, whatever proxy the layer shows); playing, from what is shown. The item must have a key. The box is in canvas pixels, (x0, y0) to (x1, y1); a point (x1, y1 not past it) averages 5 by 5 of the picture's own pixels round it. With `source` (a chroma key) its color is set to it: one undo step. Reply result_json: {"colour": [r, g, b] (straight, 0 to 1), "alpha", "box": [left, top, right, bottom] as shares of the picture}.

*As a member:* the eyedropper: a box of an item's picture before its key, averaged (and a chroma key's color set)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item with a key |
| `source` | `uint32` | 2 | its chroma key to set; 0 only reads |
| `monitor` | [`MonitorRole`](#monitorrole) | 3 | the active one if unset |
| `x0` | `float` | 4 | the box's left on the canvas, pixels (a point's x) |
| `y0` | `float` | 5 | its top (a point's y) |
| `x1` | `float` | 6 | its right (not past x0: a point) |
| `y1` | `float` | 7 | its bottom |
| `label` | `string` | 8 | the undo step's name; empty for "Pick the key color" |

### `SetReferenceFrame` <a id="setreferenceframe"></a>

A difference key's clean plate: the item's picture as the active monitor shows it now, before the key (after its correction and effects); parked, from the original at its own size (waited for, up to 5 s, whatever proxy the layer shows). Kept in the mattes folder of the library holding its media (plates/, a 16-bit PNG) and its file frame kept with the key ("plate_frame"). One undo step. Take it again if the item's correction changes. Reply result_json: {"frame", "size": [w, h]}.

*As a member:* a difference key's clean plate: the item's picture as the monitor shows it now

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `source` | `uint32` | 2 | its difference key |
| `monitor` | [`MonitorRole`](#monitorrole) | 3 | the active one if unset |
| `label` | `string` | 4 | the undo step's name; empty for "Clean plate" |

### `BeginStroke` <a id="beginstroke"></a>

Painting (docs/compositing-audio-spec.md, step 8): a stroke painted on a monitor's picture as a session, played as it goes on every interface (UpdateStroke adds points), CommitStroke one undo step. One at a time. A stroke is on the frame it was painted on (the item's clip time there) unless `whole_item`; its points are kept as shares of the picture, so it survives a proxy switch, and it keeps the file frame it was painted on (a tracker it or its group follows moves it from there). `continues`: the id of a stroke to carry on painting (its points go on from its last). Reply result_json {"stroke"}.

*As a member:* a stroke painted on a monitor as a session: opened

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `tool` | `string` | 2 | colour, clone, blur, smear, heal, matte or erase |
| `monitor` | [`MonitorRole`](#monitorrole) | 3 | the active one if unset |
| `brush_json` | `string` | 4 | {"size" pixels of the picture, "hardness", "opacity", "spacing", "pressure": size \| opacity \| both \| neither} |
| `params_json` | `string` | 5 | {"colour": [r, g, b], "offset": [dx, dy] shares (clone, heal), or "source": [x, y] the canvas pixel clone copies from (the offset from the stroke's first point), "subtract" (matte: black), "follows", "group"} |
| `whole_item` | `bool` | 6 | on every frame of the item, not only this one |
| `continues` | `uint32` | 7 | a stroke to carry on (0: a new one) |
| `label` | `string` | 8 | the undo step's name; empty for the tool's ("Clone stroke") |

### `UpdateStroke` <a id="updatestroke"></a>

Points added to the stroke being painted: [[x, y, pressure], ...], x and y in the monitor's canvas pixels (the engine finds where they are on the picture), pressure 0 to 1 (a mouse: 1). Send at most a hundred times a second.

*As a member:* points added to the stroke being painted

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `points_json` | `string` | 1 | as above |

### `CommitStroke` <a id="commitstroke"></a>

The stroke being painted kept: one undo step (a matte stroke on an item with no Paint source gives it one). Reply result_json {"stroke", "offset" (its clone offset, for the next stroke to keep)}.

*As a member:* the stroke kept: one undo step

No fields.

### `CancelStroke` <a id="cancelstroke"></a>

The stroke being painted dropped.

*As a member:* the stroke dropped

No fields.

### `SetStroke` <a id="setstroke"></a>

One stroke changed (fields_json as GetPaint gives a stroke; "extend_to": a clip time, flicks, or "playhead" (the active monitor's frame), that its frames are made to reach, either way). One undo step.

*As a member:* one stroke's settings, frames, group or tracker changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `id` | `uint32` | 2 | the stroke |
| `fields_json` | `string` | 3 | as above |
| `label` | `string` | 4 | the undo step's name; empty for "Stroke" |
| `also` | repeated [`SetStroke`](#setstroke) | 5 | More strokes changed in the same undo step, of this item or others (`item`, `id` and `fields_json` of each are read): the chosen strokes made to reach a frame, or moved together. |

### `RemoveStroke` <a id="removestroke"></a>

A stroke taken away. One undo step.

*As a member:* a stroke taken away

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `id` | `uint32` | 2 | the stroke |
| `label` | `string` | 3 | the undo step's name; empty for "Remove stroke" |
| `also` | repeated [`RemoveStroke`](#removestroke) | 4 | More strokes taken away in the same undo step, of this item or others (`item` and `id` of each are read); the step is "Remove strokes" when no label is given. |

### `MoveStroke` <a id="movestroke"></a>

A stroke moved to place `to` (0 first) in the order strokes are painted. One undo step.

*As a member:* a stroke moved in the order they are painted

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `id` | `uint32` | 2 | the stroke |
| `to` | `uint32` | 3 | its new place |
| `label` | `string` | 4 | the undo step's name; empty for "Move stroke" |

### `SetPaint` <a id="setpaint"></a>

An item's whole strokes and groups (paint_json {"strokes": [...], "groups": [...]}, as GetPaint gives them with their points; [] or empty: none). One undo step.

*As a member:* an item's whole strokes and groups (for scripts)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `paint_json` | `string` | 2 | as above |
| `label` | `string` | 3 | the undo step's name; empty for "Paint" |

### `SetStrokeGroup` <a id="setstrokegroup"></a>

A group of strokes made (group 0) or changed: fields_json {"name", "strokes" (the ids in it: they leave any other group), "follows" (a point or plane track on the item's clip; its strokes that follow nothing of their own move with it from the frames they were painted on), "hidden"}. One undo step. Reply created: the group's id.

*As a member:* a group of strokes made or changed (its strokes, name, tracker)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `group` | `uint32` | 2 | the group; 0 a new one |
| `fields_json` | `string` | 3 | as above |
| `label` | `string` | 4 | the undo step's name; empty for "Stroke group" |

### `RemoveStrokeGroup` <a id="removestrokegroup"></a>

A group undone: its strokes kept, in no group. One undo step.

*As a member:* a group undone (its strokes kept)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `group` | `uint32` | 2 | the group |
| `label` | `string` | 3 | the undo step's name; empty for "Ungroup strokes" |

### `SetStabilize` <a id="setstabilize"></a>

An item's stabilization (docs/compositing-audio-spec.md, step 9): `settings_json` the fields to change of {"on", "track" (the stabilize pass's track.plane: StartPass kind "stabilize" makes it), "mode" ("smooth" | "lock"), "model" ("translation" | "similarity"), "smoothness" (1 to 120 frames), "strength" (0 to 1; keyframes "stabilize.strength"), "framing" ("crop" | "none"), "max_zoom" (1 to 2)}; "null" takes it off. One undo step.

*As a member:* an item's stabilization set (its track, mode, smoothness, framing)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item playing a clip |
| `settings_json` | `string` | 2 | the fields to change, as above; "null" takes it off |
| `label` | `string` | 3 | the undo step's name ("Stabilize" if empty) |

### `ScanPlugins` <a id="scanplugins"></a>

Look through the plugin folders (docs/compositing-audio-spec.md, "Third-party audio plugins"): the standard ones for CLAP, LV2 and VST3, their environment variables' (CLAP_PATH, LV2_PATH, VST3_PATH) and the user's own (SetPluginFolders). Each plugin file is probed by editbrain-plughost in a process of its own, so one that crashes is listed as failed, with why, and skipped. It runs in the background: GetPlugins says "scanning" until it is done, then what it found. Not an undo step.

*As a member:* the plugin folders looked through, in the background (GetPlugins says when done)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `all` | `bool` | 1 | probe every file again; else only those new or changed since the last scan |
| `file` | `string` | 2 | only this one file again (a failed one's Try again) |

### `SetPluginFolders` <a id="setpluginfolders"></a>

The user's own folders for one format, scanned as well as the standard ones (which always are). Not an undo step: kept with the catalog, beside the engine's settings.

*As a member:* the user's own folders scanned for plugins of a format

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `format` | `string` | 1 | "clap", "lv2" or "vst3" |
| `folders` | repeated `string` | 2 | every one of the user's folders for it (the list replaces the last) |

### `ReloadInsert` <a id="reloadinsert"></a>

Start again a plugin insert that stopped (its process crashed or stopped answering): a new process, from the insert's settings and kept state. Not an undo step.

*As a member:* a plugin that stopped started again from its insert's settings and state

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on, or a sequence (with bus) |
| `insert` | `string` | 2 | its id |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |

### `SetInsertState` <a id="setinsertstate"></a>

Put in what a plugin insert holds beyond its settings (its state, as GetInsertState gives it): one undo step.

*As a member:* what a plugin insert holds beyond its settings put in (scripts)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on, or a sequence (with bus) |
| `insert` | `string` | 2 | its id |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |
| `hex` | `string` | 4 | the state, hex; empty takes it away |
| `label` | `string` | 5 | the undo step's name; empty for "plugin state" |

### `OpenPluginEditor` <a id="openplugineditor"></a>

Open a plugin insert's own window (its editor), floating over editbrain's: the plugin's process makes it. Settings changed in it come back as undo steps (one a drag, named for the setting; with the plugin's state when it says something beyond its settings changed). Not itself an undo step. Refused for a plugin without a window, missing or stopped.

*As a member:* a plugin insert's own window opened (or brought up)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on, or a sequence (with bus) |
| `insert` | `string` | 2 | its id |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |
| `title` | `string` | 4 | the window's title; empty for the plugin's name |
| `transient_for` | `uint64` | 5 | the X11 window it is kept above (the shell's main window); 0 for none |

### `ClosePluginEditor` <a id="closeplugineditor"></a>

Close a plugin insert's own window. Not an undo step.

*As a member:* a plugin insert's own window closed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on, or a sequence (with bus) |
| `insert` | `string` | 2 | its id |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |

### `CloseSession` <a id="closesession"></a>

Empty the active monitor: its session closed, nothing shown or heard, as before anything was loaded (a trim's source monitor put back as it was, docs/trim-spec.md). Lets the gang go.

*As a member:* the active monitor emptied (control.proto)

No fields.

### `SetDriveAccess` <a id="setdriveaccess"></a>

The media drives (media locations, by name) this engine's media commands may use, as the media tool's job allows them: "off" (not read), "look" (read, never written) or "write". Every command that moves, copies, takes in, renames or deletes media is refused before it starts when it would write to a drive not set to "write" or read one set "off", naming the drive; a folder in no media location counts as off. Unset (as editbrain runs) every drive may be used. Kept by this engine until set again.

*As a member:* which media drives this engine's media commands may read and write (a media tool job)

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `drives` | map<`string`, `string`> | 1 | location name: "off", "look" or "write"; a location not named is off |
| `clear` | `bool` | 2 | every drive allowed again, as when never set |

### `MoveLibraryPart` <a id="movelibrarypart"></a>

One part of a library copied to another media location, each file checked against its source, then its catalog written there and the part found there from then on (every engine finds it there the next time it looks for the library: projects need no relinking). The old folder stays, its catalog put aside (catalog.db.moved) and a note (MOVED.json) of where it went, until DeleteLeftBehind. Runs in the background as a job (GetMoves), holding the library's media lock so nobody ingests into it, moves or deletes from it meanwhile; a journal in the new folder lets it carry on, trusting only files it checked, if stopped (StopMove) or cut short. Refused for a part another machine writes, one not there now, while files are ingested into it, while someone holds its media lock, when its drive or the one it goes to may not be written (SetDriveAccess), or without room there. Renders are never in a part: they stay, made again where next needed. result_json: {"job": its id (0 on a dry run), "from", "to", "files", "bytes", "free" (at the new drive), "seconds" (a guess), "refused": [why...]}.

*As a member:* a library part copied to another drive, checked, then found there

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `part` | `string` | 1 | a part's id (or folder) |
| `location` | `string` | 2 | the media location it goes to, by name |
| `dry_run` | `bool` | 3 | only say what would be done |
| `parts` | repeated `string` | 4 | In place of `part`: several parts to the one location. A dry run answers for them together: result_json {"bytes", "files", "seconds": summed, "free": at the new drive, "refused": [why, each once; with why one part cannot be read; and that the drive has not room for them all]}. Otherwise each is moved as a job of its own, none when one is refused: result_json {"jobs": [each one's answer]}. |

### `GetMoves` <a id="getmoves"></a>

The part moves this engine has run, and folders moves left behind in the media locations it may read; "home": the moves home BringProjectBack started with move_to ({"to", "state": "moving", "waiting" (for the travel drive), "failed" or "done", "moves": [{"part", "job", "from", "waiting"}], "bytes", "bytes_done", "done" (how many are home), "notes": [why one failed]}; null when none was asked for, or once another is). result_json: {"moves": [{"job", "part", "library", "from", "to", "state": "copying", "done", "stopped" or "failed", "files", "files_done", "bytes", "bytes_done", "note", "by"}], "left": [{"path", "to", "at", "by", "files", "bytes"}]}.

*As a member:* the part moves running and done, and folders moves left behind

No fields.

### `StopMove` <a id="stopmove"></a>

Stop a running part move: the file being copied is finished, nothing changes for the part. MoveLibraryPart to the same place again carries on from its journal.

*As a member:* a part move stopped; started again it carries on where it was

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | as MoveLibraryPart and GetMoves give it |

### `KeepFootage` <a id="keepfootage"></a>

Footage kept from a library that's going (a rescue), into a library that stays. Whole clips are moved as MoveMedia moves them. With handles, each clip keeps one piece from the first frame any project uses (or a kept range starts) to the last, `handles` frames more each side: its picture copied without re-encoding (intra-frame picture only: a long-GOP file is refused, keep it whole), sound to the sample, then taken in there (proxies, waveform and thumbnails made again, its transcript cut to match), and once in, every cut within that piece relinked to it keeping its frame; one using the clip beyond it is left on the old library and said. result_json: {"kept": [{"from", "to" (a key once taken in, else ""), "job" (the ingest job, for a piece), "start", "end" (frames of the clip), "whole"}], "projects": [...], "refused": [why...]}.

*As a member:* footage kept from a library: whole clips, or what is used with handles

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keys` | repeated `string` | 1 | media keys, "<library>#<media id>" |
| `library` | `string` | 2 | where it is kept: a library's id (or a part's, or folder) |
| `whole` | `bool` | 3 | whole clips; false: what is used, with handles |
| `handles` | `uint32` | 4 | frames each side of what is used |
| `ranges` | repeated [`KeptRange`](#keptrange) | 5 | stretches kept as well as what is used (the media tool's Keep this range) |
| `dry_run` | `bool` | 6 | only say what would be kept |

### `MakeLibrary` <a id="makelibrary"></a>

A new library that belongs to no project (a stock library: B-roll, a rescue's), its first part made on a media location. Whoever makes it is its owner. result_json: {"library": its id, "path"}.

*As a member:* a stock library, belonging to no project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | as its folder and lists say it |
| `location` | `string` | 2 | the media location it is made on, by name |
| `projects` | repeated `string` | 3 | project files it is associated with |

### `SetLibraryProjects` <a id="setlibraryprojects"></a>

The projects a stock library is associated with (none: it stands alone). Associating or letting go of one doesn't touch its media. Refused for a project's own library.

*As a member:* the projects a stock library is associated with

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | its id (or a part's, or folder) |
| `projects` | repeated `string` | 2 | project files |

### `SetProjectOwner` <a id="setprojectowner"></a>

Hand a project to another owner: its owner deletes its library's media (DeleteLibrary). Only its owner may, or anyone with the production's password; a project with no owner yet may be given one by anyone. Not undone.

*As a member:* a project handed to another owner

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the project file; empty: the open one |
| `owner` | `string` | 2 | a person's name, as People... says them |
| `password` | `string` | 3 | the production's password, when you aren't its owner |

### `DeleteLeftBehind` <a id="deleteleftbehind"></a>

The folder a part move left behind (GetMoves left) into the Trash, once every file it moved is checked to be where it went. Where the drive has no Trash it is left and the plain command to delete it given. The library's owner or the production's password (as DeleteLibrary). result_json: {"path", "files", "bytes", "trashed": where it went or "", "commands": [plain commands to run], "refused": [why...]}.

*As a member:* the folder a part move left behind, into the Trash

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the old folder |
| `password` | `string` | 2 | the production's password, when you aren't the library's owner |
| `dry_run` | `bool` | 3 | only say what would go |

### `IngestIntoBin` <a id="ingestintobin"></a>

An ingest already queued (Ingest gave its job) handed to the engine to finish: once the file is in, the engine makes its clip and puts it in the bin, as one undo step, as Ingest.bin does for a bin by name. For a client that made the clips itself and is leaving while files are still on their way: they are not lost with it.

*As a member:* an ingest already queued: its clip put in a bin by the engine once it is in

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the job's library, as Ingest's answer gave it |
| `job` | `int64` | 2 | the job |
| `bin` | `uint64` | 3 | the bin, by its id |
| `name` | `string` | 4 | the clip's name; empty for the file's |

### `CopyProjectOut` <a id="copyprojectout"></a>

The open project copied into folder `to` (on another drive: to take it elsewhere, or to move it there for good): its project file and bins, and with `media` every part of the libraries it uses, with every file those use where it is, outside their own folders, copied in as a file of the library's own. The copy is the same project and the same libraries, by the same ids and media ids, so its cuts find their files in either place with nothing relinked. `travel`: the copy goes and comes back; its libraries' catalogs say they are copies (where the home is connected too the home is used), and the copied project's setting "version_up" is {"on": true, "originals": [each sequence's id then]}. Not travel, the copy is a replacement: the project from then on, like any other.

`used` (with media) takes only what the project's sequences use. A clip none of them plays is left out (offline in the copy). Of a clip played in part, a piece goes: from the first frame used to the last, with `handles` frames more each side, the picture copied as it is and the sound cut to the sample, checked against the whole. The piece stands in the copy for the whole clip, by the same media id and at its own place, so every cut plays as it did and a trim past the handles finds nothing there. A still, a clip with an alpha element, a clip used nearly whole and one whose piece can't be cut go whole. Proxies are left out. It needs every bin read: the copy waits for them; a dry run asked while they are being read answers at once with "reading" true and refused, to be asked again.

A travel copy leaves the timeline renders out unless `renders` asks for them (a replacement always takes them). A render is named by what it shows, its media by what the catalog says each is, so one taken along plays in the copy, pieces and all.

With media it is a background job (GetProjectCopies): every file hashed as read and read back from where it went, a journal in each copied folder so a copy stopped (StopProjectCopy) or cut short carries on, the same command given again. Nothing at the source is changed. Result json: {"job" (0 without media), "project" (the copy's file), "parts": [{"id", "from", "to", "files", "bytes", "outside" (how many files it uses where they are), "missing" (of those, not there now: left out), "pieces" (clips of which a piece goes), "left_out" (clips nothing uses)}], "pieces", "left_out", "renders" (bytes of timeline renders there are, taken or not), "files", "bytes", "free" (in `to`), "missing", "refused": [why not], "sample" (its biggest file, to time a copy with; null without media), "there_files" and "there_bytes" (of those files, the ones in the copy already, checked, which are kept and not copied again), "update", "trashed": [where each thing put in the trash went, for an update]}. dry_run: that, and nothing done.

A travel copy of this project in `to` already, made before, is brought up to date by a travel copy asked for again ("update": {"at", "by" (when and by whom the one there was made), "trip" (the trip the new one is on: 1 the first time it is brought up to date)}, else null): its project and bins replaced with this project as it is now, the ones there and the project as it had left put in the trash; its media kept, and only what is new or changed copied; nothing on the drive removed. It is refused while the copy holds work not brought back (it is read as ReadProjectBack reads it: a dry run asked meanwhile answers "reading" true), and for a copy open on another machine. Any other project there is in the way ("already exists").

*As a member:* the open project copied to another drive, with its media or without

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `to` | `string` | 1 | the folder it goes in: there, and writable |
| `media` | `bool` | 2 | its libraries and their media too |
| `travel` | `bool` | 3 | a travel copy, not a replacement |
| `dry_run` | `bool` | 4 | say what it would take, and do nothing |
| `used` | `bool` | 5 | with media: only what its sequences use (see above) |
| `handles` | `uint32` | 6 | with used: frames kept each side of what is used |
| `renders` | `bool` | 7 | a travel copy with media: its timeline renders too |

### `GetProjectCopies` <a id="getprojectcopies"></a>

The project copies this engine has run. Result json: {"copies": [{"job", "name", "to", "travel", "state" ("copying", "done", "stopped", "failed"), "files", "files_done", "bytes", "bytes_done", "note"}]}.

*As a member:* the project copies running and done

No fields.

### `StopProjectCopy` <a id="stopprojectcopy"></a>

Stop a project copy at the file it is on; CopyProjectOut to the same folder carries on.

*As a member:* a project copy stopped; started again it carries on where it was

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | as CopyProjectOut and GetProjectCopies give it |

### `SetVersionUp` <a id="setversionup"></a>

The open project's choice to version up a sequence when it is first changed (a travel copy has it on: CopyProjectOut). Turned on, the sequences there now are recorded as its originals; a sequence made later, and a version made from an original, is not one. Kept with the project (not an undo step).

*As a member:* the open project's choice to version up a sequence when it is first changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `on` | `bool` | 1 | on: version up, the sequences there now its originals; off: not |

### `GetVersionUp` <a id="getversionup"></a>

Result json: {"version_up": {"on", "originals": [sequence ids, as text]} or null, "copied": {"from", "by", "at", "travel", "media", "trip"} or null (a project CopyProjectOut made)}.

*As a member:* that choice, its originals, and where the project was copied from

No fields.

### `ReadProjectBack` <a id="readprojectback"></a>

Read a travel copy of the open project (one CopyProjectOut made, `travel`), on a thread of its own: the copy as it is and the project as it left, kept beside it. GetProjectBack says when it is read and what it would bring; BringProjectBack brings it. Nothing in the travel copy is written. Refused for a project with nothing beside it keeping how it left.

*As a member:* a travel copy of the open project read, to see what bringing it back would do

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the travel copy's project file |

### `GetProjectBack` <a id="getprojectback"></a>

Result json: {"path", "state": "none", "reading", "read" or "failed", "note" (why it failed), and once read "report": {"versions": [{"name", "of"}] (each sequence changed away, as a new version of the one here), "sequences" and "bins": [names made away], "clips" (made away), "changed" (clips and bins renamed, marked or set away), "both": [{"name", "what"}] (changed here too: the travel's is taken), "marks" (markers on clips), "moved" (between bins), "left" (changes to what is gone here), "marked" (bins something comes into), "nothing"}, "media": [{"part", "folder" or null}] (library parts made away: their media is where that folder is until the part is moved), "renders_beside": {"folder", "to", "files", "bytes"} (timeline renders made away by a project with no library of its own, beside the travel project, that the folder beside this project lacks; absent when there are none)}.

*As a member:* how that read stands, and what it would bring

No fields.

### `BringProjectBack` <a id="bringprojectback"></a>

Bring what ReadProjectBack read of `path` into the open project, one undo step: each sequence changed away as a new version beside the one here (which nothing changes), sequences, bins and clips made away as they are, properties changed away set, what was put in a bin or moved between bins away done here; nothing here is removed. A change made here to the same thing loses to the travel's, and is said. Each bin something came into, and each sequence that came, is marked (`editbrain.came_back`: {"at", "from"}). What has been brought is kept in the project, so the same copy brought again brings only what is new since. Result json: the report, with "renders_job" (GetProjectCopies follows it) when `renders` started a copy.

*As a member:* what was made and changed in the travel copy brought into the open project

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | as ReadProjectBack's |
| `move_to` | `string` | 3 | A media location of this machine: each part of the library ingested away whose folder is connected (GetProjectBack's "media") is moved home to it once the work is brought, as MoveLibraryPart moves a part. A move whose travel drive goes away waits for it and carries on when it is back. The report has "moves": [{"part", "job", "from"}], or "moves_error" when they could not start (the work is brought all the same); GetMoves' "home" follows them. |
| `renders` | `bool` | 2 | the renders beside the travel project (GetProjectBack's "renders_beside") copied beside this one too, in the background, each file checked |

## Queries

A `Query` reads state and is answered by one `QueryReply` with its id, carrying the reply named under each query, or `error`.

### `Query` <a id="query"></a>

A read of engine state, answered with one QueryReply carrying the same id. Queries change nothing. The reply's kind has the same field number as the query's.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | chosen by the client, echoed in the reply |
| `status` | [`GetStatus`](#getstatus) | 10 | -> Status |
| `read_pixels` | [`ReadPixels`](#readpixels) | 11 | -> Pixels |
| `list_media` | [`ListMedia`](#listmedia) | 12 | -> MediaList |
| `ping` | [`Ping`](#ping) | 13 | -> Pong |
| `key_bindings` | [`GetKeyBindings`](#getkeybindings) | 14 | -> KeyBindings |
| `project` | [`GetProject`](#getproject) | 15 | -> ProjectState |
| `changes` | [`GetChanges`](#getchanges) | 16 | -> Changes |
| `slips` | [`GetSlips`](#getslips) | 17 | -> Slips |
| `timeline` | [`GetTimeline`](#gettimeline) | 18 | -> TimelineRange |
| `proxy_advice` | [`GetProxyAdvice`](#getproxyadvice) | 19 | -> ProxyAdvice |
| `objects` | [`GetObjects`](#getobjects) | 20 | -> Objects |
| `view` | [`GetView`](#getview) | 21 | -> View |
| `file` | [`GetFile`](#getfile) | 22 | -> File |
| `waveform` | [`GetWaveform`](#getwaveform) | 23 | -> Waveform |
| `preferences` | [`GetPreferences`](#getpreferences) | 24 | -> Preferences |
| `patch` | [`GetPatch`](#getpatch) | 25 | -> PatchPlan |
| `clips` | [`GetClips`](#getclips) | 26 | -> ClipList |
| `thumbnails` | [`GetThumbnails`](#getthumbnails) | 27 | -> Thumbnails |
| `projects` | [`GetProjects`](#getprojects) | 28 | -> ProjectList |
| `libraries` | [`GetLibraries`](#getlibraries) | 29 | -> LibraryList |
| `media_use` | [`GetMediaUse`](#getmediause) | 30 | -> MediaUse |
| `render_presets` | [`GetRenderPresets`](#getrenderpresets) | 31 | -> RenderPresets |
| `sequence_presets` | [`GetSequencePresets`](#getsequencepresets) | 32 | -> SequencePresets |
| `transitions` | [`GetTransitions`](#gettransitions) | 33 | -> Transitions |
| `title` | [`GetTitle`](#gettitle) | 34 | -> TitleInfo |
| `fonts` | [`GetFonts`](#getfonts) | 35 | -> Fonts |
| `clip_colour` | [`GetClipColour`](#getclipcolour) | 36 | -> ClipColour |
| `correction` | [`GetCorrection`](#getcorrection) | 37 | -> CorrectionInfo |
| `meters` | [`GetMeters`](#getmeters) | 38 | -> Meters |
| `markers` | [`GetMarkers`](#getmarkers) | 39 | -> Markers |
| `compositing` | [`GetCompositing`](#getcompositing) | 40 | -> CompositingInfo |
| `compare` | [`CompareSequences`](#comparesequences) | 41 | -> Comparison |
| `words` | [`GetWords`](#getwords) | 42 | -> Words |
| `edit_list` | [`GetEditList`](#geteditlist) | 43 | -> EditListState |
| `file_name` | [`CheckFileName`](#checkfilename) | 44 | -> FileName |
| `storage` | [`GetStorage`](#getstorage) | 45 | -> StorageInfo |
| `people` | [`GetPeople`](#getpeople) | 46 | -> PeopleList |
| `bin_view` | [`GetBinView`](#getbinview) | 47 | -> BinView |
| `render_reads` | [`GetRenderReads`](#getrenderreads) | 48 | -> RenderReads |
| `search_words` | [`SearchWords`](#searchwords) | 49 | -> FoundWords |
| `titler` | [`TitlerQuery`](#titlerquery) | 50 | -> TitlerReply |
| `sync_map` | [`GetSyncMap`](#getsyncmap) | 51 | -> SyncMap |
| `ingest_check` | [`IngestCheck`](#ingestcheck) | 52 | -> SyncReport |
| `takes` | [`TakesQuery`](#takesquery) | 53 | -> Takes |
| `multicam_grid` | [`MulticamGridQuery`](#multicamgridquery) | 54 | -> MulticamGrid |
| `track` | [`TrackQuery`](#trackquery) | 55 | -> Track |
| `inserts` | [`GetInserts`](#getinserts) | 56 | -> Inserts |
| `effect_kinds` | [`GetEffectKinds`](#geteffectkinds) | 57 | -> EffectKinds |
| `latency` | [`GetLatency`](#getlatency) | 58 | -> Latency |
| `buses` | [`GetBuses`](#getbuses) | 59 | -> Buses |
| `eq_response` | [`GetEqResponse`](#geteqresponse) | 60 | -> EqResponse |
| `chain_presets` | [`GetChainPresets`](#getchainpresets) | 61 | -> ChainPresets |
| `spectrum` | [`GetSpectrum`](#getspectrum) | 62 | -> Spectrum |
| `captions` | [`GetCaptions`](#getcaptions) | 63 | -> Captions |
| `caption_styles` | [`GetCaptionStyles`](#getcaptionstyles) | 64 | -> CaptionStyles |
| `matte` | [`GetMatte`](#getmatte) | 65 | -> Matte |
| `paint` | [`GetPaint`](#getpaint) | 66 | -> Paint |
| `stabilize` | [`GetStabilize`](#getstabilize) | 67 | -> Stabilize |
| `plugins` | [`GetPlugins`](#getplugins) | 68 | -> Plugins |
| `insert_state` | [`GetInsertState`](#getinsertstate) | 69 | -> InsertState |
| `plan_ingest` | [`PlanIngest`](#planingest) | 70 | -> IngestPlan |
| `outside` | [`GetOutside`](#getoutside) | 71 | -> Outside |
| `steps` | [`GetSteps`](#getsteps) | 72 | -> Steps |
| `sub_masters` | [`GetSubMasters`](#getsubmasters) | 73 | -> SubMasters |
| `color_management` | [`GetColorManagement`](#getcolormanagement) | 74 | -> ColorManagement |
| `ofx` | [`GetOfx`](#getofx) | 75 | -> OfxInfo |
| `shots` | [`GetShots`](#getshots) | 76 | -> Shots |
| `faces` | [`GetFaces`](#getfaces) | 77 | -> Faces |
| `nearest_cut` | [`GetNearestCut`](#getnearestcut) | 80 | -> NearestCut |
| `transition_defaults` | [`GetTransitionDefaults`](#gettransitiondefaults) | 81 | -> TransitionDefaults |
| `new_sequence_name` | [`GetNewSequenceName`](#getnewsequencename) | 82 | -> NewSequenceName |
| `key_values` | [`GetKeyValues`](#getkeyvalues) | 83 | -> KeyValues |
| `automation` | [`GetAutomation`](#getautomation) | 84 | -> Automation |
| `word_fixes` | [`GetWordFixes`](#getwordfixes) | 85 | -> WordFixes |
| `pauses` | [`GetPauses`](#getpauses) | 86 | -> Pauses |
| `script` | [`GetScript`](#getscript) | 87 | -> ScriptInfo |
| `scene_takes` | [`GetSceneTakes`](#getscenetakes) | 88 | -> SceneTakes |
| `slate_differences` | [`GetSlateDifferences`](#getslatedifferences) | 138 | -> SlateDifferences |
| `selections` | [`GetSelections`](#getselections) | 89 | -> Selections |
| `suggest_takes` | [`SuggestTakes`](#suggesttakes) | 90 | -> SuggestedTakes |
| `characters` | [`GetCharacters`](#getcharacters) | 91 | -> Characters |
| `in_view` | [`GetInView`](#getinview) | 92 | -> InView |
| `person_picture` | [`GetPersonPicture`](#getpersonpicture) | 93 | -> PersonPicture |
| `take_shots` | [`GetTakeShots`](#gettakeshots) | 94 | -> TakeShots |
| `find_shots` | [`FindShots`](#findshots) | 95 | -> FoundShots |
| `clip_characters` | [`GetClipCharacters`](#getclipcharacters) | 96 | -> ClipCharacters |
| `on_screen` | [`GetOnScreen`](#getonscreen) | 97 | -> OnScreen |
| `screen_time` | [`GetScreenTime`](#getscreentime) | 98 | -> ScreenTime |
| `find_readings` | [`FindReadings`](#findreadings) | 99 | -> Readings |
| `scenes` | [`GetScenes`](#getscenes) | 100 | -> Scenes |
| `script_said` | [`GetScriptSaid`](#getscriptsaid) | 101 | -> ScriptSaid |
| `super_tracks` | [`GetSuperTracks`](#getsupertracks) | 102 | -> SuperTracks |
| `item_times` | [`GetItemTimes`](#getitemtimes) | 103 | -> ItemTimes |
| `shot` | [`GetShot`](#getshot) | 104 | -> Shot |
| `playing` | [`GetPlaying`](#getplaying) | 105 | -> Playing |
| `dialogue_line` | [`GetDialogueLine`](#getdialogueline) | 106 | -> DialogueLine |
| `voices` | [`GetVoices`](#getvoices) | 107 | -> Voices |
| `dialogue_jobs` | [`GetDialogueJobs`](#getdialoguejobs) | 108 | -> DialogueJobs |
| `synthetic_speech` | [`GetSyntheticSpeech`](#getsyntheticspeech) | 109 | -> SyntheticSpeech |
| `quote_voice` | [`QuoteVoice`](#quotevoice) | 110 | -> VoiceQuote |
| `voice_over_sentence` | [`GetVoiceOverSentence`](#getvoiceoversentence) | 111 | -> VoiceOverSentence |
| `script_parts` | [`GetScriptParts`](#getscriptparts) | 112 | -> ScriptParts |
| `generators` | [`GetGenerators`](#getgenerators) | 113 | -> Generators |
| `quote_generate` | [`QuoteGenerate`](#quotegenerate) | 114 | -> GenerateQuote |
| `generate_plan` | [`GetGeneratePlan`](#getgenerateplan) | 115 | -> GeneratePlan |
| `generate_jobs` | [`GetGenerateJobs`](#getgeneratejobs) | 116 | -> GenerateJobs |
| `generated` | [`GetGenerated`](#getgenerated) | 117 | -> Generated |
| `title_presets` | [`GetTitlePresets`](#gettitlepresets) | 118 | -> TitlePresets |
| `title_files` | [`GetTitleFiles`](#gettitlefiles) | 119 | -> TitleFiles |
| `run_title_scripts` | [`RunTitleScripts`](#runtitlescripts) | 120 | -> TitleScriptsRun |
| `credits` | [`GetCredits`](#getcredits) | 121 | -> Credits |
| `roll_jobs` | [`GetRollJobs`](#getrolljobs) | 122 | -> RollJobs |
| `particles_looks` | [`GetParticlesLooks`](#getparticleslooks) | 123 | -> ParticlesLooks |
| `particles_jobs` | [`GetParticlesJobs`](#getparticlesjobs) | 124 | -> ParticlesJobs |
| `item_settings` | [`GetItemSettings`](#getitemsettings) | 125 | -> ItemSettings |
| `file_check` | [`GetFileCheck`](#getfilecheck) | 126 | -> FileCheck |
| `find_footage` | [`FindFootage`](#findfootage) | 127 | -> FoundFootage |
| `transcriber` | [`GetTranscriber`](#gettranscriber) | 128 | -> Transcriber |
| `gather` | [`GetGather`](#getgather) | 129 | -> Gather |
| `follow_on` | [`GetFollowOn`](#getfollowon) | 130 | -> FollowOn |
| `particles_here` | [`GetParticlesHere`](#getparticleshere) | 131 | -> ParticlesHere |
| `settings_table` | [`GetSettingsTable`](#getsettingstable) | 132 | -> SettingsTable |
| `transcript` | [`GetTranscript`](#gettranscript) | 133 | -> Transcripts |
| `long_gop_helper` | [`GetLongGopHelper`](#getlonggophelper) | 134 | -> LongGopHelper |
| `project_media` | [`GetProjectMedia`](#getprojectmedia) | 135 | -> ProjectMedia |
| `projects_and_libraries` | [`GetProjectsAndLibraries`](#getprojectsandlibraries) | 136 | -> ProjectsAndLibraries |
| `folders` | [`GetFolders`](#getfolders) | 137 | -> Folders |

One of `kind`: `status`, `read_pixels`, `list_media`, `ping`, `key_bindings`, `project`, `changes`, `slips`, `timeline`, `proxy_advice`, `objects`, `view`, `file`, `waveform`, `preferences`, `patch`, `clips`, `thumbnails`, `projects`, `libraries`, `media_use`, `render_presets`, `sequence_presets`, `transitions`, `title`, `fonts`, `clip_colour`, `correction`, `meters`, `markers`, `compositing`, `compare`, `words`, `edit_list`, `file_name`, `storage`, `people`, `bin_view`, `render_reads`, `search_words`, `titler`, `sync_map`, `ingest_check`, `takes`, `multicam_grid`, `track`, `inserts`, `effect_kinds`, `latency`, `buses`, `eq_response`, `chain_presets`, `spectrum`, `captions`, `caption_styles`, `matte`, `paint`, `stabilize`, `plugins`, `insert_state`, `plan_ingest`, `outside`, `steps`, `sub_masters`, `color_management`, `ofx`, `shots`, `faces`, `nearest_cut`, `transition_defaults`, `new_sequence_name`, `key_values`, `automation`, `word_fixes`, `pauses`, `script`, `scene_takes`, `slate_differences`, `selections`, `suggest_takes`, `characters`, `in_view`, `person_picture`, `take_shots`, `find_shots`, `clip_characters`, `on_screen`, `screen_time`, `find_readings`, `scenes`, `script_said`, `super_tracks`, `item_times`, `shot`, `playing`, `dialogue_line`, `voices`, `dialogue_jobs`, `synthetic_speech`, `quote_voice`, `voice_over_sentence`, `script_parts`, `generators`, `quote_generate`, `generate_plan`, `generate_jobs`, `generated`, `title_presets`, `title_files`, `run_title_scripts`, `credits`, `roll_jobs`, `particles_looks`, `particles_jobs`, `item_settings`, `file_check`, `find_footage`, `transcriber`, `gather`, `follow_on`, `particles_here`, `settings_table`, `transcript`, `long_gop_helper`, `project_media`, `projects_and_libraries`, `folders`.

### `QueryReply` <a id="queryreply"></a>

The answer to a Query: its kind, or error.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the query's |
| `error` | `string` | 2 | empty on success |
| `error_shown` | `string` | 3 | error in the engine's language (CommandReply.error_shown) |
| `status` | [`Status`](#status) | 10 | GetStatus |
| `pixels` | [`Pixels`](#pixels) | 11 | ReadPixels |
| `media` | [`MediaList`](#medialist) | 12 | ListMedia |
| `pong` | [`Pong`](#pong) | 13 | Ping |
| `key_bindings` | [`KeyBindings`](#keybindings) | 14 | GetKeyBindings |
| `project` | [`ProjectState`](#projectstate) | 15 | GetProject |
| `changes` | [`Changes`](#changes) | 16 | GetChanges |
| `slips` | [`Slips`](#slips) | 17 | GetSlips |
| `timeline` | [`TimelineRange`](#timelinerange) | 18 | GetTimeline |
| `proxy_advice` | [`ProxyAdvice`](#proxyadvice) | 19 | GetProxyAdvice |
| `objects` | [`Objects`](#objects) | 20 | GetObjects |
| `view` | [`View`](#view) | 21 | GetView |
| `file` | [`File`](#file) | 22 | GetFile |
| `waveform` | [`Waveform`](#waveform) | 23 | GetWaveform |
| `preferences` | [`Preferences`](#preferences) | 24 | GetPreferences |
| `patch` | [`PatchPlan`](#patchplan) | 25 | GetPatch |
| `clips` | [`ClipList`](#cliplist) | 26 | GetClips |
| `thumbnails` | [`Thumbnails`](#thumbnails) | 27 | GetThumbnails |
| `projects` | [`ProjectList`](#projectlist) | 28 | GetProjects |
| `libraries` | [`LibraryList`](#librarylist) | 29 | GetLibraries |
| `media_use` | [`MediaUse`](#mediause) | 30 | GetMediaUse |
| `render_presets` | [`RenderPresets`](#renderpresets) | 31 | GetRenderPresets |
| `sequence_presets` | [`SequencePresets`](#sequencepresets) | 32 | GetSequencePresets |
| `transitions` | [`Transitions`](#transitions) | 33 | GetTransitions |
| `title` | [`TitleInfo`](#titleinfo) | 34 | GetTitle |
| `fonts` | [`Fonts`](#fonts) | 35 | GetFonts |
| `clip_colour` | [`ClipColour`](#clipcolour) | 36 | GetClipColour |
| `correction` | [`CorrectionInfo`](#correctioninfo) | 37 | GetCorrection |
| `meters` | [`Meters`](#meters) | 38 | GetMeters |
| `markers` | [`Markers`](#markers) | 39 | GetMarkers |
| `compositing` | [`CompositingInfo`](#compositinginfo) | 40 | GetCompositing |
| `comparison` | [`Comparison`](#comparison) | 41 | CompareSequences |
| `words` | [`Words`](#words) | 42 | GetWords |
| `edit_list` | [`EditListState`](#editliststate) | 43 | GetEditList |
| `file_name` | [`FileName`](#filename) | 44 | CheckFileName |
| `storage` | [`StorageInfo`](#storageinfo) | 45 | GetStorage |
| `people` | [`PeopleList`](#peoplelist) | 46 | GetPeople |
| `bin_view` | [`BinView`](#binview) | 47 | GetBinView |
| `render_reads` | [`RenderReads`](#renderreads) | 48 | GetRenderReads |
| `found_words` | [`FoundWords`](#foundwords) | 49 | SearchWords |
| `titler` | [`TitlerReply`](#titlerreply) | 50 | TitlerQuery |
| `sync_map` | [`SyncMap`](#syncmap) | 51 | GetSyncMap |
| `sync_report` | [`SyncReport`](#syncreport) | 52 | IngestCheck |
| `takes` | [`Takes`](#takes) | 53 | TakesQuery |
| `multicam_grid` | [`MulticamGrid`](#multicamgrid) | 54 | MulticamGridQuery |
| `track` | [`Track`](#track) | 55 | TrackQuery |
| `inserts` | [`Inserts`](#inserts) | 56 | GetInserts |
| `effect_kinds` | [`EffectKinds`](#effectkinds) | 57 | GetEffectKinds |
| `latency` | [`Latency`](#latency) | 58 | GetLatency |
| `buses` | [`Buses`](#buses) | 59 | GetBuses |
| `eq_response` | [`EqResponse`](#eqresponse) | 60 | GetEqResponse |
| `chain_presets` | [`ChainPresets`](#chainpresets) | 61 | GetChainPresets |
| `spectrum` | [`Spectrum`](#spectrum) | 62 | GetSpectrum |
| `captions` | [`Captions`](#captions) | 63 | GetCaptions |
| `caption_styles` | [`CaptionStyles`](#captionstyles) | 64 | GetCaptionStyles |
| `matte` | [`Matte`](#matte) | 65 | GetMatte |
| `paint` | [`Paint`](#paint) | 66 | GetPaint |
| `stabilize` | [`Stabilize`](#stabilize) | 67 | GetStabilize |
| `plugins` | [`Plugins`](#plugins) | 68 | GetPlugins |
| `insert_state` | [`InsertState`](#insertstate) | 69 | GetInsertState |
| `plan_ingest` | [`IngestPlan`](#ingestplan) | 70 | PlanIngest |
| `outside` | [`Outside`](#outside) | 71 | GetOutside |
| `steps` | [`Steps`](#steps) | 72 | GetSteps |
| `sub_masters` | [`SubMasters`](#submasters) | 73 | GetSubMasters |
| `color_management` | [`ColorManagement`](#colormanagement) | 74 | GetColorManagement |
| `ofx` | [`OfxInfo`](#ofxinfo) | 75 | GetOfx |
| `shots` | [`Shots`](#shots) | 76 | GetShots |
| `faces` | [`Faces`](#faces) | 77 | GetFaces |
| `nearest_cut` | [`NearestCut`](#nearestcut) | 80 | GetNearestCut |
| `transition_defaults` | [`TransitionDefaults`](#transitiondefaults) | 81 | GetTransitionDefaults |
| `new_sequence_name` | [`NewSequenceName`](#newsequencename) | 82 | GetNewSequenceName |
| `key_values` | [`KeyValues`](#keyvalues) | 83 | GetKeyValues |
| `automation` | [`Automation`](#automation) | 84 | GetAutomation |
| `word_fixes` | [`WordFixes`](#wordfixes) | 85 | GetWordFixes |
| `pauses` | [`Pauses`](#pauses) | 86 | GetPauses |
| `script` | [`ScriptInfo`](#scriptinfo) | 87 | GetScript |
| `scene_takes` | [`SceneTakes`](#scenetakes) | 88 | GetSceneTakes |
| `slate_differences` | [`SlateDifferences`](#slatedifferences) | 138 | GetSlateDifferences |
| `selections` | [`Selections`](#selections) | 89 | GetSelections |
| `suggest_takes` | [`SuggestedTakes`](#suggestedtakes) | 90 | SuggestTakes |
| `characters` | [`Characters`](#characters) | 91 | GetCharacters |
| `in_view` | [`InView`](#inview) | 92 | GetInView |
| `person_picture` | [`PersonPicture`](#personpicture) | 93 | GetPersonPicture |
| `take_shots` | [`TakeShots`](#takeshots) | 94 | GetTakeShots |
| `find_shots` | [`FoundShots`](#foundshots) | 95 | FindShots |
| `clip_characters` | [`ClipCharacters`](#clipcharacters) | 96 | GetClipCharacters |
| `on_screen` | [`OnScreen`](#onscreen) | 97 | GetOnScreen |
| `screen_time` | [`ScreenTime`](#screentime) | 98 | GetScreenTime |
| `find_readings` | [`Readings`](#readings) | 99 | FindReadings |
| `scenes` | [`Scenes`](#scenes) | 100 | GetScenes |
| `script_said` | [`ScriptSaid`](#scriptsaid) | 101 | GetScriptSaid |
| `super_tracks` | [`SuperTracks`](#supertracks) | 102 | GetSuperTracks |
| `item_times` | [`ItemTimes`](#itemtimes) | 103 | GetItemTimes |
| `shot` | [`Shot`](#shot) | 104 | GetShot |
| `playing` | [`Playing`](#playing) | 105 | GetPlaying |
| `dialogue_line` | [`DialogueLine`](#dialogueline) | 106 | GetDialogueLine |
| `voices` | [`Voices`](#voices) | 107 | GetVoices |
| `dialogue_jobs` | [`DialogueJobs`](#dialoguejobs) | 108 | GetDialogueJobs |
| `synthetic_speech` | [`SyntheticSpeech`](#syntheticspeech) | 109 | GetSyntheticSpeech |
| `quote_voice` | [`VoiceQuote`](#voicequote) | 110 | QuoteVoice |
| `voice_over_sentence` | [`VoiceOverSentence`](#voiceoversentence) | 111 | GetVoiceOverSentence |
| `script_parts` | [`ScriptParts`](#scriptparts) | 112 | GetScriptParts |
| `generators` | [`Generators`](#generators) | 113 | GetGenerators |
| `quote_generate` | [`GenerateQuote`](#generatequote) | 114 | QuoteGenerate |
| `generate_plan` | [`GeneratePlan`](#generateplan) | 115 | GetGeneratePlan |
| `generate_jobs` | [`GenerateJobs`](#generatejobs) | 116 | GetGenerateJobs |
| `generated` | [`Generated`](#generated) | 117 | GetGenerated |
| `title_presets` | [`TitlePresets`](#titlepresets) | 118 | GetTitlePresets |
| `title_files` | [`TitleFiles`](#titlefiles) | 119 | GetTitleFiles |
| `run_title_scripts` | [`TitleScriptsRun`](#titlescriptsrun) | 120 | RunTitleScripts |
| `credits` | [`Credits`](#credits) | 121 | GetCredits |
| `roll_jobs` | [`RollJobs`](#rolljobs) | 122 | GetRollJobs |
| `particles_looks` | [`ParticlesLooks`](#particleslooks) | 123 | GetParticlesLooks |
| `particles_jobs` | [`ParticlesJobs`](#particlesjobs) | 124 | GetParticlesJobs |
| `item_settings` | [`ItemSettings`](#itemsettings) | 125 | GetItemSettings |
| `file_check` | [`FileCheck`](#filecheck) | 126 | GetFileCheck |
| `find_footage` | [`FoundFootage`](#foundfootage) | 127 | FindFootage |
| `transcriber` | [`Transcriber`](#transcriber) | 128 | GetTranscriber |
| `gather` | [`Gather`](#gather) | 129 | GetGather |
| `follow_on` | [`FollowOn`](#followon) | 130 | GetFollowOn |
| `particles_here` | [`ParticlesHere`](#particleshere) | 131 | GetParticlesHere |
| `settings_table` | [`SettingsTable`](#settingstable) | 132 | GetSettingsTable |
| `transcripts` | [`Transcripts`](#transcripts) | 133 | GetTranscript |
| `long_gop_helper` | [`LongGopHelper`](#longgophelper) | 134 | GetLongGopHelper |
| `project_media` | [`ProjectMedia`](#projectmedia) | 135 | GetProjectMedia |
| `projects_and_libraries` | [`ProjectsAndLibraries`](#projectsandlibraries) | 136 | GetProjectsAndLibraries |
| `folders` | [`Folders`](#folders) | 137 | GetFolders |

One of `kind`: `status`, `pixels`, `media`, `pong`, `key_bindings`, `project`, `changes`, `slips`, `timeline`, `proxy_advice`, `objects`, `view`, `file`, `waveform`, `preferences`, `patch`, `clips`, `thumbnails`, `projects`, `libraries`, `media_use`, `render_presets`, `sequence_presets`, `transitions`, `title`, `fonts`, `clip_colour`, `correction`, `meters`, `markers`, `compositing`, `comparison`, `words`, `edit_list`, `file_name`, `storage`, `people`, `bin_view`, `render_reads`, `found_words`, `titler`, `sync_map`, `sync_report`, `takes`, `multicam_grid`, `track`, `inserts`, `effect_kinds`, `latency`, `buses`, `eq_response`, `chain_presets`, `spectrum`, `captions`, `caption_styles`, `matte`, `paint`, `stabilize`, `plugins`, `insert_state`, `plan_ingest`, `outside`, `steps`, `sub_masters`, `color_management`, `ofx`, `shots`, `faces`, `nearest_cut`, `transition_defaults`, `new_sequence_name`, `key_values`, `automation`, `word_fixes`, `pauses`, `script`, `scene_takes`, `slate_differences`, `selections`, `suggest_takes`, `characters`, `in_view`, `person_picture`, `take_shots`, `find_shots`, `clip_characters`, `on_screen`, `screen_time`, `find_readings`, `scenes`, `script_said`, `super_tracks`, `item_times`, `shot`, `playing`, `dialogue_line`, `voices`, `dialogue_jobs`, `synthetic_speech`, `quote_voice`, `voice_over_sentence`, `script_parts`, `generators`, `quote_generate`, `generate_plan`, `generate_jobs`, `generated`, `title_presets`, `title_files`, `run_title_scripts`, `credits`, `roll_jobs`, `particles_looks`, `particles_jobs`, `item_settings`, `file_check`, `find_footage`, `transcriber`, `gather`, `follow_on`, `particles_here`, `settings_table`, `transcripts`, `long_gop_helper`, `project_media`, `projects_and_libraries`, `folders`.

### `GetStatus` <a id="getstatus"></a>

The engine's status, about the active monitor; the same as each state stream Event's.

*As a member:* -> Status

No fields.
Answered with [`Status`](#status).

### `ReadPixels` <a id="readpixels"></a>

Canvas pixels as RGBA 32-bit floats, row by row. Waits for the GPU. The active monitor's canvas, as composited; the rectangle must lie inside it.

*As a member:* -> Pixels

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `x` | `uint32` | 1 | canvas pixels from the left |
| `y` | `uint32` | 2 | canvas pixels from the top |
| `width` | `uint32` | 3 | pixels |
| `height` | `uint32` | 4 | pixels |
| `originals` | `bool` | 5 | Parked, wait (up to 5 s) for every layer to show its original first, whatever the proxy setting; a matte read (matte_item) is then made from the originals too. Refused while the picture moves. |
| `matte_item` | `uint64` | 6 | A picture item: its matte instead (SetMatteView's "matte": the layer of its track, what it keeps white, the rest black), the monitor's view put back after. |
Answered with [`Pixels`](#pixels).

### `ListMedia` <a id="listmedia"></a>

Every media file in a library's catalog.

*As a member:* -> MediaList

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | by id or folder |
| `ids` | repeated `int64` | 2 | Only these media, by id in the library's catalog (any not there left out); none: every one. One file looked up this way is answered at once however big the library. |
| `as_kept` | `bool` | 3 | Each file's path as the library keeps it, without looking whether the file is there: no media folder is listed, so a library whose media is spread over many folders on shared storage is answered from its catalog alone. For an asker that wants what is known of the media (its size, its transcript, its faces), not where it is. |
Answered with [`MediaList`](#medialist).

### `Ping` <a id="ping"></a>

Answered at once, with the engine's clock and this connection's number.

*As a member:* -> Pong

No fields.
Answered with [`Pong`](#pong).

### `GetKeyBindings` <a id="getkeybindings"></a>

The engine's own window's keys.

*As a member:* -> KeyBindings

No fields.
Answered with [`KeyBindings`](#keybindings).

### `GetProject` <a id="getproject"></a>

The whole open project. Answered with ProjectState; with no project open, every field is empty (open false).

*As a member:* -> ProjectState

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `header` | `bool` | 1 | Only what the project is: open, its path, version and history, and in json its id and props. No sequences read or sent: what a client asking which project is open, or its settings, needs (the whole of a big one is seconds to read and send). |
| `sequences` | repeated `uint64` | 2 | With header: these sequences too, whole (each read if it isn't yet), in json's "sequences"; ids that aren't sequences are passed over. What a bin showing a few, or a panel following one, needs without the rest. |
| `annotations_of` | repeated `uint64` | 3 | With header: the annotations on these ids (clips, items, tracks), in json's "annotations". |
| `sequence_names` | `bool` | 4 | With header: every sequence's id and name, in json's "sequence_names" ([{"id", "name"}], by id), from the project's index: no sequence is read for it. What naming a new sequence, or listing them to choose one, needs. |
Answered with [`ProjectState`](#projectstate).

### `GetChanges` <a id="getchanges"></a>

Updates after `since`, oldest first. Answered with Changes.

*As a member:* -> Changes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `since` | `uint64` | 1 | a project version the client has; it gets every update after it |
Answered with [`Changes`](#changes).

### `GetSlips` <a id="getslips"></a>

Every item of a sequence whose sound sits off its picture after a fine audio edit. Answered with Slips.

*As a member:* -> Slips

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
Answered with [`Slips`](#slips).

### `GetTimeline` <a id="gettimeline"></a>

A sequence's tracks (with their properties) and the items on them that overlap [from, to); to 0 means to the end, a negative to means no items. What a sync model reads to plan an edit. Also the annotations of the given kinds on its tracks, wherever they are. Items only on the given tracks, if any are given. With preview, as an open preview has it, whichever connection asks (the one that opened it always reads it so): what an interface drawing the preview reads. Answered with TimelineRange.

*As a member:* -> TimelineRange

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
| `from` | `int64` | 2 | flicks |
| `to` | `int64` | 3 | flicks; 0 for the end, negative for no items at all |
| `annotation_kinds` | repeated `string` | 4 | annotation kinds to include; empty for none |
| `tracks` | repeated `uint64` | 5 | only items on these tracks; empty for every track |
| `preview` | `bool` | 6 | as the open preview has it, not as committed |
Answered with [`TimelineRange`](#timelinerange).

### `GetProxyAdvice` <a id="getproxyadvice"></a>

Which proxies the session's layers need, for this machine: a layer's original whose decoding fits keeps playing; otherwise one size covering it filling the screen, and a smaller one only for layers shown small while still too much. Decode speed is measured the first time a kind of clip is seen and kept in the engine settings.

*As a member:* -> ProxyAdvice

No fields.
Answered with [`ProxyAdvice`](#proxyadvice).

### `GetObjects` <a id="getobjects"></a>

Project objects (clips, bins, folders, any kind), as the timeline's JSON: [{"id", "kind", "props"}]. Filtered by kind and by id; nothing given means all.

*As a member:* -> Objects

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `kinds` | repeated `string` | 1 | "clip", "bin", "folder"...; none: every kind |
| `ids` | repeated `uint64` | 2 | none: every id |
Answered with [`Objects`](#objects).

### `GetView` <a id="getview"></a>

View values: {"<target>": {"<key>": value}} for one target, or all with target 0.

*As a member:* -> View

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | an object id; 0: every target |
Answered with [`View`](#view).

### `GetFile` <a id="getfile"></a>

A file kept in the open project (PutFile), by id.

*As a member:* -> File

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | as PutFile replied |
Answered with [`File`](#file).

### `GetWaveform` <a id="getwaveform"></a>

A sound track's waveform: per pixel across [from, to) (flicks), the least and greatest sample, in [-1, 1). Either an audio track of a sequence of the open project (`track`), following its cuts, slips and joins in timeline time, each item at its level as the mixer plays it (its own gain, its track's and its channel role's; so a level above 0 dB can go past 1); or one of a clip's sound tracks (`clip`, `clip_track` "A1"...) in the clip's own time, as a source monitor shows it. From the files' waveform peaks, or the samples closer in than 1.25 ms a pixel. `exact` reads the samples behind the peaks instead, rounded as peaks are, to check them: slow.

*As a member:* -> Waveform

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a sequence's audio track; 0 for a clip's |
| `clip` | `uint64` | 2 | with track 0 |
| `clip_track` | `string` | 3 | the clip's sound track, "A1"... |
| `from` | `int64` | 4 | flicks |
| `to` | `int64` | 5 | flicks, after from |
| `width` | `uint32` | 6 | pixels across: one min and max each |
| `exact` | `bool` | 7 | read the samples behind the peaks: slow, for checking |
Answered with [`Waveform`](#waveform).

### `GetPreferences` <a id="getpreferences"></a>

The machine's preferences whose keys start with `prefix` (empty: all).

*As a member:* -> Preferences

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `prefix` | `string` | 1 | a key prefix, "shell." |
Answered with [`Preferences`](#preferences).

### `GetPatch` <a id="getpatch"></a>

Where each of a clip's source tracks ("V1", "A1"...) would go in a sequence through `patch_json` ({"A1": track id}; the rest as EditSource patches them), and what happens to those with nowhere to go, by `unpatched` ("leave_out", "add", "ask", "refuse"; empty: the project's editbrain.unpatched). For an interface to show the patch. Reply json: {"placed": {"V1": track id}, "left_out": [{"source_track", "reason"}], "added": ["A3"] (tracks an edit would add), "unpatched"}.

*As a member:* -> PatchPlan

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence edited into |
| `tracks` | repeated `string` | 2 | the clip's source tracks the edit would take, "V1", "A1"... |
| `patch_json` | `string` | 3 | {"A1": track id}, or empty |
| `unpatched` | `string` | 4 | as above |
Answered with [`PatchPlan`](#patchplan).

### `GetClips` <a id="getclips"></a>

What a bin shows of clips (all of the open project's if `ids` is empty), from the libraries' catalogs, opening only sound-only media (for its length). Reply json: [{"id", "tracks": ["V1", "A1"], "length" (flicks, whole frames), "rate": [num, den], "start" (flicks from midnight, by its first picture track), "timecode" (its media's, as recorded), "width", "height", "reel", "created", "online" (all its media found), "colour" (its picture's input color as set, SetClipColour), "colour_plays" (what it is converted from: a space's id or "lut:NAME"; "" with no picture), "colour_label" (that as said to people: "Sony S-Log3 / S-Gamut3.Cine", "LUT look.cube"), "roles" (each sound track's channel role, A1 first: "FL", "FR"..., null for none; SetChannels), "channels" (those said shortly: "Stereo", "5.1", "Mono", "2 mono", or the roles), "alpha" (its picture has an alpha element: its own transparency), "alpha_read" ("straight", "premultiplied" or "ignore") and "alpha_invert" (SetClipAlpha)}]; a generated clip's (made by the engine, no file) has "title" (true for a title: a picture it draws) and "generated": "colour", "gradient", "matte", "bars", "leader", "silence" or "" (text), or {"id", "error"} for one that cannot be measured.

*As a member:* -> ClipList

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ids` | repeated `uint64` | 1 | clip ids; none: every clip |
Answered with [`ClipList`](#cliplist).

### `GetThumbnails` <a id="getthumbnails"></a>

Small frames of clips, for bins: each clip's frame at `at` (flicks into the clip), or if `at` is empty its "editbrain.thumbnail" view value, else its first frame; `width` pixels wide (0 for 160, at most 640), its height in proportion. From the smallest proxy that has the frame, else the original; made in the background at a low priority and kept in the library, so one not made yet is `pending`: ask again.

*As a member:* -> Thumbnails

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clip ids, one thumbnail each |
| `width` | `uint32` | 2 | pixels; 0: 160; at most 640 |
| `at` | repeated `int64` | 3 | flicks into each clip, matching `clips` by position; empty: as above |
Answered with [`Thumbnails`](#thumbnails).

### `GetProjects` <a id="getprojects"></a>

The projects in this machine's project folders (SetProjectFolder) and the recent ones. Reply json: {"folders": {name: path}, "open": path or null, "recent": [path], "projects": [{"path", "name", "folder" (its project folder's name, or null for a recent one outside them), "modified" (unix seconds), "size" (bytes, with its log), "summary": {"sequences", "clips", "bins", "sequence_bins"} as last saved or closed (null from before), and with `media` its "media" too ({file: {"sequences": [names], "bins": [names]}}: megabytes for a feature, so left out unless asked for), "error" (why it cannot be read), "lock": {"machine", "user", "since", "stale"} while someone else holds it, else null, "backup_of" (the project's name if this is the copy of it kept from before it was split into bins, which OpenProject refuses and RestoreBackup copies as a project of its own; else null), "owner" (its owner's name, or null with none) }]}. Read from each file without opening it.

*As a member:* -> ProjectList

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `bool` | 1 | each summary with its "media": which of its bins and sequences use each file |
| `recent_only` | `bool` | 2 | Only {"open", "recent"} (those whose file is there), no project's file read: for File ▸ Open recent, at once however many projects there are or where they are kept. |
Answered with [`ProjectList`](#projectlist).

### `GetLibraries` <a id="getlibraries"></a>

The library parts this machine knows: those it has seen and those in its media locations. Reply json: [{"id", "path", "online" (its folder is there), "location" (the media location it is in, or null), "media" (how many files), "bytes" (their size), "project": {"id", "name"} it was made for, or null, "library" (the library it is part of: its first part's id), "machine" (the machine writing it, null for a library from before parts), "part" (its number among that machine's), "outside" (the files it uses where they are, outside its own folder, from its catalog alone: [{"place", "files"}], a place a media location's name, else the drive's or share's), "copy" (it is a copy of the library, used while its home is away)}]. With uses, each also has "used_by": [{"path", "name", "own" (it is that project's own library), "media" (how many of its files that project uses), "owner" (that project's owner's name, or null)}], from the projects GetProjects lists (the open one as it is now): an empty list means no project found uses it. Uses reads every project's summary, so costs more.

*As a member:* -> LibraryList

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `uses` | `bool` | 1 | say which projects use each |
Answered with [`LibraryList`](#librarylist).

### `GetMediaUse` <a id="getmediause"></a>

How media is used across the projects GetProjects lists: for each key asked (every key any of them uses if none), the projects using it. Reply json: {key: [{"path", "name", "open", "sequences": [names cut into], "bins": [names of bins holding it]}]}. The open project's use is as it is now; the others' as last saved or closed.

*As a member:* -> MediaUse

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `keys` | repeated `string` | 1 | media keys, "<library id>#<media id>"; none: every key used |
Answered with [`MediaUse`](#mediause).

### `GetRenderPresets` <a id="getrenderpresets"></a>

The render presets, built in and one's own. Reply json: [{"name", "builtin", "ext", "format" (FFmpeg's muxer), "video": {"codec", "pix_fmt", "bitrate", "bitrate_high" (above 30 fps), "args"} or null, "audio": {"codec", "bitrate", "args"}, "size": [w, h] or null (the sequence's), "limits": {"seconds", "bytes"} (each may be null), "note"}].

*As a member:* -> RenderPresets

No fields.
Answered with [`RenderPresets`](#renderpresets).

### `GetSequencePresets` <a id="getsequencepresets"></a>

The common sequence formats, for a new sequence: [{"name", "size": [w, h], "rates": [[num, den]...], "rate": the usual one}].

*As a member:* -> SequencePresets

No fields.
Answered with [`SequencePresets`](#sequencepresets).

### `GetTransitions` <a id="gettransitions"></a>

A sequence's transitions as they play: what each asked for, and what its media's handles and its items' lengths let it have. Reply json, by track, cuts then edges: [{"track", "item" (the incoming one; at an edge, the item there), "from" (the outgoing one; 0 at an edge), "cut" (frame of the cut or edge), "edge" ("" at a cut, "start" for an item coming in from nothing, "end" for one going out to nothing), "kind", "align", "curve" (a sound dissolve's: "equal_power" or "linear"; picture's "equal_power"), "frames" (asked for), "before", "after" (frames either side of the cut that play), "shortened" (before + after < frames)}].

*As a member:* -> Transitions

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `so_far` | `bool` | 2 | Answered at once, where sound files are still being opened (a reel's hundreds, a machine's first time with them on shared storage): the transitions against those are left out, and `opening` says how many files are still to come. Unset, the files are waited for. |
Answered with [`Transitions`](#transitions).

### `GetTitle` <a id="gettitle"></a>

A title clip's or a title item's title, whole, and where its parts land on a canvas, for handles and a text cursor. Reply json: {"title": {"text", "font", "bold", "italic", "size" (pixels of a frame 1080 lines high), "colour" ("#rrggbb"), "text_opacity", "align" ("left", "centre", "right"), "line_spacing" (times the font's), "transform": {"x", "y" (the anchor's place, fractions of the frame), "scale_x", "scale_y", "rotation" (degrees clockwise), "anchor_x", "anchor_y" (fractions of the text's block)}, "shadow": {"on", "colour", "opacity", "distance", "angle" (degrees: 0 to the right, 90 down), "softness"}, "outline": {"on", "colour", "opacity", "width"}, "box": {"on", "colour", "opacity", "padding"}, "opacity", and for a delivery matte in place of text "matte": {"aspect" (width over height), "colour", "opacity"}: bars outside the largest frame of that aspect, centered; for a generated picture "fill": {"kind" ("solid", "linear", "radial"), "stops": [{"colour", "at" (0 to 1, in order)}] (one for solid, two or more for a gradient), "angle" (a linear one's direction, degrees: 0 left to right, 90 top to bottom), "centre" ([x, y], a radial one's, fractions of the frame), "radius" (a radial one's reach, a fraction of half the diagonal)}: the whole frame that color or gradient (dithered, never banded) at the title's "opacity"}, "canvas": [width, height], "layout": {"block", "box" (four corners each: top left, top right, bottom right, bottom left, as [x, y] canvas pixels), "anchor" ([x, y]), "carets" ([[top], [bottom]] before each character and after the last), "lines" (the character each line starts at), "family" (the font drawn: the default sans if the title's is not here)}, "clip" (the title clip), "item" (the item, 0 for a clip)}.

*As a member:* -> TitleInfo

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a title clip or an item cut in from one |
| `width` | `uint32` | 2 | The canvas to lay it out on; 0: the item's sequence's frame size, else 1920x1080. |
| `height` | `uint32` | 3 | with width |
| `picture` | `bool` | 4 | also the title as drawn on that canvas, below |
Answered with [`TitleInfo`](#titleinfo).

### `GetFonts` <a id="getfonts"></a>

The font families on this machine, for titles.

*As a member:* -> Fonts

No fields.
Answered with [`Fonts`](#fonts).

### `GetClipColour` <a id="getclipcolour"></a>

What a clip's picture was recorded as. json: {"clip", "input" (as set: "auto", a space's id, "lut:NAME"), "detected" (what its file says: its camera's log, else its tags'; a space's id), "plays" (what it is converted from: "input" unless "auto"), "camera" ({"make", "model", "log"}, each only when known), "luts" (the LUT files in its library), "spaces" ([{"id", "label", "log", "hdr"}], every space it can be set to)}.

*As a member:* -> ClipColour

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip with a picture (a subclip says its clip's) |
Answered with [`ClipColour`](#clipcolour).

### `GetCorrection` <a id="getcorrection"></a>

A picture item's or track's color correction (SetCorrection). Reply json: {"target", "kind" ("item" or "track"), "correction" (every control, as SetCorrection names them), "set" (true if any is off its default), "track" (an item's track and "track_set", whether it has a correction of its own), "luts" (the LUT files in the libraries of its media, for "look"), "solo" (what SetCorrectionSolo has soloed of it: {"part", "secondary"}, or null)}.

*As a member:* -> CorrectionInfo

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a picture item or picture track |
| `histogram` | `bool` | 2 | Add "histogram" to the reply: 256 counts of the record monitor's parked frame by brightness (Rec. 709 luma, 0 to 1 across them; under black and over white counted at the ends), with this correction not applied: what its ranges and secondaries read. null if the monitor has no sequence or is playing. Waits for the GPU. With it, "histogram_channels": the same counts of its red, green and blue, three lists of 256. |
| `pick` | repeated `float` | 3 | Add "picked" to the reply: the color of that frame, this correction not applied, averaged over a box of the canvas ([left, top, right, bottom] in canvas pixels; two numbers: 5 by 5 pixels round that point), as {"color": [r, g, b], "secondary"}: the secondary that picks that color (its hue 30 degrees either side, its saturation and brightness a fifth either side, softly), ready for SetCorrection's "secondaries". |
Answered with [`CorrectionInfo`](#correctioninfo).

### `GetMeters` <a id="getmeters"></a>

The active monitor's sound as it plays, for meters: each track's highest level and the mix's since the last GetMeters (from anyone), and the mix's loudness. Ask about 30 times a second while the meters show.

*As a member:* -> Meters

No fields.
Answered with [`Meters`](#meters).

### `GetMarkers` <a id="getmarkers"></a>

A sequence's or a clip's markers (AddMarker), by time. Reply json: {"markers": [{"id", "kind" ("clip" or "sequence"), "at" (flicks: sequence time in a sequence, the clip's own time in a clip), "item", "track" (a clip marker in a sequence: the item and track it shows on, one row for each item playing it, linked pieces included; else 0), "clip" (the clip it is kept on), "source" (its time there, or a sequence marker's sequence time: where SetMarker's at goes), "colour", "name", "note"}], "pair": null or the relative sync pair (SetRelativeSync) as it is now: {"boss", "worker" (their ids), "boss_item", "boss_track", "boss_at", "worker_track", "worker_at", "tracks" (every track that slides, the Worker's first), "offset" (worker_at less boss_at, kept)}}.

*As a member:* -> Markers

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | a sequence; or |
| `clip` | `uint64` | 2 | a clip or subclip ("pair" null) |
Answered with [`Markers`](#markers).

### `GetCompositing` <a id="getcompositing"></a>

A picture item's Transform and compositing, a clip's own Transform, or a sequence's blending (SetCompositing). For a clip: {"target", "kind": "clip", "compositing" (its position, scale, rotation, anchor, flip and crop), "set", "canvas" (its own frame, [width, height], which its position and anchor are in pixels of), "placed", "corners" and "anchor_at" in that frame}. An item's "corners" are where its picture plays, its clip's own Transform under its own; its "compositing" and "anchor_at" are its own. Reply json for an item: {"target", "kind": "item", "track" (its track), "compositing" (every setting, as SetCompositing names them), "set" (true if any is off its default), "canvas" ([width, height], its sequence's), "linear" (its sequence's blending), and where it plays: "placed" ([x, y, width, height], before its Transform), "corners" (the cropped picture's top left, top right, bottom right and bottom left as placed, each [x, y] once moved) and "anchor_at" ([x, y]), in canvas pixels, absent if it doesn't play}; for a picture track: {"target", "kind": "track", "matte_shown"}; for a sequence: {"target", "kind": "sequence", "linear"}.

*As a member:* -> CompositingInfo

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a picture item, a clip or a sequence |
Answered with [`CompositingInfo`](#compositinginfo).

### `CompareSequences` <a id="comparesequences"></a>

Two versions of a cut compared by what is in them, each side a sequence or a set of them in order (reels: the first of one side is compared with the first of the other, so a scene moved between reels is a move). Material is matched by origin (kept for life through copies, splits and new versions), else by source and overlapping source range ("likely"); pieces an Add Edit split that play on as one are one. On each track the longest run keeping its order is in place and the rest moved, so a trim upstream is not a move. Reply json: {"a", "b" (the ids asked), "changes": [{"id", "key" (finds it again in another comparison with the same b, after changes were taken: TakeChanges), "kinds" (one or more of "added", "removed", "replaced" (other material in its place), "moved", "trimmed", "slipped", "sound", "transition", "off", "finishing"), "a", "b" (where it is on each side, null for none: {"sequence", "track" ("V1"), "items" (in order), "start", "end", "source_in", "source_out" in flicks, "origin"}), "likely", "detail": {"head", "tail" (frames the source's in and out moved, b less a), "sound": {key or "slip": [a, b]}, "transition": {"in", "out": [a, b], each null or {"kind", "frames", "align", "curve"}}, "off": [a, b], "finishing" (the other properties that differ)}, "block"}], "blocks": [{"id", "changes" (ids, in order), "kinds" ({kind: count}), "marker" (the sequence marker it is under, or null), "sequence", "start", "end" (where it is: b's place, a removal where it would have been in b)}] (shots moved together, with their sound, are one block; changes over the same stretch (a shot's picture and sound) are one; changes under one marker up to the next are one), "tracks": [{"kind" ("added" or "removed"), "sequence", "track"}], "pairs": [{"a", "b" (item ids), "likely", "change" (its id, null when the same)}] (every matched piece: what joins the two sides), "sync": [{"sequence", "track", "item", "start", "a", "b"}] (a's pieces whose sync differs from b's: flicks out of sync on each, 0 in sync; linked pieces against each other, others as Avid does, picture against sound of one source overlapping)}. A "shifted" change is alone: the gap before a piece in place differs, so its track sits earlier or later from there; its detail "by" is the flicks b has more. Changes and blocks are in order through b.

With `base` (what both sides were made from: a version of it as it was, NewVersion at), a three-way comparison: "changes" are what changed from the base to b (their keys taken into a version of a), "a" is a, "ours" is the whole comparison of the base with a, and each of b's changes has "conflicts": the keys of a's changes to the same material (both editors touched it), left out when none.

*As a member:* -> Comparison

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `a` | repeated `uint64` | 1 | one side: a sequence, or reels in order |
| `b` | repeated `uint64` | 2 | the other, compared in the same order |
| `base` | repeated `uint64` | 3 | for a three-way comparison: the base, in the same order |
Answered with [`Comparison`](#comparison).

### `GetWords` <a id="getwords"></a>

The words said in a clip or a sequence, from the transcripts of its media, in its own time: a clip's from its first sound track with a transcript (a subclip's, the clip it plays, from its in), a sequence's from its first sound track with transcribed items, in cut order (a word is in an item if its middle is). With first and last, also the in and out round those words as Mark in/out puts them: padded by the preferences transcript.pad_in and transcript.pad_out (frames; 3 and 5 unless set), each pad stopping at the next word's sound if that comes first, on the frames of the source's rate, so no word is clipped.

*As a member:* -> Words

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip's words, or |
| `sequence` | `uint64` | 2 | a sequence's |
| `first` | optional `int32` | 3 | with last: rows first to last (of those answered) to mark round |
| `last` | optional `int32` | 4 | the last word marked round, with first |
| `within_from` | optional `int64` | 5 | with within_to (sequence flicks): a sequence's words from the |
| `within_to` | optional `int64` | 6 | sound track with the most words whose middle is in that stretch |
Answered with [`Words`](#words).

### `GetEditList` <a id="geteditlist"></a>

The open project's edit list: lines gathered by their words, made into a sequence with MakeSequenceFromEditList. Kept in the project (saved with it, never undone with its edits); EditList's undo and redo are its own.

*As a member:* -> EditListState

No fields.
Answered with [`EditListState`](#editliststate).

### `CheckFileName` <a id="checkfilename"></a>

Whether a name can be a file's or folder's as it is, on every system a project, library or render may reach (Linux, macOS, Windows, a NAS's SMB shares): never / \ : * ? " < > |, a control character, a leading dot, a trailing space or dot, a Windows device name (CON, PRN, AUX, NUL, COM1-9, LPT1-9) or more than 255 bytes. A client asks as a name is typed; the engine refuses the same names wherever one is made into a file.

*As a member:* -> FileName

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the name as typed, without a folder |
Answered with [`FileName`](#filename).

### `GetStorage` <a id="getstorage"></a>

Where ingest would put media now: each storage destination in order with its drive's space.

*As a member:* -> StorageInfo

No fields.
Answered with [`StorageInfo`](#storageinfo).

### `GetPeople` <a id="getpeople"></a>

Who has worked on a project, and who holds it now. Reply json: {"people": [{"machine_id", "machine", "user", "first", "last" (unix seconds: first and last opened for editing), "holding" (they hold its lock now), "me" (this machine and user)}], the latest first, "lock": {"machine", "user", "since", "stale", "ours"} or null, "owner": {"name", "by" (who named them), "at"} or null (its owner, who may delete its media: SetProjectOwner), "you" (this machine's user's name)}. Read from the file without opening it; empty for a project from before people were kept.

*As a member:* -> PeopleList

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the project file; empty: the open one |
Answered with [`PeopleList`](#peoplelist).

### `GetBinView` <a id="getbinview"></a>

Which of the open project's bins you see (SetBinView, HideFromOthers). Reply json: {"user" (whose view), "not_mine", "show_all", "hidden" (the bins and folders you hid), "bins": {"<id>": {"made_by" ("" for everyone's), "hidden_from_others", "why"}} for every bin and folder, "why" being "" when it shows, else "Hidden by you", "Not yours" or "Hidden from others by <name>" (said even with show_all, which shows them anyway), "count" (how many bins are hidden now: 0 with show_all)}.

*As a member:* -> BinView

No fields.
Answered with [`BinView`](#binview).

### `GetRenderReads` <a id="getrenderreads"></a>

What rendering a sequence (or a part of it) reads from each media location, and how long that takes at the location's speed here (MeasureLocation): rendering reads originals, so a slow link makes a slow render.

*As a member:* -> RenderReads

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
| `from` | `int64` | 2 | flicks; from and to both 0: the whole sequence |
| `to` | `int64` | 3 | flicks, the end (not in it) |
Answered with [`RenderReads`](#renderreads).

### `SearchWords` <a id="searchwords"></a>

Where words are said in the open project's clips, from this machine's index of every transcript (kept up to date by the engine; IndexWords after changing a file by hand): the words in order as searching compares them (case and punctuation aside), the last a prefix, words taken out not said.

*As a member:* -> FoundWords

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `text` | `string` | 1 | required |
| `limit` | `uint32` | 2 | at most this many runs found; 0: 100 |
| `speaker` | `string` | 3 | only runs this speaker says every word of, by name (case aside); empty: anyone's |
Answered with [`FoundWords`](#foundwords).

### `TitlerQuery` <a id="titlerquery"></a>

A Titler document (docs/titler-spec.md) drawn, laid out or checked, or the fonts it can use. The document is `doc_json`, or title clip `clip`'s (its editbrain.titler). `op`: "render" (frame `frame` at width x height: premultiplied 8-bit RGBA in TitlerReply.rgba, json {"notdef"}: characters no face could draw), "layout" (json: each layer's ink box, anchor and units in pixels at that size, for handles), "fonts" (json: [[family, [styles]]], the built-in and the machine's), "check" (json {"ok", "error"?, "notdef"}) "set_anchor" (json: the document with layer `layer`'s anchor set to `anchor_json`, a name such as "top_left" or [x, y], its position moved so it draws where it did) or "at" (json: the document as it is at frame `frame`, its keyframed properties at their values) or "scroll" (json: each roll or crawl's [{"id", "px_per_frame", "frames", "snapped", "subpixel", "roll"}] at width x height: how fast it moves and how long it lasts) or "units" (json: each text layer's {"chars", "words", "lines": [{"index", "text", "bounds"}]} by layer id, at frame `frame`: what a title script is given) or "fill" (json: the document, made from a preset, with its fields `values_json` set where they bind and all else as it is; an unknown field or a color that is none is refused) or "scripts" (json {"has": whether it has scripts, "held": how many wait for the person to run them, being from elsewhere, "length" and "fps": the frames RunTitleScripts would run them over and the rate, `clip` naming its clip}) or "hold" (json: the document with every script marked as from elsewhere, "trusted": false, so none runs until the person runs it) or "script_examples" (json {"text": [[name, code]], "title": [[name, code]]}: what the script editor starts from; no document).

*As a member:* -> TitlerReply

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `op` | `string` | 1 | render, layout, at, units, scroll, check, set_anchor, fonts, fill, scripts, hold, script_examples; or particles (a particle document's frame, crates/particles) |
| `doc_json` | `string` | 2 | the document; empty: clip's |
| `clip` | `uint64` | 3 | a title clip whose editbrain.titler is the document |
| `width` | `uint32` | 4 | the frame drawn or laid out, in pixels |
| `height` | `uint32` | 5 | with width |
| `frame` | `int64` | 6 | which frame of the title |
| `layer` | `string` | 7 | set_anchor: the layer's id |
| `anchor_json` | `string` | 8 | set_anchor: "top_left" (JSON) or [x, y] |
| `fps` | `double` | 9 | particles: frames a second (24 if 0) |
| `values_json` | `string` | 10 | fill: {field: value} |
Answered with [`TitlerReply`](#titlerreply).

### `GetSyncMap` <a id="getsyncmap"></a>

The sync map (docs/sync-multicam-spec.md): for clips `clips` (none: every clip with a device or a place on the event clock; with `sources`, every clip that plays a file of its own), json {"clips": [{"id", "name", "device", "role" (its own or its device's, "" for none), "sync": {"offset", "rate", "confidence", "method", "locked"} or null, "order": its place among those listed in take order (scene, setup and take as its name's slate reads, numbers as numbers, then the name: a take's cameras and its sound one after another)}], "devices": [{"id", "name", "kind", "serial", "reel", "folder", "role"}], "groups": [{"id", "name", "origin", "angles": [{"name", "device"}], "range", "audio_policy"}]}.

*As a member:* -> SyncMap

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clip ids; none: every clip with a device or a place on the event clock |
| `sources` | `bool` | 2 | Of `clips` (none: of every clip), those that are sources to sync: with tracks, no title and no subclip, whether or not they have a device or a place yet. |
Answered with [`SyncMap`](#syncmap).

### `IngestCheck` <a id="ingestcheck"></a>

The sync report, made before anything is synced (docs/sync-multicam-spec.md "Ingest checks before sync"): nothing changes. json {"clips": [{"id", "name", "picture", "timecode", "drop", "rate", "start", "length", "sample_rate" (its sound's own, before ingest), "created", "source", "identity": {"serial", "make", "model", "reel", "folder"}, "channels": [{"track", "rms_db", "peak_db", "silent", "clipped", "ltc"}], "analysis_channel" (the loudest clean one, to match by), "ltc" (timecode heard on a channel, at its start), "device" (the suggested device's key), "record_run", "timecode_usable"}], "devices": [{"key", "name", "identity": {"kind", "serial"? | "reel"? | "folder"?}, "clips"}], "roles": {clip id: "self" | "scratch" | "picture" | "sound"}, "items": [{"check", "severity" ("warning", "info", "ask"), "clips", "detail", "action"}]}. Checks: no device identity, drop-frame mixed, record-run camera, rates differ, sample rates differ, silent or clipped channels, LTC on a sound channel, no timecode, unreadable.

*As a member:* -> SyncReport

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clip ids; none: every clip in the project |
Answered with [`SyncReport`](#syncreport).

### `TakesQuery` <a id="takesquery"></a>

A sequence's multicam takes (live passes kept), and where takes `a` and `b` differ: json {"takes": [{"id", "name", "sequence", "scope", "from", "punch", "events": [{"t", "angle", "scope"}]}], "diff": [{"from", "to" (null: on to the end), "a", "b"}]}.

*As a member:* -> Takes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0 for every take |
| `a` | `uint64` | 2 | a take's id, to compare with b; 0 for none |
| `b` | `uint64` | 3 | another take's id |
Answered with [`Takes`](#takes).

### `MulticamGridQuery` <a id="multicamgridquery"></a>

The multicam grid open on the source monitor (OpenMulticamGrid), or, with `sequence` set, what one of that sequence would show. Reply json: {"open": shown on the source monitor, "sequence", "group", "group_name", "layout", "page", "pages", "angles": every angle's name in tile order, "tiles": [{"key": its number key, "angle", "rect": [x, y, w, h] as fractions of the picture, "sound_only"}], "coverage": {angle: [[from, to] frames of the sequence where it has picture]}, "cut": [[from, to, angle]] the angle runs of the sequence's first picture track}.

*As a member:* -> MulticamGrid

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0 for the grid open on the source monitor |
| `layout` | `uint32` | 2 | with `sequence`: tiles a page (0 for 9) |
| `page` | `uint32` | 3 | with `sequence`: which page |
Answered with [`MulticamGrid`](#multicamgrid).

### `TrackQuery` <a id="trackquery"></a>

A track annotation's samples (track.point, track.plane), with any pass still writing it: what has been tracked so far included.

*As a member:* -> Track

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track annotation's id |
Answered with [`Track`](#track).

### `GetInserts` <a id="getinserts"></a>

A sound item's or track's insert chain (docs/compositing-audio-spec.md). Reply json: {"target", "inserts": [{"id", "kind", "name", "on", "params" ({setting: value} as set; those not set are at their defaults), "latency" (samples), "keyed" (settings with keyframes), "format" ("native" or a plugin's), and a plugin's "vendor", "gui", "missing" (not on this machine: it plays without it, its settings kept), "stopped" (why it stopped, until ReloadInsert; null while it runs), "editor" (its own window open: OpenPluginEditor) and "settings" (its settings described, as GetEffectKinds' params)}], "latency" (the chain's, those on)}.

*As a member:* -> Inserts

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 2 | with target a sequence: "master" or a bus's id |
Answered with [`Inserts`](#inserts).

### `GetEffectKinds` <a id="geteffectkinds"></a>

The audio effects an insert can be: the built-in ones, then the plugins the last scan found (ScanPlugins), each kind "plugin:<format>:<id>". Reply json: [{"kind", "name", "category", "format" ("native", "clap", "lv2", "vst3"), "vendor" and "gui" (a plugin's: whether it has a window of its own), "channels" (a plugin's main [in, out]), "latency" (samples), "params": [{"id", "name", "min", "max", "default", "unit", "log" (shown on a logarithmic control), "choices" (a choice's names, by value)}]}].

*As a member:* -> EffectKinds

No fields.
Answered with [`EffectKinds`](#effectkinds).

### `GetLatency` <a id="getlatency"></a>

The latency of a sequence's inserts. Clip and track inserts are made up by reading ahead, so they hold nothing back; reply json {"sequence", "tracks": [{"track", "latency" (its own inserts', samples), "items" (the most of its items' own)}], "total" (what playback holds the picture back by for them: 0)}.

*As a member:* -> Latency

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
Answered with [`Latency`](#latency).

### `GetBuses` <a id="getbuses"></a>

A sequence's buses (docs/compositing-audio-spec.md). Reply json {"sequence", "master", "buses": [...], "output" ("stereo")}; the master and each bus {"id", "name", "layout", "channels", "gain", "mute", "solo", "inserts" (as GetInserts), "latency" (samples, made up by reading ahead), "tracks" (the sound tracks feeding it)}.

*As a member:* -> Buses

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | required |
Answered with [`Buses`](#buses).

### `GetEqResponse` <a id="geteqresponse"></a>

An EQ insert's response curve (or any filter's), at its settings: reply json {"insert", "points": [[hertz, dB], ...]} at frequencies spaced evenly on a log scale from 20 Hz to 20 kHz.

*As a member:* -> EqResponse

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 2 | with target a sequence: "master" or a bus's id |
| `insert` | `string` | 3 | the insert's id |
| `points` | `uint32` | 4 | how many (0: 256) |
Answered with [`EqResponse`](#eqresponse).

### `GetChainPresets` <a id="getchainpresets"></a>

The chain presets: those shipped and the user's. Reply json [{"name", "shipped", "inserts": [{"kind", "params"}]}].

*As a member:* -> ChainPresets

No fields.
Answered with [`ChainPresets`](#chainpresets).

### `GetSpectrum` <a id="getspectrum"></a>

The spectrum of what an insert chain takes in and gives out at the active monitor's playhead, as it plays (a 4096-point FFT of the sound read there): reply json {"freqs" (256, 20 Hz to 20 kHz, log-spaced), "input", "output" (dB, 0 a full-scale sine), "at" (the timeline sample)}; the lists empty when nothing was read there yet.

*As a member:* -> Spectrum

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | a sound item, a sound track, or a sequence (with bus) |
| `bus` | `string` | 2 | with target a sequence: "master" or a bus's id |
Answered with [`Spectrum`](#spectrum).

### `GetCaptions` <a id="getcaptions"></a>

A caption track's cues (docs/compositing-audio-spec.md): reply json {"track", "language", "purpose", "style", "standard" (its broadcast standard's id), "standards" (each one's rules), "cues": [{"item", "start", "end", "text", "speaker", "sound", "italic", "style", "position", "cps" (characters a second), "warnings" (what it breaks of the standard: lines, characters, reading speed, time on screen, the gap to the next, shot changes, the title-safe area)}]}.

*As a member:* -> Captions

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a caption track |
Answered with [`Captions`](#captions).

### `GetCaptionStyles` <a id="getcaptionstyles"></a>

The project's caption styles, the default first: reply json [as SetCaptionStyle's].

*As a member:* -> CaptionStyles

No fields.
Answered with [`CaptionStyles`](#captionstyles).

### `GetMatte` <a id="getmatte"></a>

A picture item's matte stack (SetMatteStack): json {"sources": [...], "item", "from_mask" (it has no stack of its own: its one mask shown as one), "most" (sources a stack has at most), "kinds", "combines", "clip" (the clip it plays, whose tracker's tracks a shape may follow; 0 none)}. Its pixels: ReadPixels with matte_item.

*As a member:* -> Matte

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
Answered with [`Matte`](#matte).

### `GetPaint` <a id="getpaint"></a>

A picture item's strokes (docs/compositing-audio-spec.md, step 8): json {"item", "strokes": [{"id", "tool", "size", "hardness", "opacity", "spacing", "pressure", "colour", "offset", "subtract", "from", "to" (its clip time, flicks; null: the item's start or end), "whole_item", "follows", "follow_frame", "hidden", "group", "point_count", and "points" if asked}], "groups": [{"id", "name", "follows", "follow_frame", "hidden", "strokes"}], "tools", "file" (its stroke file), "painting" (a stroke being painted on it: its id, or 0), "canvas_per_pixel" (the active monitor's canvas pixels to one of the picture's, 0 if it isn't there)}.

*As a member:* -> Paint

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
| `points` | `bool` | 2 | each stroke's points too |
Answered with [`Paint`](#paint).

### `GetStabilize` <a id="getstabilize"></a>

An item's stabilization: reply json {"settings" (SetStabilize's, null if it has none), "size" [w, h] (its picture's pixels, which the curves are in), "first" (the file frame of the curves' first), "motion", "smooth", "correction" ([[x, y, degrees, scale] a frame]: the picture's motion from the first frame as the pass found it, its smoothed path, and what is applied), "need" (the zoom that hides every edge), "zoom" (used: at most max_zoom, 1 with framing none), "over" (true when it needs more than max_zoom: some edges show; "frames_over": on how many frames), "analysed" (the track has samples)}.

*As a member:* -> Stabilize

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item |
Answered with [`Stabilize`](#stabilize).

### `GetPlugins` <a id="getplugins"></a>

The plugins on this machine, as the last scan found them. Reply json: {"plugins": [{"kind", "format", "path", "id", "name", "vendor", "version", "category", "inputs", "outputs" (main channels), "latency", "gui", "params"}], "failed": [{"format", "path", "error"}], "folders": {"clap": [{"folder", "standard"}], "lv2": ..., "vst3": ...}, "scanned" (seconds since 1970 of the last scan; 0: never), "scanning" (one is running), "last" (the last scan's summary: {"plugins", "by_format", "probed", "failed", "seconds"}), "stopped": [{"slot", "kind", "why"}] (plugin inserts that stopped)}. Every plugin's settings make it large (a few hundred plugins, many megabytes): ask brief where they aren't needed.

*As a member:* -> Plugins

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `brief` | `bool` | 1 | each plugin without its "params" |
Answered with [`Plugins`](#plugins).

### `GetInsertState` <a id="getinsertstate"></a>

What a plugin insert holds beyond its settings, as it is now (asked of the plugin when it is running, else as kept with the insert). Reply json: {"hex"}.

*As a member:* -> InsertState

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the sound item or track it is on, or a sequence (with bus) |
| `insert` | `string` | 2 | its id |
| `bus` | `string` | 3 | with target a sequence: "master" or a bus's id |
Answered with [`InsertState`](#insertstate).

### `PlanIngest` <a id="planingest"></a>

What ingesting `paths` (files, or folders taken whole) would do, before it is asked: which can be cut as they are. A few of the files are looked at (their streams read, nothing decoded), enough to say what they are. Reply json: {"files": how many files, "looked_at": how many were looked at, "as_is": how many of those the engine plays as they are (used where they are, or with Ingest.copy copied unchanged), "kinds": [{"what": "ProRes HQ", "width", "height", "rate": [num, den], "count"}] of those, "in_location": whether every one of those is inside a media location (one outside is kept by its whole path, which breaks when its drive moves), "outside": the first few that are not, "advice": what this machine measured it does with the commonest kind (System analytics), one sentence, or null when it has not been measured, "copied_first": with cut at once on (media.long_gop_helper), how many of those looked at are long-GOP files copied before they can be cut all the same, "copied_first_why": why, in words that follow "because" ("" when there are none)}.

*As a member:* -> IngestPlan

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `paths` | repeated `string` | 1 | files, or folders taken whole, as Ingest takes them |
Answered with [`IngestPlan`](#ingestplan).

### `GetOutside` <a id="getoutside"></a>

What a library uses where it is, outside its own folders: originals ingested with nothing copied, which a copy of the library's folder does not hold. Read from the catalogs alone (no drive is touched, so a file that has gone missing is still counted). Reply json: {"files": how many, "places": [{"folder", "files", "location": the media location it is in, or null (kept by its whole path)}] by folder, "paths": every one of them}. Ingest with `again` and `copy` on those paths brings them into the library as they are.

*As a member:* -> Outside

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | a library's id (any of its parts) or path |
Answered with [`Outside`](#outside).

### `GetSteps` <a id="getsteps"></a>

Your own undo steps in the open project, oldest first: what an Undo history list shows. Reply json: {"head" (the step the project is at: those after it are undone, and Redo brings them back), "steps": [{"n", "label", "at" (when it was made, unix seconds; null for a step from before that was kept), "made" (false: undone), "touched": [{"id", "kind" ("bin", "sequence" or "project"), "name"}] (the bins and sequences it wrote), "held_by" (who holds one of them now, so Undo skips it; "" when no one else does)}]}. Marks and the view are never steps.

*As a member:* -> Steps

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `limit` | `uint32` | 1 | the newest this many; 0 for 200 |
| `sequence` | `uint64` | 2 | only the steps that wrote this sequence; 0 for all |
Answered with [`Steps`](#steps).

### `GetSubMasters` <a id="getsubmasters"></a>

The sub-masters cut into a sequence (Render with sub_master). Reply json: [{"item", "track" (the item's), "name", "from", "to" (flicks: the stretch it was made of), "tracks" (those it was made of), "out_of_date" (anything on them in that stretch has changed since it was made)}].

*As a member:* -> SubMasters

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
Answered with [`SubMasters`](#submasters).

### `GetColorManagement` <a id="getcolormanagement"></a>

How the open project's color is managed (SetColorManagement). json: {"mode" ("off" or "aces"), "modes" ([{"id", "label"}], every mode it can be set to), "working" (what its sequences are composited in: "acescct", or "" for each sequence's own color)}.

*As a member:* -> ColorManagement

No fields.
Answered with [`ColorManagement`](#colormanagement).

### `GetOfx` <a id="getofx"></a>

OpenFX picture effects (docs/ofx.md). With no item: the plugins on this machine as the last scan found them. Reply json: {"plugins": [{"id", "path", "label", "group" (where the plugin says it belongs in a menu), "version" ([major, minor]), "generator" (makes a picture of its own), "usable" and "why" (whether this host can run it, and why not), "second" (the plugin's input that takes a second picture, "B" or "UV": given what lies under the clip; "" for a plugin of one picture), "params": [{"name", "label", "kind" ("integer", "double", "boolean", "choice", "rgb", "rgba", "double2d", "double3d", "integer2d", "integer3d", "string", "custom", "group", "page", "pushbutton", "parametric"), "count" (how many values), "default", "min" and "max" (the range the plugin shows, else the one it allows; null: none), "choices", "hint", "parent" (its group), "fraction" (a place in the picture: its numbers are fractions of the frame's width and height, from the bottom left), "hidden", "enabled", "animates"}]}], "failed": [{"path", "error"}], "folders": [{"folder", "standard"}], "scanned" (seconds since 1970 of the last scan; 0: never), "scanning" (one is running), "last" (the last scan's summary)}. With a picture item: its effects. Reply json: {"item", "effects": [{"plugin", "label", "values" (every setting that holds a value: the item's own, else the plugin's default), "set" (those the item sets), "off", "problem" (why it cannot be used here, or null), "second" (as the plugin's)}], "rendered" (true when playback shows the effects: every chunk of the item's render is made, or timeline renders cover it), "from" and "to" (where the item lies in its sequence, in flicks: the range a timeline render of it takes)}.

*As a member:* -> OfxInfo

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a picture item, or 0 for the plugins on this machine |
| `brief` | `bool` | 2 | the plugins without their "params" |
Answered with [`OfxInfo`](#ofxinfo).

### `GetShots` <a id="getshots"></a>

A sequence's shots sent out (docs/shots.md). Reply json: {"sequence", "shots": [{"item", "track", "name", "folder", "target", "plate" (a movie, or a sequence's pattern with "%04d" where the frame's number is), "plate_format" ("movie" or "exr"), "script" (null with no target), "frames", "head" and "tail" (the handles the plate has), "first" (the number its first frame has in the app), "state" ("making": the plate is being cut out; "out": sent, no result yet; "back": a result is in its result folder, not yet taken; "taking": one is on its way in; "in": the item plays a version; "failed", with "problem" saying why), "result" (the newest result not yet taken, or null), "versions" ([{"clip", "name", "file"}]), "playing" (0 the original, n the nth version)}].

*As a member:* -> Shots

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence's id |
Answered with [`Shots`](#shots).

### `GetFaces` <a id="getfaces"></a>

GetFaces: each file's state while faces are found.

*As a member:* -> Faces

No fields.
Answered with [`Faces`](#faces).

### `GetNearestCut` <a id="getnearestcut"></a>

GetNearestCut: where TransitionAtCut would put a transition.

*As a member:* -> NearestCut

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the record monitor's sequence |
| `at` | optional `int64` | 2 | flicks; unset: the record playhead |
Answered with [`NearestCut`](#nearestcut).

### `GetTransitionDefaults` <a id="gettransitiondefaults"></a>

GetTransitionDefaults: what Quick Transition (TransitionAtCut) puts on a cut.

*As a member:* -> TransitionDefaults

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `rate_num` | `int64` | 1 | the rate the lengths are counted in frames of |
| `rate_den` | `int64` | 2 | positive |
| `lengths` | repeated `string` | 3 | Lengths to count in frames at the rate (those a transition box offers), each JSON as the preference keeps one: {"seconds": n} or {"frames": n}. |
Answered with [`TransitionDefaults`](#transitiondefaults).

### `GetNewSequenceName` <a id="getnewsequencename"></a>

GetNewSequenceName: the name NewSequence gives a sequence made without one, and the format a new sequence starts at.

*As a member:* -> NewSequenceName

No fields.
Answered with [`NewSequenceName`](#newsequencename).

### `GetKeyValues` <a id="getkeyvalues"></a>

GetKeyValues: what settings are at times (docs/engine.md, Keyframes): where their keyframes put them, as playback works it out; one with no keyframes, as it is set. Several settings and many times in one query: a line to draw is asked once.

*As a member:* -> KeyValues

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `curves` | repeated [`KeyCurve`](#keycurve) | 1 | the settings and the times |
Answered with [`KeyValues`](#keyvalues).

### `GetAutomation` <a id="getautomation"></a>

GetAutomation: the automation pass being recorded (RecordAutomation).

*As a member:* -> Automation

No fields.
Answered with [`Automation`](#automation).

### `GetWordFixes` <a id="getwordfixes"></a>

GetWordFixes: the transcript fixes that can be undone and redone (UndoWordFix).

*As a member:* -> WordFixes

No fields.
Answered with [`WordFixes`](#wordfixes).

### `GetPauses` <a id="getpauses"></a>

GetPauses: the pauses between the words of a clip or a sequence (GetWords' words): one before each word that begins `least` or more after the word before it ends, both in the same item of a sequence.

*As a member:* -> Pauses

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip's, or |
| `sequence` | `uint64` | 2 | a sequence's |
| `least` | optional `int64` | 3 | flicks; unset: 0.4 s |
Answered with [`Pauses`](#pauses).

### `GetScript` <a id="getscript"></a>

GetScript: the project's script (LoadScript) and its scenes.

*As a member:* -> ScriptInfo

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | also this scene's lines and takes (its key); empty: none |
| `lines` | `bool` | 2 | every scene's lines |
Answered with [`ScriptInfo`](#scriptinfo).

### `GetSceneTakes` <a id="getscenetakes"></a>

GetSceneTakes: a scene's takes as they are lined up with its lines (by the engine, as LineUpTakes does). Read with a take whose line-up is not of what it now is (its transcript changed where the engine was not told), it starts lining that up and answers with what is kept, unless just that was cancelled (CancelLineUp).

*As a member:* -> SceneTakes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
Answered with [`SceneTakes`](#scenetakes).

### `GetSlateDifferences` <a id="getslatedifferences"></a>

GetSlateDifferences: clips whose name and sound file say different slates. A production's recorder is told the scene and the take as it rolls and writes them in each file (iXML's SCENE and TAKE, or the description's sSCENE= and sTAKE= lines); each clip's is read from the first of its sound tracks' source files that says, and set against its name as the project's slates read it (SetSlates). They agree when the recorder's scene is the name's scene, setup or slate number however it is punctuated, and the takes are the same number; a part the recorder was not told does not disagree. A clip already chosen for (SetSlateFrom) is left out unless `again`. json: {"differ": [{"clip", "name", "name_says": {"setup", "take"}, "sound_says": {"scene", "take"}}], "agree": how many agree, "silent": how many have no sound file that says or that can be read now, "chosen": how many were left out}.

*As a member:* -> SlateDifferences

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | the clips |
| `again` | `bool` | 2 | those chosen for too |
Answered with [`SlateDifferences`](#slatedifferences).

### `GetSelections` <a id="getselections"></a>

GetSelections: a scene's selections (AddSelection), in order.

*As a member:* -> Selections

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
Answered with [`Selections`](#selections).

### `SuggestTakes` <a id="suggesttakes"></a>

SuggestTakes: the clips whose transcripts say a scene's lines (this machine's word index, SearchWords) and are not its takes yet. Each line of three words or more is looked for by its first five words.

*As a member:* -> SuggestedTakes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene's key |
| `limit` | `uint32` | 2 | the most found for a line; 0: 40 |
Answered with [`SuggestedTakes`](#suggestedtakes).

### `GetCharacters` <a id="getcharacters"></a>

GetCharacters: the open project's characters, the most seen first: its people (FindFaces) that the project's rule (SetCharacter's rule_share and rule_takes) says are seen often enough, and anyone named or marked a character by hand.

*As a member:* -> Characters

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `everyone` | `bool` | 1 | the occasional faces (seen three times or more) and those marked Not a character too (SetCharacter) |
| `scenes` | `bool` | 2 | with every scene the project's takes are slated with |
| `script_names` | `bool` | 3 | with the characters the project's script names |
| `people` | `bool` | 4 | with "people": everyone found by their faces, however few times seen, as they were found: [{"id", "name", "n", "face", "media"}] |
Answered with [`Transcripts`](#transcripts).

### `GetInView` <a id="getinview"></a>

GetInView: who is seen between two moments of a picture file, from the faces found in it (FindFaces), read on a thread of its own. Either a media key with seconds into the file, or a sequence item with sequence times: the engine finds the file it plays and where.

*As a member:* -> InView

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | a media key; empty with `item` |
| `from` | `double` | 2 | seconds into the file (with `media`) |
| `to` | `double` | 3 | seconds into the file |
| `item` | `uint64` | 4 | a sequence item, in place of `media` |
| `item_from` | `int64` | 5 | flicks, sequence time (with `item`); both 0: the whole item |
| `item_to` | `int64` | 6 | flicks, sequence time |
Answered with [`InView`](#inview).

### `GetPersonPicture` <a id="getpersonpicture"></a>

GetPersonPicture: one of the open project's people as a picture, read on a thread of its own: the bigger one if it has been made on this machine (MakePersonPicture), else the small one kept with the take their face was first found in.

*As a member:* -> PersonPicture

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `int64` | 1 | the person's id |
| `small` | `bool` | 2 | only the small one |
Answered with [`PersonPicture`](#personpicture).

### `GetTakeShots` <a id="gettakeshots"></a>

GetTakeShots: picture files' shots, from the faces found in them (FindFaces), read on a thread of its own. A take is cut into stretches where the shot's size and how many are in it hold for two seconds or more: the size from the largest face's height against the frame's (60% or more an extreme close-up, 35% a close-up, 22% a medium close-up, 12% a medium, less a wide), how many from the faces held with it (one under 45% of the largest is in the background). People marked Not a character are left out; a stretch said by hand (FixShot) reads as said. Worked out once and kept in this machine's cache until the file's faces change.

*As a member:* -> TakeShots

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys |
Answered with [`TakeShots`](#takeshots).

### `FindShots` <a id="findshots"></a>

FindShots: footage by character, by scene and by the kind of shot, from the faces already found (nothing is read from the footage), on a thread of its own; status says how far it has got (looking). The takes looked in are the project's whole clips with a picture, by their slate names.

*As a member:* -> FoundShots

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `who` | repeated `string` | 1 | characters, by name (whatever its capitals) or id; refused, naming the characters there are, for one who is not |
| `mode` | `string` | 2 | "with" (when empty): all of them held in the shot together; "any": any of them |
| `scenes` | repeated `string` | 3 | scene numbers as the takes are slated ("36", "A36"); none: the whole project |
| `shots` | repeated `string` | 4 | any of the sizes and any of the counts given (GetTakeShots' keys): ["cu", "two"] a close two-shot, ["two"] every two-shot, ["none"] no one in shot |
| `reframes` | `bool` | 5 | only takes whose shot changes size or who is in it |
| `camera` | `string` | 6 | "" (seen), "speaking" (seen and their voice talking) or "off" (their voice while they are not seen); a voice is a transcript's speaker named as the character is |
| `label_only` | `bool` | 7 | only the search in a few words ({"label"}): nothing is looked through |
Answered with [`FoundShots`](#foundshots).

### `GetClipCharacters` <a id="getclipcharacters"></a>

GetClipCharacters: who is in each of some clips and its kinds of shot, in words, for a bin's columns; a subclip from the part of its clip it plays. Read on a thread of its own.

*As a member:* -> ClipCharacters

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clips` | repeated `uint64` | 1 | clip ids |
Answered with [`ClipCharacters`](#clipcharacters).

### `GetOnScreen` <a id="getonscreen"></a>

GetOnScreen: who is on screen at a moment of a sequence and in what shot, from the topmost picture track playing a take whose faces were found. Read on a thread of its own.

*As a member:* -> OnScreen

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `at` | `int64` | 2 | flicks |
Answered with [`OnScreen`](#onscreen).

### `GetScreenTime` <a id="getscreentime"></a>

GetScreenTime: how long each character is on screen in a sequence and how long each speaks. Seen: held in the shot of a picture item not covered by one above it. Speaks: their voice (a transcript's speaker of their name) talking in a sound item's part of its take, the same sound on two tracks counted once. Read on a thread of its own; status says how far it has got (looking).

*As a member:* -> ScreenTime

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
Answered with [`ScreenTime`](#screentime).

### `FindReadings` <a id="findreadings"></a>

FindReadings: performance search. The words between a sequence's marks, or between two places of it given (within_from, within_to), from the sound track with the most words there, found in every take that says them: as written (every word, in order, nothing between) or, with `close`, closely (60% of the words or more, in order, extra words between counting against it). The takes looked in are the clips slated as the marked take's setup, its scene, or all of the project's. The reading the cut uses is left out; another reading in the same take is not; one whose words are strung out far longer than the line is not one. A word is the same word however it is spelled: written two ways ("Ms", "Miss"; "7", "seven") or sounding alike (a name the transcriber spells "Catwood" in one take and "Ketward" in the next). The takes' words are read on a thread of its own; status says how far it has got (looking). Refused with what is missing: "Mark in and out round the words in the cut first", "Nothing in this sequence is transcribed", "No words are said between the marks", "The words between the marks aren't from a take".

*As a member:* -> Readings

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence; 0: the record monitor's |
| `scope` | `string` | 2 | "setup", "scene" (when empty) or "project"; "none": only the marked words |
| `close` | optional `bool` | 3 | close readings too (unset: yes) |
| `camera` | `string` | 4 | keep readings "on" camera (who says it is seen saying it: Readings' "camera"), "off", or "both" (when empty) |
| `shots` | repeated `string` | 5 | Keep readings in these kinds of shot (GetTakeShots' keys); none: any. Each adds its shots: ["cu", "two"] the close-ups and the two-shots, ["two"] only two-shots, every size every shot. |
| `who` | `string` | 6 | keep readings with this character in the shot (their name); empty: anyone |
| `marked_json` | `string` | 7 | The marked words as answered before ("marked"): readings of those, though the marks have moved since; empty: the words between the marks now. |
| `within_from` | optional `int64` | 8 | The words between two places of the sequence (flicks) in place of the words between its marks, which stay as they are: the words chosen on a page. Both or neither; not looked at with marked_json given.<br><br>from here |
| `within_to` | optional `int64` | 9 | to here, after within_from |
Answered with [`Readings`](#readings).

### `GetScenes` <a id="getscenes"></a>

GetScenes: how a sequence's pieces group into scenes, and the cut planned with a scene moved (docs/second-shells.md). A piece's scene is its take's, read from its name as a slate ("12A-5" is scene 12), or the one given by hand (NameScene). A scene is a run of pieces on the lowest picture track with the same scene, the gaps inside it too; up to as many shots of another scene as the preference `scenes.absorb` says (3 unless set, 0 never) between two parts of one scene are taken into it, unless grouped by hand or kept as their own (KeepSceneShots). The cut is laid out as units: each scene, and the runs of pieces in no scene between them. Every item on a picture or sound track that is not locked belongs to one unit: its clip's, else the one it overlaps most; its part outside that unit is an overlap (a lead-in or a run-out) that moves with it. With `unit` or `scene`, the plan is the cut with that unit at place `to` among the others; else the cut as it is.

*As a member:* -> Scenes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `unit` | optional `uint32` | 2 | plan this unit (its place in the units) moved |
| `scene` | `string` | 3 | or this scene, by its key |
| `to` | `uint32` | 4 | its place among the other units, 0 first |
| `answers` | repeated [`SceneAnswer`](#sceneanswer) | 5 | where overlaps with no room go |
Answered with [`Scenes`](#scenes).

### `GetScriptSaid` <a id="getscriptsaid"></a>

GetScriptSaid: a cut beside the project's script. For each scene of the sequence (GetScenes) that the script has (by its number), which of the scene's dialogue lines the cut says: a line is said where at least six in ten of its words are found close together among the words heard in the scene (GetWords' track), as a take may say them a little differently. Read on a thread of its own.

*As a member:* -> ScriptSaid

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
Answered with [`ScriptSaid`](#scriptsaid).

### `GetSuperTracks` <a id="getsupertracks"></a>

GetSuperTracks: a sequence's super tracks, and how its tracks fold into lanes for the asker (docs/super-tracks.md).

*As a member:* -> SuperTracks

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
Answered with [`SuperTracks`](#supertracks).

### `GetItemTimes` <a id="getitemtimes"></a>

GetItemTimes: which clip time plays at moments of a sequence item, and when clip times and file frames play (docs/speed-spec.md): through its speed, a ramp's curve, a freeze and backwards, as playback works it out. Many times in one query: a client asks once for an item as it is and keeps the answer until the item changes.

*As a member:* -> ItemTimes

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | the sequence item |
| `at` | repeated `int64` | 2 | sequence times (flicks) |
| `clip` | repeated `int64` | 3 | clip times (flicks): the item's source time, its keyframes' time |
| `frames` | repeated `int64` | 4 | frames of the file its picture plays, counted from 0 |
| `start` | optional `int64` | 5 | The item drawn somewhere else than it is kept (a piece being dragged): its start and source in as drawn; not given, as kept. |
| `source_in` | optional `int64` | 6 | as `start` |
Answered with [`ItemTimes`](#itemtimes).

### `GetShot` <a id="getshot"></a>

GetShot: the shot a monitor is on, as the Tracking panel, masks and stabilizing need it (docs/tracking-particles-spec.md): the clip, its picture file and the file's frames in play. On the source monitor: its clip, whole. On the record monitor: the highest picture item under the playhead that plays a file (a title over the shot plays none), the clip it plays (a multicam piece: its angle's) and the frames the item uses, at its speed.

*As a member:* -> Shot

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | unset: the active monitor |
| `item` | `uint64` | 2 | this sequence item's shot, wherever the playhead is; 0: as above |
| `frames` | repeated `int64` | 3 | file frames to say the times of |
| `clip` | `uint64` | 4 | this clip's picture file, whole, as the source monitor's would be said ("role" "clip"); a subclip's: its clip's |
Answered with [`Shot`](#shot).

### `GetPlaying` <a id="getplaying"></a>

GetPlaying: what plays at a time of a sequence, as a clip and its time (Match frame, Find bin): the clip item at `at` on the topmost track whose selector is on (picture from the highest, then sound from A1).

*As a member:* -> Playing

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | 0: the active monitor's (a clip loaded there is answered as itself) |
| `at` | optional `int64` | 2 | flicks; not given: the monitor's playhead |
| `clip` | `uint64` | 3 | answer for this clip instead (its root and bins), no sequence looked at |
| `item` | `uint64` | 4 | answer for this sequence item instead, at `at` (not given: its start), whatever the selectors |
Answered with [`Playing`](#playing).

### `GetDialogueLine` <a id="getdialogueline"></a>

GetDialogueLine: the line said at a moment of a sequence, from its transcript: the sentence of the word there or nearest, on the sequence's first sound track with transcribed items, only its words in that item.

*As a member:* -> DialogueLine

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
| `at` | `int64` | 2 | flicks |
| `text` | `string` | 3 | the line as it should be: the answer says what would change; empty for the line alone |
| `original` | `bool` | 4 | cut the line as it is out of its file too, to hear beside a take |

### `GetVoices` <a id="getvoices"></a>

GetVoices: the voices dialogue can speak in.

*As a member:* -> Voices

No fields.

### `GetDialogueJobs` <a id="getdialoguejobs"></a>

GetDialogueJobs: dialogue jobs and what they made.

*As a member:* -> DialogueJobs

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | one job; 0 for all the engine still has (the last sixteen), oldest first |
Answered with [`DialogueJobs`](#dialoguejobs).

### `GetSyntheticSpeech` <a id="getsyntheticspeech"></a>

GetSyntheticSpeech: the synthetic speech cut into a sequence, for whoever needs to know, and what of it is in a voice whose speaker is not marked as agreeing (a built-in voice is no one's; a project voice, its consent as it is now; one from a take or a file, as the fix said).

*As a member:* -> SyntheticSpeech

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `sequence` | `uint64` | 1 | the sequence |
Answered with [`SyntheticSpeech`](#syntheticspeech).

### `QuoteVoice` <a id="quotevoice"></a>

QuoteVoice: what takes made by a service would cost. Held by the AI policy as a service.

*As a member:* -> VoiceQuote

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `made_by` | `string` | 1 | a service of GetVoices' "engines" |
| `text` | `string` | 2 | the line |
| `takes` | `uint32` | 3 | how many; 0 for 3 |

### `GetVoiceOverSentence` <a id="getvoiceoversentence"></a>

GetVoiceOverSentence: the sentence of a voice-over clip (MakeVoiceOver) nearest a moment of it, as its markers are placed: what SayAgain would say again.

*As a member:* -> VoiceOverSentence

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip |
| `source` | `int64` | 2 | flicks in the clip's own time (a marker's "source") |
Answered with [`VoiceOverSentence`](#voiceoversentence).

### `GetScriptParts` <a id="getscriptparts"></a>

GetScriptParts: a voice-over script as MakeVoiceOver would speak it: a clip a paragraph (blank lines between), a marker a sentence, a sentence over 300 characters split at its commas.

*As a member:* -> ScriptParts

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `script` | `string` | 1 | the words to say |
Answered with [`ScriptParts`](#scriptparts).

### `GetGenerators` <a id="getgenerators"></a>

GetGenerators: what can make shots and stills.

*As a member:* -> Generators

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `fresh` | `bool` | 1 | ask the worker again now (a key just kept, ComfyUI just set up); else what it said in the last minute |

### `QuoteGenerate` <a id="quotegenerate"></a>

QuoteGenerate: what a service's model would cost now, asked of the service; nothing is spent. Held by the AI policy as a service.

*As a member:* -> GenerateQuote

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `model` | `string` | 1 | a service's model |
| `seconds` | optional `double` | 2 | as Generate's |
| `sequence` | `uint64` | 3 | as Generate's |
| `prompt` | `string` | 4 | as Generate's (a price can depend on it); empty for "a test" |
| `sound` | `string` | 5 | as Generate's |

### `GetGeneratePlan` <a id="getgenerateplan"></a>

GetGeneratePlan: what a Generate with the same fields would do, nothing made or asked of a service.

*As a member:* -> GeneratePlan

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `make` | [`Generate`](#generate) | 1 | as it would be sent |

### `GetGenerateJobs` <a id="getgeneratejobs"></a>

GetGenerateJobs: this session's makes.

*As a member:* -> GenerateJobs

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | one job; 0 for all, newest first |
Answered with [`GenerateJobs`](#generatejobs).

### `GetGenerated` <a id="getgenerated"></a>

GetGenerated: what made a clip, as Generate takes it.

*As a member:* -> Generated

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip |

### `GetTitlePresets` <a id="gettitlepresets"></a>

GetTitlePresets: the Titler's presets, built-in then saved.

*As a member:* -> TitlePresets

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | also give this preset's document |
| `values_json` | `string` | 2 | with name: its fields filled, {field: value} |
Answered with [`TitlePresets`](#titlepresets).

### `GetTitleFiles` <a id="gettitlefiles"></a>

GetTitleFiles: the title files of a library: every .ebtitle in the titles folder of each of its parts that is here.

*As a member:* -> TitleFiles

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the library; empty: the open project's own (else the one most of its loaded clips' media is in) |

### `RunTitleScripts` <a id="runtitlescripts"></a>

RunTitleScripts: a title's scripts run (python/title_script_worker.py, a process of its own) over `length` frames where their code, the text or the length changed since they last ran, and what they worked out put in the document. A script held as from elsewhere is never run. Changes nothing in the project.

*As a member:* -> TitleScriptsRun

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `doc_json` | `string` | 1 | the document; empty: clip's |
| `clip` | `uint64` | 2 | its title clip |
| `length` | `int64` | 3 | frames (at most 1440); 0: the document's duration_frames, else the clip's length at the record monitor's rate, else 240 |
| `fps` | `double` | 4 | frames a second; 0: the record monitor's, else 24 |
| `force` | `bool` | 5 | run them all again |

### `GetCredits` <a id="getcredits"></a>

GetCredits: credits text (the lines a preset's "credits" field takes) read from a file: a text file as it is; a table (a .csv or .tsv name, or a comma or tab in most of its lines) a row at a time, two cells or more a credit ("Role | Name"), one cell a name or a "# Heading", an empty row a gap.

*As a member:* -> Credits

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | the file |

### `GetRollJobs` <a id="getrolljobs"></a>

GetRollJobs: this session's roll renders.

*As a member:* -> RollJobs

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | one job; 0 for all, newest first |
Answered with [`RollJobs`](#rolljobs).

### `GetParticlesLooks` <a id="getparticleslooks"></a>

GetParticlesLooks: the looks a particle clip can start from, the built-in ones then the person's own (saved in the configuration folder's particle_looks, one JSON file each).

*As a member:* -> ParticlesLooks

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | also give this look's document |
| `frames` | `int64` | 2 | with name: the document's length in frames; 0: 240 |
| `seed` | `int64` | 3 | with name: what its particles are thrown by; 0: 1 |
Answered with [`ParticlesLooks`](#particleslooks).

### `GetParticlesJobs` <a id="getparticlesjobs"></a>

GetParticlesJobs: this session's particle jobs.

*As a member:* -> ParticlesJobs

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | one job; 0 for all, newest first |
Answered with [`ParticlesJobs`](#particlesjobs).

### `GetItemSettings` <a id="getitemsettings"></a>

GetItemSettings: a sequence item's settings in groups, to paste onto other items (PasteSettings).

*As a member:* -> ItemSettings

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a sequence item |
Answered with [`ItemSettings`](#itemsettings).

### `GetFileCheck` <a id="getfilecheck"></a>

GetFileCheck: what the checks of files (CheckFiles) found.

*As a member:* -> FileCheck

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the library whose last check is asked for, by id; empty: none |
Answered with [`FileCheck`](#filecheck).

### `FindFootage` <a id="findfootage"></a>

FindFootage: one search over the footage, by the words said (the word index, as SearchWords), clips' names (each word typed in the name), people and shots (a character's name, a shot's size or count: "Mara close", "wide", "two-shot", as FindShots), and the markers and notes of a sequence and of the clips cut into it. Answered from a thread of its own.

*As a member:* -> FoundFootage

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `text` | `string` | 1 | what is looked for; empty finds nothing |
| `sequence` | `uint64` | 2 | the sequence whose markers are searched; 0: no markers |
Answered with [`FoundFootage`](#foundfootage).

### `GetTranscriber` <a id="gettranscriber"></a>

GetTranscriber: where the transcriber is on this machine, as Transcribe finds it: the preference "transcribe.tools", else $EDITBRAIN_TOOLS, else one installed in editbrain's data folder, else `tools` in the media location named test-media.

*As a member:* -> Transcriber

No fields.
Answered with [`Transcriber`](#transcriber).

### `GetGather` <a id="getgather"></a>

GetGather: the files GatherMedia is still bringing into the project's library.

*As a member:* -> Gather

No fields.
Answered with [`Gather`](#gather).

### `GetFollowOn` <a id="getfollowon"></a>

GetFollowOn: where a clip or a sequence says the lines that come after the edit list's last row: the six words said right after that row's out, in its own source, looked for as a take may say them a little differently (the stretch saying the most of them in order, if it says at least six in ten).

*As a member:* -> FollowOn

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the clip looked in, or |
| `sequence` | `uint64` | 2 | the sequence |
Answered with [`FollowOn`](#followon).

### `GetParticlesHere` <a id="getparticleshere"></a>

GetParticlesHere: the particle clip to change: the topmost under the record monitor's playhead (or `item`'s), else the source monitor's clip if it is one.

*As a member:* -> ParticlesHere

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | a particle clip's item in the record monitor's sequence; 0: under its playhead |
Answered with [`ParticlesHere`](#particleshere).

### `GetSettingsTable` <a id="getsettingstable"></a>

GetSettingsTable: the settings a settings file carries (ExportSettings, ImportSettings): which there are, which are this machine's own and never in a file, and the section of an import each is in.

*As a member:* -> SettingsTable

No fields.
Answered with [`SettingsTable`](#settingstable).

### `GetTranscript` <a id="gettranscript"></a>

Media files' transcripts as their libraries keep them (what Transcribe wrote, with the fixes made since): for what shows words and who says them. Read on a thread of its own. A client that keeps what it was given sends each one's `stamp` back and is told "same" while the transcript has not changed, with nothing read or sent.

*As a member:* -> Transcripts

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | media keys, "<library>#<media id>" |
| `stamps` | repeated `string` | 2 | for each key, in order: the stamp its transcript had when last answered; "" or left out: none kept |
| `levels` | `bool` | 3 | with the sound's levels ("levels": {"step" seconds, "db": a signed byte for each step, base64}), left out otherwise |

### `GetLongGopHelper` <a id="getlonggophelper"></a>

GetLongGopHelper: the long-GOP helper, editbrain-lghelper, which serves frames of long-GOP files so they are cut while their copy is made (docs/media-resolution-spec.md): whether the preference "media.long_gop_helper" turns it on, and, when it does, the helper started to say whether it runs.

*As a member:* -> LongGopHelper

No fields.
Answered with [`LongGopHelper`](#longgophelper).

### `GetProjectMedia` <a id="getprojectmedia"></a>

GetProjectMedia: the open project's media (docs/projects-and-media.md, Project media): every file of its own library, in every part, and every file it uses from another library, each with where this project uses it; and where its library is kept. From the catalogs alone, as ListMedia with as_kept: no media folder is looked in, and whether each file is there is what the last file check found (CheckFiles). Answered on a thread of its own, the engine answering others meanwhile.

*As a member:* -> ProjectMedia

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `others` | `bool` | 1 | Also say which other projects use each file (from every project's summary, as GetMediaUse: costs more). |
Answered with [`ProjectMedia`](#projectmedia).

### `GetProjectsAndLibraries` <a id="getprojectsandlibraries"></a>

GetProjectsAndLibraries: the projects and the libraries by how they belong together (docs/projects-and-media.md, Projects and libraries): each project with its own library, what it uses of others and the projects it shares media with; the libraries no project uses. From every project's file and every library's catalog, so answered on a thread of its own.

*As a member:* -> ProjectsAndLibraries

No fields.
Answered with [`ProjectsAndLibraries`](#projectsandlibraries).

### `GetFolders` <a id="getfolders"></a>

GetFolders: the folders this machine keeps editbrain's things in, as the engine has them (crates/platform's paths): what an interface or a worker that works them out for itself (editbrain.runtime) is held to.

*As a member:* -> Folders

No fields.
Answered with [`Folders`](#folders).

### `Status` <a id="status"></a>

The engine as it is now, about the active monitor (monitors has both); session fields are zero when no session is open. Counters and maxima run from when the session opened or since ResetStats.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `session_open` | `bool` | 1 | the active monitor has a session |
| `rate_num` | `int64` | 2 | the session's frame rate, num/den |
| `rate_den` | `int64` | 3 | as rate_num |
| `width` | `uint32` | 4 | the canvas, pixels |
| `height` | `uint32` | 5 | as width |
| `working_space` | [`WorkingSpace`](#workingspace) | 6 | the compositor's |
| `color` | `string` | 7 | The color the session's picture is composited in: "rec709", or a sequence's HDR ("rec2100-pq", "rec2100-hlg"), which the monitors show tone mapped. |
| `position` | `int64` | 10 | the timeline sample at the DAC now, 48 kHz samples |
| `frame` | `int64` | 11 | the frame due there, frames of the session's rate |
| `motion_num` | `int32` | 12 | speed as a fraction of 1x, negative in reverse; 0 when paused or held at a limit |
| `motion_den` | `uint32` | 13 | as motion_num; 1 when still |
| `display_latency` | `int64` | 14 | samples (SetDisplayLatency) |
| `limit` | [`TimelineLimit`](#timelinelimit) | 15 | Held at the start or end of the timeline because playback or a seek ran into it. |
| `end_frame` | `int64` | 16 | the frame after the last one any layer covers |
| `sync_offset` | `int64` | 17 | samples; positive holds the sound back, negative the picture |
| `layers` | repeated [`LayerStatus`](#layerstatus) | 20 | the session's picture layers, bottom first |
| `pacer` | [`PacerStats`](#pacerstats) | 21 | picture pacing; unset with no session |
| `audio` | [`AudioStats`](#audiostats) | 22 | the sound output; unset with no session |
| `render` | [`RenderStats`](#renderstats) | 23 | the render thread and compositor |
| `decode` | [`DecodeStats`](#decodestats) | 24 | the decode pool; unset with no session |
| `viewer` | [`ViewerStatus`](#viewerstatus) | 25 | the active monitor's window |
| `commands` | `uint64` | 26 | commands applied since the engine started |
| `sequence` | `uint64` | 27 | the sequence playing, 0 for a session of layers |
| `problems` | repeated [`PlaybackProblem`](#playbackproblem) | 28 | Items of the playing sequence that cannot play (show nothing, silent), and why. |
| `proxy` | `string` | 29 | the proxy mode (SetProxy): "auto", "proxies", "off" or a kind; with no session too |
| `proxy_rest_ms` | `int32` | 30 | auto: parked this long, originals show; -1 never |
| `proxy_maker` | [`ProxyMakerStatus`](#proxymakerstatus) | 31 | the background proxy maker |
| `shuttle_caps` | repeated [`ShuttleCap`](#shuttlecap) | 32 | SetShuttle's caps |
| `shuttle_proxies` | `bool` | 33 | SetShuttle proxies |
| `shuttle_step` | `int64` | 34 | fast shuttle shows every (N x this)th frame at Nx |
| `join_fade_ms` | `double` | 35 | the crossfade at every sound join (SetSoundJoins) |
| `sync_rules` | `bool` | 36 | the engine's sync rules apply to edits (SetSyncRules) |
| `proxy_budget` | [`ProxyBudget`](#proxybudget) | 37 | auto's budget for the session |
| `show_originals` | `bool` | 38 | parked, originals show in place of proxies (SetProxy) |
| `ingest` | repeated [`IngestJob`](#ingestjob) | 39 | jobs asked for with Ingest, oldest first |
| `ingest_paused` | `bool` | 52 | ingest paused (PauseIngest): no job starts until resumed |
| `transcribing` | repeated [`TranscribeJob`](#transcribejob) | 53 | jobs asked for with Transcribe, oldest first |
| `faces` | [`FacesProgress`](#facesprogress) | 97 | how far finding faces has got (FindFaces) |
| `line_up` | [`LineUpProgress`](#lineupprogress) | 98 | how far lining takes up has got (LineUpTakes, or the engine's own); unset when none are and none are to be looked at |
| `looking` | [`LookProgress`](#lookprogress) | 99 | how far a search that reads many takes has got (FindShots, GetScreenTime, FindReadings); unset when none is |
| `dialogue` | repeated [`DialogueProgress`](#dialogueprogress) | 100 | dialogue jobs queued or running (FixLine and the rest), oldest first |
| `generating` | repeated [`GenerateProgress`](#generateprogress) | 101 | shots and stills being made (Generate), oldest first |
| `rolls` | repeated [`RollProgress`](#rollprogress) | 102 | titles being written to movies (RenderRoll), oldest first |
| `particles` | repeated [`ParticlesProgress`](#particlesprogress) | 103 | particle jobs not finished (ListenParticles, BakeParticles), oldest first |
| `file_check` | [`FileCheckProgress`](#filecheckprogress) | 104 | the check of a library's files that is going (CheckFiles); unset with none |
| `peaks_making` | `uint32` | 40 | files whose waveform peaks are being made |
| `mix` | repeated [`MixLane`](#mixlane) | 41 | A sequence session's sound as the mixer has it: each audio track splits into a lane for each gain and pan its items need (by channel role, or their own). |
| `preview` | [`PreviewState`](#previewstate) | 42 | an open preview (BeginTransaction with preview) |
| `loop` | [`LoopState`](#loopstate) | 43 | what PlayLoop is looping, while it is |
| `monitor` | [`MonitorRole`](#monitorrole) | 44 | the active monitor, which the rest of status is about |
| `monitors` | repeated [`MonitorState`](#monitorstate) | 45 | both monitors |
| `media_locations` | map<`string`, `string`> | 46 | This machine's media locations, name to folder (SetMediaLocation). |
| `read_only_locations` | repeated `string` | 81 | Those of them that are read-only, by name (SetMediaLocation.read_only). |
| `unknown_locations` | repeated `string` | 82 | Media locations the open libraries name that this machine does not have and could not find by itself (a share of that name mounted, or beside a location it has): their media is offline until SetMediaLocation says where each is. |
| `linked_locations` | repeated `string` | 83 | Media locations the engine made for media used where it lies: never where ingest puts media. On a network share they are read-only too. |
| `location_proxy` | map<`string`, `string`> | 63 | Per media location, what plays from it in place of `proxy` (SetLocationProxy). |
| `location_ingest_proxy` | map<`string`, `string`> | 64 | Per media location, the proxy kind made of what is ingested into it. |
| `location_read_mb_s` | map<`string`, `double`> | 65 | Per media location, how fast it reads here, MB/s (MeasureLocation). |
| `location_measuring` | repeated `string` | 66 | Media locations being measured now (or measured, their speed not in yet). |
| `words_indexed` | `uint64` | 67 | This machine's index of transcripts' words (SearchWords): how many are in it, and how many it is still to look at. |
| `words_pending` | `uint64` | 68 | transcripts it is still to look at |
| `summaries_reading` | `uint64` | 96 | Transcripts still to be read for what the media listing says of each (its words, fixes and speakers): read as a project opens, once on each machine, then only those that change. |
| `bin_reading` | [`BinReading`](#binreading) | 69 | Whole-project work waiting while bins are read in the background; none if nothing is. |
| `open_proxy_pieces` | `uint32` | 71 | Proxy pieces (a file per 96 frames) open now: each opens when first read, and the least recently read close once 2048 are open. |
| `ingest_fast_track` | `bool` | 72 | Fast-track ingest is on (FastTrackIngest): transcodes at full speed, transcription, proxy making and new thumbnails waiting, playback and the timeline held by the shell. |
| `relinked` | repeated `string` | 47 | Files not where their catalog kept them, found again in the media locations and kept there: "<library id>#<media id> <was> -> <now>", since the engine started. |
| `renders` | repeated [`RenderJob`](#renderjob) | 48 | The render queue (Render): each job asked for since the engine started, until cleared (ClearRendered). |
| `output_folder` | `string` | 49 | Where renders go by default, and whether they take over (SetOutput): the folder set, or the default one (~/Videos; ~/Movies on macOS) when none is. |
| `output_folder_set` | `bool` | 106 | Whether a folder is set (SetOutput), output_folder being the default otherwise: a script putting the output back sets an empty folder when none was, not the default's path. |
| `render_takeover` | `bool` | 50 | renders take over at full speed rather than run in the background |
| `scopes` | [`ScopesState`](#scopesstate) | 51 | the scopes shown (SetScopes) |
| `machine` | `string` | 54 | This machine as libraries and projects know it: the name its library parts are named by, made from the computer's name the first time the engine ran here. |
| `storage` | repeated [`StorageDestination`](#storagedestination) | 55 | The storage table as set (SetStorage); empty means every media location by name. |
| `user` | `string` | 56 | Who you are, as projects' people lists and locks say it (SetUserName). |
| `project_lock` | [`ProjectLock`](#projectlock) | 57 | The open project's lock: whether it is open read-only, and who holds it. |
| `holds` | repeated [`Held`](#held) | 58 | Each bin and sequence of the open project someone holds, and who (Hold). |
| `working` | repeated [`Working`](#working) | 59 | Each engine with the open project open now, this one first. |
| `asks` | repeated [`Ask`](#ask) | 60 | Asks for what this engine holds, and this engine's own asks with their answers. |
| `idle_release` | [`IdleRelease`](#idlerelease) | 61 | The open project's idle release (SetIdleRelease). |
| `idle` | `bool` | 62 | This engine let go of what it held for being idle; the next command clears it. |
| `renders_ask` | `string` | 74 | a render cache clean-up waiting for a yes (DeleteUnusedRenders confirm): "<size>\|<lines>", or empty |
| `analytics` | `string` | 75 | System analytics measuring this machine: its progress, or empty |
| `passes` | repeated [`PassState`](#passstate) | 77 | passes run and running (StartPass): trackers and the like, newest last |
| `optical_flow` | [`OpticalFlow`](#opticalflow) | 78 | optical flow for retimed items being made in the background (docs/speed-spec.md) |
| `waveforms` | [`Waveforms`](#waveforms) | 105 | waveforms being made in the background (MakeWaveforms) |
| `plugins_editing` | repeated `string` | 80 | plugin inserts with their own windows open (OpenPluginEditor), by slot "<owner>/<insert id>" |
| `plugins_stopped` | repeated `string` | 79 | plugin inserts that stopped (crashed or stopped answering), "<slot>\|<kind>\|<why>" (slot "<owner>/<insert id>"), until ReloadInsert |
| `ai_policy_json` | `string` | 76 | the open project's AI policy: {"level": "none" \| "local" \| "services", "locked", "by", "at"} (SetAIPolicy); empty with no project |
| `renders_version` | `uint64` | 73 | counts the render cache's changes (a timeline render made or deleted): GetRenderBar again |

### `Pixels` <a id="pixels"></a>

ReadPixels' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `width` | `uint32` | 1 | as asked |
| `height` | `uint32` | 2 | as asked |
| `rgba_f32` | `bytes` | 3 | width * height * 4 little-endian floats |

### `MediaList` <a id="medialist"></a>

ListMedia's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated [`MediaInfo`](#mediainfo) | 1 | in id order |

### `Pong` <a id="pong"></a>

Ping's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `engine_time_us` | `uint64` | 1 | microseconds since the engine started (a count of its own, not Event.at_us's clock) |
| `client` | `uint64` | 2 | This connection's number, as CommandDone.client gives it. |

### `KeyBindings` <a id="keybindings"></a>

GetKeyBindings' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `bindings` | repeated [`KeyBinding`](#keybinding) | 1 | every key bound |

### `ProjectState` <a id="projectstate"></a>

The open project, whole: what a client reads on starting, and again whenever the stream says reload.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `open` | `bool` | 1 | A project is open; false (and everything else empty) when none is. |
| `path` | `string` | 2 | The project file's path. |
| `version` | `uint64` | 3 | Bumped by every edit, undo and redo. |
| `json` | `string` | 4 | The project as the timeline crate's JSON: {"id", "props", "sequences", "relationships", "annotations", "objects"}. Times in it are flicks, ids are the project's own. |
| `undo_label` | `string` | 5 | The label of the step Undo would take back; empty when there is none. |
| `redo_label` | `string` | 6 | The label of the step Redo would make again; empty when there is none. |
| `in_transaction` | `bool` | 7 | A transaction (Begin) is open: edits join it until Commit or Abort. |
| `versions` | repeated [`NamedVersion`](#namedversion) | 8 | Named points in the history (MarkVersion), oldest first. |
| `head` | `uint64` | 9 | The history step the project is at: entries 1 to head are made (undo goes back from it). What NewVersion's at takes, to make a version as it is now later. |

### `Changes` <a id="changes"></a>

The project's updates since a version (GetChanges).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `version` | `uint64` | 1 | The project's version now. |
| `reload` | `bool` | 2 | Too far behind (or ahead of the project, as after another was opened): the updates are no longer kept, so read the whole project with GetProject instead. |
| `updates_json` | `string` | 3 | Each update after `since`, oldest first: [{"version", "label", "changes"}], the version it made, its label (the edit's own, or "undo <label>" and "redo <label>"), and its changes as the timeline crate's Change JSON (an undo's are the inverse of what it takes back). "[]" with reload. |

### `Slips` <a id="slips"></a>

The slipped items of a sequence (GetSlips).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [{"item", "track", "start", "slip"}]: start in flicks, slip in samples. |

### `TimelineRange` <a id="timelinerange"></a>

A sequence with only the items asked for (GetTimeline).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | The sequence as in GetProject, with only those items on its tracks. Each item also has "plays" ({"media", "channel", "offset"} or null), "through" (true after a through edit), and a sound item "role" (its channel role, own or its clip's: "FL"..., null for none) and "pan" (-1 left to 1 right, where it plays: its own, its role's or its track's). An item with a speed change (a speed, a freeze, backwards, a ramp of speed keyframes) has "retime": {"rate": [num, den] as kept (null at 1/1: a ramp alone), "ramp" (it has speed keyframes), "percent" (its speed; a ramp's at its start), "label" (what it says beside its name: "50%", "← 100%", "Freeze", "Ramp 100–25%"), "label_sound" (the same with how its sound goes: "50% varispeed"), "silent" (as a sound item it is left out), "span": [low, high) the clip time it uses}. GetItemTimes says which clip time plays at a moment of it. |

### `ProxyAdvice` <a id="proxyadvice"></a>

GetProxyAdvice's answer. Loads are shares of the decode threads' time, 1 being all of it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `layers` | repeated [`LayerAdvice`](#layeradvice) | 1 | the session's layers, bottom first |
| `load_originals` | `double` | 2 | share of the decode threads' time playing originals |
| `load_advised` | `double` | 3 | and with the advice followed |
| `workers` | `uint32` | 4 | the session's decode threads |
| `budget` | `double` | 5 | the share the advice keeps within |

### `Objects` <a id="objects"></a>

GetObjects' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetObjects describes |

### `View` <a id="view"></a>

GetView's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetView describes |

### `File` <a id="file"></a>

GetFile's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | as it was put |
| `data` | `bytes` | 2 | its bytes, as it was put |

### `Waveform` <a id="waveform"></a>

GetWaveform's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `min` | repeated `float` | 1 | per pixel, the least sample |
| `max` | repeated `float` | 2 | per pixel, the greatest |
| `pending` | repeated `string` | 3 | Files whose peaks are being made (media from before peaks were made at ingest), or a note that a track's sound files are still being opened (a reel's first time on this machine): silent in this answer; ask again. |
| `micros` | `uint64` | 4 | Time the engine took to answer, microseconds. |

### `Preferences` <a id="preferences"></a>

GetPreferences' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `values` | map<`string`, `string`> | 1 | key to its value as JSON |

### `PatchPlan` <a id="patchplan"></a>

GetPatch's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetPatch describes |

### `ClipList` <a id="cliplist"></a>

GetClips' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetClips describes |

### `Thumbnails` <a id="thumbnails"></a>

GetThumbnails' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `thumbnails` | repeated [`Thumbnail`](#thumbnail) | 1 | in the order asked |

### `ProjectList` <a id="projectlist"></a>

GetProjects' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetProjects describes |

### `LibraryList` <a id="librarylist"></a>

GetLibraries' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetLibraries describes |

### `MediaUse` <a id="mediause"></a>

GetMediaUse's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetMediaUse describes |

### `RenderPresets` <a id="renderpresets"></a>

GetRenderPresets' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetRenderPresets describes |

### `SequencePresets` <a id="sequencepresets"></a>

GetSequencePresets' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetSequencePresets describes |

### `Transitions` <a id="transitions"></a>

GetTransitions' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetTransitions describes |
| `opening` | `uint32` | 2 | with so_far: sound files still being opened (ask again while not 0) |

### `TitleInfo` <a id="titleinfo"></a>

GetTitle's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetTitle describes |
| `rgba` | `bytes` | 2 | With `picture`: the title drawn, 8-bit R'G'B'A with straight alpha, rows top down, `width` by `height` with its top left at canvas pixel `x`, `y`; empty when it covers nothing. The monitors and renders lay exactly this over what is below. |
| `x` | `int32` | 3 | with picture |
| `y` | `int32` | 4 | with picture |
| `width` | `uint32` | 5 | with picture |
| `height` | `uint32` | 6 | with picture |

### `Fonts` <a id="fonts"></a>

GetFonts' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `families` | repeated `string` | 1 | sorted, each once |
| `default_family` | `string` | 2 | what a title is drawn in when its own font is not here |

### `ClipColour` <a id="clipcolour"></a>

GetClipColour's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetClipColour describes |

### `CorrectionInfo` <a id="correctioninfo"></a>

GetCorrection's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetCorrection describes |

### `Meters` <a id="meters"></a>

GetMeters' answer. Levels are sample values after gain and pan (1.0 is full scale, 0 dBFS; 0 for silence).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `tracks` | repeated [`TrackMeter`](#trackmeter) | 1 | sound tracks of what plays, in the sequence's order |
| `master_left` | `float` | 2 | the mix's highest level since the last GetMeters, left |
| `master_right` | `float` | 3 | and right |
| `momentary` | `double` | 4 | EBU R128 loudness of the mix, LUFS: -inf for silence, or nothing played since the last GetMeters (it starts again after a stop).<br><br>the last 400 ms |
| `short_term` | `double` | 5 | the last 3 s |
| `integrated` | `double` | 6 | all of it since playing began, gated |
| `true_peak` | `double` | 7 | the mix's highest true peak since playing began, dBTP |
| `sounding` | `bool` | 8 | sound was played since the last GetMeters |
| `buses` | repeated [`BusMeter`](#busmeter) | 9 | a sequence with buses: each bus's level after its fader (the master's id "master") |
| `channels` | repeated `float` | 10 | A surround output: each of its channels' highest level since the last GetMeters, in the order FL FR FC LFE BL BR (and SL SR); master_left and master_right are then its stereo fold-down's. Empty for a stereo output. |

### `Markers` <a id="markers"></a>

GetMarkers' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetMarkers describes |

### `CompositingInfo` <a id="compositinginfo"></a>

GetCompositing's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetCompositing describes |

### `Comparison` <a id="comparison"></a>

CompareSequences' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as CompareSequences describes |

### `Words` <a id="words"></a>

GetWords' answer. json: {"track": the sound track's id (a sequence's) or 0, "rate": [num, den], "words": [{"media", "index" (in its transcript), "text", "said" (not taken out), "start", "end" (flicks; in a sequence, within its item), "offset" (where its file's time 0 falls), "item" and "bounds" [start, end] (its item's, in a sequence), "speaker" (the name of who says it, if speakers were found)}], "in", "out" (with first and last)}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `EditListState` <a id="editliststate"></a>

GetEditList's answer. json: {"rows": [{"id", "source": {"clip": id} or {"sequence": id}, "in", "out" (flicks in the source's own time), "rate" [num, den], "text", "tracks" (the source tracks it brings; null: all), "speakers" (the names of who says its words, in the order they speak; empty if no speakers were found)}], "undo": the change undo would take back (or null), "redo"}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `FileName` <a id="filename"></a>

CheckFileName's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `refused` | `string` | 1 | why the name can't be used as it is; empty when it can |
| `made` | `string` | 2 | the name as the engine would make it from this text: each reserved character a - |

### `StorageInfo` <a id="storageinfo"></a>

GetStorage's answer. json: [{"location", "path", "keep_free_gb", "free_bytes", "total_bytes" (0 if the drive can't be read), "room" (whether ingest may put more there)}], in the order they fill.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | the destinations, as above |

### `PeopleList` <a id="peoplelist"></a>

GetPeople's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetPeople describes |

### `BinView` <a id="binview"></a>

GetBinView's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetBinView describes |

### `RenderReads` <a id="renderreads"></a>

GetRenderReads' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `reads` | repeated [`LocationRead`](#locationread) | 1 | the locations read, slowest first |
| `seconds` | `double` | 2 | the part rendered, seconds of the sequence |

### `FoundWords` <a id="foundwords"></a>

SearchWords' answer. json: {"hits": [{"clip", "name", "media", "first", "last" (rows of the clip's words, as GetWords numbers them), "text" (the words found), "before", "after" (a few words each side), "in", "out" (flicks in the clip, as Mark in/out puts them round the words), "rate" (the clip's, [num, den]), "speaker" (the name of who says the first word; "" if no speakers were found)}], "more" (more runs than the limit), "indexed", "pending" (as Status.words_indexed and words_pending)}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `TitlerReply` <a id="titlerreply"></a>

TitlerQuery's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | the op's answer (see TitlerQuery) |
| `rgba` | `bytes` | 2 | "render": width * height * 4, premultiplied, rows top to bottom |
| `width` | `uint32` | 3 | as drawn or laid out |
| `height` | `uint32` | 4 | with width |

### `SyncMap` <a id="syncmap"></a>

The sync map as JSON (GetSyncMap).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetSyncMap says |

### `SyncReport` <a id="syncreport"></a>

The sync report as JSON (IngestCheck).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as IngestCheck says |

### `Takes` <a id="takes"></a>

Takes as JSON (TakesQuery).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as TakesQuery says |

### `MulticamGrid` <a id="multicamgrid"></a>

The multicam grid as JSON (MulticamGridQuery).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as MulticamGridQuery says |

### `Track` <a id="track"></a>

A track annotation (TrackQuery): its samples as kept, with what a pass writing it has found so far.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | as asked |
| `kind` | `string` | 2 | "track.point" or "track.plane" |
| `clip` | `uint64` | 3 | the clip it belongs to |
| `name` | `string` | 4 | its name ("Point 1") |
| `samples_json` | `string` | 5 | [[frame, x, y, confidence], ...] for a point, [[frame, h0..h8, confidence], ...] for a plane (a homography from the first frame's picture), by frame; x and y are fractions of the picture's width and height from its top left; frames are the file's. |
| `pass` | `uint64` | 6 | a pass writing it now, else 0 |

### `Inserts` <a id="inserts"></a>

GetInserts' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetInserts describes |

### `EffectKinds` <a id="effectkinds"></a>

GetEffectKinds' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetEffectKinds describes |

### `Latency` <a id="latency"></a>

GetLatency's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetLatency describes |

### `Buses` <a id="buses"></a>

GetBuses' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetBuses describes |

### `EqResponse` <a id="eqresponse"></a>

GetEqResponse's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetEqResponse describes |

### `ChainPresets` <a id="chainpresets"></a>

GetChainPresets' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetChainPresets describes |

### `Spectrum` <a id="spectrum"></a>

GetSpectrum's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetSpectrum describes |

### `Captions` <a id="captions"></a>

GetCaptions' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetCaptions describes |

### `CaptionStyles` <a id="captionstyles"></a>

GetCaptionStyles' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetCaptionStyles describes |

### `Matte` <a id="matte"></a>

GetMatte's reply.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Paint` <a id="paint"></a>

GetPaint's reply.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Stabilize` <a id="stabilize"></a>

GetStabilize's reply.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Plugins` <a id="plugins"></a>

GetPlugins' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetPlugins describes |

### `InsertState` <a id="insertstate"></a>

GetInsertState's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetInsertState describes |

### `IngestPlan` <a id="ingestplan"></a>

PlanIngest's answer, as JSON.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as PlanIngest says |

### `Outside` <a id="outside"></a>

GetOutside's answer, as JSON.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetOutside says |

### `Steps` <a id="steps"></a>

GetSteps' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetSteps describes |

### `SubMasters` <a id="submasters"></a>

GetSubMasters' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetSubMasters describes |

### `ColorManagement` <a id="colormanagement"></a>

GetColorManagement's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetColorManagement describes |

### `OfxInfo` <a id="ofxinfo"></a>

GetOfx's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetOfx describes |

### `Shots` <a id="shots"></a>

GetShots's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as GetShots describes |

### `Faces` <a id="faces"></a>

GetFaces's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"queued": [key], "running": [key], "naming": [key] (read, being given people), "failed": [[key, why]]}, media keys "<library>#<media id>". |

### `NearestCut` <a id="nearestcut"></a>

GetNearestCut's answer. json: {"sequence", "rate": [num, den], "at": the edit nearest on the tracks whose selectors are on (flicks), "picture": [track id], "sound": [track id] (those of them with an edit there), "defaults": GetTransitionDefaults's answer at the sequence's rate}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `TransitionDefaults` <a id="transitiondefaults"></a>

GetTransitionDefaults's answer. json: {"kind", "align", "picture": length, "sound": length, "curve", "picture_frames", "sound_frames"}: the preference "transitions.defaults" over the built-in ones, a value it can't use left out; and "frames": each of `lengths` in frames at the rate, in order.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `NewSequenceName` <a id="newsequencename"></a>

GetNewSequenceName's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | "Untitled sequence", or numbered if a sequence has that name |
| `format_json` | `string` | 2 | The format a new sequence starts at: {"size": [w, h] or null, "rate": [num, den], "fit", "color"}. That of the record monitor's sequence, else of a sequence in the source monitor (with "of", its id); else the one last made on this machine (the preference "shell.new_sequence"); empty when there is none. |

### `KeyValues` <a id="keyvalues"></a>

GetKeyValues's answer. json: {"curves": [one for each asked, in order: {"target", "setting", "keyed" (it has keyframes), "at": each asked time as the target's own time, "values": the value at each time, one number for each part (null: no keyframes and no single value, a mask's setting or speed), "keys": [{"at" (its own time), "time" (the sequence time it plays at; an item frozen: its start), "v": the value's parts, "i": how it moves, "in" and "out": the slopes it moves with, value a second, one for each part (0 on a straight side)}]}], "settings": {"<target>": the settings it has keyframes of}}. The connection that has a preview open sees the keys in it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Automation` <a id="automation"></a>

GetAutomation's answer. json: {"pass": whether one is on, "said": why the last one stopped by itself if it failed (given once), and with a pass: "sequence", "moving" (it writes stretches as it plays; false: stopped, one key at the playhead), "timed" (its times are the client's), "held", "latched" (let go before the In on Latch) and "writing": each a list of [track, setting]}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `WordFixes` <a id="wordfixes"></a>

GetWordFixes' answer. json: {"undo": the names of the fixes made, the last the next undone, "redo": those undone, the last the next redone}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Pauses` <a id="pauses"></a>

GetPauses' answer. json: {"track", "rate" (as GetWords), "least", "pauses": [{"row": the word it comes before (numbered as GetWords answers them), "from", "to" (flicks: where the word before ends and this one begins), "in", "out" (what RemovePauses takes out, the padding round both words kept; null when the padding fills the pause)}]}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `ScriptInfo` <a id="scriptinfo"></a>

GetScript's answer. json: {"script": its id (0: the project has none), "title", "kind", "source": {"name", "kind"}, "file": the file kept in the project (GetFile) or null, "pdf_pages": {page: its place in a PDF}, "scenes": [{"key": how commands name it (its number, else "#n", the nth scene), "number", "heading", "pages", "title" ("Scene 36 · INT. KITCHEN - NIGHT · page 41"), "who": who speaks in it, "bin": the bin of its takes (0: none yet), "from": the file it came from when the script is of more than one ({"file", "kind", "name", "pages"}), "lines" (with `lines`)}]}; with `scene`, "scene": {"key", "place": its place among the scenes, "lines", "bin", "takes": [clip ids]}. Lines are as LoadScript keeps them, a dialogue line also with "spans": [[start, end]], where each of its words that lining up counts is in its text (in characters): a reading's "marks" name words by their place among these.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `SceneTakes` <a id="scenetakes"></a>

GetSceneTakes' answer. json: {"scene", "bin", "nearly": the share of a line's words as written that shows it "nearly" (the preference "page.nearly", a percent; 80 unless set), "lining_up": how many takes are still being lined up, "takes": [{"clip", "name", "setup", "short" (from its name: "36A-2" is setup "36A", take "2"), "words": whether it has a transcript, "passes": null until it is lined up, else [{"n", "start", "end" (flicks, the clip's time), "first", "last" (GetWords' rows), "covers": [first line, last line], "summary" ("lines 3–9, 2 different, 1 skipped"), "lines": {line number: {"status": "as written" | "nearly" | "different" | "skipped" | "stopped", "base" (as lined up, before Nearly), "said", "start", "end", "first", "last", "written", "exact", "score", "diffs": [{"kind": "left out" | "changed" | "added", "script", "said"}], "marks": {"left out": [the line's words], "changed": [...]}}}, "ad_libs": [{"after": the line it follows, "said", "start", "end", "first", "last"}]}], "best": {line number: the pass that says it best}, "pages": the pages it says a speech on (the "page" of each line a pass of it says; null until it is lined up), "notes": {pass number: note}}], "setups": the scene's setups in the order they run across, "order": the order every scene follows (the preference "page.order_setups": "name", 1A, 1B … 2A, unless set; "start_left" or "start_right": by the first line any take of the setup says, the earliest first or last, setups level in name order and one that says no line at the end away from the earliest), "own_order": whether the scene has an order of its own instead (the view value "page.setup_order" on its bin: [setup], those not named after them in the order every scene follows)}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `SlateDifferences` <a id="slatedifferences"></a>

GetSlateDifferences' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Selections` <a id="selections"></a>

GetSelections' answer. json: {"scene", "selections": [{"clip", "name", "n", "a", "b", "first", "last" (as AddSelection keeps them), "in", "out" (flicks in the take: what SpliceSelections cuts in; null when the take's words are no longer there)}]}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `SuggestedTakes` <a id="suggestedtakes"></a>

SuggestTakes' answer. json: [{"clip", "name", "lines": the dialogue lines it says, counted from 1}], those saying most first; a clip saying one line only is left out of a scene with more than two.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Characters` <a id="characters"></a>

GetCharacters' answer. json: {"characters": [{"id", "name", "n": faces seen, "face": {"media", "i"} or null (the take their small picture is kept with), "media": [the media they were seen in], "actor", "hidden": marked by hand, true Not a character, false a character (the last two when set), "standing": "character", "occasional" (seen too seldom, by the rule) or "not" (marked Not a character)}], "seen_least": 3, "few": how many more people were seen fewer times than that (faces in the crowd), "not_characters": how many are marked Not a character, "occasional": how many are occasional faces, "rule": {"share": the percent, "takes", "most": how often the most seen person was seen, "read": the takes anyone was seen in, "least_seen" and "least_takes": what the rule comes to now, seen at least this often in at least this many takes (1 until "counted_from" takes, twice "takes", have been read)}, "scenes" (with `scenes`): the scenes of the takes' slate names, in order (a take named "36A-4b" is scene 36, setup 36A, take 4; "A36-2" is scene A36; with an episode, "3-12G_2" is scene 3-12), "script_names" (with `script_names`): who speaks in the script, as it writes them (JANE as Jane), those with the most speeches first}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `InView` <a id="inview"></a>

GetInView's answer. json: {"media", "from", "to" (seconds into the file), "scanned": whether its faces were found, "faces": the share of the frames read there (two a second) with any face, "people": {person id: the share with theirs}, "on_camera": true (a face in half of it or more), false, or null when not scanned, "shot": the stretch that covers most of it, {"people": [ids held in the shot], "size", "count"} as GetTakeShots gives it, or null}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `PersonPicture` <a id="personpicture"></a>

GetPersonPicture's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `jpeg` | `bytes` | 1 | the picture; empty when there is none |
| `big` | `bool` | 2 | it is the bigger one |

### `TakeShots` <a id="takeshots"></a>

GetTakeShots' answer. json: {media key: {"stretches": [{"t0", "t1" (seconds into the file), "size": "ecu", "cu", "mcu", "medium", "wide" or null with no one in it, "count": "single", "two", "three", "group" or "none", "n": how many, "people": [ids seen in half its frames or more], "h": the largest face's height, of the frame's, "label": the stretch in words ("Jane, Tom · Close-up · Two-shot · 0:12 for 28 s")}], "reframes": the size or who is in it changes within the take, "move": two or more faces slide or grow together for a second or more (likely the camera), "duration"}}; a file whose faces were not found is left out.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `FoundShots` <a id="foundshots"></a>

FindShots' answer. json: {"label": the search in a few words ("Jane · Close-up · sc 36"), "read": takes whose faces were found, "unread": takes not read for faces yet, "takes": [{"clip", "name", "scene", "setup", "take", "media", "reframes", "move", "matches": [{"t0", "t1" (seconds), "in", "out" (the same in flicks, for SetMarks), "size", "count", "people", "label": the match in words ("Jane, Tom · Close-up · Two-shot · 0:12 for 28 s")}], "in", "out", "label": the first match's}], by scene, setup and take}. With nothing asked for: every stretch with someone in it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `ClipCharacters` <a id="clipcharacters"></a>

GetClipCharacters' answer. json: {clip id: {"characters": "Jane, Tom" (the most seen first), "shots": "CU, Wide, 2-shot"}}; both "" for a clip whose faces were not found.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `OnScreen` <a id="onscreen"></a>

GetOnScreen's answer. json: {"people": [names], "ids", "size", "count", "clip": the item's name}, or null when no such take plays there.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `ScreenTime` <a id="screentime"></a>

GetScreenTime's answer. json: [{"id", "name", "seen", "speaks" (seconds)}], the most seen first; people marked Not a character are left out.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Readings` <a id="readings"></a>

FindReadings' answer. json: {"marked": {"sequence", "in", "out", "text", "tokens", "start" (the first word's start, sequence flicks), "end", "clip" (the take it is cut from), "name", "scene", "setup", "track" (the sound track), "source_tracks": [{"kind", "track", "source_track"}] (that take's tracks the cut uses there), "speaker", "rows": [{"media", "index", "start", "end", "item", "text"}]}, "readings": [{"clip", "name", "setup", "take", "first", "last" (words of its transcript), "start", "end" (clip flicks), "said", "exact", "extra", "score", "status": "as written" or "close", "n" (its reading in that take, from 1), "media", "t0", "t1" (seconds into its file), "speaker": who says most of it as its transcript names them ("" when it names no one), "says": the character who says it ("" when not known) and "says_by" how that is known: "script" (its take is lined up with a scene, LineUpTakes, and the script gives the line to a character of that name) or, failing that, "voice" (the transcript's speaker is named as a character is). "camera": whether who says it is seen saying it: true when that character's face is seen in half of it or more, false when it is not, or when no character at all is seen in half of it, whoever speaks; null when not known, "camera_why" saying which: "faces" (its take was not read for faces) or "speaker" (a character is seen, and neither the script nor a named voice says which character speaks). "people": [the names of the characters seen in most of it], "kept": whether the filters keep it}], best first, "unread": how many could not be judged by the filters, "unread_speaker": how many of those for want of knowing who speaks}. An occasional face, or one marked Not a character (SetCharacter), is no one's.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Scenes` <a id="scenes"></a>

GetScenes' answer. json: {"sequence", "absorb", "entries": [the lowest picture track's pieces and gaps in cut order: {"kind" ("item" or "gap"), "id", "clip", "name" (its clip's), "start", "dur"}], "groups": [the scenes: {"key" (its name, "12#2" for the second run of that name), "name", "members" (places in entries), "start", "end", "takes", "borrowed" (pieces of another scene taken in), "by_hand"}], "units": [{"group" (its place in groups; null: pieces in no scene), "start", "end", "pieces" (item ids)}], "suggestions": [[a, b]: places in groups of scenes side by side named alike (A20, B20), to offer joining; they are never joined by themselves], "order" (the units' places in the plan's order), "plan": {"delta": {unit: flicks it moves}, "items": {item id: [track, start, end] where it goes}, "own": {item id: its unit}, "tabs": [the overlaps: {"item", "edge", "unit", "a", "b" (where it lands), "home" (its track), "home_label", "track" (where it goes; null: a new track), "state" ("ok", "clash": no room, "track", "over", "straight", "new": as answered), "free" (for a clash: tracks of its kind with room, the nearest first, above before below), "free_labels", "scene" (its unit's scene's name, or null)}]}}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `ScriptSaid` <a id="scriptsaid"></a>

GetScriptSaid's answer. json: {"script" (false: the project has none), "track" (the sound track the words are from, 0 for none), "scenes": [{"scene" (its name), "start", "end", "lines": [{"text", "who", "said", "first" (the place in GetWords' words where the line starts in the cut; null when not said), "first_word" ({"media", "index", "item"}; null when not said)}]}]}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `SuperTracks` <a id="supertracks"></a>

GetSuperTracks' answer. json: {"sequence", "groups": [each super track, as kept and made sound (two or more tracks the sequence has, a track in one only): {"id", "name", "tracks", "label" (its name, else its tracks' labels), "collapsed", "cuts": [[time, [the tracks that have a cut there]]] (cuts within half a frame of each other on different tracks are one, at the top-most track's time), "partial" (the times of the cuts only some of its tracks have, another playing through)}], "collapsed" (the ids of those collapsed for the asker), "hidden" (the tracks with no lane of their own), "chosen" (the super track a command naming none acts on: that of the top track whose selector is on; null with none), "by_kind" (what MakeSuperTrack's by_kind would make of the tracks there are: [{"name", "tracks"}]), "lanes": [each collapsed one: {"group", "lead" (its top track, where the lane is), "tracks" (top down: what an edit on the lane is made to), "label", "segments": [[start, end, track, item]] (the lane as drawn: between each pair of its cuts, the top-most track's piece playing there), "beside": {item id: [the items beside it on the lane's other tracks]} (what a piece picked takes with it), "same": [{"track", "at", "out": [[track, time]], "in": [[track, time]]}] (for a cut of one of its tracks, the cuts at that place on the others: ends of pieces, starts of pieces; what a cut trimmed takes with it)}]}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `ItemTimes` <a id="itemtimes"></a>

GetItemTimes's answer. json: {"item", "start", "dur", "source_in", "clip_at": the clip time playing at each of `at`, "at_clip": the sequence time each of `clip` plays at (a freeze: its start), "at_frame": the sequence time each of `frames` starts playing at (null for an item that plays no picture file), "frame_at": the file frame playing at each of `at` and "file_at" the same as a fraction, how far into the frame too (null likewise), "retime": as GetTimeline's item has it (null at 100%)}. Times outside the item are worked out as if it went on.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Shot` <a id="shot"></a>

GetShot's answer. json: null when there is no shot, else {"role" ("source" | "record"), "clip", "item" (0 on the source monitor), "sequence" (0 likewise), "track" and "number" (the item's track and its number; 0 likewise), "t" (the playhead, flicks), "frame" (the file frame under the playhead), "first", "last" (the file frames in play: the item's, the whole file's on the source monitor), "frames" (how many the file has), "path" (the picture file), "size": [width, height], "rate": [num, den] (the file's), "marked": [first, last] (the file frames in play between the monitor's marks; null without both marks or with none between), "at": the time (the sequence's; on the source monitor the clip's) each of `frames` starts playing at, "monitor_frames": the same as the monitor's frames}.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `Playing` <a id="playing"></a>

GetPlaying's answer. json: {"item" and "track" (0 with none: a clip in the monitor, or `clip` given), "clip" (as cut in: a subclip, a multicam), "time" (its time there, at the item's speed), "played": {"clip", "time"} (the clip whose file plays: a multicam's angle's; else the same), "root": {"clip", "time"} (the clip a subclip was made from, through every level; else as "played"), "in": [{"clip", "name", "bins": [{"id", "name"}]}] (the clips to look for in the bins, in order: as cut in, the angle's, then each one's root; with the bins each is listed in)}. Nothing there: "clip" 0, "played" and "root" null, "in" empty.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | as above |

### `DialogueLine` <a id="dialogueline"></a>

GetDialogueLine's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"sequence", "item", "track", "media", "path", "name" (the file's), "words": [{"text", "start", "end"}] (seconds in the file), "first", "last" (their numbers in the transcript), "range": [a, b] (seconds of the file the line takes in, on frames), "base" (flicks: where the file's time 0 falls in the sequence), "start" (flicks), "frame" (flicks), "text", "speaker" (a number, or null), "original"? (a WAV of the line as it is)}; with `text` also "plan": null when nothing changes, else {"text", "span": [i, j] of the line's words replaced, "new_span": [k, l] of the new text's words that replace them, "mode": "replace" \| "insert" \| "extend_end" \| "extend_start", "margin", "gone": [a, b] (the words that go, without the margin), "new": the words that come}. |

### `Voices` <a id="voices"></a>

GetVoices's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"voices": the project's own, by name [{"clip", "name", "kind", "consent", "about", "seconds", "path" (its reference file, "" if not found)}], "built_in": [{"id", "group", "label", "accents": {accent: file}, "made"}], "accents": {accent: label}, "engines": the services a key is kept for [{"id", "title", "why_not" (why the AI policy does not allow it, else "")}], "ready" and "why" (whether the speech tools are set up, and what to do if not), "design_ready" and "design_why" (the same for DesignVoice), "why_not" (why the AI policy allows no speech made on this machine, else ""), "why_not_service" (the same for speech made by a service)}. |

### `DialogueJobs` <a id="dialoguejobs"></a>

GetDialogueJobs's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [{"job", "kind" ("fix", "voice_over", "say_again", "check_voice", "keep_voice", "design_voice"), "state" ("queued", "running", "done", "failed", "cancelled"), "stage", "progress" (0 to 1, or null), "error", "result": as its command describes (null until it is done)}]. |

### `SyntheticSpeech` <a id="syntheticspeech"></a>

GetSyntheticSpeech's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"rows": [{"item", "clip", "name", "track", "start", "end" (flicks), "in", "out" (the same as timecode counted from the sequence's start, "00:00:12:05"), "what" ("fix" or "voice-over"), "voice", "agreed", "said", "replaced", "engine", "made"}] in time order, "unagreed": [{"clip", "name", "voice"}] once each}. |

### `VoiceQuote` <a id="voicequote"></a>

QuoteVoice's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"usd" or null, "credits" or null, "left" (credits left on the plan, or null), "over": why it would be refused (the plan's credits, or the month's limit "gen.spend_limit_usd"), or ""}. |

### `VoiceOverSentence` <a id="voiceoversentence"></a>

GetVoiceOverSentence's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"index" (from 0), "text", "of": how many sentences the paragraph has}; null for a clip that is not a voice-over paragraph |

### `ScriptParts` <a id="scriptparts"></a>

GetScriptParts's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"paragraphs": [[sentence, ...], ...], "sentences": how many, "words": how many, "seconds_spoken": about how long it is said, "seconds_to_make": about how long making it on this machine takes}. |

### `Generators` <a id="generators"></a>

GetGenerators's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"local": {"ok", "why" (why this machine makes none, or what it lacks for some), "card": {"name", "gb", "compute"} or null, "memory" (GB), "floor" (GB: the preference "gen.local_min_gb", 16 or 12), "install" (the ComfyUI folder, or null), "models": [{"name", "title", "kind" ("video" or "still"), "takes": [..], "needs_frame", "takes_frame", "about_s": [to start, a second of video or a still]}] best first}, "services": [{"name", "title", "kind", "vendor", "vendor_title", "seconds": [..] (the lengths it makes; none for one as long as its video), "sound" (it makes sound), "from_frame", "video" (it is given one), "video_s": [least, most] or null, "task", "needs_prompt"}] of the vendors with a key kept, by vendor then title, "vendors": [{"name", "title", "key_kept"}], "sounds": [[value, label], ...], "inside" (the model that repaints inside a plane: {"model", "title", "fps", "frames": [least, most]: what it makes}), "limit" (US dollars a month, or null), "spent" (this month), "why_not" (why the AI policy allows no generation on this machine, else ""), "why_not_service" (the same for a service)}. |

### `GenerateQuote` <a id="generatequote"></a>

QuoteGenerate's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"usd" (null if the service does not say), "body" (what would be asked of it), "for" (the sequence: {"sequence", "name", "size", "rate"}, or null), "limit", "spent", "over" (why it would be refused, or ""), "worded" (the service's pricing in words, when the price was worked out from them)}. |

### `GeneratePlan` <a id="generateplan"></a>

GetGeneratePlan's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"service" (a service's model), "why_not" (why the AI policy or this machine refuses it, else ""), "for" (as GenerateQuote's), "name" (what the shot would be called), "asks" (this machine's: {"width", "height", "fps"}; a service's: its request's fields), "seconds" (as sent on), "about_s" (about how long: this machine's estimate, or the median of that model's last makes, or null), "from_frame", "kept_frame" (it starts from start_frame_file), "started_from" ({"sequence", "name", "frame", "timecode"}, or null), "video" ({"sequence" or "clip", "name", "in_s", "out_s", "dur_s", "where", "limits": [least, most]}, or null), "video_where" (the monitor a model given a video takes it from, "record" or "source"; null for another model), "missing" (why it can't be made yet: no marks, a range too short; else ""), "offsite" (what would be asked before footage goes, or "")}. |

### `GenerateJobs` <a id="generatejobs"></a>

GetGenerateJobs's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [{"job", "name", "model", "title", "service", "state" ("making", "made" or "failed": one stopped has failed, saying so), "stage" (in words: "queued", "running", "uploading the frame", "bringing it in"), "started" (seconds since 1970), "seconds" (it took, once ended), "about_s" (as GeneratePlan's), "usd" (null: not said, or free), "error", "clip" (once in), "format" (what was made and delivered), "cut" (what cut_in did, or why not), "kept" (its working folder, left only when it did not come into the library), "request": the Generate as asked, as JSON fields}]. |

### `Generated` <a id="generated"></a>

GetGenerated's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | null for a clip nothing made; else {"model", "prompt", "seed", "seconds", "sound", "from_frame", "start_frame_file", "started_from", "video_from", "title" (the clip's name without its version: made again, the next version of it), "made_with" (the model's name), "kind", "service", "where", "made", "format", "asked", "cost_usd", "name"}. |

### `TitlePresets` <a id="titlepresets"></a>

GetTitlePresets's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"presets": [{"name", "title", "group", "about", "saved" (the person's own), "fields": [{"key", "type" ("text", "color", "speed" or "credits"), "label", "default"}]}], "folder" (where saved ones are kept), "doc" (the named preset's document, else null)}. |

### `TitleFiles` <a id="titlefiles"></a>

GetTitleFiles's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"library", "files": [{"library", "part", "path" (in the part's media folder), "file" (its full path here), "name", "modified" (seconds since 1970), "clips": the open project's loaded title clips that point at it}]}. |

### `TitleScriptsRun` <a id="titlescriptsrun"></a>

RunTitleScripts's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"doc": the document with what the scripts worked out, "errors": [{"where", "message", "line", "text"}], "ran": how many were run, "length" and "fps": the frames they ran over and the rate}. A script that fails keeps what it last worked out, and its "error" says why. |

### `Credits` <a id="credits"></a>

GetCredits's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `text` | `string` | 1 | the lines |

### `RollJobs` <a id="rolljobs"></a>

GetRollJobs's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [{"job", "name", "path" (where it is written; the working file while it is brought in), "state" ("rendering", "done" or "failed": one stopped has failed, saying "canceled"), "stage", "done", "total", "error", "clip" (once in its bin), "cut" (what cut_in did, or why not), "seconds" (it took, once ended)}]. |

### `ParticlesLooks` <a id="particleslooks"></a>

GetParticlesLooks's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"looks": [{"name" (a saved one's is "mine:<name>"), "title", "music" (drawn from a sound: Listen first), "mine"}], "folder" (where saved ones are kept), "doc" (the named look's document, else null)}. |

### `ParticlesJobs` <a id="particlesjobs"></a>

GetParticlesJobs's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [{"job", "kind" ("listen" or "bake"), "name", "particles" (the particle clip), "state" ("working", "done" or "failed": one stopped has failed, saying "canceled"), "stage", "done", "total", "error", "seconds" (it took, once ended); a listen's "frames" and "beats" (what was heard); a bake's "form", "picture", "matte" and "recipe" (the files, where they are left; null where there is none), "clip" (once in its bin) and "cut" (what cut_in did, or why not)}]. |

### `ItemSettings` <a id="itemsettings"></a>

GetItemSettings's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"item", "kind" ("Video" or "Audio"), "name" (its clip's; "the item" with none), "groups": a picture's {"transform" (position, scale, rotation, anchor, flip, crop), "mask", "frame" (border and shadow), "effects", "compositing" (opacity, blend, alpha), "correction"}, each the settings as GetCompositing and GetCorrection name them; a sound's {"sound": {"editbrain.gain", "editbrain.pan"}} (null: not set)}. |

### `FileCheck` <a id="filecheck"></a>

GetFileCheck's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"last": what the last check of the library found on this machine, {"at" (seconds since 1970), "files", "folders", "missing": [media key]}, or null if it was never checked here; "going": the check running now, {"library", "name", "done", "total", "missing"}, or null; "ended": the last check that ended since the engine started, {"library", "name", "found": {"files", "folders", "missing"} (null when it was stopped or failed), "error"}, or null}. |

### `FoundFootage` <a id="foundfootage"></a>

FindFootage's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [{"title": "Words said", "Bins", "People and shots" or "Markers and notes", "rows": [{"label", "clip", "in", "dur"}]}], groups with nothing left out, at most 40 rows in each; each row a stretch of a clip ("in" and "dur" flicks of the clip; null for a clip found by its name). |

### `Transcriber` <a id="transcriber"></a>

GetTranscriber's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"folder": the tools folder (null when there is none, or no transcriber in it), "why": what is wrong, in words ("" when it can run), "install_folder": where an install of editbrain's own goes, "installed": whether one is there}. |

### `Gather` <a id="gather"></a>

GetGather's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"waiting": [{"key" (what the project plays now), "source", "library", "job"}] (being ingested, relinked once in), "ended": [{"key", "source", "state" ("relinked", or how its ingest ended: "rejected", "failed", "cancelled", "cleared"), "to" (the key it plays now; null when it was not gathered), "note"}] (of the last GatherMedia)}. |

### `FollowOn` <a id="followon"></a>

GetFollowOn's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"want": the words looked for, as searching compares them (lower case, no punctuation; none with an empty edit list or nothing said after its last row), "row": the first word found, its number among GetWords' words for the same clip or sequence; null when they are not said there}. |

### `ParticlesHere` <a id="particleshere"></a>

GetParticlesHere's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"clip" (0 with none), "item" (0 for the source monitor's), "name", "doc" (its document), "frame" (the particle clip's frame the record monitor shows), "start", "dur", "source_in" (the item's), "shot": the picture under it there that is no particle clip, {"item", "clip" (whose file plays: a multicam's angle), "tracks": [{"id", "name"}] (its tracked points)} or null}. |

### `SettingsTable` <a id="settingstable"></a>

GetSettingsTable's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"sections": the sections' names in the order an import offers them, "settings": [{"name" (as a settings file names it: "Sound/Fade at sound joins"), "section", "machine": true for one that is this machine's own, "value": as it is now, null for a machine's own}] for the engine's settings, "preferences": [{"key", "section", "machine", "value" (null when not set)}] for the preferences the engine reads}. |

### `Transcripts` <a id="transcripts"></a>

GetTranscript's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | [for each key, in order: {"media", "stamp" ("" with no transcript, or one made from another file), "same": true when the stamp sent still holds, else "transcript": null with none, or {"words": [{"text", "start", "end" (seconds in the file's sound), "p" (how sure the transcriber was), "speaker" (an index into speakers), "removed": true for one taken out, "was": what was heard where a word was typed over, "suspect": why Find suspect words pointed it out}], "sentences": [[first word, last word]], "pauses": [[from, to]: the silence before each word, and after the last], "speakers": [{"name"}], "language", "model", "source_hash"}}]. |

### `LongGopHelper` <a id="longgophelper"></a>

GetLongGopHelper's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"on", "program": where it is looked for ($EDITBRAIN_LGHELPER, else beside the engine), "available": whether it is there, "running", "version" (null when not running), "protocol": the one the engine speaks, "hardware": the decoders it has, "why": why it can't run, in words ("" when it can)}. |

### `ProjectMedia` <a id="projectmedia"></a>

GetProjectMedia's answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `files` | repeated [`ProjectFile`](#projectfile) | 1 | the own library's first, in id order, then the others' |
| `json` | `string` | 2 | {"library": the project's own library's id (null: none yet), "name": its name, "parts": [{"id", "path", "online", "location" (its media location's name, or null), "media", "bytes"}], "outside": [{"place", "files"}] (files used where they are, outside its folders), "others": [{"id", "name", "files"}] (other libraries it uses files of, how many), "checked": {"at", "files", "missing"} (the last file check here, how many it didn't find; null: never checked), "files", "bytes"}. |

### `ProjectsAndLibraries` <a id="projectsandlibraries"></a>

GetProjectsAndLibraries' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"open": the open project's path or null, "folders": [{"name", "path"}] (the project folders, in order), "projects": [{"path", "name", "folder" (its folder's name; null for a recent one outside them), "modified", "size", "open", "sequences", "bins", "clips", "files" (the files it uses), "error", "lock", "backup_of", "owner" (as GetProjects says them), "library": its own library {"id", "name", "parts": [{"id", "path", "online", "location", "media", "bytes", "machine", "part"}], "bytes", "media"} or null (the open project's as it says; another's, of the libraries made for it, the one with the most files), "outside": [{"place", "files"}] (files its library uses where they are), "uses": [{"id", "name", "files", "online"}] (other libraries it uses files of), "shares_with": [{"path", "name", "files"}] (the other projects using files of its own library, how many)}], "unused": [{"id", "name", "made_for" ({"id", "name"} of the project it was made for, or null), "parts", "bytes", "media", "outside"}] (libraries no project listed uses a file of, and none's own)}. |

### `Folders` <a id="folders"></a>

GetFolders' answer.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `json` | `string` | 1 | {"config": where settings are kept, "data": data that isn't settings (the tools' environments, models), "cache": what can be made again (each the system's folder, "editbrain" not added), "trash": the Trash the engine moves files on the home folder's drive to, or null where the system's own takes them (Windows' Recycle Bin)}. |

## The state stream

A connection whose first message is `Subscribe` receives `Event`s from then on.

### `Subscribe` <a id="subscribe"></a>

The first message on a stream connection: from then on it carries Events.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `topics` | repeated `string` | 1 | Which kinds of event to send: "status", "transport", "project", "commands", "view", "preferences", "media". Empty means all. The first three events (status, transport, project: the state as it is) are sent whatever the topics; once they have come, no event after is missed. |
| `positions_hz` | `double` | 2 | While the picture moves, also send the transport this many times a second (up to 120). 0: only when it starts, stops, seeks or changes speed; the frame between can be worked out from the motion and at_us. |

### `Event` <a id="event"></a>

One change, sent on a stream connection inside a ServerMessage.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `seq` | `uint64` | 1 | Counts every event sent on this connection from 1. A gap never happens without a Resync. |
| `at_us` | `int64` | 2 | When the engine made the change, in microseconds of the system's monotonic clock (CLOCK_MONOTONIC; Windows' performance counter; in Python, editbrain.runtime.monotonic()). |
| `status` | [`Status`](#status) | 10 | topic "status": the engine's settings and state, whole, when any of it changes |
| `transport` | [`Transport`](#transport) | 11 | topic "transport": what plays and where |
| `project` | [`ProjectUpdate`](#projectupdate) | 12 | topic "project": the open project changed |
| `command` | [`CommandDone`](#commanddone) | 13 | topic "commands": a command any client sent was carried out |
| `resync` | [`Resync`](#resync) | 14 | always sent, whatever the topics: events were dropped |
| `view` | [`ViewUpdate`](#viewupdate) | 15 | topic "view": a view value set or removed |
| `preference` | [`PreferenceUpdate`](#preferenceupdate) | 16 | topic "preferences": a preference set or removed |
| `media` | [`MediaReplaced`](#mediareplaced) | 17 | topic "media": media was ingested again |

One of `kind`: `status`, `transport`, `project`, `command`, `resync`, `view`, `preference`, `media`.


### `Transport` <a id="transport"></a>

What plays and where: sent when any of it changes.

*As a member:* topic "transport": what plays and where

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `session_open` | `bool` | 1 | A session is open; false (and everything else empty) when none is. |
| `sequence` | `uint64` | 2 | The sequence playing, or 0 for a session of media. |
| `rate_num` | `int64` | 3 | the session's frame rate, frames a second as a fraction: 24000 |
| `rate_den` | `int64` | 4 | and 1001 for 23.976 |
| `frame` | `int64` | 5 | The frame shown (the picture's position). While the picture moves it is sent only when the motion changes and at positions_hz; between, it is worked out from the motion and Event.at_us. |
| `position` | `int64` | 6 | The sound's position, in samples at 48 kHz.<br><br>Speed as a fraction: 0/1 stopped, 1/1 playing, -2/1 twice speed backwards. |
| `motion_num` | `int64` | 7 | the speed's numerator, negative backwards; 0 stopped (or stopped at a limit) |
| `motion_den` | `int64` | 8 | the speed's denominator |
| `limit` | [`TimelineLimit`](#timelinelimit) | 9 | Playback ran into the start or end and stopped there. |
| `end_frame` | `int64` | 10 | The frame after the last one anything covers, where playing forwards stops; 0 when nothing plays.<br><br>Which monitor this is (the active one), and the clip it plays (0 for a sequence). |
| `monitor` | [`MonitorRole`](#monitorrole) | 11 | the active monitor, the one this transport is |
| `clip` | `uint64` | 12 | the clip a source monitor plays; 0 for a sequence |
| `timecode_start` | `int64` | 13 | the time of day (flicks) its timecode gives frame 0; 0 for a sequence |

### `ProjectUpdate` <a id="projectupdate"></a>

The open project changed (an edit, undo, redo, transaction, or opening or closing).

*As a member:* topic "project": the open project changed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `open` | `bool` | 1 | a project is open; false once closed |
| `path` | `string` | 2 | the project file's path |
| `version` | `uint64` | 3 | the project's version after these updates |
| `reload` | `bool` | 4 | Read the whole project again (GetProject): sent on subscribing, on opening or closing a project, and when the updates are no longer kept. |
| `updates_json` | `string` | 5 | Otherwise each step since the last ProjectUpdate, oldest first: [{"version", "label", "changes"}], as GetChanges gives. |
| `undo_label` | `string` | 6 | the step Undo would take back now; empty when none |
| `redo_label` | `string` | 7 | the step Redo would make again now; empty when none |
| `in_transaction` | `bool` | 8 | a transaction is open |

### `CommandDone` <a id="commanddone"></a>

A command the engine carried out, for a client to see what others are doing.

*As a member:* topic "commands": a command any client sent was carried out

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `client` | `uint64` | 1 | Which connection sent it (Pong.client tells a client its own), 0 for the engine's own viewer window. |
| `id` | `uint64` | 2 | the id that client gave the command |
| `name` | `string` | 3 | The command's name, as in commands.proto ("cut", "play", "set_sound_joins"). |
| `ok` | `bool` | 4 | it was done |
| `error` | `string` | 5 | why not, when not ok |
| `error_shown` | `string` | 6 | error in the engine's language (CommandReply.error_shown) |

### `Resync` <a id="resync"></a>

Events were dropped because this client fell too far behind reading them (4,096 unread): read the state again (GetStatus, GetProject, and any views and preferences it follows); the events after this one follow on from now.

*As a member:* always sent, whatever the topics: events were dropped

No fields.

### `ViewUpdate` <a id="viewupdate"></a>

A view value set or removed (SetView, or marks set with SetMarks as editbrain.mark_in and editbrain.mark_out), by any client. Never an undo step.

*As a member:* topic "view": a view value set or removed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the object it belongs to, or the number an interface chose for its own state |
| `key` | `string` | 2 | the value's key |
| `value_json` | `string` | 3 | its value as JSON; empty when removed |
| `removed` | `bool` | 4 | it was removed |

### `PreferenceUpdate` <a id="preferenceupdate"></a>

A preference set or removed (SetPreference), by any client.

*As a member:* topic "preferences": a preference set or removed

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `key` | `string` | 1 | the preference's key ("shell.layout") |
| `value_json` | `string` | 2 | its value as JSON; empty when removed |
| `removed` | `bool` | 3 | it was removed |

### `MediaReplaced` <a id="mediareplaced"></a>

Media ingested again, its file replaced: anything a client keeps that was made from it (a picture of a frame, a waveform) is of the file as it was.

*As a member:* topic "media": media was ingested again

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | repeated `string` | 1 | the media's keys ("<library>#<number>") |

## Other messages and enums

Types the messages above use, and the rest, by name.




























### `Ask` <a id="ask"></a>

Someone asking for a bin or sequence (AskFor).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the bin or sequence |
| `name` | `string` | 2 | its name now |
| `machine` | `string` | 3 | who asked: their machine |
| `user` | `string` | 4 | and their name |
| `machine_id` | `string` | 5 | AnswerAsk |
| `pid` | `uint32` | 6 | AnswerAsk |
| `at` | `int64` | 7 | when, unix seconds by their clock |
| `mine` | `bool` | 8 | this engine asked: answer says how it went |
| `answer` | `string` | 9 | "" waiting, "kept", or "given" |



### `Attachment` <a id="attachment"></a>

One thing Attach attaches: a picture (name and data) or a document (url).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | a picture's file name ("still.png") |
| `data` | `bytes` | 2 | a picture's bytes |
| `url` | `string` | 3 | a document's link: a file:// URL or a web address |

### `AudioStats` <a id="audiostats"></a>

The sound output, since the session opened.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `xruns` | `uint64` | 1 | underruns the device reported |
| `starved_frames` | `uint64` | 2 | samples of silence put in because reading fell behind; the clock waited for them |
| `callback_overruns` | `uint64` | 3 | callbacks that took longer than the sound they made |
| `timestamp_jumps` | `uint64` | 4 | device timestamps more than half a block from where the sample count put them |
| `max_callback_us` | `uint64` | 5 | the longest callback |
| `device` | `string` | 6 | the output device's name |
| `realtime_overruns` | `uint64` | 7 | Since the engine started: times a real-time thread ran past its RLIMIT_RTTIME slice and was put back to normal priority, rather than the engine killed (docs/audio-engine.md). |
| `realtime` | `string` | 8 | What the audio thread was granted: real-time priority, or why not. |
| `output` | `string` | 9 | The output's layout: "stereo", "5.1" or "7.1" (the preference "audio.output", where the device takes that many channels). |
| `output_problem` | `string` | 10 | Why the output is not the layout asked for (the device takes fewer channels), or empty. |

### `AudioTrack` <a id="audiotrack"></a>

A file's sound track in a session of layers.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `path` | `string` | 1 | a QuickTime file with 48 kHz 24-bit PCM tracks |
| `track` | `uint32` | 2 | audio track index in that file |
| `at_sample` | `int64` | 3 | timeline sample of the track's first sample |
| `gain` | `float` | 4 | 0 means 1 |
| `pan` | `float` | 5 | -1 left .. 1 right |


### `AutomationControl` <a id="automationcontrol"></a>

A control of a mixer: a sound track's setting, and where the control is.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | a sound track of the sequence |
| `setting` | `string` | 2 | "level" (dB), "pan" (-1 to 1), "pan_depth", "pan_center" or "lfe" (0 to 1) |
| `value` | optional `double` | 3 | where the control is (a fader at the bottom: -96) |







### `BinMedia` <a id="binmedia"></a>

A file of a library a clip is made of (PutInBin).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `key` | `string` | 1 | the media key |
| `name` | `string` | 2 | the clip's name |

### `BinReading` <a id="binreading"></a>

Bins and sequences read in the background for whole-project work (finding every clip of a kind, moving media, taking media in, relinking moved media), which answers once they are in.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `what` | `string` | 1 | the work waiting, as the interface names it |
| `done` | `uint32` | 2 | bins and sequences read so far |
| `total` | `uint32` | 3 | of these |
| `paused` | `bool` | 4 | waiting while the picture moves |





### `BusMeter` <a id="busmeter"></a>

One bus's meter in Meters.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `bus` | `string` | 1 | the bus's id ("master", "bus1", ...) |
| `peak` | `float` | 2 | its highest level since the last GetMeters, the loudest channel |





















































### `CutReading` <a id="cutreading"></a>

A reading to cut in, as FindReadings answered it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the take |
| `start` | `int64` | 2 | its first word's start, flicks in the clip |
| `end` | `int64` | 3 | its last word's end |


### `CutSound` <a id="cutsound"></a>

A sound cut at a scene's edge.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | its track |
| `at` | `int64` | 2 | where its cut part meets the cut now ("now") |
| `edge` | `string` | 3 | "in" or "out" |
| `by` | `int64` | 4 | how far it ran over, flicks |


### `DecodeSettings` <a id="decodesettings"></a>

The session's decode pool.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `workers` | `uint32` | 1 | decode threads; 0 picks a default |
| `slice_threads` | `uint32` | 2 | threads per frame; 0 picks a default |
| `cache_mb` | `uint64` | 3 | RAM for decoded frames; 0 picks a default |
| `urgent_threads` | `uint32` | 4 | threads for a frame someone is waiting on; 0 = all hardware threads |

### `DecodeStats` <a id="decodestats"></a>

The session's decode pool. Maxima since the session opened or ResetStats.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `frames_decoded` | `uint64` | 1 | frames decoded since the session opened (ResetStats leaves it) |
| `cache_bytes` | `uint64` | 2 | decoded frames held in RAM now |
| `workers` | `uint32` | 3 | decode threads |
| `slice_threads` | `uint32` | 4 | threads a frame |
| `urgent_threads` | `uint32` | 5 | threads for a frame someone is waiting on |
| `max_urgent_us` | `uint64` | 6 | longest wait from asking for an urgent frame to having it |
| `max_urgent_decode_us` | `uint64` | 7 | longest urgent read plus decode |
| `max_urgent_read_us` | `uint64` | 8 | longest urgent frame read from disk |
| `warming` | `bool` | 9 | decoders still warming up after the session opened |












### `DialogueProgress` <a id="dialogueprogress"></a>

A dialogue job, in status.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | its id |
| `kind` | `string` | 2 | as GetDialogueJobs's |
| `state` | `string` | 3 | "queued" or "running" |
| `stage` | `string` | 4 | what it is doing, in words |
| `progress` | `double` | 5 | 0 to 1; 0 when not known |


### `DragClip` <a id="dragclip"></a>

A clip or a sequence dragged in: its range, or its marks.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip's or a sequence's id |
| `source_in` | `int64` | 2 | flicks in its own time |
| `source_out` | `int64` | 3 | flicks; 0: its end |
| `marks` | `bool` | 4 | its own marks instead (none: its start, its end) |

### `EditAt` <a id="editat"></a>

A cut on a track.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id |
| `at` | `int64` | 2 | flicks, sequence time |



### `EditListAdd` <a id="editlistadd"></a>

A row of a clip's or sequence's words: with first and last (rows of GetWords' answer for it), round those words as Mark in/out puts them; else between mark_in and mark_out, or (neither given) its marks (SetMarks).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | a clip's words, or |
| `sequence` | `uint64` | 2 | a sequence's |
| `first` | optional `int32` | 3 | the first word (GetWords' numbers) |
| `last` | optional `int32` | 4 | the last; neither first nor last: by in and out |
| `mark_in` | optional `int64` | 5 | flicks in its own time; with neither in nor out, its marks |
| `mark_out` | optional `int64` | 6 | the out |
| `at` | `int32` | 7 | where in the list (0 the first); -1 or past the end: at the end |
| `tracks` | repeated `string` | 8 | the source tracks it brings; none: all of them |

### `EditListCutWords` <a id="editlistcutwords"></a>

Words of a row cut out of it: at its start or end that trims it, in its middle it splits it in two round them, each new end padded as Mark in/out pads. Every word of it is refused (remove the row).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `string` | 1 | the row's |
| `words` | repeated `int32` | 2 | numbered among the row's words (GetWords of its source, those within its in and out) |

### `EditListInsert` <a id="editlistinsert"></a>

Rows put into the edit list (a paste).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `rows_json` | `string` | 1 | rows as GetEditList gives them; each given a new id |
| `at` | `int32` | 2 | -1 the end |

### `EditListMove` <a id="editlistmove"></a>

Rows of the edit list moved to another place.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ids` | repeated `string` | 1 | in the order given: every row's id, to=0, puts the list in that order |
| `to` | `int32` | 2 | where they go: before the row now at this place (of the list without them); -1 the end |

### `EditListRows` <a id="editlistrows"></a>

Rows of the edit list, by id.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ids` | repeated `string` | 1 | the rows' ids |


### `EditListTracks` <a id="editlisttracks"></a>

The tracks a row of the edit list brings.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `string` | 1 | the row's |
| `tracks` | repeated `string` | 2 | none: all its source has |

### `EditRules` <a id="editrules"></a>

How an edit keeps sync. The engine's sync rules (sync locks, sync points, the conflict choice, and flagging linked pieces that come apart) apply to insert, overwrite, lift, cut and edits from a source, on by default; see docs/engine.md, Sync rules.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `preview` | `bool` | 1 | Make the edit and take it straight back: the reply's result_json lists every change it would make, its warnings, or why it would be refused. Nothing changes. |
| `on_conflict` | `string` | 2 | When sync cannot be kept without touching media: "refuse", "cut_through" or "skip"; empty for the sequence's editbrain.sync_conflict (default refuse). |
| `literal` | `bool` | 3 | This edit is literal: it touches only the tracks it names, whatever the rules say. |
| `trim_hides_markers` | `bool` | 4 | A trim, slip or slide that takes a clip marker out of an item removes it from that use of the clip (GetMarkers no longer shows it there, even trimmed back), not only out of sight; the clip and its other uses keep it. The shell sets it from its timeline.trim_hides_markers preference. |












### `FacesProgress` <a id="facesprogress"></a>

How far finding faces has got (FindFaces), in status.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `queued` | `uint64` | 1 | files waiting their turn |
| `running` | repeated `string` | 2 | the files being read now, by name |
| `done` | `uint64` | 3 | read and given people since the batch began |
| `failed` | `uint64` | 4 | GetFaces says which and why |
| `skipped` | `uint64` | 5 | left out: sound only |
| `waiting` | `bool` | 6 | nothing starts while the picture moves or a fast-tracked ingest holds |
| `seconds_left` | `double` | 7 | about how long the rest takes at the pace so far (0: not known yet) |
| `workers` | `uint32` | 8 | files read at once: as the preference "faces.workers" says (unset: from this machine's cores), or as FindFaces last said |
| `listing` | `bool` | 9 | a library is being gone through for the files to read |




### `FileCheckProgress` <a id="filecheckprogress"></a>

A check of a library's files that is going, in status.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the library's id |
| `name` | `string` | 2 | the name it is said by: its project's, else its folder's |
| `done` | `uint64` | 3 | folders looked in |
| `total` | `uint64` | 4 | folders in all; 0 while its media is still being listed |
| `missing` | `uint64` | 5 | files not found so far |






### `Fit` <a id="fit"></a>

How a layer of one size sits on a canvas of another.

| Value | # | Meaning |
| --- | --- | --- |
| `FIT_UNSPECIFIED` | 0 | fit |
| `FIT` | 1 | scale to fit inside the canvas |
| `FILL` | 2 | scale to cover the canvas, cropping |
| `ONE_TO_ONE` | 3 | no scaling, centered |








### `FoundMatch` <a id="foundmatch"></a>

A stretch of a take that matched, as FindShots answered it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `from` | `double` | 1 | seconds into the take ("t0") |
| `to` | `double` | 2 | its end ("t1") |
| `size` | `string` | 3 | its size ("size"); empty with no one in it |
| `count` | `string` | 4 | how many ("count") |
| `people` | repeated `int64` | 5 | who is held in it ("people") |


### `FoundTake` <a id="foundtake"></a>

A take FindShots found, with the stretches of it that matched.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the take |
| `matches` | repeated [`FoundMatch`](#foundmatch) | 2 | its matches, in order |









### `GenerateInside` <a id="generateinside"></a>

Made inside a plane: a clip's frames first to last and a mask of the plane over them (white inside its corners, frame by frame, from the plane's track) go to a model that repaints only the white; of more frames than the model makes, the first are sent. The made clip's "gen.inside" keeps {"clip", "first", "last", "plane", "plane_name", "sequence"}. With cut_in it is overwritten on the picture track above `above_track` (one made if there is none) from `at`, one undo step.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the shot's clip |
| `first` | `int64` | 2 | the first frame of its file sent |
| `last` | `int64` | 3 | the last |
| `plane` | `uint64` | 4 | the plane's track on that clip: its corners and where it is tracked say the mask |
| `sequence` | `uint64` | 5 | the sequence the shot is cut in; 0 for none |
| `above_track` | `uint32` | 6 | for cut_in: the number of the shot's picture track |
| `at` | `int64` | 7 | for cut_in: where frame `first` is in the sequence, flicks |



### `GenerateProgress` <a id="generateprogress"></a>

A make, in status.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | its id |
| `name` | `string` | 2 | the shot's name |
| `model` | `string` | 3 | what makes it |
| `service` | `bool` | 4 | by a service (else on this machine, editing waiting) |
| `stage` | `string` | 5 | what it is doing, in words |
| `started` | `double` | 6 | when it was asked for, seconds since 1970 |
























































































































### `Held` <a id="held"></a>

A bin or sequence someone holds.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the bin or sequence |
| `kind` | `string` | 2 | "bin" or "sequence" |
| `name` | `string` | 3 | its name now |
| `machine` | `string` | 4 | who holds it: their machine |
| `user` | `string` | 5 | and their name |
| `since` | `int64` | 6 | when they took it, unix seconds by their clock |
| `stale` | `bool` | 7 | their engine has stopped: Hold with take_over, or FreeProjectLock |
| `ours` | `bool` | 8 | this engine holds it |
| `machine_id` | `string` | 9 | their machine's id (FreeProjectLock) |
| `pid` | `uint32` | 10 | their engine's process (FreeProjectLock) |



### `IdleRelease` <a id="idlerelease"></a>

The open project's idle release.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `on` | `bool` | 1 | whether locks are given up when idle |
| `minutes` | `uint32` | 2 | after how long with no command |
| `by` | `string` | 3 | who set it last ("Sam"); empty: never set |
| `at` | `int64` | 4 | when, unix seconds by their clock |










### `IngestJob` <a id="ingestjob"></a>

A file ingested (Ingest).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the library's folder |
| `job` | `int64` | 2 | the job's id in that library's catalog |
| `source` | `string` | 3 | the file ingested |
| `state` | `string` | 4 | queued, running, done, rejected, failed, cancelled; full (not begun: its copy would leave less free on the library's drive than the storage table keeps); moved (full, and put into the next part of the project's library: moved_library and moved_job) |
| `note` | `string` | 5 | why it was rejected or failed, or what to know |
| `seconds` | `double` | 6 | the time it took, once finished |
| `media` | `int64` | 7 | the media id it became, once done |
| `key` | `string` | 8 | its media key once done, "<library id>#<media id>" |
| `progress` | `double` | 9 | how far it has got while running, 0 to 1 (1 once done) |
| `seconds_left` | `double` | 10 | the time it should take yet, at its speed so far (0 if not known) |
| `moved_library` | `string` | 11 | moved: the part's folder it went to |
| `moved_job` | `int64` | 12 | moved: its job there |
| `served` | `bool` | 13 | cut at once: its media (media, key) is in, its picture served by the long-GOP helper, and the job, queued or running again, is making its copy, which replaces it under the same id (docs/media-resolution-spec.md) |
| `bin` | `uint64` | 14 | The bin its clip goes into, by its id, while the clip is on its way (an ingest into a bin by its id: IngestIntoBin, Ingest.bin_id), the bin its clip is in while it is served (cut at once) and its copy made, and the bin a failed or canceled one was going into until it is forgotten (ClearIngested) or tried again; 0 for none, a bin given by its name, and once the clip is in and the job done. A bin shows its files coming in from these. |

### `IngestJobRef` <a id="ingestjobref"></a>

One ingest job, named as status lists it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | its library, as the job says it |
| `job` | `int64` | 2 | its id there |





















### `KeptRange` <a id="keptrange"></a>

A stretch of a clip kept as well as what is used (KeepFootage).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `key` | `string` | 1 | the clip's media key |
| `start` | `int64` | 2 | first frame, of the clip |
| `end` | `int64` | 3 | the frame after the last |

### `KeyAction` <a id="keyaction"></a>

What the viewer window's keys do. Defaults: L shuttle_forward, J shuttle_back, K stop, space play, arrows step. Any key can be bound to any action.

| Value | # | Meaning |
| --- | --- | --- |
| `KEY_ACTION_NONE` | 0 | unbind the key |
| `SHUTTLE_FORWARD` | 1 | like Shuttle direction 1 (L) |
| `SHUTTLE_BACK` | 2 | like Shuttle direction -1 (J) |
| `STOP` | 3 | like Shuttle direction 0 (K) |
| `PLAY` | 4 | play forward at 1x |
| `STEP_FORWARD` | 5 | one frame on, with its sound |
| `STEP_BACK` | 6 | one frame back, with its sound |
| `SHOW_ORIGINALS` | 7 | parked, show originals in place of proxies, or stop (a toggle) |
| `FULL_SCREEN` | 8 | the viewer full screen on the screen it is on, or back (a toggle) |

### `KeyBinding` <a id="keybinding"></a>

A key of the engine's own window and what it does.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `key` | `string` | 1 | modifiers then key, joined by "+": "l", "shift+l", "ctrl+space", "arrowright", "f5" |
| `action` | [`KeyAction`](#keyaction) | 2 | KEY_ACTION_NONE takes the key off |


### `KeyCurve` <a id="keycurve"></a>

One setting of an item, track or clip, asked at some times.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | "opacity", "level", ... (a name editbrain.keys takes) |
| `times` | repeated `int64` | 3 | flicks: the target's own time for its keys, or with sequence_time the sequence's |
| `sequence_time` | `bool` | 4 | the times are the sequence's: an item's are worked out through its speed |


### `KeyMove` <a id="keymove"></a>

One setting's keys in a MoveKeys.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | the setting they are keys of |
| `at` | repeated `int64` | 3 | the keys, by their own times |
| `parts` | repeated `uint32` | 4 | the parts `dv` moves (0 the first); none: every part |
| `dv` | `double` | 5 | added to each value, as the setting is kept (0: values left alone) |
| `lo` | optional `double` | 6 | a moved value is kept at or above this |
| `hi` | optional `double` | 7 | and at or below this |

### `KeyOf` <a id="keyof"></a>

A setting of something that takes keyframes.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | as SetKey's |

### `KeyPick` <a id="keypick"></a>

Some of one setting's keys, as DeleteKeys and SetKeyInterp name them.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | the setting; empty (DeleteKeys): every setting's keys |
| `at` | repeated `int64` | 3 | the keys, by their own times; none: every key of the setting |

### `KeySpan` <a id="keyspan"></a>

A stretch of keys to reduce.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | the item, track or clip |
| `setting` | `string` | 2 | the setting; empty: each setting it has keys of |
| `lo` | optional `int64` | 3 | only the keys from this time (their own) ... |
| `hi` | optional `int64` | 4 | ... to this one: the first and last of the stretch are kept |



### `LayerAdvice` <a id="layeradvice"></a>

One layer's advice.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | "" when the layer has nothing at the playhead |
| `width` | `uint32` | 2 | the original's size |
| `height` | `uint32` | 3 | as width |
| `screen_width` | `uint32` | 4 | the layer's size on screen now |
| `screen_height` | `uint32` | 5 | as screen_width |
| `fill_width` | `uint32` | 6 | its size filling the screen |
| `fill_height` | `uint32` | 7 | as fill_width |
| `decode_ms` | `double` | 8 | a decode thread, one frame of the original, with every decode thread at work |
| `make` | `string` | 9 | the kind to make, "" for none |
| `plays` | `string` | 10 | the kind playback would use then, "" for the original |
| `reason` | `string` | 11 | why, in words |

### `LayerStatus` <a id="layerstatus"></a>

One picture layer of the session.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media_id` | `int64` | 1 | a session of layers: its media id; 0 for a sequence's |
| `path` | `string` | 2 | a session of layers: its file |
| `fit` | [`Fit`](#fit) | 3 | how it is placed |
| `x` | `float` | 4 | where it lands on the canvas, canvas pixels |
| `y` | `float` | 5 | canvas pixels from the top |
| `width` | `float` | 6 | canvas pixels |
| `height` | `float` | 7 | canvas pixels |
| `shown_frame` | `int64` | 8 | clip frame on the layer's textures, -1 if none |
| `track` | `uint64` | 9 | the timeline track the layer plays, when playing a sequence |
| `media` | `string` | 10 | media key of the frame on the layer's textures, when playing a sequence |
| `proxy` | `string` | 11 | the kind of proxy that frame came from, "" for the original |
| `offline` | `bool` | 12 | that frame's original file is missing |
| `screen_width` | `uint32` | 13 | the layer's size on screen, which picks its proxy |
| `screen_height` | `uint32` | 14 | as screen_width |
| `proxy_floor` | `string` | 15 | Auto: the proxy this layer's clip plays from at most to keep within the budget, "" when its original fits. |
| `proxy_not_made` | `string` | 16 | A size forced (SetProxy mode "quarter" and the like) whose proxy of this frame isn't made: its kind ("quarter-lb"), the layer showing the original in its place; "" otherwise. MakeProxies makes it (with `sequence` or `bin`, all missing). |
| `not_made_file` | `string` | 17 | the original's file name, with proxy_not_made |






### `LineUpProgress` <a id="lineupprogress"></a>

How far lining takes up has got (LineUpTakes, or the engine lining them up by itself), in status: present while takes are being lined up, while scenes are marked to be looked at (a change to a scene's takes, transcripts or lines, waiting to settle), while the takes lined up have their speakers named from the script, and while a transcription just done may give a scene's take its words.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `scene` | `string` | 1 | the scene whose takes are being lined up (the first, of several), or the first to be looked at; empty: a transcription just done |
| `left` | `uint32` | 2 | takes still to line up |
| `total` | `uint32` | 3 | takes asked for since nothing was being lined up |





### `LocationRead` <a id="locationread"></a>

One media location a render reads.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `location` | `string` | 1 | its name; "" for media in no media location |
| `bytes` | `uint64` | 2 | about how much is read, the picture's originals |
| `mb_s` | `double` | 3 | its speed here; 0 not measured |
| `seconds` | `double` | 4 | reading it at that speed; 0 not measured |



### `LookProgress` <a id="lookprogress"></a>

How far a search that reads many takes has got, in status: the first of those going.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `what` | `string` | 1 | "shots" (takes' faces read for their shots) or "readings" (takes' words read) |
| `done` | `uint64` | 2 | takes read |
| `total` | `uint64` | 3 | takes to read; 0 before that is known |

### `LoopState` <a id="loopstate"></a>

PlayLoop's range, while it loops.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `on` | `bool` | 1 | looping |
| `from` | `int64` | 2 | frames |
| `to` | `int64` | 3 | frames, the first after the loop |






















### `MediaInfo` <a id="mediainfo"></a>

A media file of a library's catalog, as ingest made it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `int64` | 1 | in its library's catalog |
| `path` | `string` | 2 | the file, where it is now |
| `width` | `uint32` | 3 | picture size; 0 for sound only |
| `height` | `uint32` | 4 | as width |
| `pix_fmt` | `string` | 5 | FFmpeg's name, "yuv422p10le"; empty for sound only |
| `rate_num` | `int64` | 6 | frame rate, num/den |
| `rate_den` | `int64` | 7 | as rate_num |
| `frames` | `int64` | 8 | 0 for sound only |
| `audio_tracks` | `uint32` | 9 | mono sound tracks |
| `timecode` | `string` | 10 | start timecode as recorded ("" for sound with no timecode rate) |
| `start` | `int64` | 11 | where it starts, flicks from midnight (to the sample for sound) |
| `channels_json` | `string` | 12 | Each sound track's channel role (FFmpeg's names: FL, FR, FC, LFE, SL...) and the name a recorder gave it: [{"role", "name"}], either missing if unknown. |
| `key` | `string` | 13 | its media key, "<library id>#<media id>": what clips and items name it by |
| `source` | `string` | 14 | the file it was ingested from, as it was named then |
| `transcribed` | `bool` | 15 | it has a transcript (Transcribe) |
| `transcript_words` | `int64` | 16 | the words in it (0: no speech heard) |
| `transcript_fixed` | `int64` | 17 | its words taken out or typed over (lost if transcribed again) |
| `source_hash` | `string` | 18 | The hash of the file it was ingested from: what its thumbnails and transcript are tied to, so ones moved in by hand from another library are never taken for its own. |
| `transcript_speakers` | `int32` | 19 | the voices found in its transcript (0: none found yet; Transcribe with speakers) |
| `added` | `string` | 20 | when it came into the library, "YYYY-MM-DD HH:MM:SS" (UTC) |
| `faces_found` | `bool` | 21 | its faces were found (Find faces: the library's faces/<id>.json) |
| `peaks_made` | `bool` | 22 | its sound's waveform peaks are made (the library's peaks/<id>.peaks) |
| `proxies_made` | `bool` | 23 | it has proxies of some kind made, whole or in part |






### `MixLane` <a id="mixlane"></a>

Some of a track's items, heard alike: what reaches the outputs from each (its lanes' gains, one lane per pan, times the level its pieces carry). With no items, a lane of the track's own.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the sequence's audio track |
| `items` | repeated `uint64` | 2 | its items heard this way |
| `left` | `float` | 3 | gains into the left and right outputs |
| `right` | `float` | 4 | as left |

### `MonitorRole` <a id="monitorrole"></a>

The two monitors, Avid style: each has its own session, position and picture, and one is active. Playback commands and status are the active monitor's.

| Value | # | Meaning |
| --- | --- | --- |
| `MONITOR_ACTIVE` | 0 | whichever is active (where a command takes a monitor) |
| `RECORD` | 1 | the sequence being cut |
| `SOURCE` | 2 | clips, to mark and cut in from |

### `MonitorState` <a id="monitorstate"></a>

A monitor as status shows it, active or not.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `monitor` | [`MonitorRole`](#monitorrole) | 1 | which |
| `active` | `bool` | 2 | the active one, which status is about |
| `session_open` | `bool` | 3 | it has a session |
| `sequence` | `uint64` | 4 | the sequence it plays, 0 for clips |
| `clip` | `uint64` | 8 | the clip it plays (OpenSession with clip), 0 for sequences |
| `rate_num` | `int64` | 9 | its frame rate, which `frame` counts in |
| `rate_den` | `int64` | 10 | as rate_num |
| `end_frame` | `int64` | 11 | the frame after its last |
| `timecode_start` | `int64` | 12 | the time of day (flicks) its timecode gives frame 0: a clip's media's; 0 for a sequence |
| `frame` | `int64` | 5 | its playhead, frames of its rate; 0 on the state stream, where Transport has it |
| `playing` | `bool` | 6 | moving, not paused or held at a limit |
| `viewer` | [`ViewerStatus`](#viewerstatus) | 7 | its window |
| `guides_json` | `string` | 13 | Its guides as SetMonitorGuides sets them: {"safe", "centre", "aspect", "mask"}. |
| `title_editing` | `uint64` | 14 | the title being edited on it (SetTitleEditing), 0 for none |
| `canvas_width` | `uint32` | 15 | the picture's size in pixels: the sequence's frame, else as opened; 0 without a session |
| `canvas_height` | `uint32` | 16 | as canvas_width |
| `ganged` | `bool` | 17 | the monitors are ganged (SetGang) |
| `waveform_json` | `string` | 18 | Its waveform as SetMonitorWaveform sets it: {"on", "seconds", "height"}. |








### `MoveMode` <a id="movemode"></a>

How a move treats what is where its items land.

| Value | # | Meaning |
| --- | --- | --- |
| `MOVE_MODE_SAFE` | 0 | Only into filler: as far toward `by` as the items go without touching anything. On their own tracks they stop at the first thing in the way; moved to other tracks they land at `by` if they fit there, else at the nearest place back toward where they were that they do. Changes no length. |
| `MOVE_MODE_INSERT` | 1 | Take the stretch from the first item to the end of the last out of their tracks, closing up, and open room for it where it lands (Avid's extract and splice). Other locked tracks give up and get filler as with a cut and an insert; refused if the stretch holds anything not moved. |
| `MOVE_MODE_OVERWRITE` | 2 | Take the items out, leaving filler, and replace what is where they land (lift and overwrite). Changes no length. |



### `MulticamAngle` <a id="multicamangle"></a>

One angle of a multicam.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | an existing clip's id |
| `name` | `string` | 2 | Defaults to A, B, C... in order. |
| `mark` | `int64` | 3 | MARKS: the clip time (flicks) that lines up with the other angles' marks, such as a clap or a flash. |
| `rate` | `double` | 4 | SOUND: the angle's clock rate against the others' (SolveSync's "rate"); 0 for 1. |



### `MulticamSync` <a id="multicamsync"></a>

How a multicam's angles are lined up.

| Value | # | Meaning |
| --- | --- | --- |
| `MULTICAM_SYNC_TIMECODE` | 0 | Each clip's start timecode (its first picture track's file, with that track's offset), so the same timecode is the same moment in every angle. |
| `MULTICAM_SYNC_MARKS` | 1 | each angle's `mark` |
| `MULTICAM_SYNC_IN_POINTS` | 2 | Each clip's mark in (SetMarks), or its mark out: a clip without one is refused. |
| `MULTICAM_SYNC_OUT_POINTS` | 3 | as IN_POINTS, by mark out |
| `MULTICAM_SYNC_SOUND` | 4 | By their sound: each angle's `mark` is minus the "offset" SolveSync found for it (asked with "all", and "locks" and "place" false), its `rate` the "rate". |

### `NamedVersion` <a id="namedversion"></a>

A named point in the project's history.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | the name MarkVersion gave it |
| `entry` | `uint64` | 2 | the history entry it names (a place on the undo line, not a project version) |


















### `OpticalFlow` <a id="opticalflow"></a>

Optical flow for speed changes made in the background (docs/speed-spec.md, step 5): each retimed item set to Optical flow plays from a file of its frames once it is made.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `left` | `uint32` | 1 | files still to make (the one being made among them) |
| `made` | `uint32` | 2 | files made since the engine started |
| `held` | `bool` | 3 | the one being made held still while something plays |
| `problem` | `string` | 4 | why the last one that failed failed (it plays the nearest frame); empty if none |



### `PacerStats` <a id="pacerstats"></a>

The pacer, which picks the frame due at each refresh. Counts since the session opened or ResetStats.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `ticks` | `uint64` | 1 | refreshes paced |
| `late_ticks` | `uint64` | 2 | refreshes whose due frame was not ready in time |
| `stale_ticks` | `uint64` | 3 | refreshes that ended with a frame other than the due one on screen |
| `max_drift` | `int64` | 4 | the most frames shown and due were apart |
| `max_tick_us` | `uint64` | 5 | the longest a tick's work took |
| `settles` | `uint64` | 6 | changes of motion reaching the speakers (seeks, speed changes, pauses) |
| `max_settle_us` | `uint64` | 7 | the longest from one to the picture landing on it, within the settle budget |
| `shown_frame` | `int64` | 8 | timeline frame on screen |
| `frames_shown` | `uint64` | 9 | distinct timeline frames composited |
| `max_land_us` | `uint64` | 10 | longest jump-to-picture time, in or out of the settle budget |
| `settle_late_ticks` | `uint64` | 11 | late refreshes forgiven as a jump still landing |
| `max_reverse_wait_us` | `uint64` | 12 | longest hold before a reversal, waiting for its first frames |





### `ParticlesProgress` <a id="particlesprogress"></a>

A particle job, in status.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | its id |
| `kind` | `string` | 2 | "listen" or "bake" |
| `name` | `string` | 3 | the particle clip's name (listen) or the baked clip's (bake) |
| `done` | `int64` | 4 | a bake's frames written |
| `total` | `int64` | 5 | its frames in all |
| `stage` | `string` | 6 | "rendering the sound", "listening", "baking" or "bringing it in" |

### `PassState` <a id="passstate"></a>

A pass (StartPass) as it stands: a background job working over a clip's frames one by one (a tracker), held while a monitor plays.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | StartPass's reply's created |
| `kind` | `string` | 2 | "point", "plane", "constant" (a test) |
| `clip` | `uint64` | 3 | the clip whose frames it works over |
| `track` | `uint64` | 4 | the track annotation it writes |
| `state` | `string` | 5 | "running", "held" (a monitor playing), "done", "stopped", "failed" |
| `done` | `int64` | 6 | frames worked so far |
| `total` | `int64` | 7 | frames it will work |
| `at` | `int64` | 8 | the frame it is on (the file's frame) |
| `note` | `string` | 9 | why it failed, or what came of it |












### `Placed` <a id="placed"></a>

A range of a source to place: media is the key the engine resolves it by, channel which of its video streams or audio channels. props_json is a JSON object of the new item's properties.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | the media's key, "<library>#<media id>" |
| `channel` | `uint32` | 2 | from 0 |
| `source_in` | `int64` | 3 | flicks into the source |
| `dur` | `int64` | 4 | flicks |
| `props_json` | `string` | 5 | empty for none |
| `clip` | `uint64` | 6 | Or one of a clip's tracks ("V1", "A2"), when clip is set: the item plays whatever file and channel the clip says, so relinking the clip moves it. media and channel are then ignored. |
| `clip_track` | `string` | 7 | with clip |



### `PlaybackProblem` <a id="playbackproblem"></a>

An item of the playing sequence that cannot play.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | the item's id |
| `reason` | `string` | 2 | why, in words |







### `PreviewState` <a id="previewstate"></a>

An open preview transaction, which the playing session plays.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `open` | `bool` | 1 | a preview is open |
| `label` | `string` | 2 | its undo label, as BeginTransaction gave it |
| `client` | `uint64` | 3 | the connection that opened it (Ping says a connection's) |
| `steps` | `uint32` | 4 | Edits made in it so far: each one bumps this, so a client drawing it knows to read the timeline again (GetTimeline with preview). |

### `ProjectFile` <a id="projectfile"></a>

A file of a project's media, as GetProjectMedia lists it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | [`MediaInfo`](#mediainfo) | 1 | as ListMedia with as_kept says it |
| `own` | `bool` | 2 | in the project's own library (else in another it uses) |
| `library` | `string` | 3 | the library it is in, by id |
| `sequences` | repeated `string` | 4 | this project's sequences cut from it |
| `bins` | repeated `string` | 5 | this project's bins holding a clip of it |
| `projects` | repeated `string` | 6 | with others: the other projects using it, by name |
| `missing` | `bool` | 7 | the last file check didn't find it |
| `name` | `string` | 8 | the name a clip of it takes: the file it was ingested from (catalog::clip_name) |


### `ProjectLock` <a id="projectlock"></a>

The open project's lock (OpenProject).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `read_only` | `bool` | 1 | Someone else holds it: it is open read-only, every change refused. |
| `machine` | `string` | 2 | who holds it (read_only), or this machine |
| `user` | `string` | 3 | as machine |
| `since` | `int64` | 4 | when they opened it, unix seconds by their clock |
| `stale` | `bool` | 5 | Its engine has stopped (heartbeat unchanged for 2 minutes): OpenProject with take_over opens it for editing. |
| `free` | `bool` | 6 | They have closed it: OpenProject opens it for editing. |





### `PropertySet` <a id="propertyset"></a>

One property of one object, as SetProperty has it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `target` | `uint64` | 1 | any object's id |
| `key` | `string` | 2 | the property's name |
| `value_json` | `string` | 3 | any JSON; ignored with remove |
| `remove` | `bool` | 4 | take it off |
| `path` | repeated `string` | 5 | the member to set inside the property's map; empty: the property itself |


### `ProxyBudget` <a id="proxybudget"></a>

Auto's budget for the session: at the timeline's heaviest moment, the share of each resource playing originals and as auto plays it, against what it may use.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `decode_originals` | `double` | 1 | of the decode threads' time |
| `copy_layer_originals` | `double` | 2 | of a frame interval, the slowest layer's copy to the GPU |
| `copy_total_originals` | `double` | 3 | of a frame interval, all layers' copies |
| `decode` | `double` | 4 | the same three as auto plays it |
| `copy_layer` | `double` | 5 | as copy_layer_originals, as auto plays it |
| `copy_total` | `double` | 6 | as copy_total_originals, as auto plays it |
| `budget_decode` | `double` | 7 | what each may use |
| `budget_copy_layer` | `double` | 8 | the most copy_layer may be |
| `budget_copy_total` | `double` | 9 | the most copy_total may be |
| `copy_mb_s` | `double` | 10 | the copy speed assumed |
| `needed` | repeated `string` | 11 | Proxies auto needs and has not got ("lib#3 half-lb"); they are queued for making. |

### `ProxyMakerStatus` <a id="proxymakerstatus"></a>

The background proxy maker (MakeProxies).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `queued` | repeated `string` | 1 | media keys with kinds, "lib#3 half-lb" |
| `making` | `string` | 2 | media key of the chunk being made, "" if none |
| `making_frame` | `int64` | 3 | the parent frame it starts at |
| `paused` | `bool` | 4 | held still while the picture moves |
| `chunks_made` | `uint64` | 5 | since the engine started |
| `frames_made` | `uint64` | 6 | since the engine started |
| `speed` | `double` | 7 | media seconds made per second |
| `errors` | repeated `string` | 8 | the last 20 failures, "<key>: <why>" |
| `pause_while_playing` | `bool` | 9 | SetProxyMaking's |
| `threads` | `uint32` | 10 | FFmpeg threads (SetProxyMaking) |
| `batch_done` | `uint64` | 11 | This batch, since the queue was last empty: chunks made, of the chunks its clips need (each clip counted as the maker first looks at it, so the total can grow while more is queued, and shrinks as work is canceled); both 0 once nothing is queued. |
| `batch_total` | `uint64` | 12 | The chunks this batch needs in all (batch_done of these made so far). |









### `Rate` <a id="rate"></a>

A frame rate, frames a second as num / den (24000/1001 for 23.976). No command takes one yet: sequences carry their rate as two numbers (AddSequence, SequenceFormat).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `num` | `int64` | 1 | frames |
| `den` | `int64` | 2 | a second's worth, positive |





































### `RenderJob` <a id="renderjob"></a>

A render in the queue (Render).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `id` | `uint64` | 1 | the job, as Render replied |
| `sequence` | `string` | 2 | its name when queued |
| `preset` | `string` | 3 | the render preset's name |
| `path` | `string` | 4 | the file it makes |
| `state` | `string` | 5 | queued, rendering, held (still while the picture moves), done, failed, cancelled |
| `done` | `double` | 6 | 0 to 1 |
| `seconds` | `double` | 7 | rendering so far, held time left out |
| `seconds_left` | `double` | 8 | an estimate, 0 until there is one |
| `note` | `string` | 9 | why it failed, or what to know (a platform limit passed) |
| `timeline` | `bool` | 10 | a timeline render (RenderTimeline), into the render cache |
| `background` | `bool` | 11 | queued by background rendering (preference renders.background), behind every render asked for |




### `RenderStats` <a id="renderstats"></a>

The render thread, which uploads frames, composites and presents. Counts and maxima since ResetStats (frames since the engine started).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `frames` | `uint64` | 1 | render loop iterations (one per vsync with a window) |
| `composites` | `uint64` | 2 | canvases composited |
| `uploads` | `uint64` | 3 | frames put on a layer's textures |
| `upload_bytes` | `uint64` | 4 | their bytes |
| `max_upload_us` | `uint64` | 5 | the longest upload |
| `max_composite_us` | `uint64` | 6 | the longest composite |
| `missed_vsyncs` | `uint64` | 7 | refreshes missed: loop iterations that took more than 1.5 refreshes; on Windows through a viewer, refreshes the screen showed an earlier picture on when a new one was due, and pictures never shown (DXGI's frame statistics; as elsewhere where they can't be read) |
| `max_interval_us` | `uint64` | 8 | longest gap between iterations |
| `display_hz` | `double` | 9 | the refresh rate presenting is paced to, measured |
| `gpu` | `string` | 10 | the GPU's name, driver and API |
| `viewer_stalls` | `uint64` | 11 | times the window stopped taking frames (screen off, hidden) |
| `direct_uploads` | `uint64` | 12 | uploads not staged ahead, copied on the render thread |
| `staged` | `uint64` | 13 | frames copied into staging buffers by the upload thread |
| `max_stage_us` | `uint64` | 14 | longest copy into a staging buffer |
| `upload_waits` | `uint64` | 15 | refreshes that kept the old picture: new frames not staged yet |
| `device_resets` | `uint64` | 16 | times the GPU device was lost and made again (a client's window destroyed under it) |
| `max_gpu_us` | `uint64` | 17 | the longest a frame for a viewer took from its submission to the GPU finishing it (macOS; 0 elsewhere) |
| `late_hand_backs` | `uint64` | 18 | Windows, through a viewer: images handed back more than 1.5 refreshes after the one before, most still shown in time (0 elsewhere) |







### `RollProgress` <a id="rollprogress"></a>

A roll render, in status.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `job` | `uint64` | 1 | its id |
| `name` | `string` | 2 | the movie's name |
| `done` | `int64` | 3 | frames written |
| `total` | `int64` | 4 | frames in all |
| `stage` | `string` | 5 | "rendering" or "bringing it in" |










### `SceneAnswer` <a id="sceneanswer"></a>

Where an overlap with no room where it lands goes (GetScenes, MoveScene).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `item` | `uint64` | 1 | the item the overlap is part of |
| `edge` | `string` | 2 | "in" (its lead-in) or "out" (its run-out) |
| `how` | `string` | 3 | "track" (onto `track`), "over" (over what is there), "straight" (ended at its scene's edge) or "new" (onto a new track) |
| `track` | `uint64` | 4 | with "track": a track of its kind with room (the overlap's "free") |



### `ScopesState` <a id="scopesstate"></a>

The scopes the engine presents (SetScopes).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `windows` | repeated [`ScopeWindow`](#scopewindow) | 1 | the windows presented into, each with its scope |
| `frames` | `uint64` | 2 | samples of the picture drawn since the engine started (not streamed) |
| `max_us` | `uint64` | 3 | the longest one took to work out and draw into every window, microseconds, the first after SetScopes left out (it makes the windows ready); ResetStats clears it (not streamed) |
| `window_lost` | `string` | 4 | a window that went away or could not be presented into, and why |

### `ScopeWindow` <a id="scopewindow"></a>

One scope's window.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `window` | `uint32` | 1 | the client's X11 window id |
| `kind` | `string` | 2 | "waveform" (luma, -10% to 110%, lines at 0, 25, 50, 75 and 100%), "parade" (R, G, B side by side, the same scale), "vectorscope" (Rec. 709 Cb across, Cr up, the 75% and 100% targets, the skin-tone line) or "histogram" (R, G, B over 0 to 100%, square-root heights, lines at each quarter) |

### `Screen` <a id="screen"></a>

A screen attached to this machine.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | as SetViewer screen names it |
| `width` | `uint32` | 2 | pixels |
| `height` | `uint32` | 3 | pixels |
| `refresh_hz` | `double` | 4 | as the screen reports it; RenderStats display_hz is measured |












### `SequenceFormat` <a id="sequenceformat"></a>

What to set of a sequence's format; a field left out is left as it is.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `width` | optional `uint32` | 1 | Even, 2 to 16384 pixels a side. A sequence without one shows at the size its monitor's OpenSession asked for. |
| `height` | optional `uint32` | 2 | with width |
| `rate_num` | optional `int64` | 3 | Changed only while the sequence is empty (its items are on its frame grid). |
| `rate_den` | optional `int64` | 4 | with rate_num |
| `aspect_num` | optional `int64` | 5 | A pixel's width over its height; 1:1 is square. Kept, not yet shown. |
| `aspect_den` | optional `int64` | 6 | with aspect_num |
| `fit` | optional `string` | 7 | "fit", "fill" or "1:1": how media of another size is placed, unless its track or the item says otherwise (the "editbrain.fit" property on either). |
| `color` | optional `string` | 8 | "rec709", "rec2100-pq" or "rec2100-hlg": the color the sequence is composited and delivered in. The last two are HDR: its footage keeps its range, ordinary footage sits at 203 nits, the monitors show it tone mapped, and renders that hold 10 bits are tagged for HDR. |












































































































### `ShuttleCap` <a id="shuttlecap"></a>

A shuttle cap: at most so many pictures a second when a layer is so tall.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `min_height` | `uint32` | 1 | applies when a layer's original is at least this tall |
| `pictures_per_second` | `uint32` | 2 | shown at most, at any speed |























### `StorageDestination` <a id="storagedestination"></a>

One row of the storage table.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `location` | `string` | 1 | a media location's name (SetMediaLocation) |
| `keep_free_gb` | `double` | 2 | gigabytes ingest leaves free on its drive |




### `StoryboardClip` <a id="storyboardclip"></a>

One clip of a Storyboard.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the clip's id |
| `source_in` | optional `int64` | 2 | flicks; unset: its mark in, else its start |
| `source_out` | optional `int64` | 3 | flicks; unset: its mark out, else its end |

### `SubMaster` <a id="submaster"></a>

A sub-master: a stretch of some of a sequence's tracks rendered to one clip, in the project's library (DNxHR HQX at the sequence's size, with the stereo mix of the sound tracks taken, if any), its clip put in the bin "Sub-masters". With in_cut it is also cut in on a new picture track above, over the stretch it was made of, which is left as it is under it: one undo step, "sub-master <name>". Its item's "editbrain.sub_master" says what it was made of ({"name", "from", "to" (flicks), "tracks", "made_of"}), and GetSubMasters whether that has changed since. Render's preset, path and bin are not used; from and to are needed (else the sequence's marks).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `name` | `string` | 1 | its clip's name; empty for "<sequence> sub-master" |
| `in_cut` | `bool` | 2 | cut in on a new picture track above; else its clip in the bin only |
| `again` | `uint64` | 3 | a sub-master's item to make again: its own stretch and tracks as they are now, the item playing the new clip once it is made |






















### `Thumbnail` <a id="thumbnail"></a>

One clip's small frame.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `clip` | `uint64` | 1 | the clip asked for |
| `at` | `int64` | 2 | flicks into the clip, as used |
| `width` | `uint32` | 3 | pixels; 0 when there is none |
| `height` | `uint32` | 4 | in proportion to width |
| `rgb` | `bytes` | 5 | 8-bit RGB, row after row |
| `pending` | `bool` | 6 | being made: ask again |
| `error` | `string` | 7 | why there is none (no picture, media offline) |


### `Time` <a id="time"></a>

Exact time in seconds as a fraction. den > 0.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `num` | `int64` | 1 | seconds times den |
| `den` | `int64` | 2 | positive |

### `TimelineLimit` <a id="timelinelimit"></a>

Where playback is held by the timeline's ends.

| Value | # | Meaning |
| --- | --- | --- |
| `TIMELINE_LIMIT_NONE` | 0 | free |
| `TIMELINE_LIMIT_START` | 1 | held at frame 0 |
| `TIMELINE_LIMIT_END` | 2 | held at the end (end_frame) |









### `TrackKind` <a id="trackkind"></a>

What a track holds.

| Value | # | Meaning |
| --- | --- | --- |
| `TRACK_KIND_UNSPECIFIED` | 0 | refused |
| `TRACK_KIND_VIDEO` | 1 | picture |
| `TRACK_KIND_AUDIO` | 2 | sound, one channel (mono tracks with channel roles) |
| `TRACK_KIND_CAPTION` | 3 | captions or subtitles: cued text (docs/compositing-audio-spec.md) |

### `TrackMeter` <a id="trackmeter"></a>

One track's meter in Meters.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the sequence track (0 for a clip's own sound on the source monitor) |
| `peak` | `float` | 2 | its highest level since the last GetMeters, the louder side |



### `TranscribeJob` <a id="transcribejob"></a>

One transcription asked for (Transcribe), as status lists it.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `key` | `string` | 1 | the media key, "<library id>#<media id>" |
| `state` | `string` | 2 | queued, running, done, failed, cancelled |
| `note` | `string` | 3 | why it failed |
| `progress` | `double` | 4 | how far it has got while running, 0 to 1 (1 once done) |
| `seconds_left` | `double` | 5 | the time it should take yet, at its speed so far (0 if not known) |
| `words` | `int64` | 6 | the words heard, once done (0: no speech) |
| `seconds` | `double` | 7 | the time it took, once finished |
| `speakers_only` | `bool` | 8 | only finding who speaks (Transcribe with speakers): the words kept |
| `speakers` | `int32` | 9 | the voices found, once done |
| `stage` | `string` | 10 | what it is doing while running: "reading its sound", "loading whisper", "hearing the words", "placing the words", "finding who speaks" |










### `TrimPoint` <a id="trimpoint"></a>

An edit point: on `track`, at `at` (where one item or filler ends and the next begins).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `track` | `uint64` | 1 | the track's id |
| `at` | `int64` | 2 | flicks, sequence time |
| `side` | [`TrimSide`](#trimside) | 3 | required |

### `TrimSide` <a id="trimside"></a>

Trims, slips and slides: through the sync rules like the other edits (see EditRules), and checked against the media, so nothing is trimmed past the end of what it plays. `by` is flicks, later if positive; on a video track a whole number of frames.

| Value | # | Meaning |
| --- | --- | --- |
| `TRIM_SIDE_UNSPECIFIED` | 0 | refused: a trim point needs a side |
| `TRIM_SIDE_OUT` | 1 | The outgoing side (A side): what plays before the point gets longer by `by`, and everything after moves with it. |
| `TRIM_SIDE_IN` | 2 | The incoming side (B side): what plays after the point starts `by` later in its source, and everything after moves with it. |
| `TRIM_SIDE_BOTH` | 3 | Both sides, a roll: the point moves and nothing else does. |







### `VideoLayer` <a id="videolayer"></a>

A whole clip on a layer of a session of layers.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `library` | `string` | 1 | the library, by id or folder |
| `media_id` | `int64` | 2 | id in that library's catalog |
| `at_frame` | `int64` | 3 | timeline frame of the clip's first frame |
| `fit` | [`Fit`](#fit) | 4 | unspecified: fit |


### `ViewerStatus` <a id="viewerstatus"></a>

A monitor's window.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `open` | `bool` | 1 | a window is being presented into, the engine's own or a client's |
| `width` | `uint32` | 2 | its size, pixels |
| `height` | `uint32` | 3 | as width |
| `window` | `uint64` | 4 | the client's window presented into, 0 for the engine's own |
| `full_screen` | `bool` | 5 | the engine's own window is full screen |
| `screen` | `string` | 6 | the screen the engine's own window is on |
| `window_lost` | `string` | 7 | the client's window went away, and how it was found |
| `screens` | repeated [`Screen`](#screen) | 8 | the screens there are |
| `display_hz` | `double` | 9 | the refresh its picture is paced to, measured; to the nearest Hz on the state stream |
| `shared` | `bool` | 10 | shown through a viewer in the client's process (shared images), not a swapchain of the engine's |
| `viewer_socket` | `string` | 11 | where a client's viewer asks for a monitor's picture (crate frameshare) |
| `shared_sync` | `bool` | 12 | shared: each frame handed over with a semaphore the viewer waits on (the image released as the standard asks); false where the viewer's GL or this GPU can't |






### `Waveforms` <a id="waveforms"></a>

Waveforms made in the background (MakeWaveforms).

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `left` | `uint32` | 1 | files still to make (the one being made among them) |
| `made` | `uint32` | 2 | files made since the engine started |
| `held` | `bool` | 3 | waiting while something plays |
| `problem` | `string` | 4 | why the last one that failed failed; empty if none |

### `WordFix` <a id="wordfix"></a>

One word's fix (FixWords). The fields given are made; `restore` and `keep` are fixes by what the word is now.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | the media key, "<library>#<media id>" |
| `index` | `int32` | 2 | the word, numbered in its transcript (GetWords' "index") |
| `text` | optional `string` | 3 | typed over: what is said (it may be several words); empty: as the transcriber heard it |
| `removed` | optional `bool` | 4 | taken out (it keeps its place; nothing reads it as said), or not |
| `suspect` | optional `string` | 5 | why it is likely not speech; empty: it is not suspect |
| `speaker` | optional `int32` | 6 | who speaks it, numbered among the transcript's speakers; negative: no one |
| `restore` | `bool` | 7 | back as the transcriber heard it: not taken out, not typed over, not suspect |
| `keep` | `bool` | 8 | speech after all: no longer suspect, if it was |


### `WordRef` <a id="wordref"></a>

A word of a transcript.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `media` | `string` | 1 | the media key |
| `index` | `int32` | 2 | the word, numbered in its transcript |


### `Working` <a id="working"></a>

An engine with the project open.

| Field | Type | # | Meaning |
| --- | --- | --- | --- |
| `machine` | `string` | 1 | its machine's name |
| `user` | `string` | 2 | who is at it |
| `machine_id` | `string` | 3 | its machine's id (FreeProjectLock) |
| `pid` | `uint32` | 4 | its process (FreeProjectLock) |
| `since` | `int64` | 5 | when it opened the project, unix seconds by its clock |
| `stale` | `bool` | 6 | it has stopped: FreeProjectLock frees what it held |
| `me` | `bool` | 7 | this engine |

### `WorkingSpace` <a id="workingspace"></a>

The compositor's float format, which every layer is converted into.

| Value | # | Meaning |
| --- | --- | --- |
| `WORKING_SPACE_UNSPECIFIED` | 0 | the saved default |
| `HALF` | 1 | RGBA 16-bit float: exact up to 10-bit sources |
| `FULL` | 2 | RGBA 32-bit float: exact for 12-bit sources |
