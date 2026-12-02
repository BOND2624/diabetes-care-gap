# Care Gap Outreach

A web app that helps a diabetes care team close **care gaps**: the tests and visits a patient is
due for (an HbA1c blood test, an eye exam, a kidney test, a primary care follow-up).

A **voice agent** talks to each patient. It checks who they are, explains what they are due for
and books an appointment. When something needs a person (a clinical question, a cost or transport
problem, a callback, a safety concern) it hands it to the care team through the **Worklist**.

All patients in the app are made-up test data.

| Part | Stack | Docs |
|---|---|---|
| Backend | Python 3.12+, FastAPI, SQLAlchemy 2, Alembic (SQLite locally, PostgreSQL on Azure) | [backend/README.md](backend/README.md) |
| Frontend | React 19, TypeScript (strict), Vite, Vitest | [frontend/README.md](frontend/README.md) |
| Voice agent | The approved-script agent (offline) or the Azure OpenAI realtime agent | [backend/docs/agent-scenarios.md](backend/docs/agent-scenarios.md) |

---

## Contents

1. [How it works](#1-how-it-works)
2. [Roles](#2-roles)
3. [Screens](#3-screens)
4. [The voice agent](#4-the-voice-agent)
5. [Rules the app enforces](#5-rules-the-app-enforces)
6. [Email to the Admin](#6-email-to-the-admin)
7. [Run it](#7-run-it)
8. [Test it](#8-test-it)
9. [Known limits](#9-known-limits)
10. [Where the code is](#10-where-the-code-is)

---

## 1. How it works

1. A **Campaign Coordinator** creates a campaign for **one care gap**: dates, calling hours, and
   the eligible patients they propose to call.
2. The **Admin** reviews it, can change which patients are called, and **approves** it (or rejects
   it with a reason). The campaign is now **Running**.
3. The **voice agent** talks to each patient: on the **Chat** page (typed), out loud on the
   **Browser call** page (both saved like a real call), and through the scheduled calling job
   (simulated dialer). It verifies identity, explains the care gap, offers
   free days and times, and books only what the patient confirms.
4. Anything that needs a person becomes a **Worklist** item, **assigned automatically** to the
   right person, who starts it, helps the patient and resolves it with a note.
5. **Dashboard**, **Conversations**, **Appointments** and the **Audit log** show what happened.

---

## 2. Roles

| Role | Demo login | What they do |
|---|---|---|
| **Admin** | `admin@example.com` | Everything: approves or rejects campaigns, has the final say on a campaign's patients, adds or removes patients, opens appointment slots, manages users, permissions, settings and the audit log. Gets the email when a person must call a patient back. |
| **Campaign Coordinator** | `campaigns@example.com` | Creates campaigns and proposes patients, submits them, runs them, uses Chat and Browser call. Cannot approve or change patients after submitting; does not work the Worklist. |
| **Staff Coordinator** | `coordinator@example.com` | Runs the Worklist and the team: handles most items, assigns unassigned ones, sets callback times, books and updates appointments, updates care-gap status. Cannot create or run campaigns. |
| **Staff** | `outreach@example.com` | Works the Worklist items assigned to them (general callbacks). Sees everything else read-only, with phone numbers and birth dates masked. |

- `python -m app.outreach.seed --demo` creates these users and prints each **temporary password**
  once (valid 24 hours). The first sign-in asks for a new password.
  `python -m app.outreach.seed --reset-admin-password` gives the Admin a new one.
- The Admin can change what one person may do on the **Permissions** page.
- The menu shows only what your role allows, and the server checks the same rules on every request.

---

## 3. Screens

Menu: Dashboard, Patients, Campaigns, Conversations, Worklist, Appointments, Chat, Browser call,
and for the Admin: Users, Permissions, Audit log, Settings.

### Sign in
Email and password. The first sign-in (or after a reset) asks for a new password. Repeated wrong
passwords lock the account for a while. The session renews itself while you work; after about 28
idle minutes you get "Are you still there?", and at 30 minutes you are signed out.

### Dashboard (everyone)
Calls made, average calls per day, identity verified, appointments booked and Worklist items
waiting, for all campaigns or one campaign and date range. Each number links to its details.
Calls can be downloaded as CSV (patients by MRN only).

### Patients (everyone)
Search by MRN. A patient's page shows their details and calling hours, campaigns, appointments,
care gaps (open or closed; Staff Coordinator and Admin can change them) and full call history.
Coordinators and the Admin can add patients and care gaps.

### Campaigns (everyone views; coordinators and Admin act)
- **List**: each campaign and its status (Draft → Submitted → Running → Completed).
- **New campaign**:
  1. Name and description.
  2. **One care gap** per campaign.
  3. Dates, calling window and maximum calls per patient. **Schedule availability** shows the
     free appointment slots for that care gap in those dates, after what running campaigns need.
  4. **Eligible patients**: a checkbox per MRN and **Select All** (only what the search shows).
     Everyone who can be called starts ticked. Patients who cannot be ticked are greyed out with
     the reason (prefers mail, already in another active campaign for this care gap, already
     booked). At least one patient is required, and the server checks every ticked patient again.
     If more patients are ticked than there are free slots, only the first ones up to the free
     slots are taken and the rest are listed. A coordinator's ticks are a **proposal**.
  5. **Create draft** (then **Submit**), or for the Admin **Start campaign** in one step.
- **Campaign page**: status, patients selected, remaining appointment capacity, campaign details,
  schedule availability, and the members:
  - Admin before approval: **Change patients**. Admin while running: **Add Patients** (only while
    capacity is left; the server checks again) and **Remove** a patient (their open callbacks are
    cancelled, their past calls kept). A campaign always keeps at least one patient.
  - A green alert says how many more patients the free slots allow.
  - **Agent call plan**: the voice agent's days as a timeline, one row per day and one cell per
    10-minute call slot: this campaign's calls made, callbacks, first calls and retries planned,
    other campaigns' calls, free slots, and slots that passed with no call. The campaign's last
    working days are shown too, so unused time is visible. Click a day for its calls. It also shows
    the patients still to call, the calling days, the share of the agent and how many patients won't
    fit before the end date. A campaign not running yet is shown as if approved now. The same panel
    is on the **New campaign** form, recalculated as the dates, window and ticks change.
  - **Patients** tab: the patients the campaign calls, with their outreach status, whether a slot
    fits them, and **Pause / Resume** calls. Excluded patients are not shown on the campaign.
  - **Approve**, **Reject** with a reason (Admin); **Edit** while it is a draft.
  - **Delete** (Admin, after confirming): removes the campaign and everything it produced (its
    patient list, calls and conversations, Worklist items and booked visits, whose slots become free
    again). Patients and slots stay; it's logged as `campaign.delete`. Not while one of its calls is
    in progress.

### Automated campaigns (simulation)
On the campaign form, **How the calls are made** is **Normal** (as above) or **Automated
(simulation)**. An automated campaign runs on its own once it is running:
- At each planned time (the Agent call plan's slot, a callback's time, a retry after the retry
  spacing) the calling job's agent-calls run makes the call. Instead of the dialer, the **LLM
  agent** (the same agent, prompt, tools and safety checks as the Chat, on the chat model) talks to
  a **simulated patient** played by a chat model (`SIMULATED_PATIENT_DEPLOYMENT`, default the chat
  deployment, e.g. gpt-4.1-mini). The simulated patient knows the patient's name, date of birth and
  ZIP code, and follows its **scenario**.
- Scenarios: books a visit; callback, then books; no answer, then books; never answers; clinical
  question; transport barrier; cost barrier; wants a person; stop calling me; politely declines;
  already done; wrong number; wrong date of birth; won't give a date of birth; emergency; mental
  health crisis. When the campaign starts every patient gets one, in a weighted mix spread so even
  a small campaign gets a variety (patients added later continue the mix). The **Scenario** column on
  the campaign page shows each one, and coordinators can change it.
- Everything is saved like a chat (channel `automated`): conversations, outcomes, Worklist items,
  callbacks, appointments, the Admin email. Callbacks are made at their booked time and retries
  follow the retry spacing, so a "callback, then books" patient books on the second call.
- It needs the scheduler running (`python -m app.jobs schedule`) and an Azure chat model; without
  one no automated call is made (logged), and the patient is planned again later.

### Chat (Campaign Coordinator, Admin; Worklist staff from their item)
You type as the patient; the agent answers exactly as on a phone call, and everything is saved
(conversation, outcomes, Worklist items, appointments).
- From the menu: choose a campaign, then a patient (**Ready to chat** first).
- From a Worklist item: **Start Chat** opens the patient with "Chat on behalf of Worklist item
  WL-…" and starts the conversation; earlier conversations stay above it in the same window.
- **Booking**: the next two dates with free slots ("21 Nov: 3 slots"), then that day's times,
  then **Confirm Booking / Choose Another Slot**. The slot is checked again on confirm.
- **"Call me later"**: the next two days with free call slots, then up to 8 times that day.
  A patient who doesn't want to talk now is never asked for a date of birth and hears nothing
  about the care gap.
- **Time limit**: a warning at 7 minutes; at 10 minutes the agent says it can't hold the line,
  the patient picks a time, and a **person** calls back (the Admin is emailed).
- When it ends the chat stays on screen, read-only, with a **Conversation completed** panel: the
  outcome, the appointment or Worklist item, and the next action. The side panel **In the
  system now** shows what was recorded.

### Browser call (Campaign Coordinator, Admin)
The voice agent calls a campaign patient **out loud** through the browser, and you answer as the
patient. Choose a running campaign and a patient (the same list as the Chat; patients who can't be
called now are greyed out); the patient's name, MRN, **date of birth** and ZIP code are shown for
reference, since the agent asks for them. Press **Start call**, and speak into the microphone. The agent
answers in its own voice; live captions show exactly what it heard. You can hang up at any time.
- It is the Chat's conversation, out loud: the same agent, the same decisions (prompt,
  code-checked tools, safety monitor, greeting and conduct gates), and the same records. The
  date of birth is checked against the patient's file, visits are booked in the real slots, and
  outcomes, Worklist items, callbacks and the Admin email are saved exactly as after a chat.
- Out loud, the code keeps the call on script: it speaks every step's approved line itself (the
  model only chooses the action), answers a plain yes / no / "not now" at its own questions, and
  never plays filler ("let me check…") or a question the patient already answered.
- It is saved as it goes, so other screens follow it live. At the end it shows the saved
  outcome and the next step, with a link to the conversation.
- A patient on a browser call can't be opened in the Chat at the same time (and the other way
  round).
- Needs the backend with the Azure realtime settings (section 7) and a browser with a
  microphone. It does not run with the offline mock data.

### Conversations (everyone)
Every call and chat, filterable by campaign, with the **Summary**, **Findings** (barriers,
questions, safety flags) and full **Transcript** (identity answers hidden).

### Worklist (everyone views; assigned people work it)
Callbacks, escalations and follow-ups that need a person.
- **Assigned automatically by concern**: a general callback goes to Staff; emergencies, clinical
  or medication questions, cost, transport or scheduling problems, visit follow-ups and general
  hand-offs go to a Staff Coordinator. Within the role, whoever has the fewest open items gets
  it. When nobody can take it, it waits as **Unassigned** with an alert for the coordinators and
  Admin.
- Statuses: Unassigned → Assigned → In progress → Resolved. Staff see only their own items.
- On an item: **Start Work**, **Resolve** with a note (optionally resuming a paused patient's
  calls), **Book appointment** (a date, then a time), **Start Chat**, **Save callback time**
  (must be a free slot in the agent's schedule), **Reassign** (unassigned items only).

### Appointments (everyone views; Staff Coordinator and Admin act)
A care-gap filter applies to the whole page.
- **Booked visits**: mark them **Attended**, **No-show** or **Cancelled**.
- **Slot calendar**: day or week view with a date picker; free, being booked, booked (with an
  agent icon when the agent booked it) and passed. Several care gaps can share a time. Each care
  gap has its own timetable:

  | Care gap | Days | Times |
  |---|---|---|
  | HbA1c test (lab) | Mon–Fri | 08:00–10:30, every half hour |
  | Eye exam | Tue, Thu | 09:00, 10:00, 11:00, 14:00, 15:00 |
  | Kidney test (lab) | Mon, Wed, Fri | 08:00, 09:00, 13:00 |
  | Primary care follow-up | Mon–Fri | 09:00, 11:00, 14:00, 16:00 |

- **Agent Call Schedule**: the agent's day in **10-minute call slots**, one call per slot, as the
  agent call planner shares them out between the running campaigns (below). Each
  row shows the patient, campaign, type (Initial Outreach, Scheduled Callback, Rescheduled Call,
  Follow-up Call) and status (Scheduled, Ready, In Progress, Completed, Cancelled, Missed), or
  **Free**.

### Admin pages
- **Users**: create a user (temporary password shown once), change role, reset password,
  disable or enable. The Admin cannot disable or demote themselves.
- **Permissions**: per person, tick what they may do; **Reset to role defaults**. Admin-only
  powers cannot be given away.
- **Audit log**: every important action with who and when, filterable by user, action and date
  (sign-ins, campaign changes, Worklist actions, jobs, `email.admin_alert`, …).
- **Settings**: calling window, maximum calls per patient, retry spacing, agent calls per hour.

---

## 4. The voice agent

Two engines answer calls and chats (`AGENT_ENGINE`):

| Engine | What it is | Used by |
|---|---|---|
| `scripted` | The approved-script agent in `backend/app/conversation`: deterministic, offline | Chat (without Azure), the calling job, the demo data |
| `realtime` | The LLM agent in `backend/app/voice_agent`: a prompt plus tools the code checks | Chat on the **chat model** (`AZURE_OPENAI_CHAT_DEPLOYMENT`, e.g. gpt-4.1-mini); Browser call (always) on the **realtime model** (`AZURE_OPENAI_REALTIME_DEPLOYMENT`, e.g. gpt-realtime-mini) |
| `auto` | `realtime` when the Azure endpoint, key and a deployment are set, otherwise `scripted` | default |

The Chat and the Browser call run the same agent session; for the Chat a small adapter
(`voice_agent/realtime/chat_completions.py`) answers it from the chat-completions API instead of
the realtime one. The greeting and the code's fixed lines are never sent to a model.

The agent follows **38 scenarios** (34 core ones plus four added: refuses a date of birth, "is
this a scam?", cancel or move a visit, abusive language). Each has a fixed line where wording
matters, an outcome code, and the test that proves it:
[backend/docs/agent-scenarios.md](backend/docs/agent-scenarios.md).

What is enforced in code, never left to the model alone:
- **Safety**: an emergency gets the fixed 911 line and the call ends; a mental health crisis
  gets 988 and a person; a clinical question gets the nurse line. A shared safety check covers
  both engines.
- **Identity first**: no health details before the date of birth (and ZIP) check; three failed
  tries end the call with a 24-hour lock.
- **Booking**: only after the patient's explicit yes, with the slot checked again, and only the
  day and time **the patient said** ("three in the afternoon" is 3 PM, whatever the model passes).
  If their words name no offered time, nothing is booked and they are asked; a weekday and date
  that disagree ("Tuesday the third" when the 3rd is a Thursday) are asked about, never guessed.
- **No reminder question**: after booking the agent confirms the time and closes; the day-before
  reminder goes out for every booked visit anyway.
- **Conduct**: opt-outs honoured at any point, a person on request, one warning then a hang-up
  for abuse, the 10-minute limit.

---

## 5. Rules the app enforces

- One care gap per campaign; a patient is never in two active campaigns for the same care gap.
- At least one patient per campaign. Only the Admin changes patients once a campaign is submitted.
- Patients are only added while appointment capacity is left (checked on the server every time).
- Patients are never called if they prefer mail or said "stop calling me", outside the calling
  window, after the maximum calls, or sooner than the retry spacing.
- One call per 10-minute slot in the agent's schedule; a call lasts at most 10 minutes.
- The agent's slots are shared between the running campaigns by the **agent call planner**
  ([backend/docs/agent-call-planner.md](backend/docs/agent-call-planner.md)): calls made and
  callbacks never move; retries go first; 20 % of each day is kept for callbacks and retries; each
  day's first calls are split by how many patients each campaign still has per calling day left,
  within its daily call limit and calling window. Any change (a campaign approved, patients added,
  removed or paused, a callback booked, a call unanswered, Settings) is in the next plan.
- Nothing is booked without the patient's confirmation.
- A campaign is completed automatically the night after its end date.
- Every important action goes to the audit log.

---

## 6. Email to the Admin

When a call reaches its time limit and a person must call back, every active Admin (or the
addresses in `ADMIN_ALERT_EMAILS`) gets an email with the MRN only (never the name, phone or
health details), the callback time, the Worklist item, who it is assigned to and a link to it.
An ordinary "call me later" sends nothing: the agent makes that call itself.

Without a mail server nothing is sent: the email is saved as an `.eml` file in `backend/outbox/`
and the audit log records `email.admin_alert` as not sent. To send real email, set `SMTP_HOST`,
`SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `MAIL_FROM` in `backend/.env` and restart. If
sending fails the email is still saved and the call is not affected.

---

## 7. Run it

You need Python 3.12+ and Node 22.

**Backend** (in `backend/`):
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env                                  # then set DATABASE_URL=sqlite:///./dev.db
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.outreach.seed --demo      # first time: demo users and data
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8011
```

**Frontend** (in `frontend/`):
```powershell
npm ci
Copy-Item .env.example .env.local
$env:API_PROXY_TARGET = "http://localhost:8011"
npx vite --port 5181
```

Open **http://localhost:5181** and sign in. API docs (Swagger): http://localhost:8011/docs.

Main settings in `backend/.env` (`.env.example` lists and explains all of them):

| Setting | Meaning |
|---|---|
| `DATABASE_URL` | `sqlite:///./dev.db` locally, PostgreSQL on Azure |
| `TOKEN_SECRET` | Required outside `ENVIRONMENT=local` |
| `AGENT_ENGINE` | `auto`, `scripted` or `realtime` (section 4) |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` | The Azure OpenAI resource for both agents |
| `AZURE_OPENAI_CHAT_DEPLOYMENT` | The Chat's model (default `gpt-4.1-mini`) |
| `AZURE_OPENAI_REALTIME_DEPLOYMENT` | The Browser call's voice model (e.g. `gpt-realtime-mini`) |
| `SIMULATED_PATIENT_DEPLOYMENT` | Automated campaigns: the chat model playing the simulated patient (empty: the chat deployment) |
| `REALTIME_VOICE`, `REALTIME_TURN_DETECTION`, `REALTIME_VAD_EAGERNESS`, … | How the realtime agent listens and speaks |
| `MAX_CALL_SECONDS`, `CALL_WARNING_SECONDS` | The time limit and warning (600 and 420) |
| `DAILY_CALLS_AT`, `NIGHTLY_CLOSURE_AT` | When the scheduled jobs run |
| `ADMIN_ALERT_EMAILS`, `SMTP_*`, `MAIL_FROM`, `MAIL_OUTBOX_DIR`, `APP_URL` | The email to the Admin (section 6) |

For a quick time-limit demo, start the backend with `$env:MAX_CALL_SECONDS="120"` and
`$env:CALL_WARNING_SECONDS="60"`. To start campaigns over without losing users and patients:
`python -m app.outreach.seed --clean`.

`backend/.env` and `frontend/.env.local` hold real keys: they are not committed and must not be shared.

---

## 8. Test it

```powershell
# backend/
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
# frontend/
npm test
npm run typecheck
npm run lint
```
The tests run offline: the realtime agent is tested against a fake connection, and the call
limit is always 10 minutes whatever `.env` says.

**A walk-through by hand**
1. As `campaigns@example.com`: create a Primary Care Follow-up campaign, keep a few patients
   ticked, **Create draft**, **Submit**.
2. As `admin@example.com`: **Change patients**, **Approve**; then **Add Patients** and **Remove**
   one.
3. **Chat**: pick a patient, confirm identity, book a visit with **Confirm Booking**; check
   **Appointments**. Start another chat and say "call me later"; check the **Agent Call Schedule**.
4. **Browser call** (with Azure set up): choose a campaign and patient, book a visit out loud,
   then open the saved conversation and check **Appointments**.
5. Time limit: with the short limit above, keep chatting past it, pick a callback time, then open
   the newest file in `backend/outbox/` and **Audit log → email.admin_alert**.
6. As `coordinator@example.com` or `outreach@example.com`: **Worklist → Start Work → Resolve**,
   and **Start Chat** from an item.

---

## 9. Known limits

- **No phone line yet**: the scheduled calling job uses a simulated dialer; there is no inbound
  line, so a patient cannot call back (scenario 32). `backend/app/telephony` holds the
  media-channel contract a phone line would plug into.
- **The LLM agent needs Azure**: a chat deployment for the Chat and a realtime deployment with
  quota for the Browser call. Without them the Chat uses the scripted agent and Browser call
  cannot start.
- **Email** is saved to the outbox until mail settings are added.
- **English only**: other languages get a hand-off to a care navigator.

---

## 10. Where the code is

| Folder | What is in it |
|---|---|
| `backend/app/api` | The web API: one router per area, Pydantic schemas, dependencies |
| `backend/app/access` | Sign-in, roles, permissions, users, audit log, settings |
| `backend/app/outreach` | Campaigns, patient selection, calling rules, worklist and auto-assignment, appointments and slots, the agent's call calendar, the email to the Admin, seed |
| `backend/app/conversation` | The approved-script agent, and `live/` which runs either engine for Chat and Browser call |
| `backend/app/voice_agent` | The realtime agent: prompt, tools, safety monitor, guardrails, conduct gates, realtime session |
| `backend/app/telephony` | The media-channel contract and its Chat and browser implementations |
| `backend/app/reporting` | Dashboard, capacity and Agent Call Schedule queries |
| `backend/app/domains/diabetes_care_gaps` | Care gaps, rules, approved wording, slot timetables, demo data |
| `backend/app/jobs.py` | The scheduled jobs |
| `backend/alembic`, `backend/tests` | Migrations, tests |
| `frontend/src/features` | One folder per screen area |
| `frontend/src/api` | The API client (`httpApi.ts`) and the offline mock (`mock/`) |
