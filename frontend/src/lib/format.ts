import type { AppRole } from "../api/types";

/** "appointment_scheduled" becomes "Appointment scheduled". */
export function humanize(value: string): string {
  const spaced = value.replaceAll("_", " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

const ROLE_LABELS: Record<AppRole, string> = {
  admin: "Admin",
  staff_coordinator: "Staff Coordinator",
  campaign_coordinator: "Campaign Coordinator",
  // Staff work the worklist items assigned to them (follow up, resolve); the rest they only view.
  staff: "Staff (worklist)",
};

export function roleLabel(role: AppRole): string {
  return ROLE_LABELS[role];
}

export function formatDateTime(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short", timeZone });
}

/** Formats a YYYY-MM-DD date without shifting it by the viewer's time zone. */
export function formatDate(isoDate: string): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return isoDate;
  return date.toLocaleDateString("en-US", { dateStyle: "medium", timeZone: "UTC" });
}

/** A clinic slot "2026-11-15T10:00:00" as "Nov 15, 2026" and "10:00 AM", never time-zone shifted. */
export function formatSlotStart(start: string): { date: string; time: string } {
  const [hours = 0, minutes = 0] = start.slice(11, 16).split(":").map(Number);
  const suffix = hours >= 12 ? "PM" : "AM";
  const hour12 = hours % 12 === 0 ? 12 : hours % 12;
  return { date: formatDate(start.slice(0, 10)), time: `${hour12}:${String(minutes).padStart(2, "0")} ${suffix}` };
}

export function formatPercent(fraction: number): string {
  return `${(fraction * 100).toFixed(1)}%`;
}

/** Value for <input type="datetime-local"> from an ISO string, in the viewer's local time. */
export function toLocalInputValue(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** Excluded-member reasons and other codes such as contact_preference_mail, for people to read. */
export function reasonLabel(code: string): string {
  const known: Record<string, string> = {
    not_in_program: "Not in the diabetes program",
    contact_preference_mail: "Prefers mail",
    contact_preference_sms: "Prefers text messages",
    existing_appointment: "Already has an appointment",
    already_enrolled: "Already in another active campaign for this care gap",
    already_member: "Already in this campaign",
    removed_by_admin: "Removed by the Admin",
    no_open_care_gap: "No open care gap of this kind",
    no_free_slot: "No free appointment slot left",
  };
  return known[code] ?? humanize(code);
}

/** "2026-11-21" as "21 November 2026" (the chat's and Appointments' way to write a day). */
export function formatDayLong(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

/** A moment as "2:00 PM" on the viewer's clock. */
export function formatClock(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

/** "2026-11-12" and "10:30" as one readable local date and time. */
export function formatSlot(date: string, time: string): string {
  return `${formatDate(date)} at ${time}`;
}
