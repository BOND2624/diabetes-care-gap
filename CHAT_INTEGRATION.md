# Voice agent integration and the Chat screen

This adds the voice-agent project (Folder 2, `capstone`) to the main app (Folder 1,
`care-gap-outreach`). The main app's database stays the only database. The Chat screen is a new
way into the same system: every message goes through the same agent, campaign rules and recorder
as a call, and is saved as it happens.

## 1. Gap analysis (before the change)

| Area | Folder 1 had | Folder 2 had | Result |
|---|---|---|---|
| Campaign backend | Full lifecycle (draft → submit → approve → start → run batch → complete), member building, call gates (dates, windows, daily limit, max attempts, retry spacing, verification lock, consent), job queue, scheduler, agent calendar, nightly closure | Its own campaign engine on separate tables (`campaign_enrollments`, `call_attempts`, `settings_json`, runner lease) | **Kept Folder 1's engine.** Folder 2's would have duplicated it on parallel tables |
| Orchestrator | Deterministic approved-script orchestrator (`app/conversation`) | LLM realtime agent: prompt, code-checked tools, safety monitor, evidence checks, end-of-call audit | **Both kept as engines** behind one interface |
| LLM / voice providers | Stubs that raise `NotImplementedError` | Working Azure OpenAI realtime connection | **Brought over** |
| Channel abstraction | `Dialer.start_call() -> result` stub | `MediaChannel` / `TelephonyProvider` contract plus text, browser, Twilio and Edesy lines | **Contract and text line brought over**; phone lines documented, not wired |
| Live conversation | "Patient call" page: preview replay, saved only at hang-up, no threads | Playground chat on its own SQLite file | **Replaced by Chat**: persisted per message, one thread per patient |
| Callbacks | Always the next working morning | The time the patient asked for ("tomorrow at 5 pm"), callback hours | **Brought over** into the agent calendar |

### Data-model conflicts and how they were resolved

| Folder 2 | Folder 1 (source of truth) | Mapping |
|---|---|---|
| `patients.patient_token`, `consent_status`, `prior_outreach_attempts` | `patients.patient_id` (MRN); attempts counted from `outreach_attempts` | Folder 2's `Patient` object is built from the Folder 1 row when a conversation starts. An opt-out (`DNC`) closes the patient in their campaigns |
| `CareGap` enum | `care_gap_types` codes | `A1c→hba1c_test`, `Eye→retinal_exam`, `KED→kidney_screening`, `PCP→primary_care_follow_up` |
| `appointment_slots.booked_by_*`, `existing_appointments` | `appointment_slots.slot_status` plus `appointments` | `AppointmentBook` implements the agent's scheduler interface by calling `app.outreach.appointments.book` / `change_status`: same rules (right clinic for the care gap, campaign dates, never in the past, one appointment per care gap) |
| One `call_outcomes` row plus 8 child tables | `outreach_attempts` → `conversations` → `conversation_turns` → coded `call_outcomes` → `worklist_items` | Transcript lines become paired turns. Barriers become `BARRIER_*`. Escalations become `ESCALATE_*`, which opens or extends the worklist item. The disposition becomes one headline code (e.g. `escalated` + clinical question → `CLINICAL_ESCALATED`). Questionnaire answers and safety interventions go into the conversation summary |
| `escalation_tickets.priority` | Worklist items have no priority (removed on purpose in migration 0007) | Priority dropped. Safety lines are flagged on the transcript turn as before |
| `callback_requests` | A callback worklist item with `callback_at` in the agent calendar | The time the patient asked for (first free hour from then if that hour is full). A time outside calling hours becomes an item without a time, for a person to arrange |
| Campaign `settings_json` hours and timezone | Campaign or Settings calling window on the server's clock | Callback hours = the Settings calling window on weekdays. The agent reads and speaks times on the server's clock (`CLINIC_TIMEZONE` only names it) |

## 2. What was moved, and what changed

**Moved from Folder 2** (logic kept as written, imports re-pointed):

| Folder 2 | Folder 1 |
|---|---|
| `app/agent/*` (prompt, tools, guardrails, safety monitor, call record, evidence, record audit, extractors, safety messages, text) | `backend/app/voice_agent/` |
| `app/agent/realtime/*` (session, protocol, connection) | `backend/app/voice_agent/realtime/` |
| `app/domain/models.py`, `app/clinic.py` + `data/clinic.json`, `app/call_timing.py`, `app/services/summary.py` | `backend/app/voice_agent/{domain,clinic,call_timing,summary}.py`, `clinic.json` |
| `app/telephony/contract.py`; `playground/chat_line.py` (rewritten as a request/response line) | `backend/app/telephony/contract.py`, `chat.py` |
| `tests/fakes.py` (fake realtime model), `tests/test_guardrails.py` | `backend/tests/voice_agent/` |

**Changed or added in Folder 1:**

| File | What |
|---|---|
| `app/voice_agent/config.py`, `scheduling.py` | The agent's settings come from the app's `Settings` (one `.env`). The scheduler interface only; the SQLite scheduler is gone |
| `app/conversation/recorder.py` | `CallRecorder`: writes a call incrementally (turns, verification, findings, live escalation status) and closes it. Batch calls use it in one go (`save_call`), so batch and chat share one write path. Behaviour of batch calls is unchanged (all 820 original tests pass) |
| `app/conversation/live/engines.py` | The engine interface. `ScriptedEngine` = Folder 1's orchestrator, turn by turn; a callback reads the patient's spoken time |
| `app/conversation/live/realtime_engine.py` | `RealtimeEngine` = Folder 2's agent session over the chat line, plus `AppointmentBook` and the record → outcome-code mapping |
| `app/conversation/live/service.py`, `runtime.py` | Live conversations: start or continue, message, hang up, campaign gates, a pending callback taken by the chat, conversations interrupted by a restart closed as dropped |
| `app/api/routers/chat.py`, `app/api/schemas/chat.py`, `app/reporting/chat_threads.py` | `/api/v1/chat/*` (permission `run_campaigns`, like the old Patient call) |
| `app/core/config.py` | Voice-agent settings (`AGENT_ENGINE`, `AZURE_OPENAI_REALTIME_*`, `REALTIME_*`, `AGENT_NAME`…, `CLINIC_TIMEZONE`, `TELEPHONY_PROVIDER`) |
| `app/core/database.py` | SQLite `check_same_thread=False` (the realtime agent uses the waiting request's connection from its loop thread) |
| `app/api/schemas/outreach.py` | Conversations expose `channel` and `agent_engine` |
| Frontend | New `features/chat/ChatPage.tsx` (+ test), API client methods (HTTP and mock), types, CSS, `chat`/`send` icons, **Chat** in the sidebar. "Patient call" was replaced by Chat (`/patient-call` redirects; its backend endpoints still exist). The Conversations list marks chats |

### Chat API (under `/api/v1`)
| Method | Path | |
|---|---|---|
| GET | `/chat/threads?campaign_id=` | the campaign's eligible patients, with thread state and whether chat is possible |
| GET | `/chat/threads/{campaign_member_id}` | the thread: conversations (turns, findings), worklist, appointments, care gaps, campaign status |
| POST | `/chat/threads/{campaign_member_id}/conversations` | start a conversation (the agent speaks first), or continue the open one |
| POST | `/chat/conversations/{id}/messages` | `{ "text": ... }` → the agent's replies plus the updated thread |
| POST | `/chat/conversations/{id}/end` | hang up; saved like the end of a call |

## 3. Database changes

**Migration `0017_conversation_channel`.** No new tables: the schema is still the 17 agreed tables.

| Change | Why |
|---|---|
| `conversations.channel` `VARCHAR(20) NOT NULL DEFAULT 'voice'` | A conversation can come from a chat or a call. Existing rows become `voice` |
| `conversations.agent_engine` `VARCHAR(20) NULL` | Which engine answered: `scripted` or `realtime` |
| `call_outcome_codes` row `ESCALATE_RECORD_REVIEW` (escalation, "Call record needs review") | The realtime agent's end-of-call self-check hands contradictions to a person. Inserted by the migration on existing databases and by the seed on new ones |

Tested up → down → up on a seeded SQLite database, with no ORM drift.

## 4. Environment
`backend/.env.example` is the combined template: Folder 1's settings, then the voice agent's, then
the phone lines (not wired yet). `backend/.env` holds the combined local values, including
**Folder 2's real Azure, Twilio and Edesy keys**, and `DATABASE_URL=sqlite:///./dev.db`. It is
git-ignored; don't commit it. Folder 2's `TELEPHONY_PROVIDER=simulated` became `none`.

`AGENT_ENGINE=auto` picks the realtime LLM agent when the `AZURE_OPENAI_*` realtime values are
set (they are, in the combined `.env`), and otherwise the offline approved-script agent. Set
`AGENT_ENGINE=scripted` to work without Azure.

## 5. Run it and test the flow
Backend (Python 3.12+):
```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
alembic upgrade head
python -m app.outreach.seed --demo        # prints temporary passwords once
python -m app.outreach.seed --reset-admin-password   # if you need the Admin's again
uvicorn app.main:app --port 8000
```
Frontend (Node 22.22+):
```bash
cd frontend
npm ci
npm run dev                               # http://localhost:5173
```
Test the full flow:
1. Sign in as the Admin (or a Campaign Coordinator) and set a new password.
2. **Chat** (sidebar) → choose the running campaign → choose a patient. Patients who can't be
   contacted show why (open worklist item, no consent, finished).
3. **Start conversation.** The agent greets the patient and the thread is saved already. Answer as
   the patient using the date of birth (and ZIP for the scripted agent) shown in the hint.
4. Escalate: say "is my blood sugar of 300 bad?". The right-hand panel shows the escalation and
   the patient as Escalated / Paused while the chat is still open.
5. Open **Worklist** in another tab: the item is there. **Conversations** lists the chat with a
   Chat badge. The patient's record shows the call in its history.
6. Booking: with another patient, answer "yes", "no", "yes", "no problems", "the first one",
   "yes". **Appointments** shows the visit; the care gap becomes appointment pending.
7. Callback: say "I'm busy, call me tomorrow at 5 pm". A callback lands in the agent calendar.
   Starting a new conversation with that patient counts as the callback and resolves it.
8. Opt-out: say "stop calling me". The patient is closed in their campaigns and the thread is closed to chat.

Checks run for this change:

| Check | Result |
|---|---|
| Backend `pytest` | 918 passed (820 original + 98 new: chat end to end, both engines, role coverage, ported guardrails) |
| `ruff check` | clean |
| Frontend `vitest` | 299 passed |
| `tsc`, `eslint`, `vite build` | clean |
| Browser end to end (fresh DB → migrations → demo seed → API → Vite → Chromium) | escalation on the Worklist during the live chat, booking in Appointments, chat in Conversations; 0 console errors. Run with the scripted engine, because Azure is not reachable from the build machine |

## 6. Not integrated, and assumptions
- **The realtime LLM agent was not run against Azure here**; the build machine cannot reach Azure.
  It is covered offline with Folder 2's fake model: escalation, booking through Folder 1's slots,
  callback time, and failing safe when the model is unreachable. On the first real run, watch for
  the model behaving differently from the fake. If Azure fails, the conversation ends as a system
  failure with a worklist item; set `AGENT_ENGINE=scripted` to keep working.
- **Phone lines (Twilio, Edesy, browser microphone) are not wired in**, as agreed (voice isn't
  built yet). The contract is in place; see `backend/app/telephony/README.md` for the steps.
- **Folder 2's campaign engine was not ported**: its demo/real-time runner, enrollment tables,
  execution report and JSON summary. Folder 1's campaign engine and scheduled jobs run the
  campaigns. Its patient simulator and scenario runner were not ported either.
- **Identity check differs by engine**: the scripted agent asks for DOB + ZIP (3 tries), the
  realtime agent DOB only (2 tries, Folder 2's rule). Align them if one rule is required.
- **A chat is a manual call**: hard rules block it (campaign not running, excluded, no consent,
  finished, an open non-callback worklist item, no open care gap). Timing rules (calling window,
  daily limit, retry spacing, max attempts, verification lock) are shown, not enforced.
- Live conversations are held in memory by one server process. Run one API worker for Chat, or add
  sticky sessions. After a restart, an open chat is closed as "dropped" the next time its thread
  is opened.
- Questionnaire answers from the realtime agent are kept in the conversation summary; Folder 1
  has no answers table (its scripted agent never stored them either).
- The UI updates the Chat panel after every message. The other screens show changes when opened
  or refreshed; there is no push.
