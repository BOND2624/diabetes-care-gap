# Diabetes Care-Gap Outreach: Integration Report

Inputs analysed: `frontend.zip` (React 19 + TS + Vite), `backend.zip` (FastAPI + SQLAlchemy 2 + Alembic),
`Database_Important_Tables_2.md` (single source of truth). **No separate Requirements document was
uploaded**; requirements were taken from the database document, the backend's own docstrings
(`enums.py` cites `docs/02-business-requirements.md`, which is not in the archive) and the READMEs.

Baseline before any change: backend **514 tests pass**, frontend **188 tests pass**, `tsc` clean.

---

## Part 1: Gap analysis (before changes)

### 1.1 Database: 17 tables vs. the document

| # | Table | ORM | Migration | Notes |
|---|---|---|---|---|
| 1 | app_users | yes | 0001, 0002, 0003 | Extra: lockout + temp-password expiry columns (security). |
| 2 | system_settings | yes | 0001 | **Gap:** any key and any value accepted by `PUT /settings/{key}`. |
| 3 | audit_events | yes | 0001 | **Gap:** successful sign-in not audited. |
| 4 | care_gap_types | yes | 0001, 0005 | A1c, Eye, KED, PCP. |
| 5 | patients | yes | 0001, 0004 | Extra `first_name`, `voice_consent` (doc §3 folds consent in). |
| 6 | patient_care_gaps | yes | 0001 | |
| 7 | campaigns | yes | 0001 | |
| 8 | campaign_care_gaps | yes | 0001 | |
| 9 | campaign_members | yes | 0001 | UQ(campaign_id, patient_id) present. |
| 10 | outreach_attempts | yes | 0001 | |
| 11 | conversations | yes | 0001 | **Gap:** doc says attempt `──1` conversation, but nothing enforces one per attempt. |
| 12 | conversation_turns | yes | 0001 | **Gap:** no UQ on (conversation_id, sequence_number). |
| 13 | call_outcome_codes | yes | 0001 | 36 codes incl. 6 barrier + 8 escalation codes. |
| 14 | call_outcomes | yes | 0001 | Partial unique index: one `is_primary` per attempt. |
| 15 | worklist_items | yes | 0001 | |
| 16 | appointments | yes | 0001 | Extra `slot_id` FK (needed to release a slot). |
| 17 | appointment_slots | yes | 0001 | |

`alembic upgrade head` on an empty DB followed by `compare_metadata` against the ORM showed **zero drift**.
Every table carries `updated_by` (FK app_users) and `updated_at` via `AuditColumns`.

### 1.2 Backend gaps

| Area | Gap |
|---|---|
| Errors | Backend returns `{"error","message"}`; the frontend only reads `detail`, so every server message was lost. |
| Campaigns | No **send-back** path (submitted → draft with a reason) although the frontend flow needs it. |
| Settings | No validation / whitelist; no `retry_spacing_hours` default; retry spacing not enforced by call gates; no service-health endpoint. |
| Audit | Filter by actor **id** and exact action only; screen filters by user email and partial action; response lacks the actor's email. |
| Worklist | Response lacks patient id, campaign id and timestamp, so the screen cannot say who the item is about. |
| Call history | No per-patient history endpoint (attempt + summary + barriers) – client would need N+1 calls. |
| Conversations / appointments | Responses lack patient id and campaign id needed by list screens. |
| Dashboard | No calls-per-day trend, no slot capacity; AI metrics never written by the call recorder, so the AI panel is always empty. |
| Integrity | Second conversation for one attempt is accepted. |
| Logging | No request logging / correlation id. |
| Data | Only 8 simulated call scripts (20+ required). Seed creates 120 patients, slots, lookups and one Admin, but **no campaigns, attempts, conversations, outcomes, worklist items or appointments**, and no non-admin users. |

### 1.3 Frontend gaps

| Area | Gap |
|---|---|
| HTTP client | `httpApi.ts` is a provisional guess: wrong paths (`/users` vs `/users/invite`, `/audit-log` vs `/audit-events`, `PUT /settings`), camelCase bodies, unwrapped arrays vs `Page<T>`. **No call would have worked against the real backend.** |
| Dev proxy | Rewrites `/api` → `/`, but the backend lives under `/api/v1`. |
| Mock by default | `.env.local` forces `VITE_USE_MOCK_API=true`; mock data is in-memory only. |
| Roles | `campaign_coordinator` role missing from types, labels and permissions. Staff cannot claim/resolve worklist items in the UI though the backend allows it. |
| Routing | `/` redirects every role to `/admin/users` (Forbidden for non-admins); Change-password, 403 and 404 pages link to `/dashboard`, which did not exist. |
| Screens missing | README: “Removed from this copy: Campaigns, Worklist, Call history and Dashboard”. Also no Patients, Conversations or Appointments screens, although the backend has full APIs for them. |
| Types | `sent_back` campaign status and `language` on campaigns are not in the database document. Worklist “notes” list has no table (doc §3: `worklist_notes` left out → use `resolution_notes`). |

### 1.4 Plan (feature by feature)

1. Backend contract fixes: settings validation + health, send-back, audit filters, enriched list responses, call-history, trend/capacity, AI metrics, login audit, request logging.
2. Migration 0006: one conversation per attempt; unique turn sequence.
3. Seed: 24 conversation scenarios; demo users; 5 campaigns across every status; calls run through the real orchestrator; appointments, outcomes, escalations, resolved/claimed worklist items; spread over 14 days.
4. Frontend: real HTTP adapter (snake_case ↔ camelCase), error parsing, proxy, roles, routing.
5. Frontend screens: Dashboard, Campaigns (list/form/detail/approve/send back/build/start/run/complete), Patients (list/detail/care gaps/call history), Conversations (list/transcript/outcomes), Worklist (claim/callback/priority/resolve), Appointments (list/status/book).
6. Tests for every new endpoint and screen; run both suites; run the stack end to end.

---

## Part 2: What was done

Every change is a separate commit in this repository (`git log`); the first commit is the upload
exactly as received, so `git diff 9807df1 HEAD` shows every line changed (91 files, +6,056 / −518).
Original Windows (CRLF) line endings were preserved in the files that had them.

### 1. Completed features

| Area | Status |
|---|---|
| Sign-in, forced password change, lockout, session expiry | Working end to end against the real API |
| RBAC: Admin, Staff Coordinator (worklist, appointments, care-gap follow-up), Campaign Coordinator (campaigns and calls), Staff | Enforced by the API on every endpoint (role-coverage test); mirrored in menus, routes and buttons |
| Users: invite, role change, enable/disable, reset password | Working end to end |
| Campaigns: create, edit draft, submit, approve, **send back with reason**, build members, start, run batch, complete, pause/resume a member | Working end to end |
| Patients: search, record, care gaps (status edit), call history, appointments | New screens; identifiers masked for Staff |
| Conversations: list by campaign, transcript with safety flags, findings, AI metrics | New screens |
| Worklist: callbacks / escalations / follow-ups, claim, resolve with notes, priority, callback time, book appointment | New screen |
| Appointments: list, attended / no-show / cancel, booking from the worklist | New screen |
| Dashboard: KPIs, funnel, calls per day, care gaps, outcomes, barriers, escalations, slot capacity, AI performance, campaign filter | New screen |
| Audit log: every write plus sign-ins and failed attempts; filter by email, action, dates | Working end to end |
| Settings: validated, saved atomically, retry spacing enforced; honest service health | Working end to end |
| Synthetic data: 120 patients, 24 conversation scenarios, 6 campaigns, ~170 calls, outcomes, escalations, appointments | `python -m app.outreach.seed --demo` |

### 2. Database changes

| Change | File | Why |
|---|---|---|
| Migration **0006**: `UNIQUE(conversations.attempt_id)` and `UNIQUE(conversation_turns.conversation_id, sequence_number)` | `backend/alembic/versions/0006_one_conversation_per_attempt.py`, `app/outreach/models/calls.py` | The document defines attempt `──1` conversation; nothing enforced it, and two turns could share a position. The upgrade refuses (naming the ids) rather than deleting data if duplicates already exist. |
| Service guard: second conversation for an attempt → `409 conversation_exists` | `app/outreach/calls.py` | Clean error instead of an integrity failure. |
| `pool_pre_ping=True` | `app/core/database.py` | Found in the E2E run: after a PostgreSQL restart/failover, pooled dead connections caused 500s. |
| New setting key `retry_spacing_hours` (default 24) in `system_settings` | `app/access/system_settings.py` | The screen showed it, but it was neither stored as a default nor enforced. |

No table was added or removed: the schema stays at **exactly the 17 tables** of the database document
(`tests/architecture/test_design.py` asserts this). Verified on SQLite and **PostgreSQL 16**: upgrade
0001→0006, downgrade to 0005, upgrade again; `compare_metadata` reports zero drift.

### 3. Backend changes (and why)

| Change | Files | Why |
|---|---|---|
| Settings whitelist + validation (ranges, HH:MM, window order), atomic `PUT /settings`, audit with old→new value, `GET /settings/health` | `access/system_settings.py`, `api/routers/settings.py`, `api/schemas/access.py` | Any key/value was accepted; moving the window key-by-key could be rejected depending on order; health was hard-coded in the UI. |
| Retry-spacing call gate | `outreach/call_gates.py` | Setting existed but had no effect. |
| `POST /campaigns/{id}/send-back` (Admin, reason required, submitted→draft, reason in audit log); `send_back_reason`, `created_by_name`, `approved_by_name` on campaigns | `outreach/campaigns.py`, `api/routers/campaigns.py`, `api/schemas/campaigns.py` | Approval needs a way to return a campaign. No new status: the DB document has none. |
| Campaign date and calling-window validation on create **and** edit | `outreach/campaigns.py` | Edit had no validation; create did not check the window. |
| **Bug fix:** a simulated call whose script ends before a decision is saved as `CALL_DROPPED_PENDING` | `conversation/worker.py` | Previously raised, returned 500 and rolled back the **whole batch** (≈8% flaky test in the original suite). |
| **Bug fix:** never offer, hold or book a slot that has passed | `outreach/appointments.py`, `conversation/adapters/database_scheduler.py`, `api/routers/appointments.py` (`from_date`) | Slots are seeded once; after three weeks the agent would have offered past dates first. |
| Audit: `user.sign_in` and `user.sign_in_failed` events; `actor_email` / `action_contains` filters; `actor_email` in responses | `access/app_identity.py`, `api/routers/audit.py` | The Audit Log screen filters by email and partial action and promises "every sign-in". |
| Patient and campaign on worklist, conversation and appointment rows; outcome labels/categories on conversation detail; `?search=` on patients | `reporting/context.py` (batched lookups, no N+1), routers | List screens could not show who an item is about. |
| `GET /patients/{id}/call-history` | `reporting/call_history.py`, `api/routers/patients.py` | One query instead of N+1 calls from the browser. |
| `GET /dashboard/calls-per-day`, `GET /dashboard/capacity` | `reporting/dashboard.py`, `api/routers/dashboard.py` | Trend and capacity panels had no data source. |
| Calls record AI metrics: measured per-turn latency, token counts (estimated, ≈4 chars/token, until the Azure client reports usage), safety pass = every flagged line was escalated | `conversation/recorder.py`, `state.py`, `worker.py` | The AI-performance panel was always empty. |
| Request logging with `X-Request-ID`; logs the route **template**, never ids or query strings | `core/request_logging.py`, `main.py` | No request logs; the logging rule forbids patient data in logs. |
| 24 conversation scenarios; demo seeder | `domains/diabetes_care_gaps/seed/simulated_calls.py`, `conversation/demo_seed.py`, `outreach/seed.py --demo` | 20+ scenarios and populated sample data required. |

### 4. Frontend changes (and why)

| Change | Files | Why |
|---|---|---|
| HTTP client rewritten to the real contract (paths, methods, `Page<T>`, snake_case ↔ camelCase in one place) | `src/api/httpApi.ts` | The provisional client matched no backend endpoint. |
| Error parsing reads the backend's `{error, message}` | `src/api/http.ts` | Every server message was replaced by "The request failed". |
| Base URL `/api/v1`; dev proxy no longer strips the prefix; real API is the default | `http.ts`, `vite.config.ts`, `.env.example` | Requests could not reach the API. |
| Types aligned to the DB document (`campaign_coordinator` added; `sent_back` status and campaign `language` removed; worklist notes → `resolutionNotes`) | `src/api/types.ts`, `client.ts` | Single source of truth. |
| Permissions: Campaign Coordinator = Staff Coordinator; Staff may claim/resolve (backend rule) | `src/lib/permissions.ts`, `format.ts` | UI disagreed with the API. |
| Routes, menu and landing page `/dashboard` for every role | `AppRoutes.tsx`, `AppLayout.tsx`, `LoginPage.tsx` | Non-admins landed on a Forbidden page; links pointed to a missing `/dashboard`. |
| New screens: Dashboard, Campaigns (list/form/detail), Patients (list/detail), Conversations (list/detail), Worklist, Appointments, booking form | `src/features/{dashboard,campaigns,patients,conversations,worklist,appointments}` | Removed from this copy or never built. Built from the existing components and CSS so the design is unchanged. |
| Mock API brought to the same interface and rules (kept for tests/offline only) | `src/api/mock/*` | Tests and offline work. |

### 5. API inventory (68 endpoints, 6 new)

| Method | Path (under /api/v1) | Roles | |
|---|---|---|---|
| GET | `/appointment-slots` | All roles |  |
| POST | `/appointment-slots` | Admin |  |
| POST | `/appointment-slots/{slot_id}/reserve` | Coordinators, Admin |  |
| POST | `/appointments` | Coordinators, Admin |  |
| GET | `/appointments` | All roles |  |
| PATCH | `/appointments/{appointment_id}` | Coordinators, Admin |  |
| GET | `/audit-events` | Admin |  |
| POST | `/auth/change-password` | Any signed-in user |  |
| POST | `/auth/login` | Public |  |
| GET | `/auth/me` | Any signed-in user |  |
| GET | `/call-outcome-codes` | All roles |  |
| POST | `/call-outcome-codes` | Admin |  |
| PATCH | `/call-outcome-codes/{code}` | Admin |  |
| GET | `/call-outcomes` | All roles |  |
| PATCH | `/call-outcomes/{outcome_id}` | Coordinators, Admin |  |
| PATCH | `/campaign-members/{member_id}` | Coordinators, Admin |  |
| GET | `/campaigns` | All roles |  |
| POST | `/campaigns` | Coordinators, Admin |  |
| GET | `/campaigns/{campaign_id}` | All roles |  |
| PATCH | `/campaigns/{campaign_id}` | Coordinators, Admin |  |
| POST | `/campaigns/{campaign_id}/approve` | Admin |  |
| POST | `/campaigns/{campaign_id}/build-members` | Coordinators, Admin |  |
| POST | `/campaigns/{campaign_id}/complete` | Coordinators, Admin |  |
| GET | `/campaigns/{campaign_id}/members` | All roles |  |
| POST | `/campaigns/{campaign_id}/run-batch` | Coordinators, Admin |  |
| POST | `/campaigns/{campaign_id}/send-back` | Admin | **new** |
| POST | `/campaigns/{campaign_id}/start` | Coordinators, Admin |  |
| POST | `/campaigns/{campaign_id}/submit` | Coordinators, Admin |  |
| GET | `/care-gap-types` | All roles |  |
| POST | `/care-gap-types` | Admin |  |
| PATCH | `/care-gap-types/{code}` | Admin |  |
| PATCH | `/care-gaps/{care_gap_id}` | Coordinators, Admin |  |
| GET | `/conversations` | All roles |  |
| POST | `/conversations` | Coordinators, Admin |  |
| GET | `/conversations/{conversation_id}` | All roles |  |
| PATCH | `/conversations/{conversation_id}/close` | Coordinators, Admin |  |
| POST | `/conversations/{conversation_id}/turns` | Coordinators, Admin |  |
| POST | `/conversations/{conversation_id}/verify` | Coordinators, Admin |  |
| GET | `/dashboard/ai-performance` | All roles |  |
| GET | `/dashboard/calls-per-day` | All roles | **new** |
| GET | `/dashboard/capacity` | All roles | **new** |
| GET | `/dashboard/outcomes` | All roles |  |
| GET | `/dashboard/summary` | All roles |  |
| GET | `/outreach-attempts` | All roles |  |
| POST | `/outreach-attempts` | Coordinators, Admin |  |
| PATCH | `/outreach-attempts/{attempt_id}` | Coordinators, Admin |  |
| POST | `/outreach-attempts/{attempt_id}/outcomes` | Coordinators, Admin |  |
| GET | `/patients` | All roles |  |
| POST | `/patients` | Coordinators, Admin |  |
| POST | `/patients/import` | Coordinators, Admin |  |
| GET | `/patients/{patient_id}` | All roles |  |
| GET | `/patients/{patient_id}/call-history` | All roles | **new** |
| GET | `/patients/{patient_id}/care-gaps` | All roles |  |
| POST | `/patients/{patient_id}/care-gaps` | Coordinators, Admin |  |
| GET | `/settings` | Coordinators, Admin |  |
| PUT | `/settings` | Admin | **new** |
| GET | `/settings/health` | Admin | **new** |
| PUT | `/settings/{key}` | Admin |  |
| GET | `/users` | Admin |  |
| POST | `/users/invite` | Admin |  |
| GET | `/users/roles` | Admin |  |
| PATCH | `/users/{user_id}` | Admin |  |
| POST | `/users/{user_id}/reset-password` | Admin |  |
| GET | `/worklist` | All roles |  |
| POST | `/worklist` | Coordinators, Admin |  |
| PATCH | `/worklist/{item_id}` | Coordinators, Admin |  |
| POST | `/worklist/{item_id}/claim` | All roles |  |
| POST | `/worklist/{item_id}/resolve` | All roles |  |
Total: 68 endpoints

Plus `GET /health` (unversioned, public).

### 6. Security review

| Topic | Finding |
|---|---|
| Authentication | bcrypt hashes; JWT with expiry; temporary passwords shown once, valid 24 h, forced change; lockout after 5 failures (15 min); same answer for unknown and locked accounts. App refuses to start outside `local` with the default `TOKEN_SECRET`. |
| Authorization | Every endpoint depends on a role check; `test_role_rules_cover_every_endpoint` fails if a new endpoint has no rule (all 6 new ones are covered and tested × 4 roles). Users with `must_change_password` get 403 until they change it. UI hiding is cosmetic only. |
| Patient data | Phone and birth date masked for Staff (API and mock). Patient utterances and barrier statements redacted before storage. Patient search limited to id and first name. Logs carry route templates only. Validation errors echo field names, never values. `%`/`_` in search terms are escaped. |
| Audit | Append-only; now includes sign-ins and failed attempts; demo backdating never edits audit rows. |
| Session | Token kept in memory only (never localStorage): no XSS-readable token, but a reload signs out (by design of the original code). |
| Dependencies | `npm audit --omit=dev`: 0 vulnerabilities. `pip-audit -r requirements.txt`: no known vulnerabilities. |
| Open items | No rate limit beyond the per-account lockout; JWT cannot be revoked before expiry (disabling a user is checked on each request, which mitigates this); CORS list must be set per environment. |

### 7. Testing results

| Suite | Before | After |
|---|---|---|
| Backend `pytest` (unit, API, scenarios, architecture) | 514 passed | **626 passed** |
| Backend `ruff check` | clean | clean |
| Frontend `vitest` | 188 passed | **211 passed** |
| Frontend `tsc --noEmit`, `eslint`, `vite build` | clean | clean |
| Migrations on PostgreSQL 16 and SQLite (up, down, up; drift check) | – | pass, zero drift |
| Demo seed on PostgreSQL and SQLite, run twice (idempotent) | – | pass; all invariants hold (one headline per call, ≤ max attempts, no open conversations, no past bookings) |
| **End to end** (PostgreSQL → FastAPI → Vite proxy → Chromium) as Admin, Coordinator, Staff: first sign-in and password change, dashboard, approve + build members, run batch, sent-back banner, conversations + transcript, patient search + history, claim/resolve, book + mark attended, invite user, audit filters, settings save + validation, RBAC (Forbidden page, no Approve button for coordinators, masked identifiers and no priority control for Staff) | – | **pass, 0 console errors, 0 server errors** |

Pre-existing flaky test fixed (see Backend changes: undecided call rolled back the batch).

### 8. Remaining issues

1. **Requirements document not supplied.** Work followed the database document, code docstrings and READMEs; please share it if any rule differs.
2. **Azure mode is not implemented.** `app/ai` clients are stubs in the original code; with `PROVIDER_MODE=azure` real calls, real token usage and real latency still need writing. Token counts in mock mode are estimates; latency is real but tiny.
3. **Page reload signs the user out** (in-memory token). If unwanted, restore the session with `GET /auth/me` and a short-lived `sessionStorage` token.
4. **Dashboard filters** cover campaign only; date range and language filters would need backend query parameters.
5. **No scheduler process in this repo**: daily batches (`queue_all_running_campaigns`) and nightly closure (`run_nightly_closure`) exist as functions but need a cron/Container Apps job.
6. Slots are seeded once for 21 days; add slots via `POST /appointment-slots` (Admin, API only, no screen yet) or a recurring job.
7. `npm run generate:api` (OpenAPI-generated types) is not used; types are hand-written and pinned by `httpApi.test.ts`.

### 9. Deployment steps

**Local**
```bash
# Backend (Python 3.12+)
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set DATABASE_URL, TOKEN_SECRET, SEED_ADMIN_EMAIL
alembic upgrade head
python -m app.outreach.seed --demo   # prints temporary passwords once
uvicorn app.main:app --port 8000

# Frontend (Node 22.22.2+ or 24.15+; vitest 5 and jsdom 30 need it)
cd frontend
npm ci
cp .env.example .env.local      # VITE_USE_MOCK_API=false
npm run dev                     # http://localhost:5173
```

**Azure / production**
1. PostgreSQL Flexible Server; set `DATABASE_URL=postgresql+psycopg://…?sslmode=require`.
2. Secrets in Key Vault: `TOKEN_SECRET` (long random), Azure service keys; `ENVIRONMENT=prod`.
3. Backend container: `alembic upgrade head` as a release step, then `uvicorn app.main:app --host 0.0.0.0 --port 8000` (2+ workers behind the ingress). Health probe `GET /health`.
4. Seed once without `--demo` in production: `python -m app.outreach.seed` (creates lookups, first Admin). Use `--demo` only in demo environments: it creates synthetic people and calls.
5. `CORS_ORIGINS=["https://<frontend-host>"]`.
6. Frontend: `VITE_USE_MOCK_API=false VITE_API_BASE_URL=https://<api-host>/api/v1 npm run build`, serve `dist/` from Static Web Apps or a CDN with SPA fallback to `index.html`.
7. Schedule `queue_all_running_campaigns` (calling hours) and `run_nightly_closure` (nightly).
8. Run the server on clinic time (`TZ`), as `call_gates.py` notes.
