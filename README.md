# Care Gap Outreach

A web app that helps a diabetes care team close **care gaps**: tests and visits a patient is due
for, such as an HbA1c blood test, an eye exam, a kidney test or a primary care follow-up.

A **voice agent** (an AI assistant) talks to each patient. It checks who they are, explains what
they are due for, and books an appointment. When something needs a person (a question, a
problem, a callback), the agent hands it over to the care team in the **Worklist**.

All patients in this app are made-up test data.

---

## Contents

1. [How it works, in one story](#1-how-it-works-in-one-story)
2. [Who uses the app (the 4 roles)](#2-who-uses-the-app-the-4-roles)
3. [Every page, one by one](#3-every-page-one-by-one)
4. [The main processes, step by step](#4-the-main-processes-step-by-step)
5. [Rules the app follows](#5-rules-the-app-follows)
6. [Email to the Admin](#6-email-to-the-admin)
7. [How to run it](#7-how-to-run-it)
8. [How to test it](#8-how-to-test-it)
9. [What was built in this round of changes](#9-what-was-built-in-this-round-of-changes)
10. [Still to do](#10-still-to-do)
11. [Where the code is](#11-where-the-code-is)

---

## 1. How it works, in one story

1. A **Campaign Coordinator** creates a campaign: "Call patients who are due a primary care
   follow-up this December". They choose **one care gap**, the dates and the calling hours, and
   tick the patients they propose to call.
2. The **Admin** reviews it. The Admin can change which patients are ticked, then **approves**
   it. The campaign starts running.
3. The **voice agent** talks to each patient (on the **Chat** page in this version). It checks
   the patient's identity, offers the next two days that have free appointments, then the free
   times, and books the one the patient confirms.
4. If the patient has a question, a cost or transport problem, wants a callback, or the call runs
   too long, the agent creates a **Worklist** item. The system **assigns it automatically** to
   the right person.
5. That person clicks **Start Work**, helps the patient, and **resolves** the item with a note.
6. The **Dashboard**, **Appointments** and **Audit log** show what happened.

---

## 2. Who uses the app (the 4 roles)

| Role | Demo login | What they do |
|---|---|---|
| **Admin** | `admin@example.com` | Everything. Approves or rejects campaigns, has the final say on which patients a campaign calls, adds or removes patients, opens more appointment slots, manages users, permissions, settings and the audit log. Gets the email when a person must call a patient back. |
| **Campaign Coordinator** | `campaigns@example.com` | Plans and runs campaigns: creates them, proposes patients, submits them for approval, starts and completes them, uses Chat. Cannot approve, cannot change patients after submitting, does not work the Worklist. |
| **Staff Coordinator** | `coordinator@example.com` | Runs the Worklist and the team: handles most Worklist items, reassigns items, sets callback times, books and updates appointments, updates care-gap status. Cannot create or run campaigns. |
| **Staff** | `outreach@example.com` | Works the Worklist items assigned to them (general callbacks): start, help the patient, resolve. Sees everything else read-only. |

- Passwords are the ones set when the demo users were created; the first sign-in asks for a new one.
  On a fresh copy, `python -m app.outreach.seed --demo` creates these 4 users and prints each
  one's **temporary password** once (valid 24 hours; write them down).
  `python -m app.outreach.seed --reset-admin-password` gives the Admin a new one if needed.
- The Admin can change what any one person may do on the **Permissions** page (see below).
- What you can see in the menu depends on your role. The server checks the same rules on every
  action, so hiding a button is never the only protection.

---

## 3. Every page, one by one

The menu on the left shows: Dashboard, Patients, Campaigns, Conversations, Worklist,
Appointments, Chat, and for the Admin: Users, Permissions, Audit log, Settings.

### 3.1 Sign in and change password
- Sign in with email and password.
- First sign-in, or after the Admin resets a password: you must choose a new password.
- Too many wrong passwords lock the account for a while.
- While you work the session renews itself. After about 28 minutes without a click you get an
  "Are you still there?" warning, and at 30 minutes you are signed out.

### 3.2 Dashboard (everyone)
The headline numbers for all campaigns, or one campaign and a date range (**Filters** button):
- **Calls made**, **Average calls per day**, **Identity verified** (how many patients confirmed
  who they are), **Appointments booked**, **Worklist items waiting**.
- Each number links to the page with the details.
- You can download the calls as a CSV file (patients by MRN only).

### 3.3 Patients (everyone)
- Search patients by **MRN** (the patient's record number, like `MRN-002`).
- Open a patient to see:
  - **Patient details**: contact preference, calling hours.
  - **Campaigns** they are in (and past ones).
  - **Appointments** (upcoming and past).
  - **Care gaps**: open or closed. The Staff Coordinator and Admin can change the status.
  - **Call history**: every call and chat, newest first.
- Campaign Coordinators and the Admin can add patients and care gaps.

### 3.4 Campaigns (everyone can view; coordinators and Admin act)

**Campaign list**: every campaign with its status: Draft → Submitted → Running → Completed.

**New campaign form** (Campaign Coordinator, Admin):
1. **Name and description.**
2. **Care gap to close**: one care gap per campaign. For another care gap, create another campaign.
3. **Dates and calling rules**: start and end date, calling window (for example 09:00–17:00),
   maximum calls per patient. **Schedule availability** shows how many free appointment slots
   that care gap has in those dates.
4. **Eligible patients**: a checkbox before each MRN, plus **Select All** (it only ticks the
   patients the search is showing, and never ones that cannot be called).
   - Greyed-out patients cannot be ticked, with the reason (prefers mail,
     already in another active campaign for this care gap, already booked).
   - **At least one patient must be ticked**, or the campaign is not saved: "Select at least
     one eligible patient before creating the campaign." The server checks this too, and checks
     every ticked patient again.
   - For a coordinator the ticks are a **proposal**: "Your selection is a proposal: the Admin
     can change it before approving."
5. **Create draft**, then **Submit** on the campaign page.

**Campaign page:**
- **Top right:** status, **Patients selected: N**, **Remaining appointment capacity: N**, and:
  - Admin, before approval: **Change patients** (tick or untick the proposed patients, then
    **Save selection**; at least one stays ticked).
  - Admin, once running: **Add Patients**, only when capacity is above 0. When it is 0 the button
    is greyed out with "Additional patients cannot be added because no appointment slots are
    currently available for this care gap and campaign period." The server checks the capacity
    again when patients are added, and never adds more than it allows.
  - Campaign Coordinator: the counts and "Only the Admin can select or unselect patients".
- **Green "slots available" alert:** when free slots remain, for example "3 appointment slots
  are available for this campaign's care gap and dates. You can add up to 3 more patients."
  with an **Add patients now** button (Admin), or "only the Admin can add them" (others).
- **Edit** (draft only), **Approve** and **Reject** with a reason (Admin).
- **Campaign details**: care gap, calling window, maximum calls, who created it.
- **Schedule availability**: per care gap, free slots against patients who still need a visit;
  the Admin can open more slots here.
- **Members**:
  - **Eligible** tab: each patient's outreach status, whether a slot is available for them, and
    their workflow status. **Pause / Resume** a patient's calls.
  - **Remove** (Admin, running campaign): asks "Remove? The agent will not call them again."
    The patient moves to **Excluded** with "Removed by the Admin"; their open callbacks are
    cancelled; their past calls stay on record. A campaign always keeps at least one patient.
  - **Excluded** tab: patients who cannot be called, with the reason.

### 3.5 Chat (Campaign Coordinator, Admin; Worklist staff from their item)
You play the patient and talk to the voice agent exactly as it would speak on a phone call.
Everything is saved as you go.
- **From the menu** (Campaign Coordinator, Admin): choose a **campaign**, then a **patient**.
  Patients who are **Ready to chat** are listed first.
- **From the Worklist** (whoever handles the item: the assigned person, a Staff Coordinator or the
  Admin): **Start Chat** on the item opens the Chat page on that patient and the conversation
  starts by itself. One line at the top says **"Chat on behalf of Worklist item WL-…"**, and the
  earlier conversations with the patient stay open in the **same chat window**, above the new
  one, with a divider line between them (not folded away as transcripts to click open).
- **Patient doesn't want to talk now** ("I'm busy", "not now", "call me back", "I don't want to
  talk"), at the greeting or when asked for the date of birth: the agent does **not** ask for the
  date of birth and says **nothing about the care gap**; it offers callback days and times from
  its own call schedule and books the callback.
- The agent checks identity (date of birth and ZIP code; these are hidden in the saved
  transcript), then explains the care gap.
- **Booking:** the agent shows the next **two dates** with free slots ("21 Nov: 3 slots"), then
  that day's **times**, then **Confirm Booking / Choose Another Slot**. Nothing is booked until
  the patient confirms, and the slot is checked again at that moment.
- **"Call me later"** without a time: the agent offers the next two days with free call slots
  ("23 Nov: 78 free call slots"), then up to 8 times on the chosen day.
- **Time limit:** at **7 minutes** the agent says a few minutes are left; at **10 minutes** it
  says "I'm sorry, I can't hold the line any longer", the patient picks a time, and a **person**
  calls them back. The Admin gets an email (see section 6). In the chat the agent checks the time
  when the patient sends a message.
- When the conversation ends, the chat **stays on screen**, read-only, with a
  **Conversation completed** panel: the outcome, the appointment (date, time, confirmation
  number) or the Worklist item and who it went to, and the next action. Buttons: Open Worklist
  Item, Return to Campaign (the patient list stays on the left, so there is no "Select Another
  Patient").
- The side panel **In the system now** shows what was recorded: findings, Worklist items,
  appointments, care gaps.
- Opening the patient again shows the latest conversation.

### 3.6 Conversations (everyone)
- Every call and chat, filterable by campaign.
- Open one to see the **Summary** (outcome, next action), **Findings** (barriers, questions,
  safety flags) and the full **Transcript**.

### 3.7 Worklist (everyone can view; assigned people work it)
Things that need a person: **callbacks**, **escalations** (questions, safety concerns) and
**follow-ups** (for example a missed visit).

- **Automatic assignment, no claiming.** Each new item goes straight to a person by its concern:

  | Concern | Goes to |
  |---|---|
  | General callback | Staff |
  | Emergency concern, clinical or medication question, cost or financial concern, transport or scheduling, visit follow-up, general hand-off | Staff Coordinator |

  Within the role, the person with the fewest open items gets it. If nobody can take it, it waits
  as **Unassigned** and the Admin and coordinators see an alert.
- **Statuses:** Unassigned → Assigned → In progress → Resolved.
- **Filters:** whose items (mine / everyone's), progress, and type tabs.
- **On each item:** the reference (like `WL-3F2A9C10`), patient, concern, reason, who it is
  assigned to, the callback time.
  - **Start Work**: the assigned person starts it (Assigned → In progress).
  - **Resolve** with a note (and, for a paused patient, whether to resume the calls).
  - **Book appointment** (Staff Coordinator, Admin): only a **Date**, then a **Time** on that
    date. The care gap comes from the campaign, and there is no visit type to choose.
  - **Start Chat**, next to Book appointment: talk with the patient on the Chat page without
    searching for them there (see 3.5).
  - **Save callback time** (Staff Coordinator, Admin). It must be a free slot in the agent's
    schedule, otherwise: "The voice agent already has a call at that time (one call per 10
    minutes); choose another time".
  - **Reassign**: only shown on unassigned items (coordinators, Admin).
- **Staff** see only the items assigned to them.
- Starting and resolving are recorded in the Audit log with the item, patient, concern and person.

### 3.8 Appointments (everyone can view; Staff Coordinator and Admin act)
A **Care gap** dropdown at the top filters everything on the page. There is one hospital, which
offers several care gaps; the clinic name is not shown.

- **Booked visits**: Patient, MRN, care gap, appointment date and time, booked by (voice agent
  or a person), status. Mark a visit **Attended**, **No-show** or **Cancelled**.
- **Slot calendar**: the hospital's appointment slots.
  - **Day** or **Week** view, Previous / Today / Next, and a date picker.
  - Each slot shows its care gap; **2–3 care gaps can have a slot at the same time** (for
    example an HbA1c test and an eye exam both at 09:00).
  - Free, being booked, booked (with the patient and a small agent icon when the voice agent
    booked it) and passed.
  - A **Free slots** count per day, and "Booked this week by care gap".
  - Each care gap has its own real timetable (not the same number every day):

    | Care gap | Days | Times |
    |---|---|---|
    | HbA1c test (lab) | Mon–Fri | 08:00–10:30, every half hour |
    | Eye exam | Tue, Thu | 09:00, 10:00, 11:00, 14:00, 15:00 |
    | Kidney test (lab) | Mon, Wed, Fri | 08:00, 09:00, 13:00 |
    | Primary care follow-up | Mon–Fri | 09:00, 11:00, 14:00, 16:00 |

  - When the shown day or week has no free slot, it says when the next one is, with a button to go there.
- **Agent Call Schedule**: the voice agent's own day, in **10-minute call slots** (9:00, 9:10,
  9:20…), with Previous day / Today / Next day and a date picker.
  - Counts at the top: **Calls booked**, **Free slots**, **Next free slot**.
  - One row per slot: the patient, MRN, campaign, call type (Initial Outreach, Scheduled
    Callback, Rescheduled Call, Follow-up Call) and status (Scheduled, Ready, In Progress,
    Completed, Cancelled, Missed), or **Free**.
  - The agent makes **one call per slot**. Before any call is booked it checks this schedule
    and takes the first free slot, so two calls never land at the same time.

### 3.9 Users (Admin)
- **Create user**: email, name, role. A temporary password is shown once.
- Change a person's role, reset their password, disable or enable their account.
- The Admin cannot disable or demote themselves.

### 3.10 Permissions (Admin)
- Choose a person and tick or untick what they may do: view dashboard, view, create or run
  campaigns, view or add patients, update care gaps, view conversations, view or work the
  worklist, view or book appointments.
- **Reset to role defaults** undoes the changes. The server blocks anything unticked.
- Admin-only powers (users, permissions, audit log, settings, approving campaigns, choosing
  patients) cannot be given to anyone else.

### 3.11 Audit log (Admin)
Every important action, with who did it and when. Filter by user, action and dates. Examples:
- `user.sign_in`, user created or changed, settings changed;
- `campaign.build_members` (patients selected), `campaign.add_members`, `campaign.remove_members`,
  approvals and rejections;
- `worklist.create`, `worklist.start`, `worklist.resolve`, reassignments;
- `email.admin_alert`: the email to the Admin, who it went to, and whether it was sent.

### 3.12 Settings (Admin)
- **Calling window** start and end: the hours the agent may call.
- **Maximum calls per patient** and **Retry spacing (hours)** between calls to the same patient.
- **Voice agent calls per hour**: an upper limit; the 10-minute slots also allow at most 6 an hour.

---

## 4. The main processes, step by step

### 4.1 From campaign to approval
1. Campaign Coordinator: **Campaigns → New campaign**, fill in the form, tick patients,
   **Create draft**, **Submit**.
2. Admin: open the campaign, **Change patients** if needed, **Save selection**, **Approve**.
   (Or **Reject** with a reason: it goes back to draft and the coordinator sees the reason.)
3. The campaign is **Running**. The agent calls patients inside the calling window, on the
   campaign's dates.

### 4.2 Adding or removing patients later (Admin)
- Add: the green alert or **Add Patients**, tick patients (never more than the free slots), **Add**.
- Remove: **Members → Remove → Yes, remove**.

### 4.3 A conversation that books a visit
Identity check → the agent explains the care gap → two dates with slot counts → times →
**Confirm Booking** → booked (the slot is checked again) → the appointment appears in
**Appointments** and on the patient's page → **Conversation completed** panel.

### 4.4 A conversation that needs a person
The patient raises a question, a cost or transport problem, asks for a callback or the call hits
the time limit → a **Worklist item** is created and assigned automatically → the person clicks
**Start Work** → helps the patient (books, sets a callback time) → **Resolve** with a note.

### 4.5 The 10-minute time limit (human in the loop)
7 minutes: warning → 10 minutes: "I can't hold the line any longer" → the patient picks a day and
time → a callback item for a **person** (the agent will not make this call itself) → **email to
the Admin** → the assigned person calls the patient at that time and resolves the item.

### 4.6 Callbacks the agent makes itself
"Call me later" → the patient picks a free call slot (or names a time) → the callback shows in
the **Agent Call Schedule** → at that time the agent calls again. Moving it from the Worklist
shows it as a **Rescheduled Call**.

---

## 5. Rules the app follows

- **One care gap per campaign.** A patient cannot be in two active campaigns for the same care gap.
- **At least one patient** in every campaign, checked by the server.
- **Only the Admin selects and unselects patients** once a campaign is submitted. The
  coordinator's ticks are a proposal.
- **Add Patients only while appointment capacity is left.** Capacity = free slots of that care
  gap in the campaign's dates, minus slots its patients need, minus slots being booked. It is
  checked again on the server every time.
- **Patients are never called** if they prefer mail, said "stop calling me" (closed in their
  campaigns), outside the calling window, more than the maximum calls, or sooner than the retry
  spacing.
- **One call per 10-minute slot** in the agent's schedule.
- **Calls last at most 10 minutes** (warning at 7).
- **Nothing is booked without the patient's confirmation**, and the slot is checked again.
- **Safety first:** if a patient mentions an emergency (for example chest pain), the agent gives
  the emergency guidance and hands it to a person, even at the time limit.
- Every important action is written to the **Audit log**.

---

## 6. Email to the Admin

When a call reaches its 10-minute limit and a person must call the patient back, the Admin gets
an email:

```
Subject: Action needed: call MRN-002 back on Tuesday 24 November at 9:00 AM

  Patient (MRN):    MRN-002
  Campaign:         Primary Care Follow-up – December 2026
  Care gap:         PCP
  Call back on:     Tuesday 24 November at 9:00 AM
  Worklist item:    WL-3F2A9C10
  Assigned to:      Sam Ortiz

Open the item: http://localhost:5181/worklist?item=...
```

- **Who gets it:** every active Admin user, or the addresses in `ADMIN_ALERT_EMAILS` in
  `backend/.env` (comma separated).
- **What it contains:** the MRN only, never the patient's name, phone or health details. The
  link opens the item in the app.
- **Only for the time limit.** An ordinary "call me later" sends nothing: the agent makes that
  call itself.
- **Without a mail server** (today): nothing is sent. The email is saved as an `.eml` file in
  `backend/outbox/` (double-click to open it in Outlook or Mail), and the Audit log shows
  `email.admin_alert` with "not_sent".
- **To send real emails:** add to `backend/.env` and restart the backend:
  ```
  SMTP_HOST=smtp.gmail.com
  SMTP_PORT=587
  SMTP_USERNAME=your.address@gmail.com
  SMTP_PASSWORD=your-app-password
  MAIL_FROM=your.address@gmail.com
  ```
  If sending fails, the email is still saved to the outbox and the call is still saved.

---

## 7. How to run it

You need Python 3.12 and Node 22. On the development machine they are on `D:` (see
`backend/README.md`).

**First time only, after unzipping:**
```powershell
# backend/
python -m venv .venv                                         # Python 3.12
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env                                  # then fill in your own values (optional for the demo)
```
The database (`dev.db`) is not in the zip: the two commands below create it with demo data.

**Backend** (in `backend/`):
```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head          # create or update the database
.\.venv\Scripts\python.exe -m app.outreach.seed --demo      # first time only: demo users and data
.\.venv\Scripts\python.exe -m app.outreach.seed --clean     # optional: start campaigns over (see below)
$env:AGENT_ENGINE = "scripted"                               # the approved-script agent (no Azure)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8011
```

**Frontend** (in `frontend/`):
```powershell
npm install                                                  # first time only
$env:API_PROXY_TARGET = "http://localhost:8011"
npx vite --port 5181
```

Open **http://localhost:5181** and sign in.

Useful settings in `backend/.env` (`.env.example` lists them all):

| Setting | Default | Meaning |
|---|---|---|
| `MAX_CALL_SECONDS` | 600 | The call time limit (10 minutes) |
| `CALL_WARNING_SECONDS` | 420 | When the agent warns (7 minutes) |
| `AGENT_ENGINE` | auto | `scripted` (offline), `realtime` (Azure AI agent) or `auto` |
| `ADMIN_ALERT_EMAILS`, `SMTP_*`, `MAIL_FROM` | empty | The email to the Admin (section 6) |
| `MAIL_OUTBOX_DIR` | outbox | Where emails are saved when not sent |
| `APP_URL` | http://localhost:5173 | Where links in emails point (set to http://localhost:5181 here) |

For a quick demo of the time limit, start the backend with `$env:MAX_CALL_SECONDS="120"` and
`$env:CALL_WARNING_SECONDS="60"` (2 minutes and 1 minute) before the `uvicorn` command.

`backend/.env` holds real service keys: it is not committed and must not be shared.

---

## 8. How to test it

**Automatic tests**
```powershell
# backend/
.\.venv\Scripts\python.exe -m pytest -q          # 1,039 tests
.\.venv\Scripts\python.exe -m ruff check app tests
# frontend/
npx vitest run                                   # 327 tests
npx tsc -b --noEmit
npx eslint src
```
All of them pass, on Windows too. The tests use the 10-minute call limit whatever `.env` sets.

**By hand: a full walk-through**
1. As `campaigns@example.com`: create a **Primary Care Follow-up** campaign, tick MRN-002,
   MRN-006 and MRN-007, **Create draft**, **Submit**. Check you see "Only the Admin can select or
   unselect patients" and no Add or Remove buttons.
2. As `admin@example.com`: **Change patients**, untick MRN-007, tick MRN-017, **Save selection**,
   **Approve**. Check the green "slots available" alert, **Add Patients**, and **Remove** a patient.
3. **Chat**: pick MRN-002 Taylor Thomas, answer `yes this is me`, then `1954-12-08 and 11201`,
   book a visit with the date and time buttons and **Confirm Booking**. Check **Appointments**.
4. Start another chat and say "call me later": pick a day and time; check the **Agent Call Schedule**.
5. For the time limit, use the short demo limit (section 7), keep chatting past it, pick a
   callback time, then open the newest file in `backend/outbox/` and check **Audit log →
   email.admin_alert**.
6. As `coordinator@example.com` or `outreach@example.com`: open **Worklist**, **Start Work**,
   **Resolve** with a note; check the **Audit log** as Admin.
7. On a Worklist item, click **Start Chat**: the Chat page opens on that patient with "Chat on
   behalf of Worklist item WL-…" and the conversation already started; earlier conversations are
   above it in the same window.
8. In a chat, answer the greeting with "I'm busy, I don't want to talk now": no date-of-birth
   question, no care-gap details, and callback days and times from the agent's schedule.
9. On a Worklist item, **Book appointment**: pick a **Date**, then a **Time**, and book.

---

## 9. What was built in this round of changes

From **final changes.txt** and the **handwritten notes**:

| # | Change | Where to see it |
|---|---|---|
| 1 | Checkboxes before each MRN, Select All, at least one patient (checked by the server) | New campaign form |
| 2 | Patients selected and remaining appointment capacity; Add Patients only when slots are free, with the reason when not; the server checks capacity again | Campaign page, top right |
| 3 | Chat offers the next two dates with slot counts, then times, then Confirm Booking; no more "morning or afternoon?" | Chat |
| 4 | The finished chat stays visible and read-only, with a Conversation completed panel | Chat |
| 5 | One hospital with several care gaps: each care gap has its own slots and timetable, 2–3 care gaps can be booked at the same time | Appointments → Slot calendar |
| 6 | Clinic name removed; a care-gap dropdown instead | Appointments |
| 7 | Slot calendar by day as well as by week, with a working date picker | Appointments → Slot calendar |
| 8 | "Agent calls 0/10" replaced by the Agent Call Schedule: 10-minute call slots, one call per slot, the agent checks its schedule before booking | Appointments → Agent Call Schedule |
| 9 | Worklist: automatic assignment by concern (no claiming), Start Work, statuses, Admin alert for unassigned items, audit details | Worklist, Audit log |
| 10 | Calls warn at 7 minutes and stop at 10; at the limit the agent says it cannot hold the line and the patient picks a time for a person to call back | Chat |
| 11 | Email to the Admin when a person must call back (saved to the outbox until mail settings are added) | `backend/outbox/`, Audit log |
| 12 | Only the Admin selects and unselects patients after submission: Change patients, Add Patients, Remove | Campaign page |
| 13 | "Slots available" alert | Campaign page |
| 14 | Chat lists Ready to chat patients first, and reopens on the latest conversation | Chat |
| 15 | Free call slots shown with their real count per day ("78 free call slots") | Chat |

**Latest changes (November 2026):**

| # | Change | Where to see it |
|---|---|---|
| 16 | New campaign: every eligible patient is ticked by default (untick to leave out); Add Patients sits on the Eligible / Excluded tabs line | New campaign form, Campaign page |
| 17 | More patients ticked than free appointment slots: the first ones up to the free slots are added, the rest are listed in an alert ("No free appointment slot left"); the server enforces it | New campaign form, Add Patients |
| 18 | Worklist **Start Chat** next to Book appointment: opens the Chat page on that patient, starts the conversation, one line "Chat on behalf of Worklist item …", earlier conversations kept open in the same window | Worklist, Chat |
| 19 | Worklist **Book appointment**: just Date, then Time; the campaign's care gap is used, no visit type | Worklist |
| 20 | Patient who doesn't want to talk now: no date of birth, no care-gap details, callback days and times from the agent's call schedule | Chat |
| 21 | Voice consent removed (voice-only use case). "Stop calling me" closes the patient in their campaigns so nobody calls them again | Campaigns, Chat |

No new roles were added: every concern is handled by the 4 existing roles.

---

## 10. Still to do

- **Demo / storytelling script**: features, how to show each one, where the impact is, and
  end-user support (final changes.txt section 12 and the handwritten notes).
- **Real email sending**: needs the mail server settings (section 6).
- **Voice (speech) for the agent**: the realtime agent (`AGENT_ENGINE=realtime`) needs an Azure
  OpenAI realtime deployment (e.g. `gpt-realtime-mini`); our subscription has no quota for it yet
  (requested). Options once it is there: a browser microphone, or a phone line (Twilio trial /
  Azure Communication Services) through `backend/app/telephony`.
- **Consent**: the use case lists consent as a campaign rule and a data field; it was removed on
  request (voice only). Confirm with the mentor whether a simple "consent to be called" should
  come back.
- Optional: in the chat, show the 7-minute warning and 10-minute stop even when the patient is
  silent (a phone call already does this).

---

## 11. Where the code is

| Folder | What is in it |
|---|---|
| `backend/app/api` | The web API: one router per area (campaigns, chat, worklist, appointments…) |
| `backend/app/access` | Sign-in, roles, permissions, users, audit log, settings |
| `backend/app/outreach` | Campaigns, patient selection (`eligibility.py`), calling rules, worklist and auto-assignment, appointments and slots, the agent's call calendar (`agent_calendar.py`), the email to the Admin (`admin_email.py`) |
| `backend/app/conversation` | The approved-script voice agent: identity check, booking, callbacks, time limit |
| `backend/app/voice_agent` | The Azure realtime AI agent |
| `backend/app/reporting` | Dashboard, capacity and Agent Call Schedule queries |
| `backend/app/domains/diabetes_care_gaps` | Care gaps, slot timetables, approved wording, demo data |
| `backend/alembic` | Database changes (migrations) |
| `backend/tests` | Backend tests |
| `frontend/src/features` | One folder per page: campaigns, chat, worklist, appointments, patients, conversations, dashboard, admin, auth |
| `frontend/src/api` | How the screens talk to the backend (`httpApi.ts`), and an offline stand-in for tests (`mock/`) |

More detail: `backend/README.md`, `frontend/README.md`, `frontend/DEMO.md`, `frontend/TESTING.md`.
