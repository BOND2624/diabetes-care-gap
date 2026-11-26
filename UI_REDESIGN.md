# UI/UX Redesign — Care-Gap Outreach

A visual-only redesign of the React frontend. **No backend, API, data model, business-logic,
auth, permission, routing or calculation code was changed.** Every existing test passes
unmodified, and the redesigned UI was run end-to-end against the real FastAPI backend.

- Patch of every change: `deliverables/ui-redesign/ui-redesign.patch`
- Before / after screenshots: `deliverables/ui-redesign/screenshots-before/`, `screenshots-after/`

---

## 1. What was wrong before (analysis)

| Area | Issue |
|---|---|
| Navigation | A single wrapping row of text links. At phone width it broke into 4 rows; no icons, no grouping, weak active state |
| Brand | Plain text "Care-Gap Outreach" with no mark, favicon or theme colour |
| Dashboard | KPI cards with no hierarchy, icon or trend; line chart had no axis, scale, gridlines, fill or dates |
| Tables | No sticky header, flat rows, no hover, small and same-coloured status badges |
| Forms | Controls misaligned in filter bars, native select arrows, no focus ring on inputs, plain error text |
| Feedback | Banners, empty, error and loading states were plain boxes with no icon |
| Records | Patient, campaign and conversation detail were long label/value lists; the transcript was a flat list |
| Login | A lone card on a grey page |

## 2. Design system

All tokens live at the top of `frontend/src/index.css` as CSS custom properties.

**Colour**

| Role | Token | Value |
|---|---|---|
| Primary: medical blue | `--blue-600` / text links `--blue-700` | `#1d6fe0` / `#1559b8` |
| Secondary: professional teal | `--teal-600` | `#0d9488` |
| Accent: soft emerald | `--emerald-600` | `#059669` |
| Success | `--success` on `--success-bg` | `#047857` on `#ecfdf5` |
| Warning | `--warning` on `--warning-bg` | `#92400e` on `#fffbeb` |
| Error | `--danger` on `--danger-bg` | `#b42318` on `#fef3f2` |
| Information | `--info` on `--info-bg` | `#1559b8` on `#eff6ff` |
| Neutrals | `--slate-25 … --slate-900` | cool slate scale |
| Sidebar | `--sidebar-bg` | deep navy `#0b1f3a` |

Gradients are used sparingly: the brand mark, the sidebar active indicator, progress meters and the sign-in panel.

**Type**: Inter (when installed) → Segoe UI → system UI. No web-font request, so no external calls from a clinical network. Scale: h1 1.625rem/700, h2 1.0625rem/650, body 0.9375rem, table header 0.72rem uppercase. Tabular numerals for all figures.

**Shape and depth**: radius 6 / 10 / 14 px and pill; four shadow levels (`--shadow-xs … --shadow-lg`).

**Motion**: 120–260 ms with `cubic-bezier(0.2, 0, 0, 1)`. Everything is disabled under `prefers-reduced-motion`.

**Status chips**: one colour family per meaning, each with a leading dot. The text always names the status, so colour is never the only signal.

| Family | Statuses |
|---|---|
| Success | approved, completed, active, eligible, resolved, booked, closed, appointment_scheduled |
| Information | submitted, claimed, running, in_progress, callback_requested |
| Teal (waiting) | pending, appointment_pending |
| Neutral | draft, paused |
| Warning | open, escalated, sent_back, unreachable, no_show |
| Error | disabled, refused, excluded, cancelled, verification_failed |

**Components** (class names): `.card`, `.kpi` (+ `.kpi-blue/teal/emerald/indigo/amber`), `.btn`, `.btn-primary`, `.btn-sm`, `.badge-*`, `.chip`, `.tabs` (segmented control), `.table-wrap` (sticky header, scroll container), `.filter-bar`, `.form-section` + `.step-badge`, `.form-footer`, `.stat-tiles`, `.details-columns`, `.meter`, `.banner-*`, `.state`, `.turn-patient/agent`, `.work-card-*`.

**Responsive**: ≥1024 px fixed 256 px sidebar · <1024 px off-canvas drawer with backdrop · <640 px single-column forms, 2-up KPI grid, full-width tabs · <380 px single-column KPIs.

## 3. Modified files

**Logic check for every file below:** no change to state, effects, handlers, API calls, validation, permissions checks, routes or computed values. No API or backend file was touched.

| File | What changed | Why it helps |
|---|---|---|
| `src/index.css` | Rewritten as a token-based design system. Every existing class kept; new ones added | Consistent colour, spacing, type; sticky table headers; focus rings; responsive drawer; reduced-motion and print styles |
| `src/components/Icon.tsx` **(new)** | Inline SVG icon set and brand mark. All `aria-hidden`, with no text | Iconography with no effect on accessible names |
| `public/favicon.svg` **(new)**, `index.html` | Favicon, theme colour, meta description | Brand identity in the browser tab |
| `features/auth/AppLayout.tsx` | Header nav → `<aside>` sidebar: brand, grouped nav with icons, active indicator, top bar with section context, mobile drawer (Escape closes, focus managed) | Enterprise navigation; fixes the 4-row wrap on phones. Same links, same `can()` filtering, same order |
| `features/auth/UserMenu.tsx` | Avatar, name and role in the trigger; icons on items; sign-out styled as the destructive action | Clearer identity and menu scanning. Same `aria-label`, links and sign-out handler |
| `features/auth/LoginPage.tsx` | Split layout with a brand panel; footnote | Professional first impression. Same form, fields, validation and redirect |
| `features/auth/ChangePasswordPage.tsx` | Centred panel, icon, one line naming the account | Clear task focus. Same validation and submit |
| `features/dashboard/DashboardPage.tsx` | KPI cards with icon, accent, connect-rate meter, sparkline and trend chip; download icon; descriptive hints | Executive-grade metrics. All figures, filters, URL params, CSV export and `averagePerDay` unchanged |
| `components/TrendChart.tsx` | Area fill, gridlines, y-scale, date axis, legend, point markers | Readable chart. The `<polyline>` and its point maths are identical; the screen-reader table is kept |
| `components/Banner.tsx` | Status icon and body wrapper | Faster recognition. Same `role` logic |
| `components/EmptyState.tsx`, `ErrorState.tsx` | Icon badge | Friendlier, scannable states. Same text, role and retry |
| `components/LoadingState.tsx` | Shimmer placeholder lines (`aria-hidden`) | Perceived speed. Same `role="status"` and label |
| `components/Pagination.tsx` | Chevron icons | Affordance. Same buttons and handlers |
| `components/PageHeader.tsx` | Optional `leading` and `meta` slots (visual) | Record headers with avatar and chips. Existing callers unchanged |
| `features/patients/PatientsPage.tsx` | Search icon field, monospace MRN, language chip, table footer | Easier record scanning |
| `features/patients/PatientDetailPage.tsx` | Avatar header, open-gap chip, details in columns, care-gap table in a scroll container | Chart-style patient summary |
| `features/campaigns/CampaignDetailPage.tsx` | Details in columns; capacity as stat tiles with a progress meter; primary style on the forward action; duplicate emoji icons removed (the Banner icon replaces them) | Capacity is legible at a glance; the next step is obvious. The action list, `show` rules and handlers are unchanged |
| `features/campaigns/CampaignFormPage.tsx` | Three numbered sections (step indicators) and a footer action bar | Guided form. Same fields, validation and submit |
| `features/conversations/ConversationsPage.tsx` | Monospace MRN, table footer | Scanning |
| `features/conversations/ConversationDetailPage.tsx` | Summary heading, verified chip, transcript as chat bubbles (patient left, agent right), findings in a scroll container | Natural transcript reading |
| `features/worklist/WorklistCard.tsx` | Status-coloured card edge, icon link, card heading h3 → h2 | Triage by colour edge. Heading fix resolves a pre-existing WCAG heading-order issue |
| `features/worklist/WorklistPage.tsx` | Filter checkboxes grouped in a toolbar | Tidy header |
| `features/appointments/AppointmentsPage.tsx` | Monospace IDs, no-wrap dates, compact row buttons | Denser, cleaner rows |
| `features/admin/UserRow.tsx` | Avatar in the name cell, compact buttons | Scannable user list |
| `features/admin/AuditLogPage.tsx` | Action as a monospace chip, no-wrap timestamps | Log readability |
| `features/admin/CreateUserForm.tsx`, `SettingsPage.tsx`, `RolePermissionsPage.tsx` | Submit buttons in a form footer | Consistent form layout |

**Not modified:** everything in `backend/`, `src/api/`, `src/hooks/`, `src/lib/`, `AppRoutes.tsx`, `main.tsx`, `RouteGuards.tsx`, `AuthContext.tsx`, every `*.test.*` file, `package.json`, `package-lock.json`, `vite.config.ts`, `.env*`, `dev.db`. No new npm dependency was added.

## 4. Verification checklist (all run, all passed)

| Check | How | Result |
|---|---|---|
| Unit and integration tests | `npm test` (28 files) | ✅ **246 / 246 pass**, no test edited |
| Type safety | `npm run typecheck` (strict) | ✅ clean |
| Lint, including jsx-a11y | `npm run lint` | ✅ clean |
| Production build | `npm run build` | ✅ builds |
| Backend untouched | `git diff -- backend` | ✅ empty; `dev.db` byte-identical |
| Real API integration | Playwright against the live FastAPI backend (fresh seeded SQLite) | ✅ 27 endpoints, **0 HTTP errors, 0 console errors** |
| Authentication | Sign-in → forced change password → dashboard → sign-out → sign-in with new password | ✅ |
| Routing and permissions | Every nav link; capability-filtered menu (tests cover staff vs admin) | ✅ |
| Dashboards | KPIs load; campaign filter updates the URL and the figures (169 → 90); CSV downloads | ✅ |
| Forms submit | Change password, create user, save settings, claim a worklist item | ✅ |
| Tables | Patient search, pagination, members tabs, conversations, appointments, audit log | ✅ |
| Validation messages | Campaign form submitted empty shows field errors | ✅ |
| Responsive | All 14 screens at 1440 px and 390 px, checked for horizontal overflow | ✅ none |
| Mobile drawer | Hidden when closed (also from screen readers); focus moves in; Escape closes and returns focus; link closes it | ✅ |
| Accessibility | axe-core (WCAG 2.1 AA + best practice) on all 14 screens | ✅ **0 violations** (the original had 1) |

## 5. Run it

```bash
cd frontend
npm ci
npm run dev                                   # real backend on :8000 (see backend/README.md)
VITE_USE_MOCK_API=true npm run dev            # or the offline mock API
```

## 6. Final project structure

`★ NEW` = added · `✎ UI-modified` = visual changes only · everything else is unchanged.

```
care-gap-outreach-complete/
├── backend/
│   ├── alembic/   (unchanged: 25 files)
│   ├── app/   (unchanged: 228 files)
│   ├── scripts/
│   │   └── export_openapi.py
│   ├── tests/   (unchanged: 39 files)
│   ├── .env.example
│   ├── .gitignore
│   ├── README.md
│   ├── alembic.ini
│   ├── dev.db
│   ├── pyproject.toml
│   └── requirements.txt
├── deliverables/
│   ├── ui-redesign/                ★ NEW
│   │   ├── screenshots-after/      (24 PNG)
│   │   ├── screenshots-before/     (19 PNG)
│   │   └── ui-redesign.patch
│   ├── all-changes.patch
│   └── change-log.txt
├── frontend/
│   ├── public/
│   │   └── favicon.svg ★ NEW
│   ├── src/
│   │   ├── api/
│   │   │   ├── mock/
│   │   │   │   ├── mockApi.test.ts
│   │   │   │   ├── mockApi.ts
│   │   │   │   ├── mockDashboard.ts
│   │   │   │   └── seedData.ts
│   │   │   ├── ApiContext.tsx
│   │   │   ├── client.ts
│   │   │   ├── http.test.ts
│   │   │   ├── http.ts
│   │   │   ├── httpApi.test.ts
│   │   │   ├── httpApi.ts
│   │   │   └── types.ts
│   │   ├── components/
│   │   │   ├── AsyncView.test.tsx
│   │   │   ├── AsyncView.tsx
│   │   │   ├── Banner.tsx ✎ UI-modified
│   │   │   ├── BarList.tsx
│   │   │   ├── EmptyState.tsx ✎ UI-modified
│   │   │   ├── ErrorState.tsx ✎ UI-modified
│   │   │   ├── ForbiddenPage.tsx
│   │   │   ├── FormField.test.tsx
│   │   │   ├── FormField.tsx
│   │   │   ├── Icon.tsx ★ NEW
│   │   │   ├── LoadingState.tsx ✎ UI-modified
│   │   │   ├── NotFoundPage.tsx
│   │   │   ├── PageHeader.tsx ✎ UI-modified
│   │   │   ├── Pagination.tsx ✎ UI-modified
│   │   │   ├── StatusBadge.tsx
│   │   │   ├── Tabs.test.tsx
│   │   │   ├── Tabs.tsx
│   │   │   ├── TrendChart.tsx ✎ UI-modified
│   │   │   ├── charts.test.tsx
│   │   │   └── small-components.test.tsx
│   │   ├── features/
│   │   │   ├── admin/
│   │   │   │   ├── AuditLogPage.test.tsx
│   │   │   │   ├── AuditLogPage.tsx ✎ UI-modified
│   │   │   │   ├── CreateUserForm.tsx ✎ UI-modified
│   │   │   │   ├── RolePermissionsPage.tsx ✎ UI-modified
│   │   │   │   ├── SettingsPage.test.tsx
│   │   │   │   ├── SettingsPage.tsx ✎ UI-modified
│   │   │   │   ├── UserRow.tsx ✎ UI-modified
│   │   │   │   ├── UsersPage.test.tsx
│   │   │   │   ├── UsersPage.tsx
│   │   │   │   ├── settingsValidation.test.ts
│   │   │   │   └── settingsValidation.ts
│   │   │   ├── appointments/
│   │   │   │   ├── AppointmentsPage.tsx ✎ UI-modified
│   │   │   │   ├── BookAppointmentForm.tsx
│   │   │   │   └── appointments.test.tsx
│   │   │   ├── auth/
│   │   │   │   ├── AppLayout.tsx ✎ UI-modified
│   │   │   │   ├── AuthContext.tsx
│   │   │   │   ├── ChangePasswordPage.tsx ✎ UI-modified
│   │   │   │   ├── LoginPage.tsx ✎ UI-modified
│   │   │   │   ├── RouteGuards.tsx
│   │   │   │   ├── UserMenu.test.tsx
│   │   │   │   ├── UserMenu.tsx ✎ UI-modified
│   │   │   │   ├── passwordValidation.test.ts
│   │   │   │   └── passwordValidation.ts
│   │   │   ├── campaigns/
│   │   │   │   ├── CampaignDetailPage.tsx ✎ UI-modified
│   │   │   │   ├── CampaignFormPage.tsx ✎ UI-modified
│   │   │   │   ├── CampaignSkeletons.tsx
│   │   │   │   ├── CampaignsPage.tsx
│   │   │   │   ├── campaignLoadingAndCapacity.test.tsx
│   │   │   │   ├── campaignValidation.ts
│   │   │   │   ├── campaigns.test.tsx
│   │   │   │   └── useCareGapLabels.ts
│   │   │   ├── conversations/
│   │   │   │   ├── ConversationDetailPage.tsx ✎ UI-modified
│   │   │   │   ├── ConversationsPage.tsx ✎ UI-modified
│   │   │   │   └── conversations.test.tsx
│   │   │   ├── dashboard/
│   │   │   │   ├── DashboardPage.tsx ✎ UI-modified
│   │   │   │   └── dashboard.test.tsx
│   │   │   ├── patients/
│   │   │   │   ├── PatientDetailPage.tsx ✎ UI-modified
│   │   │   │   ├── PatientsPage.tsx ✎ UI-modified
│   │   │   │   └── patients.test.tsx
│   │   │   ├── worklist/
│   │   │   │   ├── WorklistCard.tsx ✎ UI-modified
│   │   │   │   ├── WorklistPage.tsx ✎ UI-modified
│   │   │   │   └── worklist.test.tsx
│   │   │   └── mentorReview.test.tsx
│   │   ├── hooks/
│   │   │   ├── useAction.test.tsx
│   │   │   ├── useAction.ts
│   │   │   ├── useAsync.test.tsx
│   │   │   └── useAsync.ts
│   │   ├── lib/
│   │   │   ├── download.ts
│   │   │   ├── errors.test.ts
│   │   │   ├── errors.ts
│   │   │   ├── format.test.ts
│   │   │   ├── format.ts
│   │   │   ├── permissions.test.ts
│   │   │   ├── permissions.ts
│   │   │   ├── validation.test.ts
│   │   │   └── validation.ts
│   │   ├── test/
│   │   │   ├── helpers.ts
│   │   │   ├── render.tsx
│   │   │   └── setup.ts
│   │   ├── AppRoutes.tsx
│   │   ├── index.css ✎ UI-modified
│   │   └── main.tsx
│   ├── .env.example
│   ├── .env.local
│   ├── .gitignore
│   ├── DEMO.md
│   ├── README.md
│   ├── TESTING.md
│   ├── eslint.config.js
│   ├── index.html ✎ UI-modified
│   ├── package-lock.json
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── .gitignore
├── INTEGRATION_REPORT.md
├── UI_REDESIGN.md ★ NEW
└── use-tools.ps1
```
