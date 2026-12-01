import type { CallPlan, CallPlanDay, SlotState } from "../types";

/**
 * The offline stand-in for the backend's agent call planner (app/outreach/call_planner.py), with
 * the same rules for first calls: 10-minute slots in the Settings calling window on weekdays, at
 * most `agentCallsPerHour` an hour, 20 % of each day kept for callbacks and retries (released on
 * a campaign's last calling day), and each day's first calls shared between the campaigns in
 * proportion to patients still to call / calling days left, capped by each campaign's daily call
 * limit and calling window. The mock has no calls in progress or retries to plan.
 */

export const RESERVE_SHARE = 0.2;
const HORIZON_DAYS = 42;
const SHOW_DAYS = 14;
const SLOT_MS = 10 * 60_000;

export interface PlanInputCampaign {
  id: string;
  name: string;
  startDate: string;
  endDate: string;
  callingWindowStart: string; // HH:mm
  callingWindowEnd: string;
  dailyCallLimit: number;
  patients: string[]; // MRNs still to call (in calling order); "" for the form's stand-ins
}

export interface PlanSettings {
  callingWindowStart: string;
  callingWindowEnd: string;
  agentCallsPerHour: number;
}

interface Placed {
  campaignId: string;
  patientToken: string;
  at: number;
}

const isoDay = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
/** Today on the viewer's clock, as YYYY-MM-DD. */
export const localToday = () => isoDay(new Date());
const clock = (ms: number) => new Date(ms).toTimeString().slice(0, 5);
const isWorkday = (day: string) => {
  const weekday = new Date(`${day}T00:00:00`).getDay();
  return weekday >= 1 && weekday <= 5;
};

function daySlots(day: string, settings: PlanSettings): number[] {
  if (!isWorkday(day)) return [];
  const [hour = 8, minute = 0] = settings.callingWindowStart.split(":").map(Number);
  const moment = new Date(`${day}T00:00:00`);
  moment.setHours(hour, minute - (minute % 10), 0, 0);
  const slots: number[] = [];
  while (isoDay(moment) === day && clock(moment.getTime()) < settings.callingWindowEnd) {
    if (clock(moment.getTime()) >= settings.callingWindowStart) slots.push(moment.getTime());
    moment.setMinutes(moment.getMinutes() + 10);
  }
  return slots;
}

const minutes = (hhmm: string) => {
  const [hour = 0, minute = 0] = hhmm.split(":").map(Number);
  return hour * 60 + minute;
};
const windowMinutes = (c: PlanInputCampaign) => minutes(c.callingWindowEnd) - minutes(c.callingWindowStart);

function callingDaysBetween(first: string, last: string): number {
  let count = 0;
  const day = new Date(`${first}T00:00:00`);
  while (isoDay(day) <= last) {
    if (isWorkday(isoDay(day))) count += 1;
    day.setDate(day.getDate() + 1);
  }
  return count;
}

function lastCallingDay(campaign: PlanInputCampaign): string {
  const day = new Date(`${campaign.endDate}T00:00:00`);
  while (!isWorkday(isoDay(day)) && isoDay(day) > campaign.startDate) day.setDate(day.getDate() - 1);
  return isoDay(day);
}

/** Splits `room` in proportion to `weights` (highest averages), never above each cap. */
function shares(room: number, weights: Map<string, number>, caps: Map<string, number>): Map<string, number> {
  const given = new Map([...weights.keys()].map((key) => [key, 0]));
  for (let i = 0; i < room; i += 1) {
    let best: string | null = null;
    let bestScore = -1;
    for (const [key, weight] of weights) {
      const count = given.get(key) ?? 0;
      if (count >= (caps.get(key) ?? 0) || weight <= 0) continue;
      const score = weight / (count + 1);
      if (score > bestScore) {
        best = key;
        bestScore = score;
      }
    }
    if (best === null) break;
    given.set(best, (given.get(best) ?? 0) + 1);
  }
  return given;
}

/** Plans every campaign's first calls from `now`; returns the plan as `campaignId` sees it. */
export function planCalls(
  campaigns: PlanInputCampaign[],
  campaignId: string,
  settings: PlanSettings,
  now: Date = new Date(),
): CallPlan {
  const today = isoDay(now);
  const nowSlot = Math.floor(now.getTime() / SLOT_MS) * SLOT_MS;
  const lastEnd = campaigns.reduce((max, c) => (c.endDate > max ? c.endDate : max), today);
  const horizon = new Date(`${today}T00:00:00`);
  horizon.setDate(horizon.getDate() + HORIZON_DAYS - 1);
  const planUntil = lastEnd < isoDay(horizon) ? lastEnd : isoDay(horizon);
  const waiting = new Map(campaigns.map((c) => [c.id, [...c.patients]]));
  const taken = new Set<number>();
  const placed: Placed[] = [];
  const days: CallPlanDay[] = [];
  const mine = campaigns.find((c) => c.id === campaignId);

  const cursor = new Date(`${today}T00:00:00`);
  for (let i = 0; i < HORIZON_DAYS; i += 1, cursor.setDate(cursor.getDate() + 1)) {
    const day = isoDay(cursor);
    const all = daySlots(day, settings);
    const past = all.filter((slot) => slot < nowSlot).length;
    const reserve = Math.ceil(all.length * RESERVE_SHARE);
    const perHour = new Map<number, number>();
    const free = () =>
      all.filter(
        (slot) => slot >= nowSlot && !taken.has(slot) && (perHour.get(Math.floor(slot / 3_600_000)) ?? 0) < settings.agentCallsPerHour,
      );
    const fits = (slot: number, c: PlanInputCampaign) =>
      clock(slot) >= c.callingWindowStart && clock(slot) < c.callingWindowEnd;
    const active = day <= planUntil ? campaigns.filter((c) => c.startDate <= day && day <= c.endDate) : [];
    const used = new Map(active.map((c) => [c.id, 0]));
    const place = (c: PlanInputCampaign): boolean => {
      const slot = free().find((s) => fits(s, c));
      const patient = waiting.get(c.id)?.[0];
      if (slot === undefined || patient === undefined) return false;
      taken.add(slot);
      const hour = Math.floor(slot / 3_600_000);
      perHour.set(hour, (perHour.get(hour) ?? 0) + 1);
      waiting.get(c.id)?.shift();
      used.set(c.id, (used.get(c.id) ?? 0) + 1);
      placed.push({ campaignId: c.id, patientToken: patient, at: slot });
      return true;
    };
    const roomFor = (c: PlanInputCampaign) => c.dailyCallLimit - (used.get(c.id) ?? 0);

    let room = Math.max(0, free().length - reserve);
    const weights = new Map<string, number>();
    const caps = new Map<string, number>();
    for (const c of active) {
      const still = waiting.get(c.id)?.length ?? 0;
      if (!still) continue;
      weights.set(c.id, still / Math.max(1, callingDaysBetween(day, c.endDate < planUntil ? c.endDate : planUntil)));
      caps.set(c.id, Math.min(still, roomFor(c), free().filter((s) => fits(s, c)).length));
    }
    const quotas = shares(room, weights, caps);
    // The narrowest calling window picks first, so as many calls as possible fit.
    const order = [...active].sort((a, b) => windowMinutes(a) - windowMinutes(b));
    for (const c of order) {
      for (let n = 0; n < (quotas.get(c.id) ?? 0); n += 1) if (place(c)) room -= 1;
    }
    for (const c of [...active].sort((a, b) => (weights.get(b.id) ?? 0) - (weights.get(a.id) ?? 0))) {
      while (room > 0 && roomFor(c) > 0 && place(c)) room -= 1;
    }
    for (const c of active) {
      if (day !== lastCallingDay(c)) continue;
      while (roomFor(c) > 0 && place(c));
    }

    if (i < SHOW_DAYS) {
      const onDay = placed.filter((p) => isoDay(new Date(p.at)) === day);
      const firstCalls = onDay.filter((p) => p.campaignId === campaignId).length;
      const owner = new Map(onDay.map((p) => [p.at, p.campaignId]));
      const states: SlotState[] = all.map((slot) => {
        const who = owner.get(slot);
        if (who === undefined) return slot < nowSlot ? "missed" : "free";
        return who === campaignId ? "first" : "other";
      });
      days.push({
        day,
        slots: all.length,
        firstSlot: all.length ? new Date(all[0]!).toISOString() : null,
        states,
        past,
        reserve: all.length ? reserve : 0,
        made: 0,
        callbacks: 0,
        firstCalls,
        retries: 0,
        others: onDay.length - firstCalls,
        free: states.filter((state) => state === "free").length,
        missed: states.filter((state) => state === "missed").length,
        inCampaign: Boolean(mine && mine.startDate <= day && day <= mine.endDate && isWorkday(day)),
        isPast: false,
      });
    }
  }

  const ours = placed.filter((p) => p.campaignId === campaignId).sort((a, b) => a.at - b.at);
  const callingDays = [...new Set(ours.map((p) => isoDay(new Date(p.at))))].sort();
  const leftOver = waiting.get(campaignId)?.length ?? 0;
  const shownSlots = days.reduce((sum, d) => sum + d.slots - d.past, 0);
  const shownOurs = days.reduce((sum, d) => sum + d.firstCalls, 0);
  const lastShown = days.at(-1)?.day ?? today;
  return {
    patientsToCall: mine?.patients.length ?? 0,
    planned: ours.length,
    firstCalls: ours.length,
    retries: 0,
    wontFit: mine && mine.endDate <= planUntil ? leftOver : 0,
    later: mine && mine.endDate > planUntil ? leftOver : 0,
    firstCallDay: callingDays[0] ?? null,
    lastCallDay: callingDays.at(-1) ?? null,
    callsPerDay: callingDays.length ? Math.round((ours.length / callingDays.length) * 10) / 10 : 0,
    shareOfAgent: shownSlots ? Math.round((shownOurs / shownSlots) * 1000) / 1000 : 0,
    days,
    upcoming: ours.slice(0, 8).map((p) => ({
      startsAt: new Date(p.at).toISOString(),
      kind: "first",
      patientToken: p.patientToken || null,
    })),
    sharingWith: campaigns
      .filter((c) => c.id !== campaignId)
      .map((c) => ({
        campaignId: c.id,
        campaignName: c.name,
        planned: placed.filter((p) => p.campaignId === c.id && isoDay(new Date(p.at)) <= lastShown).length,
      }))
      .sort((a, b) => b.planned - a.planned || a.campaignName.localeCompare(b.campaignName)),
  };
}
