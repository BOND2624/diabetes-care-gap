# Frontend

React 19 + TypeScript (strict) + Vite, tested with Vitest and Testing Library. No UI framework:
shared components are in `src/components` and the styles in `src/index.css`.

## Run

```powershell
npm ci
Copy-Item .env.example .env.local
npm run dev                                   # http://localhost:5173
```

| Setting (`.env.local`) | Meaning |
|---|---|
| `VITE_USE_MOCK_API` | `false`: the screens call the FastAPI backend. `true`: an in-memory mock API with demo data (resets on reload, nothing saved) |
| `VITE_API_BASE_URL` | `/api/v1` in development; the backend's URL in a deployed build |

In development Vite proxies `/api` (including the Browser call WebSocket) to `API_PROXY_TARGET`,
default `http://localhost:8000`. To use a backend on another port:

```powershell
$env:API_PROXY_TARGET = "http://localhost:8011"
npx vite --port 5181
```

**Against the backend**, sign in with the demo users the backend seed creates
(`admin@example.com`, `campaigns@example.com`, `coordinator@example.com`,
`outreach@example.com`; temporary passwords printed by `python -m app.outreach.seed --demo`).

**With the mock API**, sign in as `admin@example.test` / `Admin#Pass1234`; the other mock users
are in `src/api/mock/seedData.ts`. Browser call needs the backend and does not run on the mock.

The session token is kept in memory only, so reloading the page signs you out. The session renews
itself while you work; after 28 idle minutes a warning appears, and at 30 you are signed out.

## Structure

| Folder | What is in it |
|---|---|
| `src/api` | `client.ts` (the interface every screen uses), `httpApi.ts` (the real backend), `http.ts` (requests, errors, the token), `mock/` (the offline stand-in, same rules as the backend) |
| `src/components` | Shared UI: page header, banners, form fields, tabs, status badges, async views |
| `src/hooks` | `useAsync` (loading, error, refresh) and `useAction` (one action at a time, with its error) |
| `src/lib` | Permissions, validation, error text, formatting, file download |
| `src/features` | One folder per screen area (below) |
| `src/test` | Test setup and helpers (`renderApp` signs in a role and opens a route) |

## Screens

| Screen | Route | Folder | Who |
|---|---|---|---|
| Sign in, change password | `/login`, `/change-password` | `auth` | Everyone |
| Dashboard | `/dashboard` | `dashboard` | View dashboard |
| Patients | `/patients`, `/patients/:patientToken` | `patients` | View patients (identifiers masked for Staff) |
| Campaigns | `/campaigns`, `/campaigns/new`, `/campaigns/:id`, `/campaigns/:id/edit` | `campaigns` | View: all; create and run: coordinators; approve and choose patients: Admin |
| Conversations | `/conversations`, `/conversations/:id` | `conversations` | View conversations |
| Worklist | `/worklist` | `worklist` | View: all; work: the assigned person and coordinators |
| Appointments | `/appointments` (visits, slot calendar, Agent Call Schedule) | `appointments` | View: all; act: Staff Coordinator, Admin |
| Chat | `/chat` | `chat` | Run campaigns; Worklist staff from their item |
| Browser call | `/chat/call` | `browserCall` | Run campaigns |
| Users, Permissions, Audit log, Settings | `/admin/users`, `/admin/permissions`, `/admin/audit-log`, `/admin/settings` | `admin` | Admin |

The menu (`features/auth/AppLayout.tsx`) and the route guards (`AppRoutes.tsx`) show only what the
user's permissions allow; the server checks the same permissions on every request.

**Browser call** (`features/browserCall`): `audio.ts` captures the microphone as PCM16 at 24 kHz
in an AudioWorklet and plays the agent's voice; `useBrowserCall.ts` runs the WebSocket (the
sign-in token goes in the first message), captions, hang-up and the end-of-call summary.

## Tests

```powershell
npm test                  # every test
npm run test:watch
npm run test:coverage
npx vitest src/features/worklist   # one folder
npm run typecheck
npm run lint
npm run build
```

| Level | Where | What it proves |
|---|---|---|
| Unit | `src/lib`, `src/api/http*.test.ts`, `*Validation*.test.ts` | Permissions, validation, formatting, the HTTP wrapper and endpoint mapping |
| Mock API | `src/api/mock/mockApi.test.ts` | The stand-in enforces the same roles and status rules as the backend |
| Hooks, components | `src/hooks`, `src/components` | Loading, errors and stale answers; accessible shared UI |
| Screens | `src/features/**/*.test.tsx` | Each screen: validation, role differences, loading, empty and error states, actions |

Keep `httpApi.test.ts` and `mockApi.test.ts` in step with the backend's API, so the mock and the
real backend don't drift. Colour contrast and screen-reader output still need a manual check.
