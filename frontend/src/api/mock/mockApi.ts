import type { ApiClient } from "../client";
import { ApiError, getAuthToken } from "../http";
import type {
  AddPatientsResult,
  AgentCalendar,
  AppRole,
  Appointment,
  BuildMembersResult,
  CallAttempt,
  Campaign,
  CampaignInput,
  CampaignSaved,
  CampaignStatus,
  EligiblePatient,
  OutcomeStatus,
  Patient,
  RejectedPatient,
  RunBatchResult,
  ScheduledCall,
  Slot,
  User,
  UserPermissions,
  WorklistAlerts,
  WorklistItem,
} from "../types";
import { PERMISSION_CATALOG, ROLE_DEFAULT_PERMISSIONS } from "../../lib/permissions";
import { createMockChat, type BaseMockApi } from "./mockChat";
import { runMockCall } from "./mockCall";
import { buildMockCallsCsv, buildMockDashboard } from "./mockDashboard";
import {
  CLINIC_FOR_SERVICE,
  CONCERN_LABELS,
  concernOf,
  createSeed,
  GAP_SERVICE,
  MOCK_OPTIONS,
  patientDetails,
  SERVICE_LABELS,
  type StoredUser,
} from "./seedData";

const MAX_FAILED_LOGINS = 5;
const MIN_PASSWORD_LENGTH = 10;
// Same split as the backend (app/access/roles.py).
const CAMPAIGN_PLANNERS: AppRole[] = ["admin", "campaign_coordinator"];
const WORKLIST_SUPERVISORS: AppRole[] = ["admin", "staff_coordinator"];
const WORKLIST_WORKERS: AppRole[] = [...WORKLIST_SUPERVISORS, "staff"];
const PAGE_SIZE = 25;
/** The same forward-only path as backend/app/outreach/campaigns.py NEXT_STATUS. */
const NEXT_STATUS: Partial<Record<CampaignStatus, CampaignStatus>> = {
  draft: "submitted",
  submitted: "approved",
  approved: "running",
  running: "completed",
};

/** Like the backend, staff see only the last four digits of a phone and no birth date. */
/** A local calendar date as YYYY-MM-DD (the clinic's day, not UTC). */
function localDay(when: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}`;
}

function maskFor(user: StoredUser, patient: Patient): Patient {
  if (user.role !== "staff") return patient;
  return { ...patient, phoneNumber: `***-***-${patient.phoneNumber.slice(-4)}`, dateOfBirth: "****-**-**" };
}

function toPublicUser({ password: _password, ...user }: StoredUser): User {
  return user;
}

/**
 * In-memory stand-in for the backend, for offline UI work and tests. It follows the same role
 * rules and status changes the real API enforces. Every createMockApi() starts from fresh data.
 */
export function createMockApi(options: { latencyMs?: number } = {}): ApiClient {
  const state = createSeed();
  const failedLogins: Record<string, number> = {};
  const latencyMs = options.latencyMs ?? 0;

  function respond<T>(compute: () => T): Promise<T> {
    const wait = latencyMs > 0 ? new Promise((resolve) => setTimeout(resolve, latencyMs)) : Promise.resolve();
    // Copy the result so a screen can never change the mock's own data by accident.
    return wait.then(() => structuredClone(compute()));
  }

  function nextId(prefix: string): string {
    state.nextId += 1;
    return `${prefix}-${state.nextId}`;
  }

  function currentUser(): StoredUser {
    const token = getAuthToken();
    const user = state.users.find((candidate) => `mock-token-${candidate.id}` === token);
    if (!user || !user.isActive) throw new ApiError(401, "Your session has expired. Sign in again.");
    return user;
  }

  function requireRole(...roles: AppRole[]): StoredUser {
    const user = currentUser();
    if (!roles.includes(user.role)) throw new ApiError(403, "Forbidden");
    return user;
  }

  const requirePlanner = () => requireRole(...CAMPAIGN_PLANNERS);
  const requireSupervisor = () => requireRole(...WORKLIST_SUPERVISORS);

  function audit(userEmail: string, action: string, resource: string, details: string): void {
    state.audit.unshift({ id: nextId("l"), at: new Date().toISOString(), userEmail, action, resource, details });
  }

  function find<T extends { id: string }>(rows: T[], rowId: string, what: string): T {
    const found = rows.find((candidate) => candidate.id === rowId);
    if (!found) throw new ApiError(404, `${what} not found.`);
    return found;
  }

  const findUser = (userId: string) => find(state.users, userId, "User");
  const findCampaign = (campaignId: string) => find(state.campaigns, campaignId, "Campaign");
  const findWorklistItem = (itemId: string) => find(state.worklist, itemId, "Worklist item");

  function moveCampaign(campaignId: string, target: CampaignStatus, user: StoredUser): Campaign {
    const existing = findCampaign(campaignId);
    if (NEXT_STATUS[existing.status] !== target) {
      throw new ApiError(409, `Cannot move from ${existing.status} to ${target}`);
    }
    existing.status = target;
    if (target === "submitted") existing.sendBackReason = null;
    if (target === "approved") existing.approvedBy = user.name;
    audit(user.email, `campaign.${target === "submitted" ? "submit" : target === "approved" ? "approve" : target === "running" ? "start" : "complete"}`, `campaign ${existing.id}`, existing.name);
    return existing;
  }

  function checkSchedule(input: CampaignInput): void {
    // As the backend: one care gap per campaign.
    if (new Set(input.careGapCodes).size > 1) {
      throw new ApiError(422, "A campaign closes one care gap; create one campaign per care gap");
    }
    if (input.endDate < input.startDate) throw new ApiError(422, "End date is before the start date");
    if (input.callingWindowEnd <= input.callingWindowStart) {
      throw new ApiError(422, "The calling window must end after it starts");
    }
  }

  /** As the backend: patients in other active campaigns for these care gaps, by MRN. */
  function enrolledElsewhere(codes: string[], campaignId?: string): Map<string, string> {
    const enrolled = new Map<string, string>();
    for (const other of state.campaigns) {
      if (other.id === campaignId || !["submitted", "approved", "running"].includes(other.status)) continue;
      if (!other.careGapCodes.some((code) => codes.includes(code))) continue;
      for (const member of state.members[other.id] ?? []) {
        if (member.status === "eligible" && member.workflowStatus !== "closed") enrolled.set(member.patientToken, other.name);
      }
    }
    return enrolled;
  }

  /** As the backend: who has an open gap of these codes, who may be ticked, and why not. */
  function eligibilityFor(codes: string[], campaignId?: string): EligiblePatient[] {
    const wanted = new Set(codes);
    const enrolled = enrolledElsewhere(codes, campaignId);
    const members = new Set(
      (campaignId ? (state.members[campaignId] ?? []) : [])
        .filter((member) => member.status === "eligible")
        .map((member) => member.patientToken),
    );
    return state.patients
      .filter((patient) =>
        state.careGaps.some((gap) => gap.patientToken === patient.id && wanted.has(gap.code) && gap.status !== "closed"),
      )
      .map((patient) => {
        const reason = patient.contactPreference !== "voice" ? `contact_preference_${patient.contactPreference}` : null;
        return {
          patientToken: patient.id,
          fullName: patient.fullName,
          hospital: patient.hospital,
          eligible: reason === null,
          exclusionReason: reason,
          selectable: reason === null && !enrolled.has(patient.id),
          enrolledIn: enrolled.get(patient.id) ?? null,
          isMember: members.has(patient.id),
        };
      });
  }

  /**
   * The draft's member list, built again from its care gap (on create, edit or rebuild). With
   * `selected`, only those eligible patients are called (each checked again); excluded patients
   * stay listed with their reason, as the backend does.
   */
  function rebuildMembers(campaign: Campaign, user: StoredUser, selected?: string[]): CampaignSaved {
    const rows = eligibilityFor(campaign.careGapCodes, campaign.id);
    const chosen = selected ? new Set(selected) : null;
    const rejected: RejectedPatient[] = [];
    for (const patientToken of selected ?? []) {
      const row = rows.find((candidate) => candidate.patientToken === patientToken);
      if (!row) rejected.push({ patientToken, reason: "no_open_care_gap" });
      else if (!row.eligible) rejected.push({ patientToken, reason: row.exclusionReason ?? "not_eligible" });
      else if (!row.selectable) rejected.push({ patientToken, reason: "already_enrolled" });
    }
    const members = rows
      .filter((row) => !row.eligible || !chosen || (chosen.has(row.patientToken) && row.selectable))
      .map((row, index) => ({
        id: `${campaign.id}-m${index + 1}`,
        patientToken: row.patientToken,
        status: row.eligible ? ("eligible" as const) : ("excluded" as const),
        exclusionReason: row.exclusionReason,
        memberStatus: row.exclusionReason ?? "not_contacted",
        workflowStatus: "open" as const,
      }));
    const eligible = members.filter((member) => member.status === "eligible").length;
    if (chosen && eligible === 0) {
      throw new ApiError(422, "None of the selected patients can be called for this campaign. Select at least one eligible patient.");
    }
    state.members[campaign.id] = members;
    audit(user.email, "campaign.build_members", `campaign ${campaign.id}`, `${eligible} eligible`);
    return { campaign, selectedCount: chosen ? eligible : 0, rejected };
  }

  /** Room for more patients: free slots in the campaign's days that its waiting patients do not need. */
  function remainingCapacity(campaign: Campaign): number {
    if (campaign.status === "completed") return 0;
    const free = freeSlots(campaign.startDate, campaign.endDate).filter((slot) =>
      campaign.careGapCodes.some((code) => GAP_SERVICE[code] === slot.service),
    ).length;
    const waiting = (state.members[campaign.id] ?? []).filter(
      (member) =>
        member.status === "eligible" &&
        member.workflowStatus !== "closed" &&
        state.careGaps.some(
          (gap) => gap.patientToken === member.patientToken && campaign.careGapCodes.includes(gap.code) && gap.status === "open",
        ),
    ).length;
    return Math.max(0, free - waiting);
  }

  /** The scripted agent's conversation for this campaign and patient (see mockCall.ts). */
  function mockCall(campaignId: string, patientToken: string, lines: string[]) {
    const found = findCampaign(campaignId);
    if (found.status !== "running") throw new ApiError(409, "Choose a running campaign");
    const member = (state.members[campaignId] ?? []).find((row) => row.patientToken === patientToken && row.status === "eligible");
    if (!member) throw new ApiError(404, "This patient is not eligible in this campaign");
    const patient = find(state.patients, patientToken, "Patient");
    const code = found.careGapCodes[0] ?? "";
    const label = MOCK_OPTIONS.careGapTypes.find((type) => type.code === code)?.label ?? code;
    const today = new Date().toISOString().slice(0, 10);
    const slots = freeSlots(today, found.endDate).filter((slot) => slot.service === GAP_SERVICE[code]);
    return runMockCall(patient, label, slots, lines);
  }

  function temporaryPassword(): string {
    return `Temp-${nextId("pw").replace("pw-", "")}-Aa1`;
  }

  function memberById(memberId: string) {
    for (const [campaignId, members] of Object.entries(state.members)) {
      const member = members.find((candidate) => candidate.id === memberId);
      if (member) return { campaignId, member };
    }
    throw new ApiError(404, "Campaign member not found.");
  }

  /** Free slots, soonest first; optionally only between two dates (YYYY-MM-DD, inclusive). */
  function freeSlots(fromDate?: string, toDate?: string): Slot[] {
    return state.slots
      .filter((slot) => slot.status === "available")
      .filter((slot) => (!fromDate || slot.date >= fromDate) && (!toDate || slot.date <= toDate))
      .sort((a, b) => `${a.date}${a.startTime}`.localeCompare(`${b.date}${b.startTime}`));
  }

  function permissionsView(user: StoredUser): UserPermissions {
    const defaults = [...ROLE_DEFAULT_PERMISSIONS[user.role]];
    return {
      userId: user.id,
      role: user.role,
      permissions: user.role === "admin" ? defaults : (user.permissions ?? defaults),
      roleDefaults: defaults,
      isCustom: user.role !== "admin" && user.permissions !== undefined,
      editable: user.role !== "admin",
      catalog: [...PERMISSION_CATALOG],
    };
  }

  function historyFor(patientToken: string): CallAttempt[] {
    return state.attempts
      .filter((attempt) => memberById(attempt.memberId).member.patientToken === patientToken)
      .map((attempt) => {
        const { campaignId } = memberById(attempt.memberId);
        const talk = state.conversations.find((candidate) => candidate.id === attempt.conversationId);
        const primary = talk?.findings.find((finding) => finding.isPrimary);
        return {
          id: attempt.id,
          attemptedAt: attempt.attemptedAt,
          campaignName: findCampaign(campaignId).name,
          callResult: attempt.callResult,
          outcome: talk?.outcome ?? "unreachable",
          outcomeLabel: primary?.label ?? (attempt.callResult === "no_answer" ? "No answer" : "Busy line"),
          verified: talk?.verified ?? false,
          barriers: talk?.findings.filter((f) => f.category === "barrier").map((f) => f.label) ?? [],
          escalations: talk?.findings.filter((f) => f.category === "escalation").map((f) => f.label) ?? [],
          summary: talk?.summary ?? "",
          nextAction: talk?.nextAction ?? "Retry queue",
          conversationId: talk?.id ?? null,
        };
      })
      .sort((a, b) => b.attemptedAt.localeCompare(a.attemptedAt));
  }

  function updateWorklist(itemId: string, change: (item: WorklistItem) => void): WorklistItem {
    const item = findWorklistItem(itemId);
    change(item);
    item.updatedAt = new Date().toISOString();
    return item;
  }

  const api: BaseMockApi = {
    login: (email, password) =>
      respond(() => {
        const key = email.trim().toLowerCase();
        if ((failedLogins[key] ?? 0) >= MAX_FAILED_LOGINS) {
          throw new ApiError(429, "Too many failed attempts. Try again later.");
        }
        const user = state.users.find((candidate) => candidate.email === key);
        if (!user || user.password !== password) {
          failedLogins[key] = (failedLogins[key] ?? 0) + 1;
          throw new ApiError(401, "Invalid email or password.");
        }
        if (!user.isActive) throw new ApiError(403, "This account is disabled. Contact an administrator.");
        failedLogins[key] = 0;
        audit(user.email, "user.sign_in", `app_user ${user.id}`, "Signed in");
        return { token: `mock-token-${user.id}`, user: toPublicUser(user) };
      }),

    refreshSession: () =>
      respond(() => {
        const user = currentUser(); // refused when not signed in, as the backend
        if (!user.isActive) throw new ApiError(401, "Sign in again");
        return `mock-token-${user.id}`;
      }),

    changePassword: (currentPassword, newPassword) =>
      respond(() => {
        const user = currentUser();
        if (user.password !== currentPassword) throw new ApiError(400, "The current password is not correct.");
        if (newPassword.length < MIN_PASSWORD_LENGTH) {
          throw new ApiError(400, `The new password must be at least ${MIN_PASSWORD_LENGTH} characters.`);
        }
        user.password = newPassword;
        user.mustChangePassword = false;
        audit(user.email, "user.change_password", `app_user ${user.id}`, "Changed own password");
      }),

    listUsers: () =>
      respond(() => {
        requireRole("admin");
        return state.users.map(toPublicUser);
      }),

    createUser: (input) =>
      respond(() => {
        const admin = requireRole("admin");
        const email = input.email.trim().toLowerCase();
        if (state.users.some((candidate) => candidate.email === email)) {
          throw new ApiError(409, "A user with this email already exists.");
        }
        const password = temporaryPassword();
        const user: StoredUser = {
          id: nextId("u"),
          email,
          name: input.name.trim(),
          role: input.role,
          isActive: true,
          mustChangePassword: true,
          password,
        };
        state.users.push(user);
        audit(admin.email, "user.create", `app_user ${user.id}`, `Role ${input.role}`);
        return { user: toPublicUser(user), temporaryPassword: password };
      }),

    changeUserRole: (userId, role) =>
      respond(() => {
        const admin = requireRole("admin");
        const user = findUser(userId);
        if (user.id === admin.id) throw new ApiError(400, "You cannot change your own role.");
        user.role = role;
        audit(admin.email, "user.update", `app_user ${user.id}`, `Set ${user.email} to ${role}`);
        return toPublicUser(user);
      }),

    resetUserPassword: (userId) =>
      respond(() => {
        const admin = requireRole("admin");
        const user = findUser(userId);
        user.password = temporaryPassword();
        user.mustChangePassword = true;
        audit(admin.email, "user.reset_password", `app_user ${user.id}`, `Reset password for ${user.email}`);
        return { temporaryPassword: user.password };
      }),

    setUserActive: (userId, isActive) =>
      respond(() => {
        const admin = requireRole("admin");
        const user = findUser(userId);
        if (user.id === admin.id) throw new ApiError(400, "You cannot disable your own account.");
        user.isActive = isActive;
        audit(admin.email, isActive ? "user.enable" : "user.disable", `app_user ${user.id}`, user.email);
        return toPublicUser(user);
      }),

    getUserPermissions: (userId) =>
      respond(() => {
        requireRole("admin");
        return permissionsView(findUser(userId));
      }),

    setUserPermissions: (userId, permissions) =>
      respond(() => {
        const admin = requireRole("admin");
        const user = findUser(userId);
        if (user.role === "admin") throw new ApiError(409, "Admins always have every permission");
        const known = new Set(PERMISSION_CATALOG.map((p) => p.key));
        const unknown = (permissions ?? []).filter((key) => !known.has(key));
        if (unknown.length > 0) throw new ApiError(422, `Unknown permission: ${unknown.join(", ")}`);
        user.permissions = permissions === null ? undefined : [...new Set(permissions)].sort();
        audit(admin.email, "user.permissions", `app_user ${user.id}`, permissions === null ? "Role defaults" : "Custom");
        return permissionsView(user);
      }),

    getCampaignOptions: () =>
      respond(() => {
        currentUser();
        return MOCK_OPTIONS;
      }),

    getCampaignDefaults: () =>
      respond(() => {
        requirePlanner();
        return { ...state.settings };
      }),

    listCampaigns: () =>
      respond(() => {
        currentUser();
        return state.campaigns;
      }),

    getCampaign: (campaignId) =>
      respond(() => {
        currentUser();
        return findCampaign(campaignId);
      }),

    createCampaign: (input: CampaignInput) =>
      respond(() => {
        const user = requirePlanner();
        checkSchedule(input);
        // As the backend: at least one selected patient, each checked again.
        if (!input.patientIds?.length) {
          throw new ApiError(422, "Select at least one eligible patient before creating the campaign.");
        }
        const { patientIds, ...fields } = input;
        const created: Campaign = {
          ...fields,
          id: nextId("c"),
          status: "draft",
          sendBackReason: null,
          createdBy: user.name,
          approvedBy: null,
        };
        created.description = (input.description ?? "").trim();
        const saved = rebuildMembers(created, user, patientIds); // throws before saving anything
        state.campaigns.push(created);
        audit(user.email, "campaign.create", `campaign ${created.id}`, created.name);
        return saved;
      }),

    previewEligiblePatients: (careGapCode, campaignId) =>
      respond(() => {
        requirePlanner();
        return eligibilityFor([careGapCode], campaignId);
      }),

    approveAndStartCampaign: (campaignId) =>
      respond(() => {
        const user = requireRole("admin");
        const existing = findCampaign(campaignId);
        if (!["draft", "submitted", "approved"].includes(existing.status)) {
          throw new ApiError(409, `Only a draft campaign can be approved, not ${existing.status}`);
        }
        if (!(state.members[campaignId] ?? []).some((member) => member.status === "eligible")) {
          throw new ApiError(409, "Nobody is eligible to call for this campaign's care gap");
        }
        existing.status = "running";
        existing.approvedBy = user.name;
        existing.sendBackReason = null;
        audit(user.email, "campaign.approve", `campaign ${existing.id}`, existing.name);
        audit(user.email, "campaign.start", `campaign ${existing.id}`, existing.name);
        return existing;
      }),

    rejectCampaign: (campaignId, reason) =>
      respond(() => {
        const user = requireRole("admin");
        const existing = findCampaign(campaignId);
        if (!["draft", "submitted", "approved"].includes(existing.status)) {
          throw new ApiError(409, `Only a draft campaign can be rejected, not ${existing.status}`);
        }
        if (!reason.trim()) throw new ApiError(422, "Say why the campaign is rejected");
        existing.status = "draft";
        existing.sendBackReason = reason.trim();
        audit(user.email, "campaign.reject", `campaign ${existing.id}`, reason.trim());
        return existing;
      }),

    updateCampaign: (campaignId, input) =>
      respond(() => {
        const user = requirePlanner();
        const existing = findCampaign(campaignId);
        if (existing.status !== "draft") throw new ApiError(409, "Only a draft campaign can be edited");
        checkSchedule(input);
        const { patientIds, ...fields } = input;
        const gapChanged = fields.careGapCodes.join() !== existing.careGapCodes.join();
        if (patientIds === undefined && gapChanged) {
          throw new ApiError(422, "The care gap changed: select the eligible patients for the new care gap.");
        }
        const kept = (state.members[campaignId] ?? [])
          .filter((member) => member.status === "eligible")
          .map((member) => member.patientToken);
        Object.assign(existing, fields, { description: (input.description ?? "").trim() });
        existing.sendBackReason = null; // edited since the Admin rejected it
        audit(user.email, "campaign.update", `campaign ${existing.id}`, existing.name);
        // As the backend: the list always matches the care gap and keeps the selection.
        return rebuildMembers(existing, user, patientIds ?? kept);
      }),

    submitCampaign: (campaignId) =>
      respond(() => {
        const user = requirePlanner();
        if (!(state.members[campaignId] ?? []).some((member) => member.status === "eligible")) {
          throw new ApiError(409, "Build the member list first: nobody is eligible to call");
        }
        return moveCampaign(campaignId, "submitted", user);
      }),
    approveCampaign: (campaignId) => respond(() => moveCampaign(campaignId, "approved", requireRole("admin"))),
    startCampaign: (campaignId) =>
      respond(() => {
        const user = requirePlanner();
        if (!(state.members[campaignId] ?? []).some((member) => member.status === "eligible")) {
          throw new ApiError(409, "Build the member list first: nobody is eligible to call");
        }
        return moveCampaign(campaignId, "running", user);
      }),
    completeCampaign: (campaignId) => respond(() => moveCampaign(campaignId, "completed", requirePlanner())),

    reopenCampaign: (campaignId, reason) =>
      respond(() => {
        const user = requireRole("admin");
        const existing = findCampaign(campaignId);
        if (existing.status !== "completed") throw new ApiError(409, "Only a completed campaign can be reopened");
        if (!reason.trim()) throw new ApiError(422, "Say why the campaign is being reopened");
        if (existing.endDate < new Date().toISOString().slice(0, 10)) {
          throw new ApiError(409, "This campaign's dates have ended; create a new campaign instead");
        }
        existing.status = "running";
        audit(user.email, "campaign.reopen", `campaign ${existing.id}`, reason.trim());
        return existing;
      }),

    sendBackCampaign: (campaignId, reason) =>
      respond(() => {
        const user = requireRole("admin");
        const existing = findCampaign(campaignId);
        if (existing.status !== "submitted") throw new ApiError(409, "Only a submitted campaign can be sent back");
        if (!reason.trim()) throw new ApiError(422, "Say why the campaign is being sent back");
        existing.status = "draft";
        existing.sendBackReason = reason.trim();
        audit(user.email, "campaign.send_back", `campaign ${existing.id}`, reason.trim());
        return existing;
      }),

    buildCampaignMembers: (campaignId) =>
      respond(() => {
        const user = requirePlanner();
        const existing = findCampaign(campaignId);
        if (existing.status !== "draft") {
          throw new ApiError(409, "The member list is fixed once the campaign is submitted");
        }
        rebuildMembers(existing, user);
        const members = state.members[campaignId] ?? [];
        const eligible = members.filter((member) => member.status === "eligible").length;
        return { eligible, excluded: members.length - eligible } satisfies BuildMembersResult;
      }),

    runCampaignBatch: (campaignId) =>
      respond((): RunBatchResult => {
        requirePlanner();
        const existing = findCampaign(campaignId);
        if (existing.status !== "running") return { queued: 0, processed: 0, skipped: { campaign_not_running: 1 } };
        const open = (state.members[campaignId] ?? []).filter(
          (member) => member.status === "eligible" && member.workflowStatus === "open",
        );
        const queued = Math.min(open.length, existing.dailyCallLimit);
        return { queued, processed: queued, skipped: {} };
      }),

    listCampaignMembers: (campaignId) =>
      respond(() => {
        currentUser();
        findCampaign(campaignId);
        return state.members[campaignId] ?? [];
      }),

    setMemberWorkflow: (memberId, status) =>
      respond(() => {
        const user = requirePlanner();
        const { member } = memberById(memberId);
        member.workflowStatus = status;
        audit(user.email, "campaign_member.update", `campaign_member ${memberId}`, status);
        return member;
      }),

    // Same rules as the backend, except that the mock does not hold slots for other campaigns.
    getCampaignCapacity: (campaignId) =>
      respond(() => {
        currentUser();
        const found = findCampaign(campaignId);
        const eligible = (state.members[campaignId] ?? []).filter((member) => member.status === "eligible");
        const needing = new Map<string, string[]>(
          found.careGapCodes.map((code) => [GAP_SERVICE[code] ?? "primary_care", []]),
        );
        for (const member of eligible) {
          if (member.workflowStatus === "closed") continue;
          const gap = state.careGaps
            .filter((row) => row.patientToken === member.patientToken && row.status === "open")
            .filter((row) => found.careGapCodes.includes(row.code))
            .sort((a, b) => a.code.localeCompare(b.code))[0];
          if (gap) needing.get(GAP_SERVICE[gap.code] ?? "primary_care")?.push(member.id);
        }
        const needingVisit = [...needing.values()].reduce((sum, ids) => sum + ids.length, 0);
        if (found.status === "completed") {
          return {
            canSchedule: false,
            eligible: eligible.length,
            needingVisit,
            availableSlots: 0,
            schedulable: 0,
            remaining: 0,
            remainingCapacity: 0,
            totalSlots: 0,
            bookedSlots: 0,
            reservedSlots: 0,
            services: [],
            schedulableMemberIds: [],
            unscheduledMemberIds: [],
          };
        }
        const services = [...needing.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([service, ids]) => {
          const free = freeSlots(found.startDate, found.endDate).filter((slot) => slot.service === service).length;
          const schedulable = Math.min(ids.length, free);
          return {
            row: {
              service,
              label: SERVICE_LABELS[service] ?? service,
              needing: ids.length,
              freeSlots: free,
              neededByOtherCampaigns: 0,
              available: free,
              schedulable,
              shortfall: ids.length - schedulable,
            },
            schedulableIds: ids.slice(0, schedulable),
            unscheduledIds: ids.slice(schedulable),
          };
        });
        const rows = services.map(({ row }) => row);
        const inDays = state.slots.filter(
          (slot) =>
            slot.date >= found.startDate &&
            slot.date <= found.endDate &&
            found.careGapCodes.some((code) => GAP_SERVICE[code] === slot.service),
        );
        return {
          canSchedule: true,
          eligible: eligible.length,
          needingVisit,
          availableSlots: rows.reduce((sum, row) => sum + row.available, 0),
          schedulable: rows.reduce((sum, row) => sum + row.schedulable, 0),
          remaining: rows.reduce((sum, row) => sum + row.shortfall, 0),
          remainingCapacity: remainingCapacity(found),
          totalSlots: inDays.length,
          bookedSlots: inDays.filter((slot) => slot.status === "booked").length,
          reservedSlots: inDays.filter((slot) => slot.status === "reserved").length,
          services: rows,
          schedulableMemberIds: services.flatMap(({ schedulableIds }) => schedulableIds),
          unscheduledMemberIds: services.flatMap(({ unscheduledIds }) => unscheduledIds),
        };
      }),

    addCampaignSlots: (campaignId, service, count) =>
      respond(() => {
        const admin = requireRole("admin");
        const found = findCampaign(campaignId);
        const clinic = CLINIC_FOR_SERVICE[service];
        if (!clinic) throw new ApiError(422, "There is no such service");
        if (found.status === "completed") throw new ApiError(409, "The campaign has no days left to schedule");
        for (let index = 0; index < count; index += 1) {
          state.slots.push({
            id: nextId("s"),
            date: found.endDate,
            startTime: `${String(8 + (index % 9)).padStart(2, "0")}:30`,
            endTime: `${String(9 + (index % 9)).padStart(2, "0")}:00`,
            service,
            serviceLabel: SERVICE_LABELS[service] ?? null,
            status: "available",
          });
        }
        audit(admin.email, "slots.add", `campaign ${campaignId}`, `${count} ${service} slots added`);
        return count;
      }),

    listCampaignCandidates: (campaignId) =>
      respond(() => {
        requirePlanner();
        const found = findCampaign(campaignId);
        return eligibilityFor(found.careGapCodes, campaignId);
      }),

    setCampaignSelection: (campaignId, patientIds) =>
      respond((): CampaignSaved => {
        const admin = requireRole("admin");
        const found = findCampaign(campaignId);
        if (!["draft", "submitted", "approved"].includes(found.status)) {
          throw new ApiError(
            409,
            "The member list is fixed once the campaign is calling; remove or add patients one by one instead",
          );
        }
        if (patientIds.length === 0) throw new ApiError(422, "Select at least one eligible patient before creating the campaign.");
        return rebuildMembers(found, admin, patientIds);
      }),

    removeCampaignPatients: (campaignId, patientIds) =>
      respond(() => {
        const admin = requireRole("admin");
        const found = findCampaign(campaignId);
        if (found.status === "completed") throw new ApiError(409, "A completed campaign cannot be changed");
        const members = state.members[campaignId] ?? [];
        const eligible = members.filter((member) => member.status === "eligible");
        const leaving = eligible.filter((member) => patientIds.includes(member.patientToken));
        if (leaving.length !== new Set(patientIds).size) throw new ApiError(422, "Not every patient is in this campaign");
        if (eligible.length - leaving.length < 1) {
          throw new ApiError(422, "A campaign must keep at least one patient. Complete the campaign instead.");
        }
        for (const member of leaving) {
          member.status = "excluded";
          member.exclusionReason = "removed_by_admin";
          member.memberStatus = "removed_by_admin";
          member.workflowStatus = "closed";
        }
        audit(admin.email, "campaign.remove_members", `campaign ${campaignId}`, `removed=${leaving.length}`);
        return leaving.length;
      }),

    addCampaignPatients: (campaignId, patientIds) =>
      respond((): AddPatientsResult => {
        const user = requireRole("admin");
        const found = findCampaign(campaignId);
        if (found.status === "completed") throw new ApiError(409, "A completed campaign takes no more patients");
        if (patientIds.length === 0) throw new ApiError(422, "Select at least one patient to add.");
        // As the backend: the capacity is checked again now, never taken from the screen.
        const room = remainingCapacity(found);
        if (room <= 0) {
          throw new ApiError(
            409,
            "Additional patients cannot be added because no appointment slots are currently available for this care gap and campaign period.",
          );
        }
        const rows = eligibilityFor(found.careGapCodes, campaignId);
        const rejected: RejectedPatient[] = [];
        const accepted: string[] = [];
        for (const patientToken of patientIds) {
          const row = rows.find((candidate) => candidate.patientToken === patientToken);
          if (!row) rejected.push({ patientToken, reason: "no_open_care_gap" });
          else if (!row.eligible) rejected.push({ patientToken, reason: row.exclusionReason ?? "not_eligible" });
          else if (row.isMember) rejected.push({ patientToken, reason: "already_member" });
          else if (!row.selectable) rejected.push({ patientToken, reason: "already_enrolled" });
          else accepted.push(patientToken);
        }
        if (accepted.length > room) {
          throw new ApiError(
            409,
            `Only ${room} more ${room === 1 ? "patient" : "patients"} can be added: there are not enough free appointment slots for ${accepted.length}.`,
          );
        }
        const members = state.members[campaignId] ?? (state.members[campaignId] = []);
        for (const patientToken of accepted) {
          members.push({
            id: nextId(`${campaignId}-m`),
            patientToken,
            status: "eligible",
            exclusionReason: null,
            memberStatus: "not_contacted",
            workflowStatus: "open",
          });
        }
        audit(user.email, "campaign.add_members", `campaign ${campaignId}`, `added=${accepted.length}`);
        return { added: accepted.length, rejected, remainingCapacity: remainingCapacity(found) };
      }),

    listCallablePatients: (campaignId) =>
      respond(() => {
        requirePlanner();
        const found = findCampaign(campaignId);
        return (state.members[campaignId] ?? [])
          .filter((member) => member.status === "eligible" && member.workflowStatus !== "closed")
          .filter((member) =>
            state.careGaps.some(
              (gap) => gap.patientToken === member.patientToken && found.careGapCodes.includes(gap.code) && gap.status === "open",
            ),
          )
          .map((member) => {
            const patient = find(state.patients, member.patientToken, "Patient");
            return { patientToken: patient.id, fullName: patient.fullName };
          });
      }),

    // Chat runs on these too: Worklist workers chat with their item's patient (Start Chat).
    previewCall: (campaignId, patientToken, lines) =>
      respond(() => {
        requireRole(...CAMPAIGN_PLANNERS, "staff_coordinator", "staff");
        const { bookedSlot: _booked, ...preview } = mockCall(campaignId, patientToken, lines);
        return preview;
      }),

    finishCall: (campaignId, patientToken, lines) =>
      respond(() => {
        const user = requireRole(...CAMPAIGN_PLANNERS, "staff_coordinator", "staff");
        const result = mockCall(campaignId, patientToken, lines);
        const found = findCampaign(campaignId);
        const member = (state.members[campaignId] ?? []).find((row) => row.patientToken === patientToken)!;
        const patient = find(state.patients, patientToken, "Patient");
        const now = new Date().toISOString();
        const id = nextId("cv");
        const outcome = result.outcomeStatus ?? "unreachable";
        // Saved like a phone call the agent made: conversation, booking or callback, audit.
        state.conversations.unshift({
          id,
          patientToken,
          patientName: patient.fullName,
          campaignId,
          campaignName: found.name,
          startedAt: now,
          endedAt: now,
          verified: result.verified,
          outcome: outcome as OutcomeStatus,
          summary: `Outcome: ${outcome}.`,
          nextAction: result.nextAction,
          aiLatencyMs: null,
          promptTokens: null,
          completionTokens: null,
          tokensEstimated: null,
          safetyCheckPassed: true,
          turns: result.turns.map((turn, index) => ({
            id: `${id}-t${index}`,
            sequence: index + 1,
            patientText: turn.speaker === "patient" ? turn.text : null,
            agentText: turn.speaker === "agent" ? turn.text : null,
            safetyFlag: "none",
          })),
          findings: [],
        });
        state.attempts.push({ id: nextId("a"), memberId: member.id, attemptedAt: now, callResult: "connected", conversationId: id });
        const gap = state.careGaps.find(
          (row) => row.patientToken === patientToken && found.careGapCodes.includes(row.code) && row.status === "open",
        );
        if (result.bookedSlot && gap) {
          const slot = find(state.slots, result.bookedSlot.id, "Slot");
          slot.status = "booked";
          gap.status = "appointment_pending";
          state.appointments.push({
            id: nextId("ap"),
            memberId: member.id,
            careGapId: gap.id,
            patientToken,
            patientName: patient.fullName,
            campaignId,
            campaignName: found.name,
            careGapCode: gap.code,
            start: new Date(`${slot.date}T${slot.startTime}:00`).toISOString(),
            visitMode: "in_person",
            status: "booked",
            confirmationId: `CONF-${state.nextId}`,
            slotId: slot.id,
            bookedInConversationId: id,
            reminderSentAt: null,
            reminderChannel: null,
          });
        }
        if (outcome === "callback_requested") {
          // As the backend: a callback item, assigned by the system (a general callback goes to Staff).
          const staff = state.users.find((row) => row.isActive && row.role === "staff" && !row.mustChangePassword);
          const reason = result.nextAction || "Call back at a better time";
          const concern = concernOf("callback", reason);
          const itemId = nextId("w");
          state.worklist.push({
            id: itemId,
            type: "callback",
            status: staff ? "assigned" : "unassigned",
            memberId: member.id,
            patientToken,
            patientName: patient.fullName,
            hospital: patient.hospital,
            campaignName: found.name,
            reason,
            updatedAt: now,
            callbackAt: null,
            assignedTo: staff?.name ?? null,
            assignedToId: staff?.id ?? null,
            resolvedBy: null,
            resolutionNotes: null,
            sourceConversationId: id,
            careGapCode: gap?.code ?? null,
            suggestedSlot: null,
            assignedRole: staff ? "staff" : "staff_coordinator",
            assignmentSource: "automatic",
            assignedAt: now,
            concern,
            concernLabel: CONCERN_LABELS[concern] ?? null,
            reference: `WL-${itemId.toUpperCase()}`,
          });
        }
        audit(user.email, "patient_call.finish", `conversation ${id}`, outcome);
        return { conversationId: id, outcomeStatus: outcome, summary: `Outcome: ${outcome}.` };
      }),

    getAgentCalendar: (weekStart) =>
      respond((): AgentCalendar => {
        currentUser();
        // As the backend: Mon–Fri, hourly calling slots inside the Settings window; an hour is
        // used by the calls placed in it and the open callbacks booked into it.
        const { callingWindowStart, callingWindowEnd, agentCallsPerHour } = state.settings;
        const [startHour = 0, startMinute = 0] = callingWindowStart.split(":").map(Number);
        const first = startHour + (startMinute ? 1 : 0);
        const hours = Array.from({ length: 24 - first }, (_, i) => first + i).filter(
          (hour) => `${String(hour).padStart(2, "0")}:00` < callingWindowEnd,
        );
        const start = new Date(`${weekStart}T00:00:00`);
        start.setDate(start.getDate() - ((start.getDay() + 6) % 7)); // back to Monday
        const key = (when: Date) => `${localDay(when)} ${when.getHours()}`;
        const calls = new Map<string, number>();
        for (const attempt of state.attempts) {
          const k = key(new Date(attempt.attemptedAt));
          calls.set(k, (calls.get(k) ?? 0) + 1);
        }
        const callbacks = state.worklist.filter((row) => row.type === "callback" && row.status !== "resolved" && row.callbackAt);
        const days = Array.from({ length: 5 }, (_, offset) => {
          const day = new Date(start);
          day.setDate(start.getDate() + offset);
          const date = localDay(day);
          return {
            date,
            hours: hours.map((hour) => {
              const booked = callbacks
                .filter((row) => key(new Date(row.callbackAt!)) === `${date} ${hour}`)
                .map((row) => ({
                  itemId: row.id,
                  patientToken: row.patientToken,
                  patientName: row.patientName,
                  reason: row.reason,
                  at: row.callbackAt!,
                }));
              const placed = calls.get(`${date} ${hour}`) ?? 0;
              const used = placed + booked.length;
              return { hour, calls: placed, callbacks: booked, used, free: Math.max(0, agentCallsPerHour - used) };
            }),
          };
        });
        return { callsPerHour: agentCallsPerHour, hours, days };
      }),

    getCallSchedule: (filters) =>
      respond((): ScheduledCall[] => {
        currentUser();
        // As the backend: callbacks with their times, calls already placed, and the next run
        // that reaches each running campaign's patients not yet called.
        const from = new Date(`${filters.fromDate}T00:00:00`).getTime();
        const to = new Date(`${filters.toDate}T23:59:59.999`).getTime();
        const now = Date.now();
        const inRange = (at: string) => new Date(at).getTime() >= from && new Date(at).getTime() <= to;
        const who = (memberId: string) => {
          const { campaignId, member } = memberById(memberId);
          const campaign = findCampaign(campaignId);
          return {
            memberId,
            patientToken: member.patientToken,
            patientName: patientDetails(member.patientToken).name,
            campaignId,
            campaignName: campaign.name,
          };
        };
        const rows: ScheduledCall[] = [];
        for (const item of state.worklist) {
          if (item.type !== "callback" || !item.callbackAt || !inRange(item.callbackAt)) continue;
          const at = new Date(item.callbackAt).getTime();
          const status =
            item.status === "resolved"
              ? (item.resolutionNotes ?? "").startsWith("The voice agent called back")
                ? "completed"
                : "cancelled"
              : now < at
                ? "scheduled"
                : now < at + 3_600_000
                  ? "ready"
                  : "missed";
          rows.push({
            ...who(item.memberId),
            scheduledAt: item.callbackAt,
            callType: "scheduled_callback",
            status,
            worklistItemId: item.id,
            conversationId: null,
            reason: item.reason,
          });
        }
        for (const attempt of state.attempts) {
          if (!inRange(attempt.attemptedAt)) continue;
          const earlier = state.attempts.some(
            (other) => other.memberId === attempt.memberId && other.attemptedAt < attempt.attemptedAt,
          );
          rows.push({
            ...who(attempt.memberId),
            scheduledAt: attempt.attemptedAt,
            callType: earlier ? "follow_up_call" : "initial_outreach",
            status: "completed",
            worklistItemId: null,
            conversationId: attempt.conversationId,
            reason: null,
          });
        }
        // As the backend: each planned call takes the agent's next free 10-minute slot.
        const nextRun = new Date();
        nextRun.setHours(nextRun.getHours() + 1, 0, 0, 0);
        const taken = new Set(rows.map((row) => Math.floor(new Date(row.scheduledAt).getTime() / 600_000)));
        if (nextRun.getTime() <= to) {
          for (const campaign of state.campaigns.filter((row) => row.status === "running")) {
            for (const member of state.members[campaign.id] ?? []) {
              if (member.status !== "eligible" || member.workflowStatus !== "open") continue;
              if (state.attempts.some((attempt) => attempt.memberId === member.id)) continue;
              if (state.worklist.some((item) => item.memberId === member.id && item.type === "callback" && item.status !== "resolved")) continue;
              while (taken.has(Math.floor(nextRun.getTime() / 600_000))) nextRun.setMinutes(nextRun.getMinutes() + 10);
              if (nextRun.getTime() > to) break;
              taken.add(Math.floor(nextRun.getTime() / 600_000));
              rows.push({
                ...who(member.id),
                scheduledAt: nextRun.toISOString(),
                callType: "initial_outreach",
                status: "scheduled",
                worklistItemId: null,
                conversationId: null,
                reason: null,
              });
            }
          }
        }
        return rows
          .filter((row) => !filters.campaignId || row.campaignId === filters.campaignId)
          .filter((row) => !filters.status || row.status === filters.status)
          .sort((a, b) => a.scheduledAt.localeCompare(b.scheduledAt));
      }),

    getAgentDay: async (day) => {
      // As the backend: the calling window in 10-minute slots, each free or with its call.
      const calls = await api.getCallSchedule({ fromDate: day, toDate: day });
      const { callingWindowStart, callingWindowEnd } = state.settings;
      const [startHour = 8, startMinute = 0] = callingWindowStart.split(":").map(Number);
      const slots = [];
      const moment = new Date(`${day}T00:00:00`);
      moment.setHours(startHour, startMinute - (startMinute % 10), 0, 0);
      const weekday = moment.getDay();
      while (weekday >= 1 && weekday <= 5 && moment.toTimeString().slice(0, 5) < callingWindowEnd) {
        const start = moment.getTime();
        const inSlot = calls.filter((call) => {
          const at = new Date(call.scheduledAt).getTime();
          return at >= start && at < start + 10 * 60_000;
        });
        slots.push({ startsAt: moment.toISOString(), free: inSlot.length === 0, calls: inSlot });
        moment.setMinutes(moment.getMinutes() + 10);
      }
      return { day, slotMinutes: 10, slots };
    },

    countFreeSlots: (fromDate, toDate, careGapCodes) =>
      respond(() => {
        currentUser();
        const services = new Set(careGapCodes.map((code) => GAP_SERVICE[code]));
        const free = freeSlots(fromDate, toDate).filter((slot) => services.size === 0 || services.has(slot.service)).length;
        if (services.size === 0) return { freeSlots: free, neededByOtherCampaigns: 0, available: free };
        // As the backend: running or approved campaigns in the same days keep the slots they need.
        let needed = 0;
        for (const other of state.campaigns) {
          if (!["running", "approved"].includes(other.status)) continue;
          if (other.endDate < fromDate || other.startDate > toDate) continue;
          const otherServices = new Set(other.careGapCodes.map((code) => GAP_SERVICE[code]));
          if (![...services].some((service) => otherServices.has(service))) continue;
          needed += (state.members[other.id] ?? []).filter(
            (member) =>
              member.status === "eligible" &&
              state.careGaps.some(
                (gap) => gap.patientToken === member.patientToken && other.careGapCodes.includes(gap.code) && gap.status === "open",
              ),
          ).length;
        }
        const neededByOtherCampaigns = Math.min(free, needed);
        return { freeSlots: free, neededByOtherCampaigns, available: free - neededByOtherCampaigns };
      }),

    listPatients: (filters) =>
      respond(() => {
        const user = currentUser();
        const term = filters.search?.trim().toLowerCase();
        const page = filters.page ?? 1;
        // By MRN only, like the backend.
        const matches = state.patients.filter((patient) => !term || patient.id.toLowerCase().includes(term));
        const masked = matches.map((patient) => maskFor(user, patient));
        return {
          items: masked.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
          total: matches.length,
          page,
          pageSize: PAGE_SIZE,
        };
      }),

    getPatient: (patientToken) =>
      respond(() => maskFor(currentUser(), find(state.patients, patientToken, "Patient"))),

    listPatientCampaigns: (patientToken) =>
      respond(() => {
        currentUser();
        return state.campaigns.flatMap((found) => {
          const member = (state.members[found.id] ?? []).find((row) => row.patientToken === patientToken);
          if (!member) return [];
          return [
            {
              campaignId: found.id,
              campaignName: found.name,
              campaignStatus: found.status,
              eligibilityStatus: member.status,
              workflowStatus: member.workflowStatus,
            },
          ];
        });
      }),

    listCareGaps: (patientToken) =>
      respond(() => {
        currentUser();
        return state.careGaps.filter((gap) => gap.patientToken === patientToken);
      }),

    setCareGapStatus: (careGapId, status) =>
      respond(() => {
        const user = requireSupervisor();
        const gap = find(state.careGaps, careGapId, "Care gap");
        gap.status = status;
        audit(user.email, "care_gap.update", `patient_care_gap ${careGapId}`, status);
        return gap;
      }),

    getCallHistory: (patientToken) =>
      respond(() => {
        currentUser();
        return historyFor(patientToken);
      }),

    listConversations: (filters) =>
      respond(() => {
        currentUser();
        const page = filters.page ?? 1;
        const rows = state.conversations
          .filter((row) => !filters.campaignId || row.campaignId === filters.campaignId)
          .filter((row) => !filters.patientToken || row.patientToken === filters.patientToken)
          .map(({ turns: _turns, findings: _findings, ...summary }) => summary);
        return { items: rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE), total: rows.length, page, pageSize: PAGE_SIZE };
      }),

    getConversation: (conversationId) =>
      respond(() => {
        currentUser();
        return find(state.conversations, conversationId, "Conversation");
      }),

    listWorklist: (filters) =>
      respond(() => {
        const user = currentUser();
        // Like the backend: Staff see only the items assigned to them; each unresolved item is
        // offered the next free slot, one slot each.
        const slots = freeSlots().values();
        return state.worklist
          .filter((item) => user.role !== "staff" || item.assignedToId === user.id)
          .filter((item) => !filters.status || item.status === filters.status)
          .map((item) => {
            const slot = item.status !== "resolved" && item.careGapCode ? slots.next().value : undefined;
            return { ...item, suggestedSlot: slot ? { id: slot.id, start: `${slot.date}T${slot.startTime}:00` } : null };
          });
      }),

    getWorklistItem: (itemId) =>
      respond(() => {
        const user = currentUser();
        const item = findWorklistItem(itemId);
        if (user.role === "staff" && item.assignedToId !== user.id) {
          throw new ApiError(403, "This worklist item is assigned to someone else");
        }
        return item;
      }),

    getWorklistAlerts: () =>
      respond((): WorklistAlerts => {
        requireSupervisor();
        const count = state.worklist.filter((item) => item.status === "unassigned").length;
        const words: Record<number, string> = { 1: "One", 2: "Two", 3: "Three" };
        return {
          unassigned: count,
          message:
            count === 0
              ? null
              : `${words[count] ?? count} Worklist ${count === 1 ? "item" : "items"} could not be assigned because no active authorized user was available.`,
        };
      }),

    startWorklistItem: (itemId) =>
      respond(() => {
        const user = requireRole(...WORKLIST_WORKERS);
        const item = findWorklistItem(itemId);
        if (item.status === "resolved") throw new ApiError(409, "This item is already resolved");
        if (!item.assignedToId) throw new ApiError(409, "Assign this item to someone first");
        if (item.assignedToId !== user.id && !WORKLIST_SUPERVISORS.includes(user.role)) {
          throw new ApiError(403, "This worklist item is assigned to someone else");
        }
        audit(user.email, "worklist.start", `worklist_item ${itemId}`, "");
        return updateWorklist(itemId, (row) => {
          row.status = "in_progress";
        });
      }),

    listWorklistAssignees: () =>
      respond(() => {
        requireSupervisor();
        // As the backend: active users who work the worklist (not the Campaign Coordinator).
        return state.users
          .filter((row) => row.isActive && WORKLIST_WORKERS.includes(row.role))
          .map((row) => ({ id: row.id, name: row.name, role: row.role }))
          .sort((a, b) => a.name.localeCompare(b.name));
      }),

    assignWorklistItem: (itemId, userId) =>
      respond(() => {
        const user = requireSupervisor();
        if (findWorklistItem(itemId).status === "resolved") throw new ApiError(409, "This item is already resolved");
        let assignee: StoredUser | null = null;
        if (userId !== null) {
          assignee = state.users.find((row) => row.id === userId) ?? null;
          if (!assignee || !assignee.isActive || !WORKLIST_WORKERS.includes(assignee.role)) {
            throw new ApiError(422, "This person cannot be given worklist items");
          }
        }
        audit(user.email, "worklist.assign", `worklist_item ${itemId}`, `Assigned to ${assignee?.name ?? "nobody"}`);
        return updateWorklist(itemId, (row) => {
          row.status = assignee ? "assigned" : "unassigned";
          row.assignedTo = assignee?.name ?? null;
          row.assignedToId = assignee?.id ?? null;
          row.assignedRole = assignee?.role ?? row.assignedRole;
          row.assignmentSource = "manual";
          row.assignedAt = new Date().toISOString();
        });
      }),

    setWorklistCallback: (itemId, callbackAt) =>
      respond(() => {
        requireSupervisor();
        if (findWorklistItem(itemId).status === "resolved") throw new ApiError(409, "This item is already resolved.");
        return updateWorklist(itemId, (row) => {
          row.callbackAt = callbackAt;
        });
      }),

    resolveWorklistItem: (itemId, resolutionNotes, resumeCalls = false) =>
      respond(() => {
        const user = requireRole(...WORKLIST_WORKERS);
        const item = findWorklistItem(itemId);
        if (item.status === "resolved") throw new ApiError(409, "This item is already resolved");
        if (item.assignedToId !== user.id && !WORKLIST_SUPERVISORS.includes(user.role)) {
          throw new ApiError(403, "Only the person it is assigned to or a Staff Coordinator can resolve it");
        }
        if (!resolutionNotes.trim()) throw new ApiError(422, "Say how the item was resolved");
        if (resumeCalls) {
          // Same rules as the backend: never a closed patient, never over another open item.
          const { member } = memberById(item.memberId);
          if (member.workflowStatus === "closed") {
            throw new ApiError(409, "This patient said no or is finished, so they are not called again");
          }
          const othersOpen = state.worklist.some(
            (row) => row.memberId === item.memberId && row.id !== item.id && row.status !== "resolved",
          );
          if (othersOpen) throw new ApiError(409, "Another worklist item for this patient is still open; resolve it first");
          if (member.workflowStatus === "paused") member.workflowStatus = "open";
          audit(user.email, "campaign_member.resume", `campaign_member ${member.id}`, "Calls resumed from the worklist");
        }
        audit(user.email, "worklist.resolve", `worklist_item ${itemId}`, "");
        return updateWorklist(itemId, (row) => {
          row.status = "resolved";
          row.resolvedBy = user.name;
          row.resolutionNotes = resolutionNotes.trim();
        });
      }),

    listAppointments: (filters) =>
      respond(() => {
        currentUser();
        return state.appointments
          .filter((row) => !filters.status || row.status === filters.status)
          .filter((row) => !filters.patientToken || row.patientToken === filters.patientToken)
          .filter((row) => !filters.careGapCode || row.careGapCode === filters.careGapCode);
      }),

    setAppointmentStatus: (appointmentId, status) =>
      respond(() => {
        const user = requireSupervisor();
        const appointment = find(state.appointments, appointmentId, "Appointment");
        if (!["pending", "booked"].includes(appointment.status)) {
          throw new ApiError(409, "This appointment can no longer change");
        }
        if ((status === "completed" || status === "no_show") && new Date(appointment.start) > new Date()) {
          throw new ApiError(409, "This visit has not happened yet: mark it attended or missed after its time");
        }
        appointment.status = status;
        if (status === "cancelled") {
          // As the backend: a cancelled visit frees its own slot for others.
          const slot = appointment.slotId
            ? state.slots.find((row) => row.id === appointment.slotId)
            : state.slots.find(
                (row) =>
                  row.status === "booked" &&
                  new Date(`${row.date}T${row.startTime}:00`).toISOString() === appointment.start,
              );
          if (slot) slot.status = "available";
        }
        const gap = state.careGaps.find((row) => row.id === appointment.careGapId);
        if (gap) gap.status = status === "completed" ? "closed" : status === "booked" ? "appointment_pending" : "open";
        audit(user.email, "appointment.update", `appointment ${appointmentId}`, status);
        return appointment;
      }),

    listOpenSlots: (careGapCode) =>
      respond(() => {
        currentUser();
        const service = careGapCode ? GAP_SERVICE[careGapCode] : undefined;
        return state.slots.filter((slot) => slot.status === "available" && (!service || slot.service === service));
      }),

    listSlots: (filters) =>
      respond(() => {
        currentUser();
        const gapService = filters.careGapCode ? GAP_SERVICE[filters.careGapCode] : undefined;
        return state.slots
          .filter((slot) => slot.date >= filters.fromDate && slot.date <= filters.toDate)
          .filter((slot) => !filters.service || slot.service === filters.service)
          .filter((slot) => !gapService || slot.service === gapService)
          .sort((a, b) => `${a.date}${a.startTime}${a.id}`.localeCompare(`${b.date}${b.startTime}${b.id}`))
          .map((slot) => {
            if (slot.status !== "booked") return slot;
            // As the backend: whose visit holds the slot and who booked it (cancelled visits freed it).
            const start = new Date(`${slot.date}T${slot.startTime}:00`).toISOString();
            const visit = state.appointments.find(
              (row) =>
                (row.slotId ? row.slotId === slot.id : row.start === start) && row.status !== "cancelled",
            );
            return visit
              ? {
                  ...slot,
                  patientToken: visit.patientToken,
                  bookedBy: visit.bookedInConversationId ? "voice_agent" : "staff",
                  careGapCode: visit.careGapCode,
                }
              : slot;
          });
      }),

    bookAppointment: (input) =>
      respond(() => {
        const user = requireSupervisor();
        const { campaignId, member } = memberById(input.memberId);
        const gap = find(state.careGaps, input.careGapId, "Care gap");
        if (gap.patientToken !== member.patientToken) throw new ApiError(422, "This care gap is for a different patient");
        if (state.appointments.some((row) => row.careGapId === gap.id && ["pending", "booked"].includes(row.status))) {
          throw new ApiError(409, "This care gap already has an appointment");
        }
        const slot = find(state.slots, input.slotId, "Slot");
        if (slot.status !== "available") throw new ApiError(409, "This slot is no longer available");
        if (slot.service !== GAP_SERVICE[gap.code]) {
          throw new ApiError(422, "This slot is not for this kind of visit; choose a time for this care gap");
        }
        slot.status = "booked";
        gap.status = "appointment_pending";
        const appointment: Appointment = {
          id: nextId("ap"),
          memberId: member.id,
          careGapId: gap.id,
          slotId: slot.id,
          patientToken: member.patientToken,
          patientName: patientDetails(member.patientToken).name,
          campaignId,
          campaignName: findCampaign(campaignId).name,
          careGapCode: gap.code,
          start: new Date(`${slot.date}T${slot.startTime}:00`).toISOString(),
          visitMode: input.visitMode ?? "in_person",
          status: "booked",
          confirmationId: `CONF-${state.nextId}`,
          bookedInConversationId: null,
          reminderSentAt: null,
          reminderChannel: null,
        };
        state.appointments.push(appointment);
        audit(user.email, "appointment.book", `appointment ${appointment.id}`, "");
        // As the backend: once nothing the campaign targets is left open, the agent's booked
        // callback for this patient is no longer needed and frees its hour in the agent's calendar.
        const targets = findCampaign(campaignId).careGapCodes;
        const stillOpen = state.careGaps.some(
          (row) => row.patientToken === member.patientToken && targets.includes(row.code) && row.status === "open",
        );
        if (!stillOpen) {
          for (const row of state.worklist) {
            if (row.memberId === member.id && row.type === "callback" && row.status !== "resolved" && row.callbackAt) {
              row.status = "resolved";
              row.resolutionNotes = "Visit booked: the agent's callback is no longer needed";
            }
          }
        }
        return appointment;
      }),

    listAuditLog: (filters) =>
      respond(() => {
        requireRole("admin");
        const user = filters.userEmail?.trim().toLowerCase();
        const action = filters.action?.trim().toLowerCase();
        return state.audit.filter((entry) => {
          const day = entry.at.slice(0, 10);
          return (
            (!user || entry.userEmail.toLowerCase().includes(user)) &&
            (!action || entry.action.toLowerCase().includes(action)) &&
            (!filters.dateFrom || day >= filters.dateFrom) &&
            (!filters.dateTo || day <= filters.dateTo)
          );
        });
      }),

    getSettings: () =>
      respond(() => {
        requireRole("admin");
        return { settings: state.settings, health: state.health };
      }),

    updateSettings: (settings) =>
      respond(() => {
        const admin = requireRole("admin");
        if (settings.callingWindowEnd <= settings.callingWindowStart) {
          throw new ApiError(422, "The calling window must end after it starts");
        }
        state.settings = { ...settings };
        audit(admin.email, "setting.update", "system_setting", "Changed system settings");
        return { settings: state.settings, health: state.health };
      }),

    getDashboard: (filters) =>
      respond(() => {
        currentUser();
        if (filters.dateFrom && filters.dateTo && filters.dateFrom > filters.dateTo) {
          throw new ApiError(422, "The start date must be on or before the end");
        }
        return buildMockDashboard(filters);
      }),
    exportCallsCsv: async (filters) => {
      const rows = await respond(() => {
        const user = currentUser();
        const lines = buildMockCallsCsv(filters);
        audit(user.email, "report.export", "report calls.csv", `${lines.length - 1} calls`);
        return lines;
      });
      // Built after respond(): its structuredClone copy would turn a Blob into an empty object.
      return { filename: "calls.csv", content: new Blob([rows.join("\r\n")], { type: "text/csv" }) };
    },
  };
  return { ...api, ...createMockChat(api, state) };
}
