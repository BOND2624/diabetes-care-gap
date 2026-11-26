# Frontend testing guide

## How the tests are organised

| Level | Where | What it proves |
|---|---|---|
| Unit | `src/lib`, `src/api/http*.test.ts`, `*Validation.test.ts`, `campaignStatus.test.ts` | Pure rules: permissions, validation, formatting, error text, HTTP wrapper, endpoint table |
| Mock API | `src/api/mock/mockApi.test.ts` | The stand-in backend enforces the same roles and status rules the real API must |
| Hooks | `src/hooks/*.test.tsx` | Loading / error / refresh behaviour, stale answers ignored |
| Component | `src/components/*.test.tsx` | Shared UI behaves and is accessible (labels, roles, keyboard) |
| Screen | `src/features/**/*.test.tsx` | Each screen: validation, role differences, loading / empty / error states, actions |
| Integration | `src/test/integration/*.test.tsx` | Multi-screen flows, role x screen matrix, failure recovery, session expiry |

Run: `npm test` (all), `npm run test:coverage` (about 97% statements), `npx vitest src/features/worklist`
(one folder), `npm run test:watch`.

## Acceptance criteria (per feature) and where each is tested

| Feature | Done when | Tests |
|---|---|---|
| Sign-in | Valid credentials open the dashboard; wrong password, disabled account and lockout show the server message; fields validated; first-login user must change password | `LoginPage`, `ChangePasswordPage`, `user-onboarding-flow` |
| Roles and routes | Menu shows only allowed links; blocked pages show "Not authorized"; signed-out users go to login and return after sign-in; sign-out starts clean | `RouteGuards`, `role-matrix` |
| Admin users | List, create (temporary password shown once), change role, reset password, disable / enable; cannot change or disable self | `UsersPage`, `user-onboarding-flow` |
| Audit log | Filter by user, action and date; bad date range refused; empty state | `AuditLogPage` |
| Settings | Edit limits and windows with validation; service health is read-only text | `SettingsPage`, `settingsValidation` |
| Campaign form | Inline errors, valid draft saves, edit prefilled, only draft / sent-back editable | `CampaignFormPage`, `campaignValidation` |
| Campaign list and detail | Status filter; submit / approve / send back (reason required) by the right roles only | `CampaignListPage`, `CampaignDetailPage`, `campaign-approval-flow` |
| Eligible / excluded | Counts, status and reason filters (with counts), paging, token links | `CampaignDetailPage` (patients tab) |
| Worklist | Tabs with counts; claim, callback, note, resolve; Staff is view-only | `WorklistPage`, `worklist-and-history-flow` |
| Call history | Lookup with validation; newest-first timeline; empty state | `CallHistoryPage` |
| Dashboard | KPIs, funnel, splits, AI panel, trend; capacity-exhausted banner; filters with Apply / Reset | `DashboardPage` |
| Failure handling | Every data screen shows a readable error and recovers with Try again | `failure-recovery`, each screen file |
| UI matches API | No screen a role can open triggers a 403 from the API | `role-matrix` |

## Manual QA checklists

### Smoke (5 minutes, before every demo)
- [ ] `npm run dev`, open the app, sign in as each of the three roles
- [ ] Dashboard loads with numbers and charts
- [ ] Campaigns list opens; one campaign opens; the patients tab shows counts
- [ ] Worklist opens and tabs switch
- [ ] Sign out returns to the login page

### Role regression (every role, every release)
- [ ] Admin: all 7 menu items; approve and send back work; users, audit log and settings open
- [ ] Campaign Coordinator: can create, edit, submit, start and run a campaign; cannot approve; worklist is view-only (no Claim, callback or Book controls); typing `/admin/users` shows Not authorized
- [ ] Staff Coordinator: no New campaign / Submit / Run buttons; worklist actions (claim, callback, resolve, book) work; items show no priority; can mark appointments attended / no-show; typing `/admin/users` shows Not authorized
- [ ] Staff: 4 menu items; no create / edit / approve / worklist buttons anywhere; "view-only" notice on worklist
- [ ] First-login user is forced to change the password and cannot reach other pages first

### Usability and accessibility pass (plan Day 14)
- [ ] Whole app usable with keyboard only; focus ring always visible; skip link works
- [ ] Tabs work with the left / right arrow keys
- [ ] Every input has a label; errors are announced and linked to their field
- [ ] Status is never shown by colour alone (badges contain text)
- [ ] Zoom to 200% and resize to 375 px wide: no horizontal page scroll, tables scroll inside their box
- [ ] Contrast: check text and badges with a contrast tool (not covered by automated tests)

### Against Azure (once the real API is live)
- [ ] Set `VITE_USE_MOCK_API=false`; repeat the smoke and role checklists
- [ ] Confirm each endpoint in `httpApi.test.ts` matches the OpenAPI contract
- [ ] Expired token: the app returns to login with the "session expired" message
- [ ] No patient text, phone numbers or tokens appear in the browser console or network URLs
  (only tokenized patient IDs)

## Known gaps and risks
- Colour contrast and screen-reader announcements need a manual check; jsdom cannot judge them.
- The mock API and the real API can drift. Keep `httpApi.test.ts` and `mockApi.test.ts` in step with the OpenAPI contract.
- Load tests are not a frontend concern, but large lists (more than a few hundred patients) would need server-side paging. The patients tab pages in the browser (25 rows) which is fine for the 100+ synthetic patients.
- Audit log has no paging yet.
