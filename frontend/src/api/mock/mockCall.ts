import type { CallPreview, CallTurn, ChatChoice, OutcomeStatus, Patient, Slot } from "../types";

/**
 * A small scripted voice agent for the mock API (tests and the offline demo). The real backend
 * runs its full agent; this one follows the same steps: greeting, identity (date of birth and ZIP
 * code), purpose, then booking as the chat does it: the next two dates with free slots (and how
 * many), that day's times, then an explicit confirmation before anything is booked. Each step
 * offers buttons (`choices`). "Call me later" ends the call with a callback; "no" at the purpose
 * step is a polite refusal.
 */

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
  "October", "November", "December"];
const CONFIRM: ChatChoice = { label: "Confirm Booking", value: "Yes, confirm the booking", kind: "confirm" };
const CHOOSE_AGAIN: ChatChoice = { label: "Choose Another Slot", value: "Choose another slot", kind: "confirm" };

/** "21 November" (a slot's date, YYYY-MM-DD). */
export function dayWords(date: string): string {
  const [, month = 1, day = 1] = date.split("-").map(Number);
  return `${day} ${MONTHS[month - 1]}`;
}

/** "2:00 PM" (a slot's HH:mm). */
export function clockTime(time: string): string {
  const [hours = 0, minutes = 0] = time.split(":").map(Number);
  return `${hours % 12 || 12}:${String(minutes).padStart(2, "0")} ${hours < 12 ? "AM" : "PM"}`;
}

const slotCount = (count: number) => `${count} ${count === 1 ? "slot" : "slots"}`;
const yes = (text: string) => /\b(yes|yeah|yep|yup|sure|ok|okay|correct)\b/.test(text);
const no = (text: string) => /\b(no|not interested|nope)\b/.test(text);
const ORDINAL = [/\b(first|1st|earliest)\b/, /\b(second|2nd)\b/, /\b(third|3rd)\b/];

function pickDate(text: string, dates: string[]): number {
  const exact = dates.findIndex((date) => text === dayWords(date).toLowerCase() || text.includes(date));
  if (exact >= 0) return exact;
  const number = text.match(/\b(\d{1,2})(?:st|nd|rd|th)?\b/);
  if (number) {
    const found = dates.findIndex((date) => Number(date.slice(8, 10)) === Number(number[1]));
    if (found >= 0) return found;
  }
  return ORDINAL.findIndex((pattern) => pattern.test(text));
}

function pickTime(text: string, slots: Slot[]): number {
  const exact = slots.findIndex((slot) => text === clockTime(slot.startTime).toLowerCase());
  if (exact >= 0) return exact;
  const clock = text.match(/\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b/);
  if (clock) {
    let hours = Number(clock[1]);
    const minutes = Number(clock[2] ?? 0);
    if (clock[3] === "pm" && hours < 12) hours += 12;
    const wanted = [hours, ...(clock[3] ? [] : [hours + 12])];
    const found = slots.findIndex((slot) => {
      const [h = 0, m = 0] = slot.startTime.split(":").map(Number);
      return wanted.includes(h) && m === minutes;
    });
    if (found >= 0) return found;
  }
  return ORDINAL.findIndex((pattern) => pattern.test(text));
}

export interface MockCallResult extends CallPreview {
  bookedSlot: Slot | null;
  choices: ChatChoice[];
}

export function runMockCall(patient: Patient, gapLabel: string, slots: Slot[], lines: string[]): MockCallResult {
  const turns: CallTurn[] = [];
  const agent = (text: string) => turns.push({ speaker: "agent", text });
  const first = patient.firstName || patient.fullName.split(" ")[0] || "there";
  agent(`Hi, this is a virtual assistant calling from Northside Primary Care. Am I speaking with ${first}?`);

  // The next two dates with a free slot, each with its times (slots arrive soonest first).
  const byDate = new Map<string, Slot[]>();
  for (const slot of slots) {
    if (!byDate.has(slot.date) && byDate.size >= 2) break;
    byDate.set(slot.date, [...(byDate.get(slot.date) ?? []), slot]);
  }
  const dates = [...byDate.keys()];
  const dateChoices: ChatChoice[] = dates.map((date) => ({
    label: `${dayWords(date).replace(/(\w{3})\w*$/, "$1")}: ${slotCount(byDate.get(date)!.length)}`,
    value: dayWords(date),
    kind: "date",
  }));
  // As the backend: how busy each day is in words (the counts are on the buttons).
  const busy = (count: number) =>
    count >= 10 ? "plenty of times" : count >= 5 ? "some times" : count >= 2 ? "a few times" : "just one time left";
  const weekday = (date: string) => new Date(`${date}T00:00:00`).toLocaleDateString("en-US", { weekday: "long" });
  const offerDates = () =>
    `The next days with free times are ${dates
      .map((date) => `${weekday(date)} ${dayWords(date)} (${busy(byDate.get(date)!.length)})`)
      .join(" or ")}. Which day works for you?`;

  let step = "greeting";
  let verified = false;
  let failed = 0;
  let day = "";
  let times: Slot[] = [];
  let chosen: Slot | null = null;
  let choices: ChatChoice[] = [];
  let outcome: OutcomeStatus | null = null;
  let nextAction = "";
  const end = (status: OutcomeStatus, text: string, action = "") => {
    agent(text);
    outcome = status;
    nextAction = action;
    step = "ended";
    choices = [];
  };
  const toDates = () => {
    step = "date_selection";
    choices = dateChoices;
    agent(offerDates());
  };

  for (const raw of lines) {
    if (step === "ended") break;
    const text = raw.trim().toLowerCase();
    turns.push({ speaker: "patient", text: raw.trim() });
    choices = [];
    if (/call me (back )?later|not now|bad time/.test(text)) {
      end("callback_requested", "Of course. I'll call you back at a better time. Goodbye.", "Agent calls back");
      continue;
    }
    if (step === "greeting") {
      if (yes(text)) {
        step = "verification";
        agent("Thank you. To keep your information private, please tell me your date of birth and ZIP code.");
      } else {
        end("unreachable", "Sorry for the trouble. Goodbye.");
      }
    } else if (step === "verification") {
      if (text.includes(patient.dateOfBirth) && text.includes(patient.zipCode)) {
        verified = true;
        step = "purpose";
        agent(`Thank you, that matches. I'm calling because you are due for your ${gapLabel}. Would you like to book a visit?`);
      } else if (++failed >= 2) {
        end("verification_failed", "I'm sorry, I couldn't confirm your details. A team member will follow up. Goodbye.");
      } else {
        agent("That didn't match our records. Please say your date of birth and ZIP code again.");
      }
    } else if (step === "purpose") {
      if (no(text)) {
        end("refused", "That's fine. Thank you for your time. Goodbye.");
      } else if (yes(text)) {
        if (dates.length === 0) {
          end("callback_requested", "I don't have a free time right now. Someone will call you to book. Goodbye.", "Book by phone");
        } else {
          toDates();
        }
      } else {
        agent(`Would you like to book a visit for your ${gapLabel}? Please say yes or no.`);
      }
    } else if (step === "date_selection") {
      const index = pickDate(text, dates);
      if (index >= 0 && index < dates.length) {
        day = dates[index]!;
        times = byDate.get(day)!;
        step = "time_selection";
        choices = times.map((slot) => ({ label: clockTime(slot.startTime), value: clockTime(slot.startTime), kind: "time" }));
        agent(`Here are the free times on ${dayWords(day)}. Which one would you like?`); // the times are the buttons
      } else if (no(text)) {
        end("refused", "That's fine. Thank you for your time. Goodbye.");
      } else {
        choices = dateChoices;
        agent(`Sorry, which day would you like: ${dates.map(dayWords).join(" or ")}?`);
      }
    } else if (step === "time_selection") {
      const index = pickTime(text, times);
      if (/another|other day|different/.test(text)) {
        toDates();
      } else if (index >= 0 && index < times.length) {
        chosen = times[index]!;
        step = "read_back";
        choices = [CONFIRM, CHOOSE_AGAIN];
        agent(`You selected ${dayWords(day)} at ${clockTime(chosen.startTime)}. Shall I confirm this booking?`);
      } else {
        choices = times.map((slot) => ({ label: clockTime(slot.startTime), value: clockTime(slot.startTime), kind: "time" }));
        agent(`Sorry, which time on ${dayWords(day)}?`);
      }
    } else if (step === "read_back") {
      if (yes(text) && chosen) {
        end(
          "appointment_scheduled",
          `You're all set for ${dayWords(day)} at ${clockTime(chosen.startTime)}. You'll get a reminder the day before. Goodbye!`,
          "Send reminders",
        );
      } else {
        toDates();
      }
    }
  }

  return {
    turns,
    step,
    ended: step === "ended",
    verified,
    slotChoices: [],
    choices,
    outcomeStatus: outcome,
    nextAction,
    bookedSlot: outcome === "appointment_scheduled" ? chosen : null,
  };
}
