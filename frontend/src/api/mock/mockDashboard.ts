import type { DashboardData, DashboardFilters } from "../types";

function lastDays(count: number): string[] {
  const today = new Date();
  return Array.from({ length: count }, (_, index) => {
    const day = new Date(today);
    day.setDate(today.getDate() - (count - 1 - index));
    return day.toISOString().slice(0, 10);
  });
}

/** Every day from `from` to `to`, inclusive (YYYY-MM-DD, compared as UTC days). */
function daysBetween(from: string, to: string): string[] {
  const days: string[] = [];
  for (let day = new Date(`${from}T00:00:00Z`); day <= new Date(`${to}T00:00:00Z`); day.setUTCDate(day.getUTCDate() + 1)) {
    days.push(day.toISOString().slice(0, 10));
  }
  return days;
}

/** Fixed numbers, scaled down for each filter, so every filter visibly does something. */
export function buildMockDashboard(filters: DashboardFilters): DashboardData {
  const scale =
    (filters.campaignId ? 0.4 : 1) * (filters.dateFrom || filters.dateTo ? 0.6 : 1);
  const n = (value: number) => Math.round(value * scale);
  const callsMade = n(170);
  const connected = n(112);
  return {
    kpis: {
      callsMade,
      connected,
      connectRate: callsMade ? connected / callsMade : 0,
      verified: n(98),
      appointments: n(46),
      openWorklist: n(24),
    },
    trend: (filters.dateFrom && filters.dateTo ? daysBetween(filters.dateFrom, filters.dateTo) : lastDays(14)).map((date, index) => {
      const calls = n(6 + ((index * 7) % 9));
      return { date, calls, connected: Math.round(calls * 0.65) };
    }),
  };
}

/** Same columns as the backend export: header first, patients by id only. */
export function buildMockCallsCsv(filters: DashboardFilters): string[] {
  const header =
    "dialed_at_utc,campaign,patient_id,language,call_result,outcome_status,identity_verified,primary_outcome,barriers,escalations";
  const language = "en"; // English only
  const day = filters.dateFrom ?? "2026-10-30";
  return [
    header,
    `${day}T14:00:00+00:00,Overdue HbA1c Test Outreach,MRN-001,${language},connected,appointment_scheduled,yes,Appointment booked,Transportation,`,
    `${day}T15:30:00+00:00,Overdue HbA1c Test Outreach,MRN-002,${language},no_answer,unreachable,no,No answer,,`,
  ];
}
