# Frontend Demo

## Against the real backend (default)
```bash
# terminal 1, in backend/: database, demo data, API on :8000
alembic upgrade head
python -m app.outreach.seed --demo      # prints the temporary passwords once
uvicorn app.main:app --port 8000
# terminal 2, in frontend/
npm install
npm run dev                              # http://localhost:5173, proxies /api to :8000
```
Sign in as `admin@example.com` with the printed temporary password; you are asked to choose a
new one. Demo users: `coordinator@example.com` (Staff Coordinator), `campaigns@example.com` (Campaign
Coordinator), `outreach@example.com` (Staff).

The session token is kept in memory only, so reloading the page signs you out (by design).
While you work, the session renews itself (`POST /auth/refresh`), so it does not expire. After 28
minutes without a click or key press a warning appears ("Are you still there?"); at 30 minutes you
are signed out, and signing in again returns you to the same page.

## Offline, with the mock API
Set `VITE_USE_MOCK_API=true` in `.env.local`. Data is in memory and resets on reload.
Demo login: `admin@example.test` / `Admin#Pass1234` (others are listed on the login page).

## Screens
| Screen | Route | Who |
|---|---|---|
| Sign-in, change password | `/login`, `/change-password` | Everyone |
| Dashboard (funnel, care gaps, outcomes, barriers, escalations, capacity, AI performance) | `/dashboard` | All roles |
| Campaigns: list, create/edit draft, submit, approve, send back, build members, start, run batch, complete | `/campaigns` | View: all; act: coordinators; approve: Admin |
| Patients: search, record, care gaps, call history, appointments | `/patients` | All roles (identifiers masked for Staff) |
| Conversations: list, transcript, findings, AI metrics | `/conversations` | All roles |
| Worklist: claim, resolve with notes, callback time, book appointment (no priority: staff decide the order) | `/worklist` | Claim/resolve: all; the rest: coordinators |
| Appointments: list, attended / no-show / cancel | `/appointments` | View: all; act: coordinators |
| Admin: users, audit log, settings and service health | `/admin/*` | Admin |
