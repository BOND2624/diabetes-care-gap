# Cleanup plan

How this list was made: a static import graph of the backend (`app.main`, `app.jobs`,
`app.outreach.seed`, Alembic) and the frontend (`src/main.tsx`), a search for top-level backend
symbols used nowhere, and the API calls in `frontend/src/api/httpApi.ts` compared with every
backend route. No backend module is fully dead: the domain pack loads through `import_module`.

This folder is **not a git repository**, so a deletion here cannot be undone. Run `git init` and
make a first commit (or copy the folder) before deleting anything.

---

## Tier 1: safe to delete (build output, copies from another machine, old history)

| Path | Size | Why |
|---|---|---|
| `backend/.venv/` | 132 MB | Built on another PC (`C:\Users\45156`, Python 3.14.7) and broken here. Rebuild it with `python -m venv .venv` and `pip install -r requirements.txt` |
| `frontend/node_modules/` | 196 MB | Reinstall with `npm ci`. It works today, but it doesn't belong in a copy you share |
| `backend/care_gap_outreach.egg-info/` | 19 KB | Created by `pip install -e .` |
| every `__pycache__/` outside `.venv` | 25 folders | Python bytecode cache |
| `backend/dev.db` | 1.2 MB | Local SQLite data. Rebuild it with `alembic upgrade head` and `python -m app.outreach.seed --demo` (this drops the demo history) |
| `deliverables/` | 11 MB | Old `.patch` files, a git log printout and before/after screenshots from earlier sessions. Nothing reads them |
| `Flow.txt` | 12 KB | Out of date: it describes claiming items, campaigns with several care gaps, and "no verification lock", none of which is true now. `README.md` replaces it |
| `INTEGRATION_REPORT.md`, `CHAT_INTEGRATION.md`, `UI_REDESIGN.md` | 57 KB | Reports on past change rounds. Keep any part still useful by moving it into `README.md` |
| `use-tools.ps1` | 1 KB | Points to `D:\diabetes_care_gap_tools`, which doesn't exist on this PC |

`backend/.env` is not on this list, but it holds live Azure, Twilio and Edesy keys. Leave it out
of any copy you share, and rotate the keys if it has already been shared.

## Tier 2: dead code (nothing in the app uses it; deleting it needs small test edits)

| Where | What |
|---|---|
| `frontend/src/components/BarList.tsx` (and its test in `components/charts.test.tsx`) | Only a test uses it |
| `backend/app/voice_agent/domain.py` | `EscalationTicket`, `Enrollment`, `CallAttempt`, `OPEN_ENROLLMENT_STATUSES`: copied over from the voice-agent project and never used |
| `backend/app/telephony/contract.py` | `UnknownCallError`: never raised |
| `backend/app/api/dependencies.py` + `access/roles.py` | `CampaignPlanner`, `WorklistSupervisor`, `WorklistWorker` and the role checks behind them: every endpoint uses permissions now |
| `backend/app/access/identity.py` | The `IdentityProvider` protocol: a placeholder for Entra ID, implemented by nothing else |
| `backend/app/ai/providers.py` | `get_voice_agent`, `get_content_search` (tests only), plus `MockVoiceAgent`, `MockContentSearch` and the `VoiceAgent`/`ContentSearch` protocols in `conversation/adapters/` |
| `backend/app/core/config.py` | Settings no code reads: `foundry_hosted_agent_name`, `azure_service_bus_queue`, `applicationinsights_connection_string`. The `demo_docs_only` comment points to `scripts/start-demo.ps1`, which doesn't exist |
| `backend/.env.example` | `TWILIO_*`, `EDESY_*`, `PUBLIC_BASE_URL` and `AZURE_OPENAI_PATIENT_DEPLOYMENT` are read by nothing (the settings ignore unknown names) |
| `frontend/package.json` | The `generate:api` script writes to `src/api/generated/`, which nothing uses |
| `frontend/src/api` (`client.ts`, `httpApi.ts`, `mock/`) | Methods no screen calls: `submitCampaign`, `approveCampaign`, `sendBackCampaign`, `startCampaign`, `completeCampaign`, `reopenCampaign`, `buildCampaignMembers`, `runCampaignBatch`, `listCallablePatients`, `previewCall`, `finishCall`, `getAgentCalendar`, `getCallSchedule`, `getWorklistItem` |

## Tier 3: stubs and old features (product decision first)

| Area | State | Decide |
|---|---|---|
| `PROVIDER_MODE=azure`: `app/ai/azure_openai.py`, `azure_search.py`, `foundry_telephony.py`, `foundry_voice_agent.py`, `ServiceBusJobQueue` in `outreach/job_queue.py`, and the `REQUIRED_FOR_AZURE` check | Every method raises `NotImplementedError`. The real AI path is the realtime engine (`voice_agent/`), which doesn't use these | Delete them if real phone calls will come through the realtime agent rather than Foundry |
| `app/telephony/README.md` | Describes Twilio/Edesy adapters that aren't in this repo (`contract.py` and `chat.py` are used, so keep those) | Delete the README, or keep it as the plan |
| Patient-call preview: `api/routers/patient_call.py`, `conversation/live_call.py`, `tests/scenarios/test_patient_call.py` | No screen calls them (the Chat page replaced them) | Delete |
| Old campaign flow: the `/submit`, `/approve`, `/send-back`, `/start`, `/build-members`, `/run-batch` endpoints and the `SUBMITTED`/`APPROVED` statuses | The UI uses `approve-and-start` and `reject` only. Many tests and `demo_seed` still use the old flow | Keep for now. Removing them is a refactor (a migration plus test rewrites) |
| Raw write endpoints in `api/routers/outreach.py` (POST/PATCH `outreach-attempts`, `outcomes`, `conversations`, `verify`, `turns`, `close`) | Only Swagger and tests use them, and they let a user make up call records | Delete them, or make them Admin-only |
| Endpoints no screen calls: `dashboard/outcomes`, `ai-performance`, `dashboard/capacity`, `users/roles`, `PUT /settings/{key}`, `POST /worklist`, `GET /worklist/{id}`, `/agent-calendar`, `/call-schedule` (range), `appointment-slots` POST/reserve/next-dates, `lookups` POST/PATCH, `call-outcome-codes` | Tested, but no screen calls them | Keep anything meant for the Swagger demo, delete the rest |
| Adding patients and care gaps (`POST /patients`, `/patients/import`, `/patients/{id}/care-gaps`) | The README says coordinators can add patients, but no screen does it | Build the screen, or remove the claim from the README. Keep the endpoints |
| Two agent engines (scripted and realtime) | Both work. They have different safety lists (see the review) | Pick one, or share one safety list between them |
