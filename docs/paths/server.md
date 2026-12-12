# joe as a server

A program using joe over HTTP: a video editor, alfred, through the media API;
voice tools, vox and qmcp, through the voice routes; scripts through the
library's; and a family's hub through the family routes. joe has no
authentication -- what it serves, it serves to anything
that reaches its port -- so each part is a setting, and
[security.md](../security.md) says what each one exposes.
[api.md](../api.md) and [media.md](../media.md) have every route and field.

This lane's checks are Python tests, run with the suite:

```bash
uv run pytest tests/
```

## 1. Start joe as a server

1. `uv run joe backend` serves the media API alone, listening on `127.0.0.1`,
   and says as it starts that it has no authentication and what is on.
   `--allow` names what else to serve -- `library`, `microphone`,
   `transcripts`, `family`, `media`, or `all` -- as do the settings
   `JOE_ALLOW_<NAME>=1`. A name that is no capability starts nothing, and a
   setting joe cannot read stops it.

   - test: tests/test_cli_access.py::test_each_allow_turns_its_capability_on_for_the_api
   - test: tests/test_cli_access.py::test_allow_all_turns_every_one_on
   - test: tests/test_cli_access.py::test_a_name_that_is_no_capability_starts_nothing
   - test: tests/test_access.py::test_the_banner_says_there_is_no_authentication_and_what_is_on
   - test: tests/test_access.py::test_the_server_will_not_start_on_a_setting_it_cannot_read

2. `GET /api/health` says which capabilities are on. A route whose capability
   is off answers `403`, naming the setting that turns it on, before it does
   anything it was asked. The vocabulary is always served, and the media API
   unless `JOE_ALLOW_MEDIA=0` turns it off.

   - test: tests/test_access.py::test_the_health_check_says_which_capabilities_are_on
   - test: tests/test_access.py::test_a_fresh_joe_serves_the_media_api_and_nothing_else
   - test: tests/test_access.py::test_a_capability_that_is_off_answers_403_naming_its_setting
   - test: tests/test_access.py::test_a_refusal_comes_before_anything_the_route_was_asked
   - test: tests/test_access.py::test_every_route_belongs_to_the_capability_this_table_says
   - test: tests/test_access.py::test_the_vocabulary_is_always_served

3. joe's page is at `/joe/` on the same port, and `/` leads there: what a
   program that links to joe opens. `joe backend` builds the page when it is
   out of date; where npm's packages are not installed, the page says which
   commands build it.

   - test: tests/test_page.py::test_joe_s_address_leads_to_its_page
   - test: tests/test_page.py::test_the_page_and_its_parts_are_served
   - test: tests/test_page.py::test_a_page_not_built_says_how_to_build_it_and_is_served_once_it_is
   - test: tests/test_cli_access.py::test_the_backend_builds_a_page_that_is_missing_or_older_than_its_source

## 2. Caption and analyse a video for an editor

What joe hears in a clip, for alfred: the words with their times, for captions,
and its beats, loudness, silences and waveform, for cutting.

1. Put ffmpeg on `PATH`, or name it in `JOE_FFMPEG`. Start the API alone on a
   port alfred does not use -- alfred has 8000 -- and check that joe answers
   there:

   ```powershell
   uv run uvicorn api:app --port 8010
   curl http://localhost:8010/openapi.json   # "title": "Joe API"
   ```

   - test: tests/test_media_api.py::test_no_ffmpeg_is_503_and_says_how_to_name_one

2. Upload the clip, and ask about it from then on by the answer's `media_id`:

   ```bash
   curl -X POST http://localhost:8010/api/media \
     -H "Content-Type: video/mp4" --data-binary @clip.mp4
   # {"media_id": "323be26e5105eb0a57ca72d44566409b", "duration": 2.005,
   #  "sample_rate": 48000, "channels": 1, "has_audio": true}
   ```

   A clip with no sound track is refused with a `422`, not kept, and one over the
   size cap (`JOE_MEDIA_MAX_BYTES`) with a `413` as it arrives.

   - test: tests/test_media_api.py::test_every_audio_and_video_type_is_taken_and_its_sound_kept_three_ways
   - test: tests/test_media_api.py::test_a_video_with_no_sound_track_is_422
   - test: tests/test_media_api.py::test_a_body_larger_than_the_cap_is_413_while_it_arrives

3. Ask for the words with their times, and for what the sound does. Every time
   in the answers is a time in the clip.

   ```bash
   curl -X POST "http://localhost:8010/api/media/323be26e5105eb0a57ca72d44566409b/transcribe"
   curl -X POST "http://localhost:8010/api/media/323be26e5105eb0a57ca72d44566409b/analyze?features=beats,loudness,silence"
   ```

   - test: tests/test_media_transcribe.py::test_a_transcript_has_segment_and_word_times_in_v1_s_shape
   - test: tests/test_media_api.py::test_an_analysis_answers_every_feature_in_v1_s_shape
   - test: tests/test_media_api.py::test_only_the_features_asked_for_are_answered
   - test: tests/test_media_api.py::test_a_track_that_starts_late_is_kept_on_the_media_s_own_time

4. Delete it when done, or leave it: an upload goes an hour after its last use
   (`JOE_MEDIA_TTL`).

   ```bash
   curl -X DELETE http://localhost:8010/api/media/323be26e5105eb0a57ca72d44566409b
   ```

   - test: tests/test_media_api.py::test_delete_removes_the_upload_and_its_files
   - test: tests/test_media_api.py::test_an_upload_expires_an_hour_after_its_last_use_and_is_swept

## 3. Put a recording in the library and run the pipeline

Needs `--allow library` (`JOE_ALLOW_LIBRARY=1`).

```bash
curl -X POST http://localhost:8000/api/audio/upload \
  -H "Content-Type: audio/wav" --data-binary @my_recording.wav
# {"filename": "capture_20240101_120000_000000.wav"}
curl -X POST http://localhost:8000/api/run/capture_20240101_120000_000000.wav
curl http://localhost:8000/api/results/latest
```

No test reads `GET /api/results/latest`.

- test: tests/test_audio_upload.py::test_an_upload_enters_the_library_whole
- test: tests/test_api.py::test_run_on_file_runs_pipeline_for_file_inside_audio_dir

- test: tests/test_audio_upload.py::test_a_type_joe_does_not_take_is_refused_before_its_length
- test: tests/test_audio_upload.py::test_a_declared_length_over_the_cap_is_refused_before_a_byte_is_read
- test: tests/test_api.py::test_run_on_file_rejects_non_bare_names
- test: tests/test_access.py::test_nothing_is_written_to_the_library_while_it_is_off

## 4. Hear and transcribe for a voice tool

1. `POST /api/voice/listen` records a take from joe's microphone and answers
   what was heard (`microphone`). With no microphone it answers `503`. A hint
   is handed to the transcriber, within its bound, and what the microphone
   reports is published to the conversation stream.

   - test: tests/test_api_voice.py::test_voice_listen_refuses_a_hint_longer_than_its_bound
   - test: tests/test_api_voice.py::test_voice_listen_returns_503_when_no_microphone
   - test: tests/test_api_voice.py::test_voice_listen_hands_the_hint_to_the_transcriber
   - test: tests/test_conversation.py::test_the_listen_route_publishes_what_the_microphone_reports

2. `POST /api/voice/transcribe?filename=` transcribes a file already in joe's
   folders by its name (`library`), looking in `Data/Voice/` before
   `Data/Audio/`: `vox loop` writes `said.wav` and `echo.wav` to `Data/Voice/`
   and asks for them by name. No test calls the route itself; these check the
   look-up it makes.

   - test: tests/test_api.py::test_a_name_in_both_folders_is_the_voice_folders
   - test: tests/test_api.py::test_resolve_audio_path_rejects_non_bare_names

3. A conversation run by another program posts its states to
   `POST /api/voice/conversation` (`microphone`), and the page reads them from
   `GET /api/voice/conversation` (`transcripts`), a stream that resumes after
   the last event a reader saw. What was said and heard is kept, and
   `GET /api/voice/history` serves it; a take's recording is served by its id,
   from joe's own voice folder only.

   - test: tests/test_conversation.py::test_the_dialog_posts_its_own_states
   - test: tests/test_conversation.py::test_the_stream_resumes_after_the_last_event_the_client_saw
   - test: tests/test_history.py::test_a_sentence_said_is_written_from_the_conversation_route
   - test: tests/test_take_audio.py::test_a_recording_outside_joe_s_voice_folder_is_never_served

## 5. Take a hub's cue, as a member of a family

Needs `--allow family` (`JOE_ALLOW_FAMILY=1`). joe keeps the family contract,
`family/1`, which hearth publishes; [api.md](../api.md#the-performing-family)
has each route.

1. `GET /family/identity` says what this joe is: its member name and family,
   the contract it keeps and the version of the contract's cases its suite
   replays, its verb, `take`, and the running instance, which is new each time
   the API starts.

   - test: tests/test_family.py::test_the_identity_says_what_joe_is_and_which_contract_it_keeps
   - test: tests/test_family.py::test_a_joe_started_again_is_another_instance

2. `POST /family/cue` with a cue and a `take` of note names is answered `202`
   at once, busy, naming the instance that took it. joe synthesizes the notes
   into `Data/Audio/` and runs the pipeline on that recording after the
   answer, one take at a time. Anything joe does not understand is `422` and
   changes nothing, the record of the last cue included.

   - test: tests/test_family.py::test_a_take_is_accepted_at_once_and_reported_when_the_pipeline_is_done
   - test: tests/test_family.py::test_each_answer_to_a_cue_names_the_instance_the_identity_names
   - test: tests/test_family.py::test_takes_run_in_turn_and_the_latest_is_the_last
   - test: tests/test_family.py::test_what_joe_does_not_understand_is_422_and_changes_nothing
   - test: tests/test_family.py::test_a_cue_joe_fails_taking_is_500_in_the_contract_s_shape_and_changes_nothing

3. `GET /family/state` says the last cue taken, the newest take the pipeline
   finished, by its file and the note events found in it, whether a take is
   waiting or running, and the last take's failure if it failed.
   `GET /family/events` sends the same as it changes: at once, when a cue is
   taken, and when its take ends. A follower that falls behind is sent the
   newest state, and a quiet stream is kept open.

   - test: tests/test_family.py::test_state_before_any_cue_names_joe_and_nothing_else
   - test: tests/test_family.py::test_a_pipeline_that_fails_is_reported_and_keeps_the_last_good_take
   - test: tests/test_family.py::test_a_cue_reaches_a_follower_and_so_does_its_take_finishing
   - test: tests/test_family.py::test_a_follower_behind_is_sent_the_newest_state_not_a_backlog
   - test: tests/test_family.py::test_a_quiet_stream_is_kept_open_by_a_comment
   - test: tests/test_family.py::test_a_cue_s_take_runs_through_the_real_pipeline_and_is_reported

4. `hearth check <url> --action '{"take": {"notes": ["C4"], "seconds_per_note": 0.25}}'`,
   from a checkout of hearth, is the contract's own test of a joe that is up.
   joe's suite replays the same cases over a real socket.

   - test: tests/test_family_conformance.py::test_joe_passes_every_member_case_of_the_pinned_vector_set

## 6. Put a recording beside what joe hears in it

A person does this on [Leo](https://github.com/quaternionmedia/leo)'s Scores page, and
Leo does it here; Leo's README says how to start the two. joe needs `--allow library`,
and `JOE_ALLOWED_ORIGINS` naming Leo's page; [api.md](../api.md#get-apipieces) has each
route.

1. On the page's **Add**, drop recordings, with their scores in MusicXML or
   MIDI or without, and press **Have joe listen**. Each recording is a piece
   from then on, and joe listens to them in the order they came, one at a
   time unless `JOE_PIECES_AT_ONCE` says more.

   - test: tests/test_pieces.py::test_a_recording_becomes_a_piece
   - test: tests/test_pieces.py::test_a_recording_is_of_a_kind_joe_takes
   - test: tests/test_pieces.py::test_a_piece_is_given_a_score_in_place_of_any_it_has
   - test: tests/test_pieces.py::test_pieces_run_one_at_a_time_in_the_order_asked

2. While joe listens, the page says what it is doing and draws the notes it
   has so far, as a piano roll that fills in: first those of what it has
   heard, then all of them, coloured by who plays, on the bars it counts.

   - test: tests/test_transcription.py::test_what_is_heard_so_far_is_told_and_changes_nothing
   - test: tests/test_pieces.py::test_a_run_says_what_it_has_as_it_goes
   - test: tests/test_pieces.py::test_what_joe_has_so_far_is_said_only_while_it_listens
   - test: tests/test_pieces.py::test_a_run_that_fails_leaves_nothing_said_of_how_far_it_got

3. When joe has listened, some twenty seconds for each minute of music, the
   recording and joe's `.mid` of it are there to hear, and the sheet music of
   both to read; with a score, joe's notes are marked against it. joe works
   out by itself how fast it is played, in what key, and whether with its
   repeats. The same files come to the same each time.

   - test: tests/test_pieces.py::test_a_piece_comes_to_its_sound_and_its_sheet_music_and_how_right_joe_is
   - test: tests/test_pieces.py::test_a_piece_with_no_score_is_heard_and_not_judged
   - test: tests/test_pieces.py::test_a_piece_comes_to_the_same_each_time
   - test: tests/test_lineup.py::test_a_score_is_lined_up_however_fast_it_is_played
   - test: tests/test_pieces.py::test_what_went_wrong_is_said_until_it_is_run_again

4. Say who plays it, or how much of it to listen to, and **Listen again**; or
   give it another score, or **Remove** it.

   - test: tests/test_pieces.py::test_a_run_is_as_it_was_asked
   - test: tests/test_pieces.py::test_a_piece_said_to_be_played_by_someone_is
   - test: tests/test_pieces.py::test_a_piece_is_let_alone_while_it_runs
   - test: tests/test_pieces.py::test_a_piece_that_was_added_can_be_removed_and_no_other

5. However many pieces there are, and however many people look at them, the
   list stays quick: it is said again only when it has changed, and leaves
   out each piece's bars, which the piece's own route has. Several pieces may
   run at once, and those asked for are run though joe stops and starts
   again in between.

   - test: tests/test_pieces.py::test_the_list_is_said_again_only_when_it_has_changed
   - test: tests/test_pieces.py::test_the_list_leaves_out_each_bar_which_the_piece_itself_has
   - test: tests/test_pieces.py::test_a_piece_is_read_again_only_when_it_has_changed
   - test: tests/test_pieces.py::test_the_folder_is_looked_at_once_a_second_however_many_ask
   - test: tests/test_pieces.py::test_so_many_run_at_once_as_is_said
   - test: tests/test_pieces.py::test_what_was_asked_for_is_run_when_joe_starts_again
   - test: tests/test_pieces.py::test_no_piece_is_added_when_the_disk_is_nearly_full
