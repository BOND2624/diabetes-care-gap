import type { ApiClient } from "./client";
import { request, requestFile, toQuery } from "./http";
import type {
  CallType,
  CampaignSaved,
  ChatChoice,
  EligiblePatient,
  RejectedPatient,
  ScheduledCall,
  ScheduledCallStatus,
  WorklistAlerts,
  AppRole,
  Appointment,
  AppointmentStatus,
  AuditEntry,
  CallAttempt,
  CallFinding,
  CallResult,
  Campaign,
  CampaignInput,
  CampaignMember,
  CampaignStatus,
  CareGap,
  CareGapStatus,
  ChatReply,
  ChatThread,
  ChatThreadRow,
  ConversationChannel,
  ConversationDetail,
  ConversationSummary,
  DashboardFilters,
  HealthStatus,
  OutcomeCategory,
  OutcomeStatus,
  Page,
  Patient,
  SafetyFlag,
  ServiceHealth,
  SettingsView,
  Slot,
  SlotStatus,
  User,
  UserPermissions,
  VisitMode,
  WorkflowStatus,
  WorklistItem,
  WorklistStatus,
  WorklistType,
} from "./types";

/**
 * The real backend (FastAPI, /api/v1). Wire shapes are the backend's Pydantic schemas in
 * backend/app/api/schemas; each `Wire*` interface mirrors one of them, and each `to*` function
 * is the only place its snake_case fields are read.
 */

const id = encodeURIComponent;
const ALL = "200"; // the backend's largest page; lists on these screens stay well below it

// ---------- wire shapes (backend/app/api/schemas) ----------

interface WirePage<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

interface WireToken {
  access_token: string;
  must_change_password: boolean;
  user_id: string;
  full_name: string;
  role: AppRole;
  permissions?: string[];
}

interface WireUser {
  user_id: string;
  email: string;
  full_name: string;
  role: AppRole;
  must_change_password: boolean;
  is_active: boolean;
}

interface WireInvitedUser {
  user_id: string;
  email: string;
  username: string;
  role: AppRole;
  must_change_password: boolean;
  temporary_password: string;
}

interface WireCampaign {
  campaign_id: string;
  campaign_name: string;
  description?: string;
  start_date: string;
  end_date: string;
  calling_window_start: string;
  calling_window_end: string;
  max_attempts: number;
  daily_call_limit: number;
  status: CampaignStatus;
  gap_codes: string[];
  created_by: string;
  created_by_name: string | null;
  approved_by_name: string | null;
  send_back_reason: string | null;
}

interface WireAgentCalendar {
  calls_per_hour: number;
  hours: number[];
  days: {
    day: string;
    hours: {
      hour: number;
      calls: number;
      used: number;
      free: number;
      callbacks: {
        worklist_item_id: string;
        patient_id: string | null;
        patient_name: string | null;
        reason: string;
        callback_at: string;
      }[];
    }[];
  }[];
}

interface WireEligiblePatient {
  patient_id: string;
  full_name: string;
  hospital: string;
  eligible: boolean;
  exclusion_reason: string | null;
  selectable?: boolean;
  enrolled_in?: string | null;
  is_member?: boolean;
}

interface WireRejected {
  patient_id: string;
  reason: string;
}

interface WireCampaignSaved extends WireCampaign {
  selected_count: number;
  rejected_count: number;
  rejected: WireRejected[];
}

interface WireScheduledCall {
  campaign_member_id: string;
  patient_id: string | null;
  patient_name: string | null;
  campaign_id: string | null;
  campaign_name: string | null;
  scheduled_at: string;
  call_type: CallType;
  status: ScheduledCallStatus;
  worklist_item_id: string | null;
  conversation_id: string | null;
  reason: string | null;
}

interface WireChatChoice {
  label: string;
  value: string;
  kind: ChatChoice["kind"];
}

interface WireMember {
  campaign_member_id: string;
  patient_id: string;
  eligibility_status: "eligible" | "excluded";
  member_status: string;
  workflow_status: WorkflowStatus;
}

interface WirePatient {
  patient_id: string;
  first_name: string;
  last_name: string;
  full_name: string;
  hospital: string;
  phone_number: string;
  date_of_birth: string;
  zip_code: string;
  preferred_language: string;
  contact_preference: Patient["contactPreference"];
  in_diabetes_program: boolean;
  calling_window_start?: string | null; // HH:MM:SS
  calling_window_end?: string | null;
}

interface WireCareGap {
  care_gap_id: string;
  patient_id: string;
  care_gap_code: string;
  status: CareGapStatus;
  due_date: string | null;
}

interface WireHistory {
  attempt_id: string;
  dialed_at: string;
  campaign_name: string;
  call_result: CallResult | null;
  outcome_status: OutcomeStatus | null;
  primary_outcome_label: string | null;
  conversation_id: string | null;
  verified: boolean;
  summary: string | null;
  next_action: string | null;
  barriers: string[];
  escalations: string[];
}

interface WireConversation {
  conversation_id: string;
  started_at: string;
  ended_at: string | null;
  verification_passed_at: string | null;
  summary: string | null;
  outcome_status: OutcomeStatus | null;
  next_action: string | null;
  ai_avg_latency_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  tokens_estimated?: boolean | null;
  safety_check_passed: boolean | null;
  channel?: ConversationChannel;
  patient_id: string | null;
  patient_name: string | null;
  campaign_id: string | null;
  campaign_name: string | null;
}

interface WireConversationDetail extends WireConversation {
  turns: {
    turn_id: string;
    sequence_number: number;
    patient_utterance: string | null;
    agent_utterance: string | null;
    safety_flag: SafetyFlag;
  }[];
  outcomes: {
    call_outcome_id: string;
    outcome_code: string;
    label: string | null;
    category: OutcomeCategory | null;
    stated_summary: string | null;
    next_action: string | null;
    is_primary: boolean;
  }[];
}

interface WireWorklistItem {
  worklist_item_id: string;
  campaign_member_id: string;
  item_type: WorklistType;
  status: WorklistStatus;
  reason: string;
  callback_at: string | null;
  assigned_to: string | null;
  assigned_to_name: string | null;
  resolved_by_name: string | null;
  resolution_notes: string | null;
  source_conversation_id: string | null;
  updated_at: string;
  patient_id: string | null;
  patient_name: string | null;
  hospital: string | null;
  campaign_id?: string | null;
  campaign_name: string | null;
  care_gap_code: string | null;
  suggested_slot_id: string | null;
  suggested_slot_start: string | null;
  assigned_role?: AppRole | null;
  assignment_source?: "automatic" | "manual" | null;
  assigned_at?: string | null;
  concern?: string | null;
  concern_label?: string | null;
  reference?: string | null;
}

interface WireAppointment {
  appointment_id: string;
  campaign_member_id: string;
  care_gap_id: string;
  slot_id?: string;
  appointment_start: string;
  visit_mode: VisitMode;
  status: AppointmentStatus;
  confirmation_id: string;
  booked_in_conversation_id: string | null;
  reminder_sent_at?: string | null;
  reminder_channel?: string | null;
  patient_id: string | null;
  patient_name: string | null;
  campaign_id?: string | null;
  campaign_name: string | null;
  care_gap_code: string | null;
}

interface WireSlot {
  slot_id: string;
  appointment_date: string;
  start_time: string;
  end_time: string;
  service: string;
  service_label?: string | null;
  slot_status: SlotStatus;
  patient_id?: string | null;
  booked_by?: "voice_agent" | "staff" | null;
  care_gap_code?: string | null;
}

interface WireAuditEvent {
  audit_id: string;
  actor_email: string | null;
  action_type: string;
  resource_type: string;
  resource_id: string;
  change_description: string;
  occurred_at: string;
}

interface WireSetting {
  setting_key: string;
  setting_value: string;
}

interface WireSummary {
  eligible: number;
  excluded: number;
  calls_made: number;
  calls_connected: number;
  connect_rate: number;
  verified: number;
  appointments_booked: number;
  open_worklist: number;
  gaps_by_type: Record<string, number>;
}

// ---------- mapping ----------

/** "09:00:00" -> "09:00" for <input type="time">. */
export function hhmm(time: string): string {
  return time.slice(0, 5);
}

interface WirePermissions {
  user_id: string;
  role: AppRole;
  permissions: string[];
  role_defaults: string[];
  is_custom: boolean;
  editable: boolean;
  catalog: { key: string; group: string; label: string }[];
}

interface WireServiceCapacity {
  service: string;
  label: string;
  needing: number;
  free_slots: number;
  needed_by_other_campaigns: number;
  available: number;
  schedulable: number;
  shortfall: number;
}

interface WireCapacity {
  can_schedule: boolean;
  eligible: number;
  needing_visit: number;
  available_slots: number;
  schedulable: number;
  remaining: number;
  remaining_capacity?: number;
  total_slots?: number;
  booked_slots?: number;
  reserved_slots?: number;
  services: WireServiceCapacity[];
  schedulable_member_ids: string[];
  unscheduled_member_ids: string[];
}

interface WirePatientCampaign {
  campaign_id: string;
  campaign_name: string;
  campaign_status: CampaignStatus;
  eligibility_status: string;
  workflow_status: WorkflowStatus;
}

function toPermissions(wire: WirePermissions): UserPermissions {
  return {
    userId: wire.user_id,
    role: wire.role,
    permissions: wire.permissions,
    roleDefaults: wire.role_defaults,
    isCustom: wire.is_custom,
    editable: wire.editable,
    catalog: wire.catalog,
  };
}

function toUser(wire: WireUser): User {
  return {
    id: wire.user_id,
    email: wire.email,
    name: wire.full_name,
    role: wire.role,
    isActive: wire.is_active,
    mustChangePassword: wire.must_change_password,
  };
}

function toCampaign(wire: WireCampaign): Campaign {
  return {
    id: wire.campaign_id,
    name: wire.campaign_name,
    description: wire.description ?? "",
    careGapCodes: wire.gap_codes,
    startDate: wire.start_date,
    endDate: wire.end_date,
    callingWindowStart: hhmm(wire.calling_window_start),
    callingWindowEnd: hhmm(wire.calling_window_end),
    maxAttempts: wire.max_attempts,
    dailyCallLimit: wire.daily_call_limit,
    status: wire.status,
    sendBackReason: wire.send_back_reason,
    createdBy: wire.created_by_name ?? wire.created_by,
    approvedBy: wire.approved_by_name,
  };
}

function campaignBody(input: CampaignInput) {
  return {
    campaign_name: input.name,
    description: input.description,
    gap_codes: input.careGapCodes,
    start_date: input.startDate,
    end_date: input.endDate,
    calling_window_start: input.callingWindowStart,
    calling_window_end: input.callingWindowEnd,
    max_attempts: input.maxAttempts,
    daily_call_limit: input.dailyCallLimit,
    // Left out of an edit that does not change the selection (the server keeps it).
    ...(input.patientIds !== undefined ? { patient_ids: input.patientIds } : {}),
  };
}

function toRejected(wire: WireRejected[] | undefined): RejectedPatient[] {
  return (wire ?? []).map((row) => ({ patientToken: row.patient_id, reason: row.reason }));
}

function toCampaignSaved(wire: WireCampaignSaved): CampaignSaved {
  return { campaign: toCampaign(wire), selectedCount: wire.selected_count ?? 0, rejected: toRejected(wire.rejected) };
}

function toEligiblePatient(wire: WireEligiblePatient): EligiblePatient {
  return {
    patientToken: wire.patient_id,
    fullName: wire.full_name,
    hospital: wire.hospital,
    eligible: wire.eligible,
    exclusionReason: wire.exclusion_reason,
    selectable: wire.selectable ?? wire.eligible,
    enrolledIn: wire.enrolled_in ?? null,
    isMember: wire.is_member ?? false,
  };
}

function toScheduledCall(wire: WireScheduledCall): ScheduledCall {
  return {
    memberId: wire.campaign_member_id,
    patientToken: wire.patient_id ?? "",
    patientName: wire.patient_name ?? "",
    campaignId: wire.campaign_id ?? "",
    campaignName: wire.campaign_name ?? "",
    scheduledAt: wire.scheduled_at,
    callType: wire.call_type,
    status: wire.status,
    worklistItemId: wire.worklist_item_id,
    conversationId: wire.conversation_id,
    reason: wire.reason,
  };
}

function toMember(wire: WireMember): CampaignMember {
  const excluded = wire.eligibility_status === "excluded";
  return {
    id: wire.campaign_member_id,
    patientToken: wire.patient_id,
    status: wire.eligibility_status,
    exclusionReason: excluded ? wire.member_status : null,
    memberStatus: wire.member_status,
    workflowStatus: wire.workflow_status,
  };
}

function toPatient(wire: WirePatient): Patient {
  return {
    id: wire.patient_id,
    firstName: wire.first_name,
    lastName: wire.last_name,
    fullName: wire.full_name || wire.first_name,
    hospital: wire.hospital,
    phoneNumber: wire.phone_number,
    dateOfBirth: wire.date_of_birth,
    zipCode: wire.zip_code,
    preferredLanguage: wire.preferred_language,
    contactPreference: wire.contact_preference,
    inDiabetesProgram: wire.in_diabetes_program,
    callingWindowStart: wire.calling_window_start ? hhmm(wire.calling_window_start) : null,
    callingWindowEnd: wire.calling_window_end ? hhmm(wire.calling_window_end) : null,
  };
}

function toCareGap(wire: WireCareGap): CareGap {
  return {
    id: wire.care_gap_id,
    patientToken: wire.patient_id,
    code: wire.care_gap_code,
    status: wire.status,
    dueDate: wire.due_date,
  };
}

function toAttempt(wire: WireHistory): CallAttempt {
  return {
    id: wire.attempt_id,
    attemptedAt: wire.dialed_at,
    campaignName: wire.campaign_name,
    callResult: wire.call_result,
    outcome: wire.outcome_status,
    outcomeLabel: wire.primary_outcome_label,
    verified: wire.verified,
    barriers: wire.barriers,
    escalations: wire.escalations,
    summary: wire.summary ?? "",
    nextAction: wire.next_action ?? "",
    conversationId: wire.conversation_id,
  };
}

function toConversation(wire: WireConversation): ConversationSummary {
  return {
    id: wire.conversation_id,
    patientToken: wire.patient_id ?? "",
    patientName: wire.patient_name ?? "",
    campaignId: wire.campaign_id ?? "",
    campaignName: wire.campaign_name ?? "",
    startedAt: wire.started_at,
    endedAt: wire.ended_at,
    verified: wire.verification_passed_at !== null,
    outcome: wire.outcome_status,
    summary: wire.summary ?? "",
    nextAction: wire.next_action ?? "",
    aiLatencyMs: wire.ai_avg_latency_ms,
    promptTokens: wire.prompt_tokens,
    completionTokens: wire.completion_tokens,
    tokensEstimated: wire.tokens_estimated ?? null,
    safetyCheckPassed: wire.safety_check_passed,
    channel: wire.channel ?? "voice",
  };
}

// ---- Chat (backend/app/api/schemas/chat.py) ----

interface WireChatThreadRow {
  campaign_member_id: string;
  patient_id: string;
  patient_name: string;
  member_status: string;
  workflow_status: WorkflowStatus;
  conversation_count: number;
  last_outcome: OutcomeStatus | null;
  open_worklist_items: number;
  live_conversation_id: string | null;
  can_chat: boolean;
  why_not: string | null;
}

interface WireChatThread {
  campaign_member_id: string;
  campaign_id: string;
  campaign_name: string;
  campaign_status: string;
  member_status: string;
  workflow_status: WorkflowStatus;
  patient: {
    patient_id: string;
    full_name: string;
    first_name: string;
    date_of_birth: string;
    zip_code: string;
    preferred_language: string;
    calling_window_start: string | null;
    calling_window_end: string | null;
  };
  can_chat: boolean;
  why_not: string | null;
  timing_notes: string[];
  agent_engine: ChatThread["agentEngine"];
  live_conversation_id: string | null;
  waiting_for_person: boolean;
  conversations: {
    conversation_id: string;
    channel: ConversationChannel;
    agent_engine: ChatThread["agentEngine"] | null;
    started_at: string;
    ended_at: string | null;
    verified: boolean;
    outcome_status: OutcomeStatus | null;
    summary: string | null;
    next_action: string | null;
    live: boolean;
    turns: {
      sequence_number: number;
      patient_utterance: string | null;
      agent_utterance: string | null;
      safety_flag: SafetyFlag;
    }[];
    outcomes: {
      outcome_code: string;
      label: string;
      category: string;
      is_primary: boolean;
      stated_summary: string | null;
      next_action: string | null;
    }[];
  }[];
  worklist: {
    worklist_item_id: string;
    reference?: string;
    item_type: WorklistType;
    status: WorklistStatus;
    reason: string;
    callback_at: string | null;
    source_conversation_id: string | null;
    updated_at: string;
    assigned_to_name?: string | null;
    assigned_role?: AppRole | null;
    concern_label?: string | null;
  }[];
  appointments: {
    appointment_id: string;
    appointment_start: string;
    status: AppointmentStatus;
    confirmation_id: string;
    booked_in_conversation_id?: string | null;
  }[];
  care_gaps: { care_gap_id: string; care_gap_code: string; status: CareGapStatus; due_date: string | null }[];
  choices?: WireChatChoice[];
}

interface WireChatReply {
  conversation_id: string;
  replies: string[];
  notices: string[];
  ended: boolean;
  waiting_for_person: boolean;
  choices?: WireChatChoice[];
  thread: WireChatThread;
}

function toChatThreadRow(wire: WireChatThreadRow): ChatThreadRow {
  return {
    memberId: wire.campaign_member_id,
    patientToken: wire.patient_id,
    patientName: wire.patient_name,
    memberStatus: wire.member_status,
    workflowStatus: wire.workflow_status,
    conversationCount: wire.conversation_count,
    lastOutcome: wire.last_outcome,
    openWorklistItems: wire.open_worklist_items,
    liveConversationId: wire.live_conversation_id,
    canChat: wire.can_chat,
    whyNot: wire.why_not,
  };
}

function toChatThread(wire: WireChatThread): ChatThread {
  return {
    memberId: wire.campaign_member_id,
    campaignId: wire.campaign_id,
    campaignName: wire.campaign_name,
    campaignStatus: wire.campaign_status,
    memberStatus: wire.member_status,
    workflowStatus: wire.workflow_status,
    patient: {
      id: wire.patient.patient_id,
      fullName: wire.patient.full_name,
      firstName: wire.patient.first_name,
      dateOfBirth: wire.patient.date_of_birth,
      zipCode: wire.patient.zip_code,
      preferredLanguage: wire.patient.preferred_language,
      callingWindowStart: wire.patient.calling_window_start,
      callingWindowEnd: wire.patient.calling_window_end,
    },
    canChat: wire.can_chat,
    whyNot: wire.why_not,
    timingNotes: wire.timing_notes,
    agentEngine: wire.agent_engine,
    liveConversationId: wire.live_conversation_id,
    waitingForPerson: wire.waiting_for_person,
    conversations: wire.conversations.map((row) => ({
      id: row.conversation_id,
      channel: row.channel,
      agentEngine: row.agent_engine,
      startedAt: row.started_at,
      endedAt: row.ended_at,
      verified: row.verified,
      outcome: row.outcome_status,
      summary: row.summary,
      nextAction: row.next_action,
      live: row.live,
      turns: row.turns.map((turn) => ({
        sequence: turn.sequence_number,
        patientText: turn.patient_utterance,
        agentText: turn.agent_utterance,
        safetyFlag: turn.safety_flag,
      })),
      findings: row.outcomes.map((outcome) => ({
        code: outcome.outcome_code,
        label: outcome.label,
        category: outcome.category,
        isPrimary: outcome.is_primary,
        statedSummary: outcome.stated_summary,
        nextAction: outcome.next_action,
      })),
    })),
    worklist: wire.worklist.map((item) => ({
      id: item.worklist_item_id,
      reference: item.reference ?? `WL-${item.worklist_item_id.slice(0, 8).toUpperCase()}`,
      type: item.item_type,
      status: item.status,
      reason: item.reason,
      callbackAt: item.callback_at,
      conversationId: item.source_conversation_id,
      updatedAt: item.updated_at,
      assignedTo: item.assigned_to_name ?? null,
      assignedRole: item.assigned_role ?? null,
      concernLabel: item.concern_label ?? null,
    })),
    appointments: wire.appointments.map((row) => ({
      id: row.appointment_id,
      start: row.appointment_start,
      status: row.status,
      confirmationId: row.confirmation_id,
      conversationId: row.booked_in_conversation_id ?? null,
    })),
    careGaps: wire.care_gaps.map((gap) => ({
      id: gap.care_gap_id,
      code: gap.care_gap_code,
      status: gap.status,
      dueDate: gap.due_date,
    })),
    choices: wire.choices ?? [],
  };
}

function toChatReply(wire: WireChatReply): ChatReply {
  return {
    conversationId: wire.conversation_id,
    replies: wire.replies,
    notices: wire.notices,
    ended: wire.ended,
    waitingForPerson: wire.waiting_for_person,
    choices: wire.choices ?? [],
    thread: toChatThread(wire.thread),
  };
}

function toConversationDetail(wire: WireConversationDetail): ConversationDetail {
  const findings: CallFinding[] = wire.outcomes.map((outcome) => ({
    id: outcome.call_outcome_id,
    code: outcome.outcome_code,
    label: outcome.label ?? outcome.outcome_code,
    category: outcome.category,
    statedSummary: outcome.stated_summary,
    nextAction: outcome.next_action,
    isPrimary: outcome.is_primary,
  }));
  return {
    ...toConversation(wire),
    turns: wire.turns.map((turn) => ({
      id: turn.turn_id,
      sequence: turn.sequence_number,
      patientText: turn.patient_utterance,
      agentText: turn.agent_utterance,
      safetyFlag: turn.safety_flag,
    })),
    findings,
  };
}

function toWorklistItem(wire: WireWorklistItem): WorklistItem {
  return {
    id: wire.worklist_item_id,
    type: wire.item_type,
    status: wire.status,
    memberId: wire.campaign_member_id,
    patientToken: wire.patient_id ?? "",
    patientName: wire.patient_name ?? "",
    hospital: wire.hospital ?? "",
    campaignId: wire.campaign_id ?? undefined,
    campaignName: wire.campaign_name ?? "",
    reason: wire.reason,
    updatedAt: wire.updated_at,
    callbackAt: wire.callback_at,
    assignedTo: wire.assigned_to_name,
    assignedToId: wire.assigned_to,
    resolvedBy: wire.resolved_by_name,
    resolutionNotes: wire.resolution_notes,
    sourceConversationId: wire.source_conversation_id,
    careGapCode: wire.care_gap_code,
    suggestedSlot:
      wire.suggested_slot_id && wire.suggested_slot_start
        ? { id: wire.suggested_slot_id, start: wire.suggested_slot_start }
        : null,
    assignedRole: wire.assigned_role ?? null,
    assignmentSource: wire.assignment_source ?? null,
    assignedAt: wire.assigned_at ?? null,
    concern: wire.concern ?? null,
    concernLabel: wire.concern_label ?? null,
    reference: wire.reference ?? `WL-${wire.worklist_item_id.slice(0, 8).toUpperCase()}`,
  };
}

function toAppointment(wire: WireAppointment): Appointment {
  return {
    id: wire.appointment_id,
    memberId: wire.campaign_member_id,
    careGapId: wire.care_gap_id,
    slotId: wire.slot_id,
    patientToken: wire.patient_id ?? "",
    patientName: wire.patient_name ?? "",
    campaignId: wire.campaign_id ?? "",
    campaignName: wire.campaign_name ?? "",
    careGapCode: wire.care_gap_code ?? "",
    start: wire.appointment_start,
    visitMode: wire.visit_mode,
    status: wire.status,
    confirmationId: wire.confirmation_id,
    bookedInConversationId: wire.booked_in_conversation_id,
    reminderSentAt: wire.reminder_sent_at ?? null,
    reminderChannel: wire.reminder_channel ?? null,
  };
}

function toSlot(wire: WireSlot): Slot {
  return {
    id: wire.slot_id,
    date: wire.appointment_date,
    startTime: hhmm(wire.start_time),
    endTime: hhmm(wire.end_time),
    service: wire.service,
    serviceLabel: wire.service_label ?? null,
    status: wire.slot_status,
    patientToken: wire.patient_id ?? null,
    bookedBy: wire.booked_by ?? null,
    careGapCode: wire.care_gap_code ?? null,
  };
}

function toAuditEntry(wire: WireAuditEvent): AuditEntry {
  return {
    id: wire.audit_id,
    at: wire.occurred_at,
    userEmail: wire.actor_email ?? "System",
    action: wire.action_type,
    resource: `${wire.resource_type} ${wire.resource_id}`,
    details: wire.change_description,
  };
}

function toPage<W, T>(wire: WirePage<W>, map: (item: W) => T): Page<T> {
  return { items: wire.items.map(map), total: wire.total, page: wire.page, pageSize: wire.page_size };
}

/** A date picked in the viewer's time zone, as the UTC instant the backend compares against. */
function startOfLocalDay(day: string): string {
  return new Date(`${day}T00:00:00`).toISOString();
}

function endOfLocalDay(day: string): string {
  return new Date(`${day}T23:59:59.999`).toISOString();
}

function tomorrow(): string {
  const day = new Date();
  day.setDate(day.getDate() + 1);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}

function settingsFrom(rows: WireSetting[]): SettingsView["settings"] {
  const value = Object.fromEntries(rows.map((row) => [row.setting_key, row.setting_value]));
  return {
    dailyCallLimit: Number(value.daily_call_limit),
    callingWindowStart: hhmm(value.calling_window_start ?? ""),
    callingWindowEnd: hhmm(value.calling_window_end ?? ""),
    maxAttempts: Number(value.max_attempts),
    retrySpacingHours: Number(value.retry_spacing_hours),
    agentCallsPerHour: Number(value.agent_calls_per_hour ?? 10),
  };
}

export function createHttpApi(): ApiClient {
  async function settingsView(rows: WireSetting[]): Promise<SettingsView> {
    const health = await request<{ service: string; status: HealthStatus }[]>("GET", "/settings/health");
    return { settings: settingsFrom(rows), health: health as ServiceHealth[] };
  }

  return {
    login: async (email, password) => {
      const wire = await request<WireToken>("POST", "/auth/login", { email, password });
      return {
        token: wire.access_token,
        user: {
          id: wire.user_id,
          email: email.trim().toLowerCase(),
          name: wire.full_name,
          role: wire.role,
          isActive: true,
          mustChangePassword: wire.must_change_password,
          permissions: wire.permissions,
        },
      };
    },
    refreshSession: async () =>
      (await request<{ access_token: string }>("POST", "/auth/refresh")).access_token,
    changePassword: (currentPassword, newPassword) =>
      request<void>("POST", "/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      }),

    listUsers: async () =>
      (await request<WirePage<WireUser>>("GET", `/users${toQuery({ page_size: ALL })}`)).items.map(toUser),
    createUser: async (input) => {
      const wire = await request<WireInvitedUser>("POST", "/users/invite", {
        email: input.email,
        username: input.name,
        role: input.role,
      });
      return {
        temporaryPassword: wire.temporary_password,
        user: {
          id: wire.user_id,
          email: wire.email,
          name: wire.username,
          role: wire.role,
          isActive: true,
          mustChangePassword: wire.must_change_password,
        },
      };
    },
    changeUserRole: async (userId, role) => toUser(await request<WireUser>("PATCH", `/users/${id(userId)}`, { role })),
    resetUserPassword: async (userId) => {
      const wire = await request<{ temporary_password: string }>("POST", `/users/${id(userId)}/reset-password`);
      return { temporaryPassword: wire.temporary_password };
    },
    setUserActive: async (userId, isActive) =>
      toUser(await request<WireUser>("PATCH", `/users/${id(userId)}`, { is_active: isActive })),
    getUserPermissions: async (userId) =>
      toPermissions(await request<WirePermissions>("GET", `/users/${id(userId)}/permissions`)),
    setUserPermissions: async (userId, permissions) =>
      toPermissions(await request<WirePermissions>("PUT", `/users/${id(userId)}/permissions`, { permissions })),

    getCampaignOptions: async () => {
      const types = await request<{ care_gap_code: string; label: string }[]>("GET", "/care-gap-types");
      return { careGapTypes: types.map((type) => ({ code: type.care_gap_code, label: type.label })) };
    },
    // Only GET /settings: /settings/health is Admin-only and a coordinator also creates campaigns.
    getCampaignDefaults: async () => settingsFrom(await request<WireSetting[]>("GET", "/settings")),
    listCampaigns: async () =>
      (await request<WirePage<WireCampaign>>("GET", `/campaigns${toQuery({ page_size: ALL })}`)).items.map(toCampaign),
    getCampaign: async (campaignId) => toCampaign(await request<WireCampaign>("GET", `/campaigns/${id(campaignId)}`)),
    previewEligiblePatients: async (careGapCode, campaignId) =>
      (
        await request<WireEligiblePatient[]>(
          "GET",
          `/campaign-eligibility${toQuery({ care_gap_code: careGapCode, campaign_id: campaignId })}`,
        )
      ).map(toEligiblePatient),
    createCampaign: async (input) =>
      toCampaignSaved(await request<WireCampaignSaved>("POST", "/campaigns", campaignBody(input))),
    approveAndStartCampaign: async (campaignId) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/approve-and-start`)),
    rejectCampaign: async (campaignId, reason) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/reject`, { reason })),
    updateCampaign: async (campaignId, input) =>
      toCampaignSaved(await request<WireCampaignSaved>("PATCH", `/campaigns/${id(campaignId)}`, campaignBody(input))),
    submitCampaign: async (campaignId) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/submit`)),
    approveCampaign: async (campaignId) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/approve`)),
    sendBackCampaign: async (campaignId, reason) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/send-back`, { reason })),
    startCampaign: async (campaignId) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/start`)),
    completeCampaign: async (campaignId) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/complete`)),
    reopenCampaign: async (campaignId, reason) =>
      toCampaign(await request<WireCampaign>("POST", `/campaigns/${id(campaignId)}/reopen`, { reason })),
    buildCampaignMembers: (campaignId) => request("POST", `/campaigns/${id(campaignId)}/build-members`),
    runCampaignBatch: (campaignId) => request("POST", `/campaigns/${id(campaignId)}/run-batch`),
    listCampaignMembers: async (campaignId) =>
      (await request<WireMember[]>("GET", `/campaigns/${id(campaignId)}/members`)).map(toMember),
    setMemberWorkflow: async (memberId, status) =>
      toMember(await request<WireMember>("PATCH", `/campaign-members/${id(memberId)}`, { workflow_status: status })),
    getCampaignCapacity: async (campaignId) => {
      const wire = await request<WireCapacity>("GET", `/campaigns/${id(campaignId)}/capacity`);
      return {
        canSchedule: wire.can_schedule,
        eligible: wire.eligible,
        needingVisit: wire.needing_visit,
        availableSlots: wire.available_slots,
        schedulable: wire.schedulable,
        remaining: wire.remaining,
        remainingCapacity: wire.remaining_capacity ?? 0,
        totalSlots: wire.total_slots ?? 0,
        bookedSlots: wire.booked_slots ?? 0,
        reservedSlots: wire.reserved_slots ?? 0,
        services: wire.services.map((row) => ({
          service: row.service,
          label: row.label,
          needing: row.needing,
          freeSlots: row.free_slots,
          neededByOtherCampaigns: row.needed_by_other_campaigns,
          available: row.available,
          schedulable: row.schedulable,
          shortfall: row.shortfall,
        })),
        schedulableMemberIds: wire.schedulable_member_ids,
        unscheduledMemberIds: wire.unscheduled_member_ids,
      };
    },
    addCampaignSlots: async (campaignId, service, count) =>
      (await request<{ added: number }>("POST", `/campaigns/${id(campaignId)}/add-slots`, { service, count })).added,
    listCampaignCandidates: async (campaignId) =>
      (await request<WireEligiblePatient[]>("GET", `/campaigns/${id(campaignId)}/candidates`)).map(toEligiblePatient),
    addCampaignPatients: async (campaignId, patientIds) => {
      const wire = await request<{ added: number; rejected: WireRejected[]; remaining_capacity: number }>(
        "POST",
        `/campaigns/${id(campaignId)}/members`,
        { patient_ids: patientIds },
      );
      return { added: wire.added, rejected: toRejected(wire.rejected), remainingCapacity: wire.remaining_capacity };
    },
    setCampaignSelection: async (campaignId, patientIds) =>
      toCampaignSaved(
        await request<WireCampaignSaved>("PUT", `/campaigns/${id(campaignId)}/selection`, { patient_ids: patientIds }),
      ),
    removeCampaignPatients: async (campaignId, patientIds) =>
      (
        await request<{ removed: number }>("POST", `/campaigns/${id(campaignId)}/members/remove`, {
          patient_ids: patientIds,
        })
      ).removed,
    listCallablePatients: async (campaignId) =>
      (
        await request<{ patient_id: string; full_name: string }[]>(
          "GET",
          `/patient-call/patients${toQuery({ campaign_id: campaignId })}`,
        )
      ).map((wire) => ({ patientToken: wire.patient_id, fullName: wire.full_name })),
    previewCall: async (campaignId, patientToken, lines) => {
      const wire = await request<{
        turns: { speaker: "agent" | "patient"; text: string }[];
        step: string;
        ended: boolean;
        verified: boolean;
        slot_choices: { text: string; reply: string }[];
        outcome_status: string | null;
        next_action: string;
      }>("POST", "/patient-call/preview", { campaign_id: campaignId, patient_id: patientToken, lines });
      return {
        turns: wire.turns,
        step: wire.step,
        ended: wire.ended,
        verified: wire.verified,
        slotChoices: wire.slot_choices,
        outcomeStatus: wire.outcome_status,
        nextAction: wire.next_action,
      };
    },
    finishCall: async (campaignId, patientToken, lines) => {
      const wire = await request<{ conversation_id: string; outcome_status: string | null; summary: string | null }>(
        "POST",
        "/patient-call/finish",
        { campaign_id: campaignId, patient_id: patientToken, lines },
      );
      return { conversationId: wire.conversation_id, outcomeStatus: wire.outcome_status, summary: wire.summary };
    },
    listChatThreads: async (campaignId) =>
      (await request<WireChatThreadRow[]>("GET", `/chat/threads${toQuery({ campaign_id: campaignId })}`)).map(
        toChatThreadRow,
      ),
    getChatThread: async (memberId, worklistItemId) =>
      toChatThread(
        await request<WireChatThread>(
          "GET",
          `/chat/threads/${id(memberId)}${toQuery({ worklist_item_id: worklistItemId })}`,
        ),
      ),
    startChat: async (memberId, worklistItemId) =>
      toChatReply(
        await request<WireChatReply>(
          "POST",
          `/chat/threads/${id(memberId)}/conversations${toQuery({ worklist_item_id: worklistItemId })}`,
        ),
      ),
    sendChatMessage: async (conversationId, text, worklistItemId) =>
      toChatReply(
        await request<WireChatReply>(
          "POST",
          `/chat/conversations/${id(conversationId)}/messages${toQuery({ worklist_item_id: worklistItemId })}`,
          { text },
        ),
      ),
    endChat: async (conversationId, worklistItemId) =>
      toChatReply(
        await request<WireChatReply>(
          "POST",
          `/chat/conversations/${id(conversationId)}/end${toQuery({ worklist_item_id: worklistItemId })}`,
        ),
      ),
    getAgentCalendar: async (weekStart) => {
      const wire = await request<WireAgentCalendar>("GET", `/agent-calendar${toQuery({ week_start: weekStart })}`);
      return {
        callsPerHour: wire.calls_per_hour,
        hours: wire.hours,
        days: wire.days.map((day) => ({
          date: day.day,
          hours: day.hours.map((row) => ({
            hour: row.hour,
            calls: row.calls,
            used: row.used,
            free: row.free,
            callbacks: row.callbacks.map((callback) => ({
              itemId: callback.worklist_item_id,
              patientToken: callback.patient_id,
              patientName: callback.patient_name,
              reason: callback.reason,
              at: callback.callback_at,
            })),
          })),
        })),
      };
    },
    getCallSchedule: async (filters) => {
      const query = toQuery({
        from_date: filters.fromDate,
        to_date: filters.toDate,
        campaign_id: filters.campaignId,
        status: filters.status,
      });
      return (await request<WireScheduledCall[]>("GET", `/call-schedule${query}`)).map(toScheduledCall);
    },
    getAgentDay: async (day) => {
      const wire = await request<{
        day: string;
        slot_minutes: number;
        slots: { starts_at: string; free: boolean; calls: WireScheduledCall[] }[];
      }>("GET", `/call-schedule/day${toQuery({ date: day })}`);
      return {
        day: wire.day,
        slotMinutes: wire.slot_minutes,
        slots: wire.slots.map((slot) => ({
          startsAt: slot.starts_at,
          free: slot.free,
          calls: slot.calls.map(toScheduledCall),
        })),
      };
    },
    countFreeSlots: async (fromDate, toDate, careGapCodes) => {
      const query = new URLSearchParams({ from_date: fromDate, to_date: toDate });
      for (const code of careGapCodes) query.append("care_gap_codes", code);
      const wire = await request<{ available: number; free_slots?: number; needed_by_other_campaigns?: number }>(
        "GET",
        `/appointment-slots/availability?${query}`,
      );
      return {
        available: wire.available,
        freeSlots: wire.free_slots ?? wire.available,
        neededByOtherCampaigns: wire.needed_by_other_campaigns ?? 0,
      };
    },

    listPatients: async (filters) => {
      const query = toQuery({ search: filters.search, page: String(filters.page ?? 1), page_size: "25" });
      return toPage(await request<WirePage<WirePatient>>("GET", `/patients${query}`), toPatient);
    },
    getPatient: async (patientToken) => toPatient(await request<WirePatient>("GET", `/patients/${id(patientToken)}`)),
    listPatientCampaigns: async (patientToken) =>
      (await request<WirePatientCampaign[]>("GET", `/patients/${id(patientToken)}/campaigns`)).map((wire) => ({
        campaignId: wire.campaign_id,
        campaignName: wire.campaign_name,
        campaignStatus: wire.campaign_status,
        eligibilityStatus: wire.eligibility_status,
        workflowStatus: wire.workflow_status,
      })),
    listCareGaps: async (patientToken) =>
      (await request<WireCareGap[]>("GET", `/patients/${id(patientToken)}/care-gaps`)).map(toCareGap),
    setCareGapStatus: async (careGapId, status) =>
      toCareGap(await request<WireCareGap>("PATCH", `/care-gaps/${id(careGapId)}`, { status })),
    getCallHistory: async (patientToken) =>
      (await request<WireHistory[]>("GET", `/patients/${id(patientToken)}/call-history`)).map(toAttempt),

    listConversations: async (filters) => {
      const query = toQuery({
        campaign_id: filters.campaignId,
        patient_id: filters.patientToken,
        page: String(filters.page ?? 1),
        page_size: "25",
      });
      return toPage(await request<WirePage<WireConversation>>("GET", `/conversations${query}`), toConversation);
    },
    getConversation: async (conversationId) =>
      toConversationDetail(await request<WireConversationDetail>("GET", `/conversations/${id(conversationId)}`)),

    listWorklist: async (filters) => {
      const query = toQuery({ status: filters.status, page_size: ALL });
      return (await request<WirePage<WireWorklistItem>>("GET", `/worklist${query}`)).items.map(toWorklistItem);
    },
    getWorklistItem: async (itemId) => toWorklistItem(await request<WireWorklistItem>("GET", `/worklist/${id(itemId)}`)),
    getWorklistAlerts: async () => request<WorklistAlerts>("GET", "/worklist/alerts"),
    listWorklistAssignees: async () =>
      (await request<{ user_id: string; full_name: string; role: AppRole }[]>("GET", "/worklist/assignees")).map(
        (wire) => ({ id: wire.user_id, name: wire.full_name, role: wire.role }),
      ),
    assignWorklistItem: async (itemId, userId) =>
      toWorklistItem(await request<WireWorklistItem>("POST", `/worklist/${id(itemId)}/assign`, { user_id: userId })),
    startWorklistItem: async (itemId) =>
      toWorklistItem(await request<WireWorklistItem>("POST", `/worklist/${id(itemId)}/start`)),
    setWorklistCallback: async (itemId, callbackAt) =>
      toWorklistItem(await request<WireWorklistItem>("PATCH", `/worklist/${id(itemId)}`, { callback_at: callbackAt })),
    resolveWorklistItem: async (itemId, resolutionNotes, resumeCalls = false) =>
      toWorklistItem(
        await request<WireWorklistItem>("POST", `/worklist/${id(itemId)}/resolve`, {
          resolution_notes: resolutionNotes,
          resume_calls: resumeCalls,
        }),
      ),

    listAppointments: async (filters) => {
      const query = toQuery({
        status: filters.status,
        patient_id: filters.patientToken,
        care_gap_code: filters.careGapCode,
      });
      return (await request<WireAppointment[]>("GET", `/appointments${query}`)).map(toAppointment);
    },
    setAppointmentStatus: async (appointmentId, status) =>
      toAppointment(await request<WireAppointment>("PATCH", `/appointments/${id(appointmentId)}`, { status })),
    listOpenSlots: async (careGapCode) => {
      const query = toQuery({ status: "available", from_date: tomorrow(), care_gap_code: careGapCode });
      return (await request<WireSlot[]>("GET", `/appointment-slots${query}`)).map(toSlot);
    },
    listSlots: async (filters) => {
      const query = toQuery({
        from_date: filters.fromDate,
        to_date: filters.toDate,
        service: filters.service,
        care_gap_code: filters.careGapCode,
      });
      return (await request<WireSlot[]>("GET", `/appointment-slots${query}`)).map(toSlot);
    },
    bookAppointment: async (input) =>
      toAppointment(
        await request<WireAppointment>("POST", "/appointments", {
          campaign_member_id: input.memberId,
          care_gap_id: input.careGapId,
          slot_id: input.slotId,
          visit_mode: input.visitMode ?? "in_person",
        }),
      ),

    listAuditLog: async (filters) => {
      const query = toQuery({
        actor_email: filters.userEmail?.trim(),
        action_contains: filters.action?.trim(),
        from: filters.dateFrom ? startOfLocalDay(filters.dateFrom) : undefined,
        to: filters.dateTo ? endOfLocalDay(filters.dateTo) : undefined,
        page_size: ALL,
      });
      return (await request<WirePage<WireAuditEvent>>("GET", `/audit-events${query}`)).items.map(toAuditEntry);
    },
    getSettings: async () => settingsView(await request<WireSetting[]>("GET", "/settings")),
    updateSettings: async (settings) => {
      const rows = await request<WireSetting[]>("PUT", "/settings", {
        values: {
          daily_call_limit: String(settings.dailyCallLimit),
          calling_window_start: settings.callingWindowStart,
          calling_window_end: settings.callingWindowEnd,
          max_attempts: String(settings.maxAttempts),
          retry_spacing_hours: String(settings.retrySpacingHours),
          agent_calls_per_hour: String(settings.agentCallsPerHour),
        },
      });
      return settingsView(rows);
    },

    getDashboard: async (filters) => {
      const scope = dashboardScope(filters);
      // Only what the screen shows: the four key numbers and the trend.
      const [summary, trend] = await Promise.all([
        request<WireSummary>("GET", `/dashboard/summary${toQuery(scope)}`),
        request<{ date: string; calls: number; connected: number }[]>(
          "GET",
          `/dashboard/calls-per-day${toQuery({ ...scope, days: "14" })}`,
        ),
      ]);
      return {
        kpis: {
          callsMade: summary.calls_made,
          connected: summary.calls_connected,
          connectRate: summary.connect_rate,
          verified: summary.verified,
          appointments: summary.appointments_booked,
          openWorklist: summary.open_worklist,
        },
        trend,
      };
    },
    exportCallsCsv: async (filters) => ({
      filename: "calls.csv",
      content: await requestFile(`/dashboard/export/calls.csv${toQuery(dashboardScope(filters))}`, "text/csv"),
    }),
  };
}

/** The backend's shared dashboard filters (app/api/routers/dashboard.py). */
function dashboardScope(filters: DashboardFilters): Record<string, string | undefined> {
  return {
    campaign_id: filters.campaignId,
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
  };
}
