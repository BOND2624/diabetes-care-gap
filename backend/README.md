# Backend

| Package | Role | May import domains? |
|---|---|---|
| `app/core` | settings, logging, db session, security, errors, redaction | no |
| `app/api` | `routers/` (one per API area), `schemas/` (Pydantic), `dependencies.py` | no |
| `app/access` | sign-in, role enforcement, users, audit log, settings | no |
| `app/outreach` | `models/`, campaigns, eligibility, call gates, batches, job queue, outcomes, worklist, appointments, closure, seed, enums | no |
| `app/conversation` | `orchestrator.py` (plain Python, no LangGraph), `state.py`, `tools.py`, `worker.py`, `recorder.py`, `nodes/`, `adapters/` (Protocols and mocks) | no |
| `app/ai` | prompts, extraction schemas, `providers.py` (the offline dialer, model and reminder sender the batch calls use) | no |
| `app/voice_agent`, `app/telephony` | the Azure OpenAI realtime voice agent used by Chat, and the media-channel contract it talks through | no |
| `app/reporting` | read-only dashboard queries | no |
| `app/domains/<name>` | domain pack: rules config, questionnaire, scripts, seed | yes (loaded by `DOMAIN_PACK`, not imported by shared code) |

Tests: `tests/unit`, `tests/api`, `tests/scenarios` (conversation), `tests/architecture`.

## Run locally
```
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.outreach.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8011
```
The seed creates the first Admin and loads 120 dummy patients. It reads `.env` (`.env.example` is the template). The first Admin's email is `SEED_ADMIN_EMAIL`; their temporary password is generated and printed once. If it is lost or has expired, run `python -m app.outreach.seed --reset-admin-password`. Local work uses SQLite (`dev.db`), and `DATABASE_URL` points at PostgreSQL on Azure.

Swagger is at `http://127.0.0.1:8000/docs`, the API at `/api/v1`.

### Demo data
`python -m app.outreach.seed --demo` also creates three demo users (Staff Coordinator, Campaign
Coordinator, Staff; temporary passwords printed once), six campaigns in every status, and about
170 calls over five weeks run through the real call pipeline using all 24 scripted scenarios
(`app/domains/diabetes_care_gaps/seed/simulated_calls.py`), with outcomes, escalations, worklist
activity and appointments. It runs once: when campaigns exist it does nothing.

### Starting campaigns over
`python -m app.outreach.seed --clean` removes every campaign, call (attempts, conversations,
transcripts, coded outcomes), worklist item and appointment. It keeps users, settings, patients,
their care gaps and the appointment slots, and puts back what the removed rows had changed: every
slot is free again and every care gap is open again, as the seed loads them. Patients' consent and
contact details are not touched. It asks for confirmation first; add `--yes` to skip the question
(e.g. in a script). The run is written to the audit log (`seed.clean`). Afterwards `--demo` can
load the demo campaigns again.

### Scheduled jobs (`app/jobs.py`)
Two jobs run once a day:

| Job | Command | What it does |
|---|---|---|
| Daily calls | `python -m app.jobs daily-calls` | Queues the calls of every running campaign and makes them (simulated: a mock dialer and the approved-script agent). Every calling rule applies: dates, calling window, daily limit, attempts, retry spacing, consent |
| Nightly check | `python -m app.jobs nightly-closure` | Adds a follow-up item for each past visit not confirmed as attended, and closes members whose care gaps are all closed |

How to run them:
- **Locally:** `python -m app.jobs schedule` keeps running and starts each job once a day at
  `DAILY_CALLS_AT` and `NIGHTLY_CLOSURE_AT` (server local time, defaults 09:00 and 02:00). If it
  starts after a job's time and the job has not run that day, it runs it straight away.
- **With cron / Windows Task Scheduler:** call the one-job commands at the times you want.
- **On Azure:** a Container Apps Job per command with a cron schedule, e.g. `0 9 * * *` and `0 2 * * *`.

Each run is written to the audit log (`job.daily_calls`, `job.nightly_closure`) with its counts.
The scheduler reads the log to see whether a job already ran today, so restarting it never runs a
job twice on the same day. A failing job is logged and tried again on the next check.

## APIs for the first screens
| Screen | Method and path | Who |
|---|---|---|
| Login | `POST /auth/login`: returns the token, `role` and `screens` (first entry is the landing screen) | Everyone |
| Login | `POST /auth/change-password`: required when `must_change_password` is true | Signed in |
| Login | `GET /auth/me`: current user and `screens` after a page refresh | Signed in |
| Invite | `POST /users/invite`: `email`, `username`, `role`; returns the generated `user_id` and `temporary_password` (shown once, valid 24 hours) | Admin |
| Invite | `POST /users/{id}/reset-password`: returns a new `temporary_password` and clears any lockout | Admin |
| Patient | `GET /patients`, `GET /patients/{id}`, `GET /patients/{id}/care-gaps` | All roles |
| Patient | `POST /patients`, `POST /patients/import`. No update at all: patient details, phone number included, come from the source data and are read-only | Coordinators, Admin |
| Campaign | `GET /campaigns`, `GET /campaigns/{id}`, `GET /campaigns/{id}/members` | All roles |
| Campaign | `POST /campaigns` (with the selected patients), `PATCH /campaigns/{id}` (a draft) | Coordinators, Admin |
| Campaign | `POST /campaigns/{id}/approve-and-start`, `/reject` (with a reason), `PUT /campaigns/{id}/selection`, `POST /campaigns/{id}/members` and `/members/remove` | Admin |
| Campaign | Older steps kept for campaigns made before: `/submit`, `/approve`, `/send-back`, `/start`, `/build-members`, `/run-batch`, `/complete`, `/reopen` | as before |
| Conversation | `GET /conversations?campaign_id=&patient_id=`, `GET /conversations/{id}` (transcript and outcomes) | All roles |
| Patient | `GET /patients?search=` (MRN, whole or part), `GET /patients/{id}/call-history` | All roles |
| Worklist | `GET /worklist`; `GET /worklist/assignees` and `POST /worklist/{id}/assign` (no claiming: a coordinator assigns each item); `POST /worklist/{id}/resolve` (the person it is assigned to, or a coordinator) | All roles view; coordinators and Admin assign |
| Worklist | `POST /worklist`, `PATCH /worklist/{id}` (callback time). Items have no priority: staff decide the order; the list shows the least recently touched first | Coordinators, Admin |
| Appointments | `GET /appointments`, `GET /appointment-slots?from_date=` | All roles |
| Appointments | `POST /appointments`, `PATCH /appointments/{id}` | Coordinators, Admin |
| Dashboard | `GET /dashboard/summary`, `/calls-per-day`. Filters: `campaign_id`, `language`, `date_from`, `date_to` (inclusive, UTC days). Dates narrow calls (dial time) and appointments (visit time); eligibility, open worklist and care gaps are the current state | All roles |
| Dashboard | `GET /dashboard/export/calls.csv` (same filters): one row per call, patients by id only, cells safe from spreadsheet formulas; each export is in the audit log | All roles |
| Settings | `GET /settings` (Coordinators, Admin); `PUT /settings` (all at once, validated), `GET /settings/health` | Admin |
| Audit | `GET /audit-events?actor_email=&action_contains=&from=&to=` | Admin |

Roles: `admin`, `staff_coordinator`, `campaign_coordinator`, `staff` (rules in `app/access/roles.py`):

| Role | Can do |
|---|---|
| Admin | Everything, plus approve / send back campaigns, users, audit log, settings |
| Campaign Coordinator | Create, edit, submit, build, start, run and complete campaigns; add patients and care gaps; call records. Views the worklist but does not work it |
| Staff Coordinator | Supervises the worklist and the Staff: create items, callback times, resolve any item, book and update appointments, update care-gap status. Cannot create or run campaigns |
| Staff | View everything (phone and birth date masked); resolve the worklist items assigned to them |
 `username` on the invite screen is stored in `app_users.full_name`, and sign-in uses the email.

## The realtime voice agent
Set `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_REALTIME_DEPLOYMENT` in `.env`
and the Chat uses the Azure OpenAI realtime agent (`AGENT_ENGINE=auto`, or force it with
`realtime`); without them, or with `AGENT_ENGINE=scripted`, it uses the approved-script agent.
Batch calls are always simulated: no phone line is connected yet.

## Writing call records by hand
`/outreach-attempts`, `/call-outcomes` and the `POST`/`PATCH` routes under `/conversations` let
an Admin write a call record directly (for testing in Swagger). Everyone who views conversations
can read them.

## Where each table lives
| Tables | File |
|---|---|
| `app_users`, `system_settings`, `audit_events` | `app/access/models.py` |
| `care_gap_types`, `patients`, `patient_care_gaps` | `app/outreach/models/patients.py` |
| `campaigns`, `campaign_care_gaps`, `campaign_members` | `app/outreach/models/campaigns.py` |
| `outreach_attempts`, `conversations`, `conversation_turns`, `call_outcome_codes`, `call_outcomes` | `app/outreach/models/calls.py` |
| `worklist_items` | `app/outreach/models/worklist.py` |
| `appointments`, `appointment_slots` | `app/outreach/models/appointments.py` |
