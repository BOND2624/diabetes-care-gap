import type {
  AppSettings,
  Appointment,
  AuditEntry,
  Campaign,
  CampaignMember,
  CampaignOptions,
  CareGap,
  ConversationDetail,
  Patient,
  ServiceHealth,
  Slot,
  User,
  WorklistItem,
} from "../types";

/**
 * Fake data for offline UI work and tests. All people and patients are synthetic.
 * The real app reads everything from the backend database (see httpApi.ts).
 */

export interface StoredUser extends User {
  password: string;
}

/** An attempt as the mock stores it: the campaign member it belongs to plus what happened. */
export interface StoredAttempt {
  id: string;
  memberId: string;
  attemptedAt: string;
  callResult: "connected" | "no_answer" | "busy";
  conversationId: string | null;
}

export interface MockState {
  users: StoredUser[];
  campaigns: Campaign[];
  members: Record<string, CampaignMember[]>;
  patients: Patient[];
  careGaps: CareGap[];
  attempts: StoredAttempt[];
  conversations: ConversationDetail[];
  worklist: WorklistItem[];
  appointments: Appointment[];
  slots: Slot[];
  audit: AuditEntry[];
  settings: AppSettings;
  health: ServiceHealth[];
  nextId: number;
}

/** Same codes and labels as the backend's care_gap_types table. */
export const MOCK_OPTIONS: CampaignOptions = {
  careGapTypes: [
    { code: "A1c", label: "HbA1c test" },
    { code: "Eye", label: "Retinal examination" },
    { code: "KED", label: "Kidney screening" },
    { code: "PCP", label: "Primary-care follow-up" },
  ],
};

/** Sign-in details for the mock API. Shown on the login page only when the mock is on. */
export const SEED_USERS: StoredUser[] = [
  {
    id: "u-admin",
    email: "admin@example.test",
    name: "Asha Admin",
    role: "admin",
    isActive: true,
    mustChangePassword: false,
    password: "Admin#Pass1234",
  },
  {
    id: "u-coordinator",
    email: "coordinator@example.test",
    name: "Carlos Coordinator",
    role: "staff_coordinator",
    isActive: true,
    mustChangePassword: false,
    password: "Coord#Pass1234",
  },
  {
    id: "u-planner",
    email: "planner@example.test",
    name: "Paula Planner",
    role: "campaign_coordinator",
    isActive: true,
    mustChangePassword: false,
    password: "Plan#Pass1234",
  },
  {
    id: "u-staff",
    email: "staff@example.test",
    name: "Sam Staff",
    role: "staff",
    isActive: true,
    mustChangePassword: false,
    password: "Staff#Pass1234",
  },
  {
    id: "u-newhire",
    email: "newhire@example.test",
    name: "Nia New-Hire",
    role: "staff",
    isActive: true,
    mustChangePassword: true,
    password: "Temp-Pass-0001",
  },
  {
    id: "u-disabled",
    email: "disabled@example.test",
    name: "Dee Disabled",
    role: "staff",
    isActive: false,
    mustChangePassword: false,
    password: "Disabled#Pass1",
  },
];

/** The patient's MRN, as the backend makes it: MRN-001. */
export function patientToken(number: number): string {
  return `MRN-${String(number).padStart(3, "0")}`;
}

const FIRST_NAMES = ["Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Elena", "Mateo"];
const LAST_NAMES = ["Smith", "Garcia", "Dsouza", "Lee", "Martinez", "Patel", "Nguyen", "Kim"];
const HOSPITALS = ["Riverside General Hospital", "Northside Medical Center", "St. Mary's Hospital"];

/** The same synthetic person everywhere the mock shows them. */
export function patientDetails(numberOrToken: number | string): { name: string; hospital: string } {
  const number = typeof numberOrToken === "number" ? numberOrToken : Number(numberOrToken.replace(/\D/g, ""));
  const first = FIRST_NAMES[(number - 1) % FIRST_NAMES.length] ?? "Alex";
  const last = LAST_NAMES[(number * 3) % LAST_NAMES.length] ?? "Smith";
  return { name: `${first} ${last}`, hospital: HOSPITALS[number % HOSPITALS.length] ?? "" };
}
const GAP_CODES = ["A1c", "Eye", "KED", "PCP"];
const CALLING_WINDOWS: (readonly [string, string] | null)[] = [
  null,
  ["09:00", "12:00"],
  ["12:00", "16:00"],
  ["16:00", "20:00"],
];

function buildPatients(): Patient[] {
  return Array.from({ length: 40 }, (_, index) => {
    const number = index + 1;
    return {
      id: patientToken(number),
      firstName: FIRST_NAMES[index % FIRST_NAMES.length] ?? "Alex",
      lastName: patientDetails(number).name.split(" ")[1] ?? "",
      fullName: patientDetails(number).name,
      hospital: patientDetails(number).hospital,
      phoneNumber: `+1555${String(number).padStart(7, "0")}`,
      dateOfBirth: `19${50 + (number % 40)}-0${1 + (number % 9)}-1${number % 10}`,
      zipCode: ["10001", "10452", "11201"][number % 3] ?? "10001",
      preferredLanguage: "en", // English only
      contactPreference: number % 10 === 0 ? "mail" : "voice",
      inDiabetesProgram: true,
      // Same pattern as the backend's synthetic patients: none, morning, afternoon, evening.
      callingWindowStart: CALLING_WINDOWS[number % CALLING_WINDOWS.length]?.[0] ?? null,
      callingWindowEnd: CALLING_WINDOWS[number % CALLING_WINDOWS.length]?.[1] ?? null,
    };
  });
}

function buildCareGaps(): CareGap[] {
  return Array.from({ length: 40 }, (_, index) => {
    const number = index + 1;
    return {
      id: `g-${number}`,
      patientToken: patientToken(number),
      code: GAP_CODES[index % GAP_CODES.length] ?? "A1c",
      status: number === 1 ? "appointment_pending" : "open",
      dueDate: "2026-12-31",
    };
  });
}

function campaign(overrides: Partial<Campaign> & Pick<Campaign, "id" | "name" | "status">): Campaign {
  return {
    description: "",
    careGapCodes: ["A1c"],
    startDate: "2026-11-01",
    endDate: "2026-11-30",
    callingWindowStart: "09:00",
    callingWindowEnd: "17:00",
    maxAttempts: 3,
    dailyCallLimit: 200,
    mode: "normal",
    sendBackReason: null,
    createdBy: "Paula Planner",
    approvedBy: null,
    ...overrides,
  };
}

const EXCLUSION_REASONS = ["contact_preference_mail", "existing_appointment", "contact_preference_sms"];

/** 40 patients per campaign; every fifth one is excluded, cycling through the reasons. */
function buildMembers(campaignId: string): CampaignMember[] {
  return Array.from({ length: 40 }, (_, index) => {
    const number = index + 1;
    const excluded = number % 5 === 0;
    const reason = EXCLUSION_REASONS[(number / 5 - 1) % 3] ?? "contact_preference_mail";
    return {
      id: `${campaignId}-m${number}`,
      patientToken: patientToken(number),
      status: excluded ? "excluded" : "eligible",
      exclusionReason: excluded ? reason : null,
      memberStatus: excluded ? reason : number <= 3 ? "contacted" : "not_contacted",
      workflowStatus: "open",
    };
  });
}

/** As the backend's rules (app/outreach/assignment.py), with the four roles the app has. */
export const CONCERN_LABELS: Record<string, string> = {
  emergency: "Emergency concern",
  clinical: "Clinical or medication question",
  cost: "Cost or financial concern",
  transport_or_scheduling: "Transportation or scheduling",
  callback: "General callback",
  follow_up: "Visit follow-up",
  general: "General hand-off",
};

export function concernOf(type: WorklistItem["type"], reason: string): string {
  const text = reason.toLowerCase();
  if (/emergency|crisis|safety concern/.test(text)) return "emergency";
  if (/clinical|nurse|medication|insulin|dose/.test(text)) return "clinical";
  if (/cost|financ|afford|pay/.test(text)) return "cost";
  if (/transport|ride|schedul/.test(text)) return "transport_or_scheduling";
  if (type === "callback") return "callback";
  if (type === "follow_up") return "follow_up";
  return "general";
}

/** A general callback goes to Staff; every other concern to the Staff Coordinator. */
const ASSIGNEE_FOR_ROLE = {
  staff: { assignedTo: "Sam Staff", assignedToId: "u-staff" },
  staff_coordinator: { assignedTo: "Carlos Coordinator", assignedToId: "u-coordinator" },
} as const;

function worklistItem(
  overrides: Partial<WorklistItem> & Pick<WorklistItem, "id" | "type" | "patientToken" | "reason">,
): WorklistItem {
  const number = Number(overrides.patientToken.replace(/\D/g, ""));
  const concern = concernOf(overrides.type, overrides.reason);
  const role = concern === "callback" ? "staff" : "staff_coordinator";
  return {
    status: "assigned",
    patientName: patientDetails(number).name,
    hospital: patientDetails(number).hospital,
    careGapCode: GAP_CODES[(number - 1) % GAP_CODES.length] ?? null,
    suggestedSlot: null,
    memberId: `c-1-m${number}`,
    campaignId: "c-1",
    campaignName: "Overdue HbA1c Test Outreach",
    updatedAt: "2026-10-30T14:00:00.000Z",
    callbackAt: null,
    ...ASSIGNEE_FOR_ROLE[role],
    assignedRole: role,
    assignmentSource: "automatic",
    assignedAt: "2026-10-30T14:00:00.000Z",
    concern,
    concernLabel: CONCERN_LABELS[concern] ?? null,
    reference: `WL-${overrides.id.toUpperCase()}`,
    resolvedBy: null,
    resolutionNotes: null,
    sourceConversationId: null,
    ...overrides,
  };
}

function conversation(
  overrides: Partial<ConversationDetail> & Pick<ConversationDetail, "id" | "patientToken" | "startedAt" | "outcome">,
): ConversationDetail {
  return {
    campaignId: "c-1",
    campaignName: "Overdue HbA1c Test Outreach",
    patientName: patientDetails(overrides.patientToken).name,
    endedAt: overrides.startedAt,
    verified: true,
    summary: `Outcome: ${overrides.outcome}.`,
    nextAction: "",
    aiLatencyMs: 640,
    promptTokens: 1240,
    completionTokens: 48,
    tokensEstimated: true,
    safetyCheckPassed: true,
    turns: [],
    findings: [],
    ...overrides,
  };
}

/**
 * One hospital, Northside Primary Care, runs every care gap side by side: each care gap has its own
 * slots (the backend's pack mapping), so two patients can be booked at the same time for
 * different care gaps.
 */
export const GAP_SERVICE: Record<string, string> = {
  A1c: "hba1c_lab",
  Eye: "eye_exam",
  KED: "kidney_lab",
  PCP: "primary_care",
};
export const SERVICE_LABELS: Record<string, string> = {
  hba1c_lab: "HbA1c test",
  eye_exam: "Retinal examination",
  kidney_lab: "Kidney screening",
  primary_care: "Primary-care follow-up",
};
/** The services the Admin may open slots for (one hospital, one service per care gap). */
export const CLINIC_FOR_SERVICE: Record<string, { name: string }> = Object.fromEntries(
  Object.keys(SERVICE_LABELS).map((service) => [service, { name: "Northside Primary Care" }]),
);

/**
 * 5 free slots in late November for each care gap, inside the running campaign's dates
 * (2026-11-01..30), all at 14:00 side by side. That leaves the running HbA1c campaign 2 slots
 * short, so the screen shows a shortfall. The HbA1c slots keep the ids s-n1..s-n5.
 */
function novemberSlots(): Slot[] {
  const days = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"];
  return Object.keys(SERVICE_LABELS).flatMap((service) =>
    days.map((date, day) => ({
      id: service === "hba1c_lab" ? `s-n${day + 1}` : `s-n${day + 1}-${service}`,
      date,
      startTime: "14:00",
      endTime: "14:30",
      service,
      serviceLabel: SERVICE_LABELS[service],
      status: "available" as const,
    })),
  );
}
export function createSeed(): MockState {
  return {
    users: SEED_USERS.map((user) => ({ ...user })),
    campaigns: [
      campaign({ id: "c-1", name: "Overdue HbA1c Test Outreach", status: "running", approvedBy: "Asha Admin" }),
      campaign({ id: "c-2", name: "Retinal Examination Outreach", status: "submitted", careGapCodes: ["Eye"] }),
      campaign({ id: "c-3", name: "Kidney Screening Outreach", status: "draft", careGapCodes: ["KED"] }),
      campaign({
        id: "c-4",
        name: "Primary-Care Follow-up Outreach",
        status: "draft",
        careGapCodes: ["PCP"],
        sendBackReason: "Calling window is too early for this population.",
      }),
    ],
    // Drafts are created with their member list (as the backend), so every campaign has one.
    members: { "c-1": buildMembers("c-1"), "c-2": buildMembers("c-2"), "c-3": buildMembers("c-3"), "c-4": buildMembers("c-4") },
    patients: buildPatients(),
    careGaps: buildCareGaps(),
    attempts: [
      { id: "a-1", memberId: "c-1-m1", attemptedAt: "2026-10-28T15:00:00.000Z", callResult: "no_answer", conversationId: null },
      { id: "a-2", memberId: "c-1-m1", attemptedAt: "2026-10-30T15:30:00.000Z", callResult: "connected", conversationId: "cv-1" },
      { id: "a-3", memberId: "c-1-m3", attemptedAt: "2026-10-30T14:00:00.000Z", callResult: "connected", conversationId: "cv-2" },
    ],
    conversations: [
      conversation({
        id: "cv-1",
        patientToken: "MRN-001",
        startedAt: "2026-10-30T15:30:00.000Z",
        outcome: "appointment_scheduled",
        nextAction: "Send reminders",
        turns: [
          { id: "t-1", sequence: 1, patientText: null, agentText: "Hello, may I speak with Alex?", safetyFlag: "none" },
          { id: "t-2", sequence: 2, patientText: "yes this is me", agentText: "I am an automated assistant calling for your clinic. Please tell me your date of birth and ZIP code.", safetyFlag: "none" },
          { id: "t-3", sequence: 3, patientText: "[DATE] and [ZIP]", agentText: "Thank you. You are due for an HbA1c test.", safetyFlag: "none" },
          { id: "t-4", sequence: 4, patientText: "I have no ride to the clinic", agentText: "Thank you for telling me. I can offer Thursday at 10:30.", safetyFlag: "none" },
          { id: "t-5", sequence: 5, patientText: "yes", agentText: "You are booked. Your confirmation is CONF-MOCK01.", safetyFlag: "none" },
        ],
        findings: [
          { id: "f-1", code: "BARRIER_TRANSPORTATION", label: "Transportation", category: "barrier", statedSummary: "I have no ride to the clinic", nextAction: "Care coordinator to help resolve the barrier", isPrimary: false },
          { id: "f-2", code: "ESCALATE_CARE_COORDINATOR", label: "Care coordinator hand-off", category: "escalation", statedSummary: null, nextAction: null, isPrimary: false },
          { id: "f-3", code: "APPT_BOOKED", label: "Appointment booked", category: "outcome", statedSummary: null, nextAction: "Send reminders", isPrimary: true },
        ],
      }),
      conversation({
        id: "cv-2",
        patientToken: "MRN-003",
        startedAt: "2026-10-30T14:00:00.000Z",
        outcome: "escalated",
        nextAction: "Nurse to respond today",
        turns: [
          { id: "t-6", sequence: 1, patientText: null, agentText: "Hello, may I speak with Taylor?", safetyFlag: "none" },
          { id: "t-7", sequence: 2, patientText: "should I take more insulin?", agentText: "I will connect you with a nurse now.", safetyFlag: "medication_request" },
        ],
        findings: [
          { id: "f-4", code: "CLINICAL_ESCALATED", label: "Clinical question escalated", category: "outcome", statedSummary: null, nextAction: "Nurse to respond today", isPrimary: true },
          { id: "f-5", code: "ESCALATE_NURSE", label: "Clinical question for a nurse", category: "escalation", statedSummary: null, nextAction: null, isPrimary: false },
        ],
      }),
    ],
    worklist: [
      worklistItem({
        id: "w-1",
        type: "callback",
        patientToken: "MRN-001",
        reason: "Patient asked for a call tomorrow afternoon",
        callbackAt: "2026-11-02T15:00:00.000Z",
      }),
      worklistItem({ id: "w-2", type: "callback", patientToken: "MRN-002", reason: "Busy, call back later" }),
      worklistItem({
        id: "w-3",
        type: "escalation",
        patientToken: "MRN-003",
        reason: "Clinical question for a nurse",
        sourceConversationId: "cv-2",
      }),
      worklistItem({ id: "w-4", type: "escalation", patientToken: "MRN-004", reason: "Patient asked for a person" }),
      worklistItem({ id: "w-5", type: "follow_up", patientToken: "MRN-006", reason: "Appointment missed; test not done" }),
      worklistItem({
        id: "w-6",
        type: "follow_up",
        patientToken: "MRN-007",
        reason: "Transport barrier reported",
        status: "resolved",
        assignedTo: "Carlos Coordinator",
        assignedToId: "u-coordinator",
        resolvedBy: "Carlos Coordinator",
        resolutionNotes: "Arranged a ride through the health plan.",
      }),
      worklistItem({ id: "w-7", type: "callback", patientToken: "MRN-008", reason: "Asked for a call after 5 pm", callbackAt: "2026-11-17T22:00:00.000Z" }),
      // Nobody could be given this one when it was created: it waits in the unassigned queue.
      worklistItem({
        id: "w-8",
        type: "callback",
        patientToken: "MRN-009",
        reason: "Wants to talk to family first",
        status: "unassigned",
        assignedTo: null,
        assignedToId: null,
        assignedRole: "staff_coordinator",
      }),
      worklistItem({ id: "w-9", type: "callback", patientToken: "MRN-011", reason: "Prefers a call after lunch" }),
      worklistItem({ id: "w-10", type: "follow_up", patientToken: "MRN-012", reason: "Attendance not confirmed" }),
      worklistItem({ id: "w-11", type: "follow_up", patientToken: "MRN-013", reason: "Lab result not received after visit" }),
    ],
    appointments: [
      {
        id: "ap-1",
        memberId: "c-1-m1",
        careGapId: "g-1",
        patientToken: "MRN-001",
        patientName: patientDetails(1).name,
        campaignId: "c-1",
        campaignName: "Overdue HbA1c Test Outreach",
        careGapCode: "A1c",
        start: "2026-12-03T15:30:00.000Z",
        visitMode: "in_person",
        status: "booked",
        confirmationId: "CONF-MOCK01",
        bookedInConversationId: "cv-1",
        reminderSentAt: "2026-12-02T15:00:00.000Z",
        reminderChannel: "sms",
      },
    ],
    slots: [
      { id: "s-1", date: "2026-12-04", startTime: "09:00", endTime: "09:30", service: "hba1c_lab", serviceLabel: "HbA1c test", status: "available" },
      { id: "s-2", date: "2026-12-04", startTime: "14:00", endTime: "14:30", service: "kidney_lab", serviceLabel: "Kidney screening", status: "available" },
      ...novemberSlots(),
    ],
    audit: [
      { id: "l-1", at: "2026-10-29T09:00:00.000Z", userEmail: "admin@example.test", action: "user.create", resource: "app_user u-coordinator", details: "Created user coordinator@example.test" },
      { id: "l-2", at: "2026-10-29T09:05:00.000Z", userEmail: "admin@example.test", action: "user.update", resource: "app_user u-staff", details: "Set staff@example.test to staff" },
      { id: "l-3", at: "2026-10-29T10:00:00.000Z", userEmail: "coordinator@example.test", action: "campaign.create", resource: "campaign c-1", details: "Created campaign Overdue HbA1c Test Outreach" },
      { id: "l-4", at: "2026-10-29T10:30:00.000Z", userEmail: "coordinator@example.test", action: "campaign.submit", resource: "campaign c-1", details: "Submitted campaign Overdue HbA1c Test Outreach" },
      { id: "l-5", at: "2026-10-30T08:00:00.000Z", userEmail: "admin@example.test", action: "campaign.approve", resource: "campaign c-1", details: "Approved campaign Overdue HbA1c Test Outreach" },
      { id: "l-6", at: "2026-10-30T11:00:00.000Z", userEmail: "admin@example.test", action: "setting.update", resource: "system_setting daily_call_limit", details: "Changed daily call limit to 200" },
    ],
    settings: {
      dailyCallLimit: 200,
      callingWindowStart: "09:00",
      callingWindowEnd: "17:00",
      maxAttempts: 3,
      retrySpacingHours: 24,
      agentCallsPerHour: 10,
    },
    health: [
      { service: "PostgreSQL", status: "healthy" },
      { service: "Service Bus", status: "healthy" },
      { service: "Azure OpenAI", status: "mock" },
      { service: "Azure AI Search", status: "degraded" },
    ],
    nextId: 100,
  };
}
