import type {
  AddPatientsResult,
  AgentDaySchedule,
  CallPlan,
  CallPlanPreviewInput,
  ScenarioInfo,
  CampaignSaved,
  WorklistAlerts,
  AppRole,
  AppSettings,
  Appointment,
  AppointmentFilters,
  AppointmentStatus,
  AuditEntry,
  AuditFilters,
  BookingInput,
  CallAttempt,
  Campaign,
  CampaignCapacity,
  CampaignInput,
  CampaignMember,
  Assignee,
  ChatReply,
  ChatThread,
  ChatThreadRow,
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
  /**
   * Admin: deletes the campaign and everything it produced (patients list, calls, Worklist items,
   * appointments; their slots are freed). Patients and slots stay. Refused while a call is live.
   */
  deleteCampaign(campaignId: string): Promise<void>;
  updateCampaign(campaignId: string, input: CampaignInput): Promise<CampaignSaved>;
  listCampaignMembers(campaignId: string): Promise<CampaignMember[]>;
  setMemberWorkflow(memberId: string, status: WorkflowStatus): Promise<CampaignMember>;
  /** What a simulated patient can do in an automated campaign. */
  listScenarios(): Promise<ScenarioInfo[]>;
  /** Automated campaigns: changes one simulated patient's scenario. */
  setMemberScenario(memberId: string, scenario: string): Promise<CampaignMember>;
  /** Eligible patients against free slots within the campaign's dates. */
  getCampaignCapacity(campaignId: string): Promise<CampaignCapacity>;
  /** How the agent call planner shares the agent's call slots with this campaign, day by day. */
  getCampaignCallPlan(campaignId: string): Promise<CallPlan>;
  /** The same plan for a campaign being created (nothing saved). */
  previewCampaignCallPlan(input: CallPlanPreviewInput): Promise<CallPlan>;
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
  /** The agent's own day, 10-minute slot by slot: what it checks before booking any call. */
  /** The agent's day slot by slot; `campaignId` keeps only that campaign's calls. */
  getAgentDay(day: string, campaignId?: string): Promise<AgentDaySchedule>;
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
  /** Items the system could not assign to anyone (coordinators and the Admin). */
  getWorklistAlerts(): Promise<WorklistAlerts>;
  /** Who items can be reassigned to (coordinators and the Admin only). */
  listWorklistAssignees(): Promise<Assignee[]>;
  /** Reassign an item to someone, or to nobody (null). New items are assigned automatically. */
  assignWorklistItem(itemId: string, userId: string | null): Promise<WorklistItem>;
  /** The assigned person starts working the item: Assigned → In progress. */
  /** One item (403 for Staff when it is assigned to someone else). */
  getWorklistItem(itemId: string): Promise<WorklistItem>;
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
