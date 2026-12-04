# Listening to the workshop

A person with joe beside apothecary, the family's hub, which drives a 3D
printer and a CNC router. While a job runs there, joe takes the workshop's
audio, measures it with what it already has, and tells the hub what it heard,
as observations. joe **drives nothing**: it sends no command to any machine,
the family verbs stay `take` alone, and what it posts says what was heard --
never what it means. [security.md](../security.md) says what turning it on
exposes; [api.md](../api.md#listening-to-the-workshop) has the routes.

This lane's checks are Python tests, and one spec for the window:

```bash
uv run pytest tests/test_workshop.py tests/test_listener.py tests/test_workshop_settings.py tests/test_access.py
npx playwright test --grep @workshop
```

## 0. Choose what joe listens with, on its page

A person sets the listener up in the **Workshop** window, as they would any
program: no setting is typed into a shell. What they choose is kept under
`Data/`, which is ignored, and wins over the environment's settings, which are
what a joe started with no page uses. The capabilities are the exception: the
`workshop` and `microphone` capabilities are turned on where joe is started, and
no page of joe's can turn them on, for whatever reaches joe's port could then
turn on the microphone.

1. **The machine.** The window lists the machines the hub's jobs name, and a
   person picks the one the microphone is at; that machine's jobs are heard, and
   a job on another is counted and not heard, as a microphone by the printer does
   not hear the router. "Every machine on the hub" hears them all.

   - test: tests/test_workshop_settings.py::test_the_machines_are_those_the_hub_s_jobs_name_each_once
   - test: tests/test_workshop_settings.py::test_a_job_is_at_the_machine_by_its_node_then_its_board_then_its_port
   - test: tests/test_workshop_settings.py::test_the_microphone_hears_only_the_machine_it_is_at

2. **The microphone.** The window lists joe's inputs, and **Test** records a
   second from the one picked and says how loud it was, keeping nothing; a person
   runs a fan or taps the printer and watches the level move. The chosen input is
   found by its name each window, as inputs are renumbered when one is plugged in
   or out, and by its name without ALSA's card number, which moves; one that is
   not plugged in is said, by the listener and by **Test**, and no other input is
   opened in its place -- which would be another room's sound, or a camera's.

   The audio backend lists the inputs once, as joe starts. A chosen input not
   among them has them listed again, so a microphone plugged in after joe started
   is heard; one pulled out is said as not plugged in; and ↻ beside the
   microphone lists them again on the page. Listing again ends every stream the
   backend has open, so it waits for none: it is not done while any of joe's is
   open, nor oftener than every ten seconds for a missing or failing microphone,
   and a start that fails is tried again at the next. Listing again renumbers the
   inputs, so the window finds its microphone by name as it opens. A test of the
   level and the listener's window take turns.

   - test: tests/test_workshop_settings.py::test_a_chosen_microphone_that_is_not_plugged_in_is_said_and_no_other_is_opened
   - test: tests/test_workshop_settings.py::test_a_microphone_plugged_in_after_joe_started_is_heard_once_the_inputs_are_listed_again
   - test: tests/test_workshop_settings.py::test_a_microphone_pulled_out_is_said_as_not_plugged_in
   - test: tests/test_workshop_settings.py::test_an_alsa_card_that_moved_number_is_the_same_microphone
   - test: tests/test_workshop_settings.py::test_the_inputs_are_not_listed_again_while_a_stream_of_joe_s_is_open
   - test: tests/test_workshop_settings.py::test_every_function_that_opens_a_stream_holds_the_backend
   - test: tests/test_workshop_settings.py::test_a_level_test_and_the_listener_take_turns_with_the_microphone
   - test: tests/test_workshop_settings.py::test_a_microphone_is_found_by_its_name_when_its_window_opens
   - test: tests/test_workshop_settings.py::test_a_failed_start_of_portaudio_is_recovered_at_the_next_listing
   - test: tests/test_workshop_settings.py::test_a_microphone_that_will_not_open_has_the_inputs_listed_again_no_oftener_than_the_list_is

3. **The window, the hub, and listening whenever joe starts** are kept the same
   way, and `null` takes a choice back: on the page, emptying the window or the
   hub. A value that cannot be kept is said and
   nothing is written; a kept file that does not read is a problem, never read
   as fewer, and the next choice kept sets it aside. A kept value that no longer
   holds -- a hub whose name was taken out of `JOE_WORKSHOP_HOSTS` -- is said,
   and every other is shown and kept as it was. A listener kept to start with
   joe on settings it cannot read says why on the page, and joe starts. A listener that runs takes a new choice at its next window and keeps
   each job's course -- its windows, baseline, stages and what was told -- so a
   change is never a second first window. Another microphone begins each job's
   stage and baseline again, as it does not hear as the last did -- from the first
   window it records, a window being recorded as it changes staying the old one's;
   another hub is a listener of its own.

   - test: tests/test_workshop_settings.py::test_what_the_page_keeps_wins_over_the_environment_and_null_takes_it_back
   - test: tests/test_workshop_settings.py::test_a_choice_that_cannot_be_kept_is_said_and_nothing_is_written
   - test: tests/test_workshop_settings.py::test_a_kept_file_that_does_not_read_is_a_problem_and_never_read_as_fewer
   - test: tests/test_workshop_settings.py::test_keeping_a_choice_over_a_kept_file_that_does_not_read_sets_that_file_aside
   - test: tests/test_workshop_settings.py::test_a_kept_value_that_no_longer_holds_is_said_and_every_other_is_still_shown_and_kept
   - test: tests/test_workshop_settings.py::test_kept_files_that_cannot_be_read_are_said_on_the_page_and_joe_still_starts
   - test: tests/test_workshop_settings.py::test_a_listener_kept_to_start_with_joe_on_a_setting_it_cannot_read_says_why_and_joe_starts
   - test: tests/test_workshop_settings.py::test_the_settings_route_keeps_a_choice_and_says_where_each_came_from
   - test: tests/test_workshop_settings.py::test_a_listener_that_runs_takes_a_change_at_its_next_window_and_keeps_the_job_s_course
   - test: tests/test_listener.py::test_a_window_recorded_as_the_microphone_changes_is_the_old_microphone_s
   - spec: the Workshop window keeps the machine, the microphone and the token as a person chooses them

4. **The hub's token for joe**, pasted from the hub's page where it was shown
   once, is kept readable by this account alone and never answered back: the
   window says only whether one is kept. A listener that runs sends it from its
   next post, and posting that the hub's `401` stopped begins again. It is kept
   with the hub it was kept for and sent to that hub alone: a hub moved to
   another port on this machine is sent none, and the window says the token is
   for the other.

   - test: tests/test_workshop_settings.py::test_the_token_is_kept_for_this_account_alone_and_never_answered_back
   - test: tests/test_workshop_settings.py::test_a_kept_token_goes_to_the_hub_it_was_kept_for_and_to_no_other

## 1. Turn it on, and point joe at the hub

1. The capability is `workshop`, off in a fresh joe like the rest:
   `uv run joe backend --allow workshop`, or `JOE_ALLOW_WORKSHOP=1`. Its routes
   answer `403` naming that setting until then.

   - test: tests/test_access.py::test_a_capability_that_is_off_answers_403_naming_its_setting
   - test: tests/test_access.py::test_every_route_belongs_to_the_capability_this_table_says

2. The hub is where apothecary is: `http://127.0.0.1:6283` unless
   `JOE_WORKSHOP_HUB` (or `--hub`) says another. joe's host rules are about who
   may ask joe, and say nothing of whom joe asks, so this one has its own: the
   hub is on this machine's loopback, and a name beyond it must be listed in
   `JOE_WORKSHOP_HOSTS` before joe will call it. A hub address joe cannot
   read, a source it does not know, or a window it cannot use stops joe
   starting, as any setting it cannot read does.

   - test: tests/test_workshop.py::test_the_hub_is_this_machine_s_unless_its_name_is_listed
   - test: tests/test_listener.py::test_a_workshop_setting_joe_cannot_read_stops_it_starting

3. The sound is joe's microphone (`JOE_WORKSHOP_SOURCE=microphone`, the
   default), or a recording played through as if live
   (`JOE_WORKSHOP_SOURCE=file` and `JOE_WORKSHOP_FILE=`). The microphone is its
   own capability and stays off until `JOE_ALLOW_MICROPHONE=1`: with it off, the
   listener says so in its state, plainly, and listens to nothing. A recording
   played through is played through whatever input is chosen on the page.

   - test: tests/test_listener.py::test_a_microphone_that_is_off_is_said_and_never_listened_through
   - test: tests/test_listener.py::test_a_recording_played_through_is_kept_when_an_input_is_chosen
   - test: tests/test_workshop.py::test_a_recording_is_played_through_in_windows_and_looped

4. A hub that asks a member for its secret is given it: the token kept on the
   page for this hub (step 0.4), else `JOE_WORKSHOP_TOKEN` when the hub is
   `JOE_WORKSHOP_HUB`'s, is sent with every post as
   `Authorization: Bearer` when one is set. It is never logged and never in the state or the
   page, and a value that cannot be a header is a setting joe cannot read.

   - test: tests/test_listener.py::test_a_token_is_sent_when_set_and_never_shown

5. `POST /api/workshop/start` starts the listener (`JOE_WORKSHOP_START=1`
   starts it with the API); `POST /api/workshop/stop` stops it, and it stops
   with the API.

   - test: tests/test_listener.py::test_the_listener_stops_cleanly

   A stop ends the window being recorded within a tenth of a second, each window
   being a stream of its own, and the hub's stream at once; nothing is told the
   hub once a stop is asked, and a window that outlasts it is dropped. Starting,
   stopping and changing the listener take one turn at a time, away from the
   routes' event loop: two listeners never run side by side, and a change waits
   for no window while joe's other answers wait for it.

   - test: tests/test_listener.py::test_a_microphone_window_ends_within_a_tenth_of_a_second_of_a_stop
   - test: tests/test_listener.py::test_a_listener_stopped_while_a_window_is_taken_drops_it_and_tells_the_hub_nothing
   - test: tests/test_listener.py::test_a_window_that_outlasts_a_stop_is_dropped_and_its_thread_ends_cleanly
   - test: tests/test_workshop.py::test_a_stream_waiting_for_the_hub_s_next_line_ends_at_once_when_closed
   - test: tests/test_workshop_settings.py::test_changing_a_setting_while_listening_holds_up_none_of_joe_s_other_answers
   - test: tests/test_workshop_settings.py::test_starts_and_changes_that_overlap_leave_one_listener_running

## 2. A job starts on the hub

1. joe reads the hub's `jobs` surface once, then follows `GET
   /surfaces/events?names=jobs`: the stream's ids, events and comments are
   read as the hub sends them, and the jobs folded into which are running, on
   which machine, since when.

   - test: tests/test_workshop.py::test_the_stream_is_read_as_events_ids_and_comments
   - test: tests/test_workshop.py::test_the_jobs_are_folded_into_which_run_on_which_machine_since_when

2. A reader that fell behind (`missed`) reads the jobs again, and a stream
   that drops is followed again with the last id it saw, after a wait that
   doubles to half a minute. A hub that is not there is a line in joe's state,
   not an error.

   - test: tests/test_listener.py::test_a_missed_event_has_the_jobs_read_again
   - test: tests/test_listener.py::test_a_stream_that_drops_is_followed_again_from_its_last_id

3. When the hub says a job's stage changed (`heating`, `printing`, ...), the
   stream's change is used: the stage is in the state and in each observation,
   and a job's baseline begins again with each stage, for a stage sounds like
   itself. A hub that says no stages is read as before, and `/surfaces/jobs`
   is still read again on connecting and after a `missed`.

   - test: tests/test_listener.py::test_a_stage_change_on_the_stream_is_folded_and_a_hub_without_stages_is_still_read
   - test: tests/test_listener.py::test_a_baseline_starts_again_with_each_stage_the_stream_says

## 3. joe listens

1. While at least one job runs, joe takes the sound a window at a time
   (`JOE_WORKSHOP_WINDOW`, ten seconds) and measures it with its own analysis:
   level and peak in dBFS, the dominant frequency in Hz, the energy of three
   bands in dBFS, and the count of onsets. No job running, nothing is taken.

   - test: tests/test_workshop.py::test_the_measures_of_a_signal_with_a_known_level_change
   - test: tests/test_listener.py::test_nothing_is_heard_while_no_job_runs

2. The first three windows of a job are its baseline. After them each window
   says how far its level and its bands are from it, in dB, in a sentence of
   what was heard -- "level rose 9 dB over the job's baseline at 12:03:10" --
   and nothing about what that would mean.

   - test: tests/test_listener.py::test_a_level_change_over_the_baseline_is_said_plainly

3. The microphone has one holder at a time. While a voice conversation, a
   backend recording, a watch or a test of its level is using it, joe takes no window, and says so
   in `listening.why` (`listening.yielded` is `true`); it listens again when
   that ends. A recording played through (`file`) has nothing to yield.

   - test: tests/test_listener.py::test_the_listener_yields_the_microphone_to_a_voice_conversation_and_says_so

## 4. joe tells the hub

1. What joe tells the hub goes to `POST /surfaces/contributed` as `by: "joe"`,
   about the `jobs` surface, frame `none`, keyed by the job's id: the job's first
   window; each window whose said change differs from the last told, at most one
   a minute after the last told (the first among them) and 48 in a job; a summary
   of each of the job's first 12 stages as it ends, before the next stage's first
   window; and one of the job, which counts what was held back. Every window is still measured and
   shown on joe's page. Each stays under the hub's 16 KB, and a long print stays
   well inside what the hub keeps of a member.

   - test: tests/test_listener.py::test_a_job_s_first_window_each_change_said_and_its_summaries_are_told
   - test: tests/test_listener.py::test_a_change_is_told_no_oftener_than_a_minute_and_no_more_than_the_most
   - test: tests/test_listener.py::test_a_stage_that_ends_is_told_before_the_next_stage_s_first_window
   - test: tests/test_listener.py::test_a_job_that_goes_back_and_forth_between_stages_tells_the_first_few_and_counts_the_rest
   - test: tests/test_listener.py::test_the_observation_is_exactly_this

2. A hub that answers `401` (it wants this member's token), `403` (joe is not
   in its table), `404` (it has no such surface) or `422` (it did not take the
   body) is not asked again for the same thing: joe's state says why, and
   posting stops after a `401`, `403` or `404`, or three `422`s in a row. A hub that cannot be reached loses that one
   observation, and the next window tries again.

   - test: tests/test_listener.py::test_a_hub_that_refuses_is_asked_no_more_and_the_state_says_why

3. The only requests joe ever makes of the hub are `GET /surfaces...` and `POST
   /surfaces/contributed`; none reaches a machine.

   - test: tests/test_listener.py::test_nothing_but_surfaces_is_ever_asked_of_the_hub

5. Against a hub that is not a stand-in -- apothecary's own simulated server,
   started from a checkout, which seeds joe's table and test token
   (`simulated-joe-token`) -- joe sees a simulated
   print begin, posts a window the hub answers `201`, posts a summary when the
   print ends, and the hub's `GET /surfaces/contributed?surface=jobs&by=joe`
   shows them. This test runs only when `JOE_APOTHECARY_CHECKOUT` names the
   checkout, and is skipped, saying so, when it does not.

   - test: tests/test_workshop_hub.py::test_joe_listens_to_a_simulated_print_on_a_real_hub
   - test: tests/test_workshop_hub.py::test_a_real_hub_wants_joe_s_token_and_joe_says_so_and_stops_asking
   - test: tests/test_workshop_hub.py::test_a_real_hub_that_does_not_list_joe_refuses_it_and_joe_stops_asking

## 5. See what joe heard

1. `GET /api/workshop` is the listener's state: whether it follows the hub,
   the jobs it hears, why it is not listening if it is not, the latest
   measures and the last observation with whether the hub took it.

   - test: tests/test_listener.py::test_the_state_route_serves_the_listener

2. The **Workshop** window (▦ **Panels** menu) shows the same: the job heard,
   its measures, and the last observation. A job shows its stage when the hub
   says one, and a count of one is "1 onset".

   - spec: the Workshop window says which job joe hears, what it measured, and whether the hub took the last observation

3. While the capability is off, the window says so and links
   [security.md](../security.md), which names the setting.

   - spec: the Workshop window says the listener is off and links the security notes
