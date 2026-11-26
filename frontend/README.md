# Frontend (React + TypeScript, strict) - owner: Sushil

- `src/api` - `client.ts` (the interface screens use), `httpApi.ts` (real backend, /api/v1), `mock/` (offline and tests)
- `src/components` - shared UI only
- `src/features/` - one folder per screen area:
  - `auth` - email/password sign-in, change password, role-aware menu and route guards
  - `admin` - users and roles, audit log, settings (Admin only)
  - `campaigns` - create/edit form, list, approve, eligible/excluded tab
  - `worklist` - callbacks, escalations, follow-ups
  - `patients` - search, record, care gaps, per-patient call history
  - `conversations` - transcripts and findings
  - `appointments` - visits and booking
  - `dashboard` - funnel, care-gap type, barriers, escalations, capacity, AI performance

Screen-by-day schedule: `docs/06-daily-task-plan.md`.