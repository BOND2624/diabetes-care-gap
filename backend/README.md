# Backend

FastAPI + SQLAlchemy 2 + Alembic. The API is served at `/api/v1`, Swagger at `/docs`, a health
check at `/health`. Local work uses SQLite (`dev.db`); on Azure `DATABASE_URL` points at PostgreSQL.

## Packages

| Package | What it holds | May import a domain pack? |
|---|---|---|
| `app/core` | Settings (`config.py`), database session, security, errors, logging, redaction | no |
| `app/api` | `routers/` (one per area), `schemas/` (Pydantic), `dependencies.py` (sign-in and permission checks) | no |
| `app/access` | Sign-in, roles and permissions, users, audit log, system settings | no |
| `app/outreach` | `models/`, campaigns, eligibility, call gates, batches, job queue, outcomes, worklist and auto-assignment, appointments and slots, `agent_calendar.py` (the agent's 10-minute call slots), `call_planner.py` (shares the slots between campaigns), `admin_email.py`, seed and clean | no |
| `app/conversation` | The approved-script agent (`orchestrator.py`, `nodes/`, `tools.py`, `recorder.py`, `worker.py`) and `live/`, which runs either engine for Chat and Browser call | no |
| `app/voice_agent` | The realtime agent: `prompt.py`, `tools.py`, `safety_monitor.py`, `guardrails.py`, `greeting_gate.py`, `call_conduct.py`, `realtime/` (the Azure session) | no |
| `app/telephony` | `contract.py` (the media-channel contract), `chat.py` (text), `browser.py` (audio from a web page) | no |
| `app/ai` | Extraction schemas and the offline dialer, model and reminder sender the calling job uses | no |
| `app/reporting` | Read-only queries: dashboard, capacity, Agent Call Schedule | no |
| `app/domains/diabetes_care_gaps` | The domain pack: rules, questionnaire, approved scripts, seed data (loaded through `DOMAIN_PACK`) | yes |

Tests: `tests/unit`, `tests/api`, `tests/scenarios` (flows and agent scenarios),
`tests/voice_agent` (the realtime agent, against a fake connection), `tests/architecture` (import
rules and the agreed tables).

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env            # set DATABASE_URL=sqlite:///./dev.db
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.outreach.seed --demo
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8011
```

`.env.example` lists every setting with a comment. `backend/.env` holds real keys and is never committed.

### Seed commands (`python -m app.outreach.seed`)

| Option | What it does |
|---|---|
| *(none)* | Creates the first Admin (`SEED_ADMIN_EMAIL`, temporary password printed once) and loads 120 synthetic patients, their care gaps and the appointment slots |
| `--demo` | Also creates the demo users (Staff Coordinator, Campaign Coordinator, Staff; passwords printed once), campaigns in every status and several weeks of calls run through the real call pipeline. Does nothing once campaigns exist |
| `--clean` | Removes every campaign, call, Worklist item and appointment; keeps users, settings, patients and slots, and frees every slot and reopens every care gap. Asks first (`--yes` skips the question); logged as `seed.clean` |
| `--reset-admin-password` | A new temporary password for the first Admin |

## Scheduled jobs (`app/jobs.py`)

| Job | Command | When | What it does |
|---|---|---|---|
| Daily calls | `python -m app.jobs daily-calls` | Each time in `DAILY_CALLS_AT` (default 09:00, 13:00, 17:00) | The same calls as the agent-calls run (simulated dialer, approved-script agent), and tomorrow's visit reminders |
| Agent calls | `python -m app.jobs agent-calls` | Every 10 minutes of the calling window | Makes the callbacks due, then the call the agent call planner has for the slot under way ([docs/agent-call-planner.md](docs/agent-call-planner.md)). For an **automated** campaign the call is the LLM agent talking to a simulated patient (`app/conversation/simulation.py`) |
| Nightly check | `python -m app.jobs nightly-closure` | `NIGHTLY_CLOSURE_AT` (default 02:00) | Follow-ups for past visits not marked attended, closes members whose care gaps are all closed, retries used up go to a person, completes campaigns past their end date |

Every calling rule applies inside the jobs: campaign status and dates, the campaign's and the
patient's calling windows, the daily limit, attempts, retry spacing and opt-outs.

- **Locally**: `python -m app.jobs schedule` keeps running and starts each job at its time
  (server local time). If it starts late it runs a missed job once, not once per missed time.
- **Cron / Task Scheduler / Azure Container Apps Jobs**: call the one-job commands.

Each run is logged (`job.daily_calls`, `job.agent_calls`, `job.nightly_closure`) with its counts,
and the scheduler reads that log, so a restart never repeats a run.

## The voice agent

`AGENT_ENGINE` picks the engine for Chat: `scripted` (offline), `realtime` (the LLM agent) or
`auto` (the LLM agent when `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` and a deployment are
set). The two lines use different models of the same agent session:

| Line | Model | Setting |
|---|---|---|
| Chat (text) | chat completions, e.g. gpt-4.1-mini, through `voice_agent/realtime/chat_completions.py` (an adapter that answers the session's realtime events; the greeting and fixed lines never go to the model) | `AZURE_OPENAI_CHAT_DEPLOYMENT` (falls back to the realtime model in text mode when empty) |
| Browser call (voice) | realtime speech to speech, e.g. gpt-realtime-mini | `AZURE_OPENAI_REALTIME_DEPLOYMENT` |

The calling job always uses the scripted agent and a simulated dialer. The scenarios the agent
follows, and the test for each, are in [docs/agent-scenarios.md](docs/agent-scenarios.md).

### Browser call (`/api/v1/browser-call/ws`)
A WebSocket on which the realtime agent calls a campaign patient out loud. It is a real
conversation, opened and recorded by the same code as a chat (`conversation/live/service.py`
`open_voice_call` / `sync_voice_call` / `finish_voice_call`, the `RealtimeEngine` on the browser's
audio line): same call rules, identity checked against the patient's file, real slots, outcomes,
Worklist items, callbacks and the Admin email. Progress is saved every second; the outcome when it
ends. While it runs, the Chat can't open the same patient.

1. The page sends `{"type": "start", "token", "campaign_member_id"}`. The sign-in token travels in
   this first message, never in the URL; the user needs the *run campaigns* permission, and the
   patient must be callable now (the Chat's rules).
2. The server answers `{"type": "started", "conversation_id", "max_call_seconds"}` or
   `{"type": "error", "message"}`.
3. Audio both ways as base64 PCM16 at 24 kHz (`{"type": "audio"}`), plus `clear` (the patient
   started talking), `transcript` lines for the captions, and `hang_up` / `transfer`.
4. At the end: `{"type": "ended", "transferred", "summary"}` with the saved outcome, the next
   step and the `conversation_id`.

## API

All paths are under `/api/v1`. The server checks the permission on every route
(`tests/api/test_role_access.py` lists who may call each one).

| Area | Routes |
|---|---|
| Auth | `POST /auth/login`, `/auth/refresh`, `/auth/change-password`; `GET /auth/me` |
| Users (Admin) | `GET /users`, `POST /users/invite`, `PATCH /users/{id}`, `POST /users/{id}/reset-password`, `GET`/`PUT /users/{id}/permissions` |
| Settings, audit | `GET`/`PUT /settings`, `GET /settings/health`, `GET /audit-events` |
| Patients | `GET /patients`, `/patients/{id}`, `/patients/{id}/care-gaps`, `/patients/{id}/campaigns`, `/patients/{id}/call-history`; `POST /patients`, `/patients/import`, `/patients/{id}/care-gaps`; `PATCH /care-gaps/{id}`. Patient details are read-only |
| Campaigns | `GET /campaigns`, `/campaigns/{id}`, `/campaigns/{id}/members`, `/campaigns/{id}/capacity`, `/campaigns/{id}/call-plan`, `/campaign-call-plan` (the form's preview), `/campaign-scenarios` (automated campaigns), `/campaigns/{id}/candidates`, `/campaign-eligibility`; `POST /campaigns`, `PATCH /campaigns/{id}`, `DELETE /campaigns/{id}` (Admin); `POST /campaigns/{id}/submit`, `/approve`, `/approve-and-start`, `/reject`, `/send-back`, `/reopen`, `/start`, `/complete`, `/build-members`, `/run-batch`, `/members`, `/members/remove`, `/add-slots`; `PUT /campaigns/{id}/selection`; `PATCH /campaign-members/{id}` (pause/resume, or an automated campaign patient's `scenario`) |
| Chat | `GET /chat/threads`, `/chat/threads/{member_id}`; `POST /chat/threads/{member_id}/conversations`, `/chat/conversations/{id}/messages`, `/chat/conversations/{id}/end` |
| Browser call | `WS /browser-call/ws` |
| Calls and conversations | `GET /outreach-attempts`, `/call-outcomes`, `/conversations`, `/conversations/{id}`. The `POST`/`PATCH` routes here let an Admin write a call record by hand (for testing in Swagger) |
| Worklist | `GET /worklist`, `/worklist/{id}`, `/worklist/assignees`, `/worklist/alerts`; `POST /worklist`, `/worklist/{id}/start`, `/assign`, `/resolve`; `PATCH /worklist/{id}` (callback time) |
| Appointments | `GET /appointments`, `/appointment-slots`, `/appointment-slots/availability`, `/call-schedule/day`; `POST /appointments`, `/appointment-slots`, `/appointment-slots/{id}/reserve`; `PATCH /appointments/{id}` |
| Dashboard | `GET /dashboard/summary`, `/dashboard/calls-per-day`, `/dashboard/export/calls.csv` (filters: `campaign_id`, `language`, `date_from`, `date_to`) |
| Lookups | `GET /care-gap-types` |

`DEMO_DOCS_ONLY=true` makes Swagger list only the demo areas; the other routes keep working.

## Tables

| Tables | File |
|---|---|
| `app_users`, `system_settings`, `audit_events` | `app/access/models.py` |
| `care_gap_types`, `patients`, `patient_care_gaps` | `app/outreach/models/patients.py` |
| `campaigns`, `campaign_care_gaps`, `campaign_members` | `app/outreach/models/campaigns.py` |
| `outreach_attempts`, `conversations`, `conversation_turns`, `call_outcome_codes`, `call_outcomes` | `app/outreach/models/calls.py` |
| `worklist_items` | `app/outreach/models/worklist.py` |
| `appointment_slots`, `appointments` | `app/outreach/models/appointments.py` |

Schema changes go through Alembic (`alembic/versions`); `alembic upgrade head` applies them.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
```
