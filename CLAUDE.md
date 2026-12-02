# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Care Gap Outreach: a diabetes care team's app. Campaigns pick patients with an open care gap, a
voice agent calls them (verifies identity, explains the gap, books a visit), and anything that
needs a person becomes a Worklist item. All patient data is synthetic. `README.md` describes every
screen and rule; `backend/README.md` and `frontend/README.md` cover each half.

## Commands

Windows; run backend commands from `backend/` with the venv's Python (`.\.venv\Scripts\python.exe`,
shown below as `python`).

```powershell
# backend/
python -m pytest -q                                   # all tests (~2-4 min)
python -m pytest -q tests/scenarios/test_chat.py::test_name   # one test
python -m pytest -q -k "browser_call"                 # by name
python -m ruff check app tests                        # lint (line length 100)
python -m alembic upgrade head                        # migrate (SQLite dev.db locally)
python -m app.outreach.seed --demo                    # demo users + data (prints temp passwords once)
python -m app.outreach.seed --clean                   # drop campaigns/calls, keep users & patients
python -m uvicorn app.main:app --port 8011            # API at /api/v1, Swagger at /docs
python -m app.jobs daily-calls | agent-calls | nightly-closure | schedule

# frontend/
npm test                                              # vitest
npx vitest run src/features/campaigns                 # one folder / file
npm run typecheck ; npm run lint ; npm run build
$env:API_PROXY_TARGET="http://localhost:8011"; npx vite --port 5181
```

`VITE_USE_MOCK_API=true` in `frontend/.env.local` runs the screens on an in-memory mock (no
backend). `backend/.env` and `frontend/.env.local` hold real keys and are git-ignored.

## Architecture

**Backend (`backend/app`)**, FastAPI + SQLAlchemy 2 + Alembic:
- `api/` routers are thin: permission dependencies (`api/dependencies.py`) plus a call into a
  domain module. Every route must appear in `tests/api/test_role_access.py` (a test fails when a
  new route has no role rule).
- `access/` sign-in (JWT), roles and per-user permissions, audit log (`log_audit`), system settings.
- `outreach/` the core domain: campaigns and their status machine (`campaigns.py`), patient
  selection (`eligibility.py`), call gates (`call_gates.py`), outcomes, worklist and auto-assignment
  (`worklist.py`, `assignment.py`), appointments and slots, the agent's 10-minute call-slot calendar
  (`agent_calendar.py`), and the agent call planner (`call_planner.py`, rules and scenarios in
  `backend/docs/agent-call-planner.md`): it shares the slots between running campaigns and is
  worked out from saved state on every read (no table), so every change is in the next plan.
  Campaigns have a `mode`: an **automated** campaign's calls (still made by the jobs, at the
  planner's slots) are the LLM agent talking to a simulated patient: `outreach/scenarios.py` (the
  scenarios and their mix, `campaign_members.scenario`) and `conversation/simulation.py` (the
  patient played by a chat model, driving `live.service` like the Chat; hooked in `worker.py`).
  Tests plug in `simulation.use_patient_model` and a fake agent; never run it on a real model.
- `domains/diabetes_care_gaps/` is the domain pack (rules, approved scripts, seed data), loaded via
  `DOMAIN_PACK` / `outreach/pack.py`. Shared packages must never import `app.domains`
  (`tests/architecture/test_boundaries.py`). `test_design.py` pins the exact table list: a new table
  must be added there too.

**Two conversation engines** answer the same turn-based interface (`conversation/live/engines.py`),
and both report a `CallProgress` that one `CallRecorder` writes to the database:
- *scripted*: `conversation/orchestrator.py` + `nodes/`, deterministic and offline. Used by the
  calling jobs, demo seed, and Chat when Azure isn't configured.
- *realtime*: `voice_agent/` (Azure OpenAI realtime). `prompt.py` is the system prompt; `tools.py`
  is the code-checked toolkit (every fact the model records must be in the patient's words; tools
  return the exact line to say); `realtime/session.py` drives the model and filters replies.
- Anything that must be the same every call is decided in code, not by the model:
  `guardrails.py` (shared `SafetyGuard`: emergency/crisis/opt-out/human/clinical patterns),
  `safety_monitor.py`, `greeting_gate.py` (busy, wrong number, voicemail before identity) and
  `call_conduct.py` (refuses DOB, "is this a scam", cancel/move visit, abuse). Both engines use
  these, so wording and outcomes match.
- Voice calls (audio) go further: `CallToolkit(exact_lines=True)` has the code speak every tool's
  line and end the call where the flow ends, `flow_gate` answers yes/no at the code's questions, and
  the session holds each reply's audio until its transcript passes the filler/repeat checks.
- `AGENT_ENGINE=auto|scripted|realtime` picks the Chat engine. The LLM agent runs on the chat
  model for the Chat (`AZURE_OPENAI_CHAT_DEPLOYMENT`, via the adapter
  `voice_agent/realtime/chat_completions.py`, which answers the session's realtime events from
  chat completions) and on the realtime model for Browser call (`AZURE_OPENAI_REALTIME_DEPLOYMENT`).
- The scenario list (38 scenarios, fixed lines, outcome codes, and the test proving each) is
  `backend/docs/agent-scenarios.md`; the manual walk-through is section 8 of `README.md`.

**Channels** implement `telephony/contract.py` `MediaChannel`: `telephony/chat.py` (text) and
`telephony/browser.py` (PCM16 24 kHz over the WebSocket in `api/routers/browser_call.py`). The
browser call is a real conversation: `service.open_voice_call` / `sync_voice_call` /
`finish_voice_call` run the Chat's `RealtimeEngine` on the audio line and record it the same way.

**Jobs** (`app/jobs.py`) run calls through `outreach/job_queue.py` (in-memory) and
`conversation/worker.py` with a simulated dialer; runs are logged as audit events and the
scheduler reads that log so restarts never repeat a run.

**Frontend (`frontend/src`)**, React 19 + strict TS, no UI library: screens use only the
`ApiClient` interface (`api/client.ts`), implemented by `api/httpApi.ts` (wire mapping) and
`api/mock/mockApi.ts` (same rules, used by tests). A new endpoint means updating `types.ts`,
`client.ts`, `httpApi.ts` and the mock. Menu and route guards: `features/auth/AppLayout.tsx`,
`AppRoutes.tsx`, `lib/permissions.ts`.

## Testing notes

- Realtime-agent tests never hit Azure: `tests/voice_agent/fakes.py` `FakeRealtimeModel` replays a
  script of `Say`/`Tool` outputs; `tests/scenarios/test_chat.py::use_fake_model` and
  `browser_call.use_connector_factory` plug it in. Don't run the real model or the servers unless
  asked.
- pytest-asyncio is strict: async tests need `@pytest.mark.asyncio`.
- `tests/conftest.py` lifts the campaign selection slot cap for most tests; mark a test
  `real_slot_limit` to check the real rule. The `running` fixture (a running campaign with one
  member) lives in `tests/scenarios/test_saved_calls.py`, shared via `tests/scenarios/conftest.py`.
- The call limit is fixed at 10 minutes in tests whatever `.env` says.

## Conventions

- Source files are mostly CRLF; keep the existing line endings when editing.
- `app/voice_agent/**` and `app/telephony/**` keep the voice-agent project's 120-column style
  (ruff per-file ignores).
- Schema changes go through a new Alembic revision in `backend/alembic/versions` (numbered
  `00NN_…`, `down_revision` the previous one).
- `main` holds the released version; feature work (e.g. the agent call scheduler) lives on its own
  branch until agreed.
