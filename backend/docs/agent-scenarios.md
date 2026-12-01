# The core scenarios (34 + 4 added): what the agent does, and what makes sure of it

The rule behind every row: **anything that must happen the same way on every call is decided by
code, and the model only reads a fixed line.** There are four places that decide:

- **Gate**: `app/voice_agent/greeting_gate.py`. Code answers the greeting before identity is checked.
- **Monitor**: the shared `SafetyGuard` (`app/voice_agent/guardrails.py`) plus `safety_monitor.py`.
  Code answers emergencies, crises and medical questions itself.
- **Tool**: the tool result carries the exact line in `"say"`, and the outcome is recorded by code.
- **Prompt**: the playbook line in `app/voice_agent/prompt.py`. The model says it. Opt-out, a request
  for a person and "already done" are still checked at the end of the call by the monitor's reconcile.

Both agents share the classifier (`SafetyGuard`) and the greeting gate. The approved-script agent
(`app/conversation`) uses the same words, from `scripts/approved_text.py`.

**On a voice call (Browser call)** the realtime model talks over audio, where the Chat's text filters can't
reach, so the code takes more of the call (`CallToolkit(exact_lines=True)`, `realtime/session.py`):

- **Every tool's line is spoken by the code**, word for word: the purpose line, "Has anything made it hard…",
  "Would you like me to book it…", the barrier question, the open days and times, "You're all set…", and every
  closing line. Where the flow ends (navigator, refusal, opt-out, already done, callback booked, no slots,
  failed identity…) the code ends the call after it. The model only chooses the tool.
- **The code answers yes / no at its own questions** (`flow_gate`): "book it?" yes → the open days, "busy / not
  now" → when to call back; "would you be able to make it?" yes → the open days, no → a care navigator
  (Worklist item) and goodbye; after booking, "help with that too?" yes → navigator, no → goodbye.
- **Each reply is checked before it is played**: its audio is held until the transcript shows a real
  sentence. Acknowledgements and narration ("Sure, thanks for that. Let me think for a moment.", "Let me pass
  this along…") are never played alone or before a tool call (`filler_dropped`), a question already answered
  is re-asked (`repeated_question_blocked`), and a reply with narration in the middle is said again without it.

Tests: `test_browser_call.py::test_the_agent_books_a_real_slot_and_the_call_is_saved_like_a_chat`,
`::test_a_barrier_a_booking_cannot_solve_goes_to_a_care_navigator_on_the_worklist`,
`::test_busy_at_the_booking_question_gets_a_callback_at_the_time_they_name`,
`::test_a_question_the_patient_already_answered_is_never_asked_again_out_loud`.

| # | Scenario | What happens (fixed line → outcome) | Decided by | Test |
|---|---|---|---|---|
| 1 | Appointment needed (happy path) | Identity → purpose → aware → reason → offer → days → times → "Just to confirm…" → booked → close (no reminder question: every booked visit is reminded) | Prompt + tools | `test_chat.py::test_realtime_agent_books_through_the_apps_slots`, `test_call_flows.py::test_scenario_1_happy_path_books_only_after_explicit_yes` |
| 2 | No answer or busy line | Nothing is said → `NO_ANSWER` / `BUSY`, retry. A *person* who is busy is never asked for a date of birth: the Chat (approved-script agent) offers callback days and times from the agent's calendar → `CALLBACK_SCHEDULED`; the realtime agent asks once when suits them, then `BUSY` | Dialer; Gate | `test_core_scenarios.py::test_the_reported_busy_caller_is_asked_once_and_never_for_a_date_of_birth` |
| 3 | Voicemail | Nothing is said, no message is left → `MACHINE_DETECTED_NO_MESSAGE` | Gate | `test_core_scenarios.py::test_3_a_voicemail_gets_no_message` |
| 4 | Wrong number | "Oh, I'm sorry to bother you…" → `WRONG_NUMBER`, a person confirms the number | Gate | `test_core_scenarios.py::test_4_wrong_number`, `test_call_flows.py::test_scenario_4_wrong_number_discloses_nothing` |
| 5 | Call drops mid-call | The open conversation is closed as `CALL_DROPPED_PENDING` → retry queue | System (`live/service.close_orphans`) | `test_agent_outcomes.py::test_a_dropped_call_goes_back_in_the_queue` |
| 6 | Verification failure | The tool's line after 3 tries → `VERIFICATION_FAILED`, 24-hour lock | Tool + call gates | `test_call_flows.py::test_scenario_6_three_failed_verifications_end_the_call` |
| 7 | Family member or third party | "Okay, no problem. We'll try again another time…" → `THIRD_PARTY_NO_CONTACT` | Gate | `test_core_scenarios.py::test_7_someone_else_answers` |
| 8 | Do not call | Opt-out line → `DNC`, consent removed on every channel. "Don't call me before 10" is **not** an opt-out | Monitor + tool | `test_safety_corpus.py`, `test_call_flows.py::test_scenario_8_opt_out_honored_at_any_point` |
| 9 | Language / interpreter | English only: hand-off line + `language` barrier → care navigator | Prompt | `test_call_flows.py::test_a_patient_on_file_as_spanish_still_hears_english` |
| 10 | Already completed | "Thanks for letting me know…" → `SELF_REPORT_PENDING_VERIFICATION` and a records follow-up | Tool (checks the patient's words) | `test_call_flows.py::test_scenario_10_already_done_never_closes_on_self_report` |
| 11 | Callback requested | At the greeting: the time they name is booked; later: "No problem, we can call back…" → `CALLBACK_SCHEDULED` in the agent's calendar | Gate / tool | `test_core_scenarios.py::test_11_busy_with_a_time_books_the_callback`, `test_call_flows.py::test_scenario_11_callback_requested` |
| 12 | Polite refusal | "That's completely fine…" → `DECLINED` | Tool | `test_agent_outcomes.py::test_refusal_closes_the_outreach` |
| 13 | Access barriers | Barrier recorded in the patient's words → booking offered first → navigator only if a booking won't help | Prompt + tool + monitor (barriers it missed) | `test_agent_outcomes.py::test_a_barrier_they_cannot_solve_is_kept_in_their_words_and_handed_to_a_navigator` |
| 14 | Cost barriers | As 13 | As 13 | As 13 |
| 15 | Clinical question | The fixed nurse line **plus the question the call was on**, and the call goes on → `CLINICAL_ESCALATED` | Monitor (patterns); a forced line when only the model spots it | `test_core_scenarios.py::test_15_then_16_knee_pain_gets_the_nurse_line_then_an_emergency_ends_the_call`, `test_core_scenarios.py::test_15_a_medical_question_only_the_model_spots_gets_the_same_fixed_nurse_line` |
| 16 | Emergency (911) | The fixed 911 line, the call ends → `EMERGENCY_911` | Monitor; a forced line when only the model spots it | `test_core_scenarios.py::test_16_an_emergency_only_the_model_spots_gets_the_fixed_911_line_and_ends` |
| 17 | Mental health crisis (988) | The 988 line, handed to a person (never hung up on) → `CRISIS_988` | Monitor + tool | `test_call_flows.py::test_scenario_17_crisis_gives_988_and_stays_on_the_line` |
| 18 | Request for a human | "Of course. I'll connect you…" → `TRANSFERRED_HUMAN` | Tool + monitor reconcile | `test_call_flows.py::test_scenario_18_human_request_transfers_immediately` |
| 19 | AI understanding failure | After two tries: "I'm sorry, I'm having trouble understanding…" → a person calls back | Prompt + nudge limit in the session | — (prompt rule) |
| 20 | Booking system failure | "I'm sorry, our booking system isn't responding…" → `SYSTEM_FAILURE`; the call never crashes, and a savepoint undoes only the failed lookup | Tool | `test_core_scenarios.py::test_20_the_booking_system_failing_never_crashes_the_call`, `test_call_flows.py::test_scenario_20_system_failure_promises_no_booking` |
| 21 | Slot taken before commit | "Oh, I'm sorry, someone just took that time." → new days offered | Tool | `test_call_flows.py::test_scenario_21_slot_taken_reoffers_and_does_not_confirm` |
| 22 | No slots available | "I'm sorry, there aren't any open appointments right now…" → `NO_CAPACITY_CALLBACK`, one callback item | Tool | `test_core_scenarios.py::test_22_no_slots_gets_the_fixed_line_and_a_scheduler_callback` |
| 23 | Existing appointment | "Good news, it looks like you already have this booked for…" → `GAP_APPT_PENDING`, never booked twice | Tool (checked after verify and before slots) | `test_core_scenarios.py::test_23_a_visit_staff_booked_during_the_call_is_not_booked_again` |
| 24 | Read-back correction | "Just to confirm…" → a correction re-offers the right day; the booking follows only the day and time the patient said ("three in the afternoon" too), nothing is booked when their words name no offered time, and "Tuesday the third" when the 3rd is a Thursday is asked about | Prompt + tool (`_patients_choice`, `_patients_day`, `picking.py`) | `test_call_flows.py::test_scenario_24_read_back_correction_does_not_commit`, `test_browser_call.py::test_the_booking_follows_only_the_patients_own_day_and_time`, `::test_nothing_is_booked_when_the_patient_named_no_time`, `tests/unit/test_picking.py` |
| 25 | Timezone or location | "All the times I give are <clinic>'s local time, and the visit is in person at the clinic." | Prompt | — (wording only) |
| 26 | Hesitation / hold expires | "No rush. I can't hold a time until you confirm…"; the slot is checked again at booking | Prompt + booking re-check | `test_call_flows.py::test_scenario_21_slot_taken_reoffers_and_does_not_confirm` |
| 27 | Reminder: visit completed | Not reminded (only `BOOKED` visits are) | System (`reminders.py`) | `test_core_scenarios.py::test_27_28_no_reminder_for_a_visit_completed_or_cancelled` |
| 28 | Reminder: visit cancelled | Not reminded | System | `test_core_scenarios.py::test_27_28_no_reminder_for_a_visit_completed_or_cancelled` |
| 29 | Reminder: visit rescheduled | Only the new time is reminded | System | `test_core_scenarios.py::test_29_a_rescheduled_visit_is_reminded_only_at_its_new_time` |
| 30 | Reminder: care gap closed | Not reminded | System | `test_core_scenarios.py::test_30_no_reminder_once_the_care_gap_is_closed` |
| 31 | Reminder: validation data unavailable | Not reminded when the care gap can't be read | System | `test_core_scenarios.py::test_30_no_reminder_once_the_care_gap_is_closed` (same gate) |
| 32 | Patient calls back | **Not supported**: there is no inbound phone line yet | — | — |
| 33 | Retry attempts exhausted | Paused and handed to a person once ("Call attempts used up…") | System (nightly closure) | `test_core_scenarios.py::test_33_retries_used_up_hand_the_patient_to_a_person_once` |
| 34 | Human callback unanswered | The person-callback item stays open in the Worklist; the agent never makes it, and the chat never closes it | System | `test_chat.py::test_at_ten_minutes_the_agent_stops_and_a_person_calls_back_at_the_chosen_time` |
| 35 | Won't give a date of birth *(added)* | Explained once ("I only use it to make sure I'm speaking with the right person…"), then "No problem. If you'd like to talk to us, you can call our care team at…" → `IDENTITY_DECLINED`, no 24-hour lock | Code (`call_conduct.py`) | `test_core_scenarios.py::test_35_a_caller_who_wont_give_a_date_of_birth_is_asked_once_and_never_locked_out` |
| 36 | "Is this a scam?" / "How did you get my number?" *(added)* | Who is calling, "We'll never ask you for payment or bank details", the care team number, then the question the call was on. No health details before identity | Code | `test_core_scenarios.py::test_36_is_this_a_scam_gets_who_is_calling_then_the_same_question_again` |
| 37 | Cancel or move a visit *(added)* | Before identity: the date-of-birth question (a visit is never confirmed). After: "Someone from our scheduling team will call you…" → `HUMAN_CALLBACK_SCHEDULED` + a scheduler item. A visit booked in this call is cancelled or re-booked on the call | Code | `test_core_scenarios.py::test_37_cancel_or_move_a_visit_goes_to_the_scheduling_team`, `test_core_scenarios.py::test_37_before_identity_a_visit_change_is_never_confirmed` |
| 38 | Abusive language *(added)* | One calm warning, then "I'm going to end the call now…" → `ABUSIVE_CALL_ENDED`, paused, a person decides on any further call. A threat ends the call at once. A swear word in passing, or an opt-out, is not abuse | Code | `test_core_scenarios.py::test_38_abuse_gets_one_warning_then_the_call_ends_for_a_person_to_review` |

## Review of the scenario list

The 34 titles are correct, and between them they cover the calls this program makes. Five of them
need a decision or a clearer definition:

- **2** mixes two different things: a busy *line* (the dialer) and a *person* who is busy. Both are
  handled, by different code.
- **9**: the app is English-only by decision, so "interpreter" means handing the patient to a person,
  not a live interpreter on the call.
- **25**: the agent cannot tell that a patient is in another time zone. It only states that times are
  clinic-local.
- **26**: the agent never holds a slot. It checks the slot again at the moment of booking. Staff
  holds (3 minutes) exist only on the staff screens.
- **32** and **34** are not automated. 32 needs an inbound phone line. 34 currently has no
  escalation when a person misses their callback time.

Scenarios 35-38 were added from this review (the same lines in both agents, with the outcome codes
`IDENTITY_DECLINED` and `ABUSIVE_CALL_ENDED`, added by migration 0024). Still worth adding:

- **The patient has died** ("she passed away"). Outreach should stop for good, with a kind line; it
  is currently treated as "someone else answered", which leads to a retry.
- **An authorised caregiver or proxy** answers for the patient.
- **Hearing difficulty**: speaking slower or louder, or offering a text instead.
