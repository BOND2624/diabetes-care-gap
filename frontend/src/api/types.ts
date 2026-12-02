/**
 * Shapes the screens work with. The HTTP client (httpApi.ts) maps the backend's snake_case
 * JSON to these camelCase types, so screens never see wire formats.
 *
 * Status and role strings are copied exactly from backend/app/outreach/enums.py, which follows
 * the 17-table database design.
 */

export const APP_ROLES = ["admin", "staff_coordinator", "campaign_coordinator", "staff"] as const;
export type AppRole = (typeof APP_ROLES)[number];

export const OUTCOME_STATUSES = [
  "completed",
  "appointment_scheduled",
  "callback_requested",
  "refused",
  "unreachable",
  "verification_failed",
  "escalated",
] as const;
export type OutcomeStatus = (typeof OUTCOME_STATUSES)[number];

/** campaigns.status. A campaign that is sent back returns to "draft" with a reason. */
export const CAMPAIGN_STATUSES = ["draft", "submitted", "approved", "running", "completed"] as const;
export type CampaignStatus = (typeof CAMPAIGN_STATUSES)[number];

/** normal: calls as usual; automated: the agent talks to simulated patients on its own. */
export type CampaignMode = "normal" | "automated";

/** What a simulated patient does in an automated campaign (books, asks for a callback, ...). */
export interface ScenarioInfo {
  scenario: string;
  label: string;
  description: string;
  weight: number; // share of patients in the mix
}

export const WORKLIST_TYPES = ["callback", "escalation", "follow_up"] as const;
export type WorklistType = (typeof WORKLIST_TYPES)[number];
/**
 * Unassigned → Assigned → In progress → Resolved. The system assigns every new item from its
 * concern; nobody claims. "open" only appears on rows older than that change.
 */
export const WORKLIST_STATUSES = ["unassigned", "assigned", "in_progress", "resolved"] as const;
export type WorklistStatus = (typeof WORKLIST_STATUSES)[number] | "open";

export type MemberStatus = "eligible" | "excluded";
export type WorkflowStatus = "open" | "paused" | "closed";
export type CallResult = "no_answer" | "busy" | "connected" | "failed" | "wrong_number";
export type CareGapStatus = "open" | "appointment_pending" | "closed";
export const APPOINTMENT_STATUSES = ["pending", "booked", "completed", "cancelled", "no_show"] as const;
export type AppointmentStatus = (typeof APPOINTMENT_STATUSES)[number];
export type VisitMode = "in_person" | "telehealth";
export type SlotStatus = "available" | "reserved" | "booked";
export type SafetyFlag = "none" | "clinical" | "emergency" | "medication_request";
export type OutcomeCategory = "care_gap" | "barrier" | "outcome" | "escalation";
/** "mock" and "configured" are reported honestly instead of claiming a service is healthy. */
export type HealthStatus = "healthy" | "degraded" | "down" | "mock" | "configured" | "not_configured";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}

// ---- Sign-in and users ----

export interface User {
  id: string;
  email: string;
  name: string;
  role: AppRole;
  isActive: boolean;
  mustChangePassword: boolean;
  /** What this user may do (backend permission keys). Absent means the role's defaults. */
  permissions?: string[];
}

export interface PermissionOption {
  key: string;
  group: string;
  label: string;
}

/** One person's permissions on the Role Permissions screen. */
export interface UserPermissions {
  userId: string;
  role: AppRole;
  permissions: string[];
  roleDefaults: string[];
  isCustom: boolean;
  editable: boolean; // false for Admins, who always have everything
  catalog: PermissionOption[];
}

export interface LoginResult {
  token: string;
  user: User;
}

export interface NewUserInput {
  email: string;
  name: string;
  role: AppRole;
}

export interface TemporaryPassword {
  temporaryPassword: string;
}

export interface CreatedUser extends TemporaryPassword {
  user: User;
}

// ---- Campaigns ----

export interface Option {
  code: string;
  label: string;
}

/** Care-gap types come from the backend (care_gap_types) so the UI holds no diabetes terms. */
export interface CampaignOptions {
  careGapTypes: Option[];
}

export interface CampaignInput {
  name: string;
  /** What the campaign is for (optional). */
  description: string;
  careGapCodes: string[];
  startDate: string; // YYYY-MM-DD
  endDate: string; // YYYY-MM-DD
  callingWindowStart: string; // HH:mm
  callingWindowEnd: string; // HH:mm
  maxAttempts: number;
  dailyCallLimit: number;
  /** Automated: at each planned call the agent talks to a simulated patient. Default normal. */
  mode?: CampaignMode;
  /**
   * The eligible patients ticked on the form (MRNs). At least one is needed to create a
   * campaign; leaving it out of an edit keeps the patients already chosen.
   */
  patientIds?: string[];
}

/** A selected patient the server refused on its own check, and why. */
export interface RejectedPatient {
  patientToken: string;
  reason: string; // contact_preference_mail, already_enrolled, no_open_care_gap, already_member...
}

/** A saved campaign and what happened to the selected patients. */
export interface CampaignSaved {
  campaign: Campaign;
  selectedCount: number;
  rejected: RejectedPatient[];
}

export interface AddPatientsResult {
  added: number;
  rejected: RejectedPatient[];
  remainingCapacity: number;
}

export interface Campaign extends CampaignInput {
  id: string;
  status: CampaignStatus;
  mode: CampaignMode;
  /** Set while a draft that an Admin rejected (or sent back) has not been edited since. */
  sendBackReason: string | null;
  createdBy: string;
  approvedBy: string | null;
}

/** Free appointment slots for a campaign being planned (the New campaign form). */
export interface SlotAvailability {
  /** Free slots of the right clinic inside the dates, from tomorrow on. */
  freeSlots: number;
  /** Of those, how many running or approved campaigns still need in the same days. */
  neededByOtherCampaigns: number;
  /** What this campaign can use: freeSlots minus neededByOtherCampaigns. */
  available: number;
}

/**
 * The agent call planner's view of one campaign: how the voice agent's 10-minute call slots are
 * shared with the other running campaigns, day by day (backend docs/agent-call-planner.md).
 */
/** What happens in one 10-minute slot, as one campaign sees it. */
export type SlotState = "made" | "callback" | "first" | "retry" | "other" | "free" | "missed";

export interface CallPlanDay {
  day: string; // YYYY-MM-DD
  slots: number; // the agent's 10-minute call slots that day (Settings calling window)
  firstSlot: string | null; // ISO start of the first slot; each next one is 10 minutes later
  states: SlotState[]; // one per slot, in time order
  past: number; // slots already gone
  reserve: number; // kept free of first calls, for callbacks and retries
  made: number; // this campaign: calls made (or in progress)
  callbacks: number; // this campaign: callbacks booked
  firstCalls: number; // this campaign: planned first calls
  retries: number; // this campaign: planned retries
  others: number; // the other campaigns' calls
  free: number; // slots nobody has (the reserve included)
  missed: number; // slots that passed with no call in them
  inCampaign: boolean; // a calling day inside the campaign's dates
  isPast: boolean; // a day before today: what happened, not a plan
}

export type PlannedCallKind = "first" | "retry";

export interface CallPlanCall {
  startsAt: string; // ISO, UTC
  kind: PlannedCallKind;
  patientToken: string | null; // null in the New campaign preview (patients not saved yet)
}

export interface CallPlanSharing {
  campaignId: string;
  campaignName: string;
  planned: number; // its planned calls in the days shown
}

export interface CallPlan {
  patientsToCall: number; // patients with a call still to make
  planned: number; // of them, planned in the weeks ahead
  firstCalls: number;
  retries: number;
  wontFit: number; // no free slot before the end date
  later: number; // past the planning horizon: planned as the days come
  firstCallDay: string | null;
  lastCallDay: string | null;
  callsPerDay: number;
  shareOfAgent: number; // 0..1 of the agent's slots in the days shown
  days: CallPlanDay[];
  upcoming: CallPlanCall[];
  sharingWith: CallPlanSharing[];
}

/** The New campaign form's preview: nothing is saved. */
export interface CallPlanPreviewInput {
  startDate: string;
  endDate: string;
  callingWindowStart: string; // HH:mm
  callingWindowEnd: string;
  dailyCallLimit: number;
  maxAttempts: number;
  patients: number;
  /** The draft being edited, left out of the other campaigns. */
  campaignId?: string;
}

/** A patient the New campaign form lists for the chosen care gap (nothing saved yet). */
export interface EligiblePatient {
  patientToken: string; // the MRN
  fullName: string;
  hospital: string;
  eligible: boolean;
  /** For an excluded patient, why (for example contact_preference_mail). */
  exclusionReason: string | null;
  /** May be ticked: eligible and not already enrolled in another active campaign for this care gap. */
  selectable: boolean;
  /** The active campaign that already calls this patient for the care gap, if any. */
  enrolledIn: string | null;
  /** Already in this campaign (editing a draft, or adding patients later). */
  isMember: boolean;
}

export interface CampaignMember {
  id: string;
  patientToken: string;
  status: MemberStatus;
  /** For excluded members, why (for example contact_preference_mail). */
  exclusionReason: string | null;
  /** Latest outreach state for eligible members (not_contacted, appointment_scheduled, ...). */
  memberStatus: string;
  workflowStatus: WorkflowStatus;
  /** Automated campaigns: the simulated patient's scenario (null until the campaign starts). */
  scenario?: string | null;
}

/** Eligible patients against free appointment slots within the campaign's dates. */
/** One kind of visit (e.g. the eye clinic): who still needs it and the free slots that fit. */
export interface ServiceCapacity {
  service: string;
  label: string;
  needing: number; // this campaign's patients still to be booked for this service
  freeSlots: number; // free slots of this service in the campaign's remaining days
  neededByOtherCampaigns: number; // of those, what other approved/running campaigns need
  available: number; // freeSlots minus what the other campaigns need
  schedulable: number;
  shortfall: number; // patients of this service with no slot for them
}

/**
 * Patients who still need a visit (not booked, refused or finished) against the free slots of
 * the right kind, in the campaign's remaining days from tomorrow.
 */
export interface CampaignCapacity {
  canSchedule: boolean; // false once the campaign is completed or its dates have passed
  eligible: number;
  needingVisit: number;
  availableSlots: number;
  schedulable: number;
  remaining: number; // patients needing a visit with no slot for them
  /** Room for more patients (the Add Patients button): 0 means no patient can be added. */
  remainingCapacity: number;
  totalSlots: number; // every slot of this kind of visit in the remaining days
  bookedSlots: number; // confirmed appointments
  reservedSlots: number; // held while someone confirms
  services: ServiceCapacity[];
  schedulableMemberIds: string[];
  unscheduledMemberIds: string[]; // still need a visit, but no slot fits them
}

// ---- Patients ----

export interface Patient {
  id: string; // the MRN
  firstName: string;
  lastName: string;
  fullName: string;
  hospital: string;
  phoneNumber: string; // masked for the staff role
  dateOfBirth: string; // masked for the staff role
  zipCode: string;
  preferredLanguage: string;
  contactPreference: "voice" | "sms" | "mail";
  inDiabetesProgram: boolean;
  /** Preferred calling hours (HH:mm); both null when the patient has no preference. */
  callingWindowStart: string | null;
  callingWindowEnd: string | null;
}

/** A campaign the patient belongs to, for the patient record. */
export interface PatientCampaign {
  campaignId: string;
  campaignName: string;
  campaignStatus: CampaignStatus;
  eligibilityStatus: string;
  workflowStatus: WorkflowStatus;
}

export interface PatientFilters {
  search?: string;
  page?: number;
}

export interface CareGap {
  id: string;
  patientToken: string;
  code: string;
  status: CareGapStatus;
  dueDate: string | null;
}

// ---- Calls and conversations ----

export interface CallAttempt {
  id: string;
  attemptedAt: string;
  campaignName: string;
  callResult: CallResult | null;
  outcome: OutcomeStatus | null;
  outcomeLabel: string | null;
  verified: boolean;
  barriers: string[];
  escalations: string[];
  summary: string;
  nextAction: string;
  conversationId: string | null;
}

export interface ConversationSummary {
  id: string;
  patientToken: string; // the MRN
  patientName: string;
  campaignId: string;
  campaignName: string;
  startedAt: string;
  endedAt: string | null;
  verified: boolean;
  outcome: OutcomeStatus | null;
  summary: string;
  nextAction: string;
  aiLatencyMs: number | null;
  promptTokens: number | null;
  /** Of promptTokens, how many the model provider served from its prompt cache. */
  cachedPromptTokens?: number | null;
  completionTokens: number | null;
  /** True when the token counts are an estimate, not what the model provider reported. */
  tokensEstimated: boolean | null;
  safetyCheckPassed: boolean | null;
  /** Where it happened: a phone call ("voice") or the Chat screen ("chat"). */
  channel?: ConversationChannel;
}

export interface TranscriptTurn {
  id: string;
  sequence: number;
  patientText: string | null; // already redacted by the backend
  agentText: string | null;
  safetyFlag: SafetyFlag;
}

export interface CallFinding {
  id: string;
  code: string;
  label: string;
  category: OutcomeCategory | null;
  statedSummary: string | null;
  nextAction: string | null;
  isPrimary: boolean;
}

export interface ConversationDetail extends ConversationSummary {
  turns: TranscriptTurn[];
  findings: CallFinding[];
}

export interface ConversationFilters {
  campaignId?: string;
  patientToken?: string;
  page?: number;
}

// ---- Worklist ----

export interface WorklistItem {
  id: string;
  type: WorklistType;
  status: WorklistStatus;
  memberId: string;
  patientToken: string; // the MRN
  patientName: string;
  hospital: string;
  /** The campaign the patient is in (Open Chat opens this campaign's thread for them). */
  campaignId?: string;
  campaignName: string;
  reason: string;
  updatedAt: string;
  callbackAt: string | null;
  /** Who the item is assigned to (name, for display); null while unassigned. */
  assignedTo: string | null;
  /** Their user id (two people can share a name). */
  assignedToId: string | null;
  resolvedBy: string | null;
  resolutionNotes: string | null;
  sourceConversationId: string | null;
  /** The care gap to close and a free slot suggested for it (unresolved items only). */
  careGapCode: string | null;
  suggestedSlot: { id: string; start: string } | null;
  /** How the system assigned it: the role its concern needs, "automatic" or "manual", when. */
  assignedRole: AppRole | null;
  assignmentSource: "automatic" | "manual" | null;
  assignedAt: string | null;
  /** What it is about, e.g. "transport_or_scheduling" / "Transportation or scheduling". */
  concern: string | null;
  concernLabel: string | null;
  /** Short id people read, e.g. WL-3F2A9C10. */
  reference: string;
}

/** Items the system could not give to anyone (no active person in the role). */
export interface WorklistAlerts {
  unassigned: number;
  message: string | null;
}

/** Someone a worklist item can be assigned to: an active user who works the worklist. */
export interface Assignee {
  id: string;
  name: string;
  role: AppRole;
}

export interface WorklistFilters {
  status?: WorklistStatus;
}

// ---- Appointments ----

export interface Appointment {
  id: string;
  memberId: string;
  careGapId: string;
  /** The slot the visit holds (cancelling frees exactly this one). */
  slotId?: string;
  patientToken: string; // the MRN
  patientName: string;
  campaignId: string;
  campaignName: string;
  careGapCode: string;
  start: string;
  visitMode: VisitMode;
  status: AppointmentStatus;
  confirmationId: string;
  /** Set when the voice agent booked it during a call; null when a person booked it. */
  bookedInConversationId: string | null;
  /** When the day-before reminder went out, and how (sms or voice); null until then. */
  reminderSentAt: string | null;
  reminderChannel: string | null;
}

export interface AppointmentFilters {
  status?: AppointmentStatus;
  patientToken?: string;
  /** Only this care gap's visits (a filter: it never changes a visit's care gap). */
  careGapCode?: string;
}

/** One hospital: slots carry no clinic name or provider on screen. */
export interface Slot {
  id: string;
  date: string; // YYYY-MM-DD
  startTime: string; // HH:mm
  endTime: string; // HH:mm
  service: string; // the care gap's own slots this one belongs to, e.g. eye_exam
  /** Which care gap the slot is for, e.g. "Retinal examination". */
  serviceLabel?: string | null;
  status: SlotStatus;
  /** For a booked slot: whose visit it is (MRN) and who booked it. Empty otherwise. */
  patientToken?: string | null;
  bookedBy?: "voice_agent" | "staff" | null;
  /** For a booked slot: which test or visit was booked (care-gap code, e.g. A1c). */
  careGapCode?: string | null;
}

/** The slot calendar's question: every slot (any status) between two days, for one care gap or all. */
export interface SlotFilters {
  fromDate: string; // YYYY-MM-DD, inclusive
  toDate: string; // YYYY-MM-DD, inclusive
  service?: string;
  /** Only slots that can take this care gap's visit. */
  careGapCode?: string;
}

// ---- The Call Schedule: when the agent talks to the patient (not when they visit) ----

export const CALL_TYPES = ["initial_outreach", "scheduled_callback", "rescheduled_call", "follow_up_call"] as const;
export type CallType = (typeof CALL_TYPES)[number];
export const CALL_STATUSES = ["scheduled", "ready", "in_progress", "completed", "cancelled", "missed"] as const;
export type ScheduledCallStatus = (typeof CALL_STATUSES)[number];

export interface ScheduledCall {
  memberId: string;
  patientToken: string; // the MRN
  patientName: string;
  campaignId: string;
  campaignName: string;
  scheduledAt: string; // ISO date-time
  callType: CallType;
  status: ScheduledCallStatus;
  worklistItemId: string | null;
  conversationId: string | null;
  reason: string | null;
}

/** One 10-minute slot of the agent's day: free, or the call it holds (one call at a time). */
export interface AgentSlot {
  startsAt: string; // ISO date-time
  free: boolean;
  calls: ScheduledCall[];
}

export interface AgentDaySchedule {
  day: string; // YYYY-MM-DD
  slotMinutes: number; // 10
  slots: AgentSlot[];
}

export interface BookingInput {
  memberId: string;
  careGapId: string;
  slotId: string;
  /** Not asked any more (the campaign's care gap decides the visit): in person by default. */
  visitMode?: VisitMode;
}

// ---- Admin ----

export interface AuditEntry {
  id: string;
  at: string;
  userEmail: string;
  action: string;
  resource: string;
  details: string;
}

export interface AuditFilters {
  userEmail?: string;
  action?: string;
  dateFrom?: string;
  dateTo?: string;
}

// ---- The Patient call page ----

export interface CallTurn {
  speaker: "agent" | "patient";
  text: string;
}

/** A time the agent offered: the button shows `text`; tapping it says `reply`. */
export interface SlotChoice {
  text: string;
  reply: string;
}

/** The conversation so far, worked out from what the patient said (nothing saved yet). */
export interface CallPreview {
  turns: CallTurn[];
  step: string;
  ended: boolean;
  verified: boolean;
  slotChoices: SlotChoice[];
  /** The mock agent's buttons (dates, times, confirm), as the chat shows them. */
  choices?: ChatChoice[];
  outcomeStatus: string | null;
  nextAction: string;
}

/** The call, once saved like a phone call the agent made. */
export interface SavedCall {
  conversationId: string;
  outcomeStatus: string | null;
  summary: string | null;
}

// ---- The voice agent's calling calendar ----

export interface AppSettings {
  dailyCallLimit: number;
  callingWindowStart: string;
  callingWindowEnd: string;
  maxAttempts: number;
  retrySpacingHours: number;
  /** The voice agent's calendar: at most this many calls in any one hour (callbacks included). */
  agentCallsPerHour: number;
}

export interface ServiceHealth {
  service: string;
  status: HealthStatus;
}

export interface SettingsView {
  settings: AppSettings;
  health: ServiceHealth[];
}

// ---- Dashboard ----

export interface DashboardFilters {
  campaignId?: string;
  dateFrom?: string; // YYYY-MM-DD, inclusive (UTC days, like the backend)
  dateTo?: string; // YYYY-MM-DD, inclusive
}

/** A file for the browser to save, e.g. a CSV export. */
export interface DownloadFile {
  filename: string;
  content: Blob;
}

export interface TrendPoint {
  date: string;
  calls: number;
  connected?: number;
}

/** What the dashboard shows: the four key numbers and the calls-per-day trend. */
export interface DashboardData {
  kpis: {
    callsMade: number;
    connected: number;
    connectRate: number; // 0 to 1
    verified: number;
    appointments: number;
    openWorklist: number;
  };
  trend: TrendPoint[];
}

// ---- Chat: talk to the voice agent as a campaign's patient, one thread per patient ----

export type ConversationChannel = "voice" | "chat";
/** The engine answering: the approved-script orchestrator, or the realtime LLM voice agent. */
export type AgentEngine = "scripted" | "realtime";

/** One patient of a campaign, with the state of their chat thread. */
export interface ChatThreadRow {
  memberId: string;
  patientToken: string; // the MRN
  patientName: string;
  memberStatus: string;
  workflowStatus: WorkflowStatus;
  conversationCount: number;
  lastOutcome: OutcomeStatus | null;
  openWorklistItems: number;
  liveConversationId: string | null;
  canChat: boolean;
  whyNot: string | null;
}

export interface ChatTurn {
  sequence: number;
  patientText: string | null; // redacted by the backend before it was saved
  agentText: string | null;
  safetyFlag: SafetyFlag;
}

export interface ChatFinding {
  code: string;
  label: string;
  category: string;
  isPrimary: boolean;
  statedSummary: string | null;
  nextAction: string | null;
}

export interface ChatConversation {
  id: string;
  channel: ConversationChannel;
  agentEngine: AgentEngine | null;
  startedAt: string;
  endedAt: string | null;
  verified: boolean;
  outcome: OutcomeStatus | null;
  summary: string | null;
  nextAction: string | null;
  live: boolean;
  turns: ChatTurn[];
  findings: ChatFinding[];
}

/** A thread: the patient's conversations and what the rest of the system now holds for them. */
export interface ChatThread {
  memberId: string;
  campaignId: string;
  campaignName: string;
  campaignStatus: string;
  memberStatus: string;
  workflowStatus: WorkflowStatus;
  patient: {
    id: string;
    fullName: string;
    firstName: string;
    dateOfBirth: string;
    zipCode: string;
    preferredLanguage: string;
    callingWindowStart: string | null;
    callingWindowEnd: string | null;
  };
  canChat: boolean;
  whyNot: string | null;
  /** What would stop a scheduled call right now; a chat goes ahead anyway (a manual call). */
  timingNotes: string[];
  agentEngine: AgentEngine;
  liveConversationId: string | null;
  waitingForPerson: boolean;
  conversations: ChatConversation[];
  worklist: ChatWorklistItem[];
  appointments: {
    id: string;
    start: string;
    status: AppointmentStatus;
    confirmationId: string;
    /** The conversation that booked it (null when a person booked it). */
    conversationId: string | null;
  }[];
  careGaps: { id: string; code: string; status: CareGapStatus; dueDate: string | null }[];
  /** Buttons under the live conversation's latest line (still there after a refresh). */
  choices: ChatChoice[];
}

export interface ChatWorklistItem {
  id: string;
  reference: string; // WL-1A2B3C4D
  type: WorklistType;
  status: WorklistStatus;
  reason: string;
  callbackAt: string | null;
  conversationId: string | null;
  updatedAt: string;
  assignedTo: string | null;
  assignedRole: AppRole | null;
  concernLabel: string | null;
}

/** A button under the agent's line: choosing it sends `value` as the patient's message. */
export interface ChatChoice {
  label: string; // "21 Nov: 3 slots", "2:00 PM", "Confirm Booking"
  value: string; // "21 November", "2:00 PM", "Yes, confirm the booking"
  kind: "date" | "time" | "confirm" | "call_date" | "call_time";
}

/** The agent's answer to one message, and the thread as it now stands everywhere. */
export interface ChatReply {
  conversationId: string;
  replies: string[];
  notices: string[];
  ended: boolean;
  waitingForPerson: boolean;
  /** Buttons under this reply (dates, then times, then Confirm / Choose another slot). */
  choices: ChatChoice[];
  thread: ChatThread;
}
