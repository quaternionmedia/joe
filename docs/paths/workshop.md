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
uv run pytest tests/test_workshop.py tests/test_listener.py tests/test_access.py
npx playwright test --grep @workshop
```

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
   listener says so in its state, plainly, and listens to nothing.

   - test: tests/test_listener.py::test_a_microphone_that_is_off_is_said_and_never_listened_through
   - test: tests/test_workshop.py::test_a_recording_is_played_through_in_windows_and_looped

4. A hub that asks a member for its secret is given it: `JOE_WORKSHOP_TOKEN`,
   the token the hub's owner made for joe (`apothecary family token joe`), is sent with every post as `Authorization:
   Bearer` when it is set. It is never logged and never in the state or the
   page, and a value that cannot be a header is a setting joe cannot read.

   - test: tests/test_listener.py::test_a_token_is_sent_when_set_and_never_shown

5. `POST /api/workshop/start` starts the listener (`JOE_WORKSHOP_START=1`
   starts it with the API); `POST /api/workshop/stop` stops it, and it stops
   with the API.

   - test: tests/test_listener.py::test_the_listener_stops_cleanly

   A window being recorded from the microphone cannot be cut short, so a stop
   takes effect when it ends, and the window says so.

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
   backend recording or a watch is using it, joe takes no window, and says so
   in `listening.why` (`listening.yielded` is `true`); it listens again when
   that ends. A recording played through (`file`) has nothing to yield.

   - test: tests/test_listener.py::test_the_listener_yields_the_microphone_to_a_voice_conversation_and_says_so

## 4. joe tells the hub

1. Each window of each running job is posted to the hub's
   `POST /surfaces/contributed` as `by: "joe"`, about the `jobs` surface, frame
   `none`, keyed by the job's id; when the job ends, one summary. Each stays
   under the hub's 16 KB.

   - test: tests/test_listener.py::test_each_window_of_a_running_job_is_posted_and_a_summary_when_it_ends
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
   says one, a count of one is "1 onset", and a microphone's note says a stop
   comes when the window being recorded ends.

   - spec: the Workshop window says which job joe hears, what it measured, and whether the hub took the last observation

3. While the capability is off, the window says so and links
   [security.md](../security.md), which names the setting.

   - spec: the Workshop window says the listener is off and links the security notes
