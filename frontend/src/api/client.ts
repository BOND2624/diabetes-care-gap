import type {
  AddPatientsResult,
  AgentDaySchedule,
  CallScheduleFilters,
  CampaignSaved,
  ScheduledCall,
  WorklistAlerts,
  AppRole,
  AppSettings,
  Appointment,
  AppointmentFilters,
  AppointmentStatus,
  AuditEntry,
  AuditFilters,
  BookingInput,
  BuildMembersResult,
  CallAttempt,
  Campaign,
  CampaignCapacity,
  CampaignInput,
  CampaignMember,
  AgentCalendar,
  Assignee,
  CallablePatient,
  ChatReply,
  ChatThread,
  ChatThreadRow,
  CallPreview,
  SavedCall,
  CampaignOptions,
  EligiblePatient,
  SlotAvailability,
  CareGap,
  CareGapStatus,
  ConversationDetail,
  ConversationFilters,
  ConversationSummary,
  CreatedUser,
  DashboardData,
  DashboardFilters,
  DownloadFile,
  LoginResult,
  NewUserInput,
  Page,
  Patient,
  PatientCampaign,
  PatientFilters,
  RunBatchResult,
  SettingsView,
  Slot,
  SlotFilters,
  TemporaryPassword,
  User,
  UserPermissions,
  WorkflowStatus,
  WorklistFilters,
  WorklistItem,
} from "./types";

/**
 * Everything the screens need from the backend. Screens depend on this interface only,
 * so the mock API (offline work, tests) and the HTTP API (real backend) are interchangeable.
 */
export interface ApiClient {
  login(email: string, password: string): Promise<LoginResult>;
  changePassword(currentPassword: string, newPassword: string): Promise<void>;
  /** A fresh token while the person is active, so a working session does not expire. */
  refreshSession(): Promise<string>;

  listUsers(): Promise<User[]>;
  createUser(input: NewUserInput): Promise<CreatedUser>;
  changeUserRole(userId: string, role: AppRole): Promise<User>;
  resetUserPassword(userId: string): Promise<TemporaryPassword>;
  setUserActive(userId: string, isActive: boolean): Promise<User>;
  getUserPermissions(userId: string): Promise<UserPermissions>;
  /** The full list to grant, or null to put the user back on their role's defaults. */
  setUserPermissions(userId: string, permissions: string[] | null): Promise<UserPermissions>;

  getCampaignOptions(): Promise<CampaignOptions>;
  /** The Settings values a new campaign starts from (coordinators and Admin). */
  getCampaignDefaults(): Promise<AppSettings>;
  listCampaigns(): Promise<Campaign[]>;
  getCampaign(campaignId: string): Promise<Campaign>;
  /**
   * Who a campaign for this care gap could call, and who is excluded (nothing is saved). With
   * `campaignId` (editing a draft) that campaign's own members are marked.
   */
  previewEligiblePatients(careGapCode: string, campaignId?: string): Promise<EligiblePatient[]>;
  /** Creates a draft calling the selected patients (at least one; each is checked again). */
  createCampaign(input: CampaignInput): Promise<CampaignSaved>;
  /** Admin: approve a draft, which starts it (Draft → Running). */
  approveAndStartCampaign(campaignId: string): Promise<Campaign>;
  /** Admin: reject a draft with a reason; it stays a draft for the coordinator to fix. */
  rejectCampaign(campaignId: string, reason: string): Promise<Campaign>;
  updateCampaign(campaignId: string, input: CampaignInput): Promise<CampaignSaved>;
  submitCampaign(campaignId: string): Promise<Campaign>;
  approveCampaign(campaignId: string): Promise<Campaign>;
  sendBackCampaign(campaignId: string, reason: string): Promise<Campaign>;
  startCampaign(campaignId: string): Promise<Campaign>;
  completeCampaign(campaignId: string): Promise<Campaign>;
  /** Admin: a completed campaign back to running while its dates last; the reason is audited. */
  reopenCampaign(campaignId: string, reason: string): Promise<Campaign>;
  buildCampaignMembers(campaignId: string): Promise<BuildMembersResult>;
  runCampaignBatch(campaignId: string): Promise<RunBatchResult>;
  listCampaignMembers(campaignId: string): Promise<CampaignMember[]>;
  setMemberWorkflow(memberId: string, status: WorkflowStatus): Promise<CampaignMember>;
  /** Eligible patients against free slots within the campaign's dates. */
  getCampaignCapacity(campaignId: string): Promise<CampaignCapacity>;
  /** Patients who could still be added to a campaign (members and the ineligible are marked). */
  listCampaignCandidates(campaignId: string): Promise<EligiblePatient[]>;
  /** Admin: adds patients while appointment capacity allows; the server checks the capacity again. */
  addCampaignPatients(campaignId: string, patientIds: string[]): Promise<AddPatientsResult>;
  /**
   * Admin, while reviewing a campaign (before it calls anyone): exactly these patients are
   * called. The coordinator's ticks are a proposal; at least one patient must stay.
   */
  setCampaignSelection(campaignId: string, patientIds: string[]): Promise<CampaignSaved>;
  /** Admin: takes patients out of a running campaign (never called again); returns how many. */
  removeCampaignPatients(campaignId: string, patientIds: string[]): Promise<number>;
  /** Admin: opens `count` more slots of one service within the campaign's remaining days. */
  addCampaignSlots(campaignId: string, service: string, count: number): Promise<number>;
  /** Patient call page: the campaign's patients who can be called. */
  listCallablePatients(campaignId: string): Promise<CallablePatient[]>;
  /** Patient call page: the agent's replies to what the patient has said so far (not saved). */
  previewCall(campaignId: string, patientToken: string, lines: string[]): Promise<CallPreview>;
  /** Patient call page: saves the call like a phone call the agent made. */
  finishCall(campaignId: string, patientToken: string, lines: string[]): Promise<SavedCall>;
  /** Chat: the campaign's patients, each with their thread's state. */
  listChatThreads(campaignId: string): Promise<ChatThreadRow[]>;
  /** Chat: one patient's thread (conversations, worklist, appointments, care gaps). */
  /** `worklistItemId` (on all four chat calls): opened from that open Worklist item (Open
   * Chat), so the item does not block the conversation and stays open for the person. */
  getChatThread(memberId: string, worklistItemId?: string): Promise<ChatThread>;
  /** Chat: start a conversation (the agent speaks first), or continue the one in progress. */
  startChat(memberId: string, worklistItemId?: string): Promise<ChatReply>;
  /** Chat: what the patient says; resolves with the agent's reply once it is saved. */
  sendChatMessage(conversationId: string, text: string, worklistItemId?: string): Promise<ChatReply>;
  /** Chat: the patient hangs up; the conversation is saved like the end of a call. */
  endChat(conversationId: string, worklistItemId?: string): Promise<ChatReply>;
  /** The voice agent's calling calendar for the week containing `weekStart` (Mon–Fri). */
  getAgentCalendar(weekStart: string): Promise<AgentCalendar>;
  /** When the agent's outreach calls and callbacks happen, with their type and status. */
  getCallSchedule(filters: CallScheduleFilters): Promise<ScheduledCall[]>;
  /** The agent's own day, 10-minute slot by slot: what it checks before booking any call. */
  getAgentDay(day: string): Promise<AgentDaySchedule>;
  /** Free appointment slots between two dates (inclusive), at clinics that offer these care gaps. */
  countFreeSlots(fromDate: string, toDate: string, careGapCodes: string[]): Promise<SlotAvailability>;

  listPatients(filters: PatientFilters): Promise<Page<Patient>>;
  getPatient(patientToken: string): Promise<Patient>;
  listPatientCampaigns(patientToken: string): Promise<PatientCampaign[]>;
  listCareGaps(patientToken: string): Promise<CareGap[]>;
  setCareGapStatus(careGapId: string, status: CareGapStatus): Promise<CareGap>;
  getCallHistory(patientToken: string): Promise<CallAttempt[]>;

  listConversations(filters: ConversationFilters): Promise<Page<ConversationSummary>>;
  getConversation(conversationId: string): Promise<ConversationDetail>;

  /** Coordinators see every item; Staff see only the items assigned to them. */
  listWorklist(filters: WorklistFilters): Promise<WorklistItem[]>;
  /** One item (403 for Staff when it is assigned to someone else). */
  getWorklistItem(itemId: string): Promise<WorklistItem>;
  /** Items the system could not assign to anyone (coordinators and the Admin). */
  getWorklistAlerts(): Promise<WorklistAlerts>;
  /** Who items can be reassigned to (coordinators and the Admin only). */
  listWorklistAssignees(): Promise<Assignee[]>;
  /** Reassign an item to someone, or to nobody (null). New items are assigned automatically. */
  assignWorklistItem(itemId: string, userId: string | null): Promise<WorklistItem>;
  /** The assigned person starts working the item: Assigned → In progress. */
  startWorklistItem(itemId: string): Promise<WorklistItem>;
  setWorklistCallback(itemId: string, callbackAt: string): Promise<WorklistItem>;
  /** `resumeCalls`: the patient goes back into the daily calls (paused patients only). */
  resolveWorklistItem(itemId: string, resolutionNotes: string, resumeCalls?: boolean): Promise<WorklistItem>;

  listAppointments(filters: AppointmentFilters): Promise<Appointment[]>;
  setAppointmentStatus(appointmentId: string, status: AppointmentStatus): Promise<Appointment>;
  /** Free slots from tomorrow; with a care-gap code, only at clinics that offer that visit. */
  listOpenSlots(careGapCode?: string): Promise<Slot[]>;
  /** Every slot between two days with its current status: free, held or booked. */
  listSlots(filters: SlotFilters): Promise<Slot[]>;
  bookAppointment(input: BookingInput): Promise<Appointment>;

  listAuditLog(filters: AuditFilters): Promise<AuditEntry[]>;
  getSettings(): Promise<SettingsView>;
  updateSettings(settings: AppSettings): Promise<SettingsView>;

  getDashboard(filters: DashboardFilters): Promise<DashboardData>;
  /** Every call matching the dashboard filters as CSV (patients by id only). */
  exportCallsCsv(filters: DashboardFilters): Promise<DownloadFile>;
}
