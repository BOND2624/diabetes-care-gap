# The agent call planner: how the voice agent's calls are shared out

The voice agent makes one call per 10-minute slot, Monday to Friday, inside the Settings calling
window, and never more than `agent_calls_per_hour` an hour. Several campaigns share that one
agent. The planner (`app/outreach/call_planner.py`) decides **which patient is called in which
slot**, for every running campaign at once, for the next weeks.

## The idea

Two kinds of calls sit in the agent's calendar:

| Kind | What it is | Can it move? |
|---|---|---|
| **Firm** | A call already made, a call in progress, a callback the patient chose ("call me Thursday at 10"), a callback time a coordinator set | **Never.** The patient was promised that time |
| **Planned** | The agent's own choice: a patient's first call, or a retry after an unanswered call | **Yes.** Re-planned whenever anything changes |

The plan is worked out from what is saved (campaigns, members, calls made, callbacks, Settings)
every time it is read, so it is always in step: add a campaign, approve one, add or remove a
patient, pause one, book a callback, change Settings, or let a call go unanswered, and the next
read already shows the new plan. There is no second copy of the schedule to drift. The calling
job asks the same planner "whose call is it now?" every 10 minutes and makes that call.

## How a day is shared

For each working day, in date order:

1. **Free slots**: the day's 10-minute slots in the Settings window, minus firm calls, minus slots
   already past, within the hourly limit.
2. **Retries first**: patients whose last call went unanswered and whose retry spacing (or the
   24-hour lock after a failed identity check) has passed get the earliest free slot that fits.
   They have waited longest and have the fewest chances left.
3. **A reserve is kept**: first calls may use at most 80 % of the day's slots. The other 20 % stay
   free for callbacks patients ask for and for retries (an unanswered first call today needs a
   slot tomorrow). On a campaign's **last calling day** its first calls may use the reserve too: a
   retry could not happen after the end date anyway.
4. **First calls are shared by urgency**: every campaign calling that day gets a share in
   proportion to *patients still to call ÷ calling days left*. A campaign that ends sooner, or
   has more patients, gets more of the day; a campaign alone gets everything. A campaign never
   gets more than it needs, more than its own daily call limit, or more than its calling window
   holds; whatever it can't use goes to the others the same day.
5. **Slots are given out narrowest-window first**: a patient who can only be called 17:00–19:00,
   or a campaign that calls only in the morning, picks before those who can be called any time,
   so as many calls as possible fit. Within a campaign the most overdue care gap goes first, then
   by MRN.

Patients who fit nowhere before the campaign's end date are listed as **won't fit**, so the
coordinator or Admin can act (extend the dates, widen the window, raise the hourly limit).

## Scenarios

| # | Scenario | What the planner does |
|---|---|---|
| 1 | One running campaign | All free slots (less the 20 % reserve) go to it, from the first free slot on |
| 2 | A second campaign is approved | From the next read on, every day both can call is split by urgency. The first campaign's planned calls move later to make room; nothing firm moves |
| 3 | Two campaigns, one ends much sooner | The one ending sooner has more patients per remaining day, so it gets the bigger share and finishes on time |
| 4 | Two campaigns, one much larger | Shares follow size per remaining day, so both finish at about the same time instead of the small one waiting |
| 5 | A campaign starts in the future | It takes no slots before its start date; until then the others have the whole day, then the day is shared |
| 6 | Campaign calling windows differ (morning only vs all day) | The morning campaign picks morning slots first; the all-day one fills the rest of the day |
| 7 | A patient has their own calling hours | Placed only inside them, and before patients with wider hours so they still fit |
| 8 | A campaign's daily call limit | Never planned above it (calls already made today count); the rest of the day goes to the others |
| 9 | The hourly limit (Settings) | Never more planned calls in an hour than the limit allows, counting firm calls |
| 10 | A patient asks for a callback at a time already planned for someone else | The callback is firm and takes the slot; the planned call moves to the next free one |
| 11 | A coordinator moves a callback | Same as 10: the plan follows the new firm time |
| 12 | A call goes unanswered | The patient's retry is planned after the retry spacing, ahead of new first calls, and only while attempts are left |
| 13 | Identity check failed | No retry for 24 hours, whatever the retry spacing says |
| 14 | Attempts used up, care gap closed, visit booked | No more calls planned for that patient |
| 15 | A patient is paused, removed or excluded | Their planned calls disappear; the freed slots go to the others |
| 16 | Patients added to a running campaign | They join that campaign's queue; its share of each day grows with its size |
| 17 | A campaign is completed, rejected or its end date passes | Its planned calls disappear; the others get the slots |
| 18 | The calling job did not run (server down) | Planned calls never pile up: anything not made moves to the next free slot. Callbacks the patient chose are still made first, oldest first |
| 19 | Too many patients for the slots before the end date | The plan lists how many won't fit and the last day with calls, on the campaign page and while creating the campaign |
| 20 | Settings change (window, hourly limit, retry spacing) | The next read plans with the new rules |
| 21 | A day is full of firm callbacks | First calls wait for the next day with room; retries take any free slot |
| 22 | Weekend | No slots: calls go to Monday |
| 23 | Creating a campaign (not saved yet) | The form shows the plan as if it were approved now: calls per day, the share it would get next to the running campaigns, and the last day of calls |
| 24 | A draft or submitted campaign | Its page shows the same "if approved now" plan; the running campaigns' own plans are not changed by it until it runs |
| 25 | A chat or browser call in progress | It holds its slot (firm); the patient is not planned again until it ends |

## Where to see it

- **Campaign form**: a small "Agent call plan" panel, recalculated as the dates, calling window
  and patient count change.
- **Campaign page**: the same panel for the campaign: a timeline, one row per day and one cell per
  10-minute slot (this campaign's calls made, callbacks, first calls and retries planned; other
  campaigns' calls; free; and slots that passed with no call), with the campaign's last working
  days before today so unused time shows; a summary (patients still to call, calling days, won't
  fit, the campaigns sharing the agent); and a day's calls when a day is clicked.
- **Appointments → Agent Call Schedule**: every campaign's calls, slot by slot (the same plan).

API: `GET /campaigns/{id}/call-plan` and `GET /campaign-call-plan` (the form's preview).
