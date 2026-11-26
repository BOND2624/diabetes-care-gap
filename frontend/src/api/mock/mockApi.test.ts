import { ApiError, setAuthToken } from "../http";
import type { CampaignInput, Slot } from "../types";
import { createMockApi } from "./mockApi";

const CAMPAIGN_INPUT: CampaignInput = {
  name: "Test campaign",
  description: "",
  careGapCodes: ["A1c"],
  startDate: "2026-12-01",
  endDate: "2026-12-31",
  callingWindowStart: "09:00",
  callingWindowEnd: "17:00",
  maxAttempts: 3,
  dailyCallLimit: 100,
  // MRN-005 has the HbA1c gap open and is in no active campaign for it (c-1 excludes it).
  patientIds: ["MRN-005"],
};

const PASSWORDS = {
  "admin@example.test": "Admin#Pass1234",
  "coordinator@example.test": "Coord#Pass1234",
  "planner@example.test": "Plan#Pass1234",
  "staff@example.test": "Staff#Pass1234",
} as const;

/** Signs in through the mock the way the app does and keeps the token for later calls. */
async function signInAs(api: ReturnType<typeof createMockApi>, email: keyof typeof PASSWORDS) {
  const result = await api.login(email, PASSWORDS[email]);
  setAuthToken(result.token);
  return result;
}

describe("mock API sign-in", () => {
  it("returns a token and the user without the password", async () => {
    const api = createMockApi();

    const result = await api.login("ADMIN@example.test ", "Admin#Pass1234");

    expect(result.user).toMatchObject({ email: "admin@example.test", role: "admin" });
    expect(result.user).not.toHaveProperty("password");
    expect(result.token).toBeTruthy();
  });

  it("rejects a wrong password with 401", async () => {
    await expect(createMockApi().login("admin@example.test", "wrong")).rejects.toMatchObject({ status: 401 });
  });

  it("rejects a disabled account with 403", async () => {
    await expect(createMockApi().login("disabled@example.test", "Disabled#Pass1")).rejects.toMatchObject({
      status: 403,
    });
  });

  it("locks the account after five failed attempts, even for the right password", async () => {
    const api = createMockApi();
    for (let attempt = 0; attempt < 5; attempt += 1) {
      await api.login("admin@example.test", "wrong").catch(() => undefined);
    }

    await expect(api.login("admin@example.test", "Admin#Pass1234")).rejects.toMatchObject({ status: 429 });
  });

  it("rejects calls that carry no token", async () => {
    await expect(createMockApi().listCampaigns()).rejects.toMatchObject({ status: 401 });
  });
});

describe("mock API role rules", () => {
  it("lets only admin list users", async () => {
    const api = createMockApi();

    await signInAs(api, "coordinator@example.test");
    await expect(api.listUsers()).rejects.toMatchObject({ status: 403 });

    await signInAs(api, "staff@example.test");
    await expect(api.listUsers()).rejects.toMatchObject({ status: 403 });

    await signInAs(api, "admin@example.test");
    await expect(api.listUsers()).resolves.toHaveLength(6);
  });

  it("lets only admin read the audit log and settings", async () => {
    const api = createMockApi();
    await signInAs(api, "coordinator@example.test");

    await expect(api.listAuditLog({})).rejects.toMatchObject({ status: 403 });
    await expect(api.getSettings()).rejects.toMatchObject({ status: 403 });
  });

  it("stops staff from creating campaigns or assigning worklist items, but lets them resolve their own", async () => {
    const api = createMockApi();
    await signInAs(api, "coordinator@example.test");
    await api.assignWorklistItem("w-2", "u-staff");

    await signInAs(api, "staff@example.test");
    await expect(api.createCampaign(CAMPAIGN_INPUT)).rejects.toMatchObject({ status: 403 });
    await expect(api.setWorklistCallback("w-2", "2026-12-01T15:00:00.000Z")).rejects.toMatchObject({ status: 403 });
    await expect(api.assignWorklistItem("w-2", "u-staff")).rejects.toMatchObject({ status: 403 });
    // Same rule as the backend: staff are view only except resolving the items assigned to them.
    await expect(api.resolveWorklistItem("w-3", "done")).rejects.toMatchObject({ status: 403 });
    await expect(api.resolveWorklistItem("w-2", "Called back")).resolves.toMatchObject({ status: "resolved" });
  });
});

describe("mock API users", () => {
  it("creates a user with a temporary password and a forced password change", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    const created = await api.createUser({ email: "New.Person@example.test", name: "New Person", role: "staff" });

    expect(created.user).toMatchObject({ email: "new.person@example.test", mustChangePassword: true, isActive: true });
    expect(created.temporaryPassword.length).toBeGreaterThanOrEqual(10);
    // The new person can sign in with it.
    await expect(api.login("new.person@example.test", created.temporaryPassword)).resolves.toBeTruthy();
  });

  it("refuses a duplicate email with 409", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    await expect(
      api.createUser({ email: "staff@example.test", name: "Copy", role: "staff" }),
    ).rejects.toMatchObject({ status: 409 });
  });

  it("does not let an admin change their own role or disable themselves", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    await expect(api.changeUserRole("u-admin", "staff")).rejects.toMatchObject({ status: 400 });
    await expect(api.setUserActive("u-admin", false)).rejects.toMatchObject({ status: 400 });
  });

  it("makes a reset password work and forces another change", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    const { temporaryPassword } = await api.resetUserPassword("u-staff");
    const result = await api.login("staff@example.test", temporaryPassword);

    expect(result.user.mustChangePassword).toBe(true);
  });

  it("blocks sign-in once a user is disabled", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");
    await api.setUserActive("u-staff", false);

    await expect(api.login("staff@example.test", "Staff#Pass1234")).rejects.toMatchObject({ status: 403 });
  });

  it("checks the current password and the length when changing a password", async () => {
    const api = createMockApi();
    await signInAs(api, "staff@example.test");

    await expect(api.changePassword("wrong", "LongEnoughPass1")).rejects.toMatchObject({ status: 400 });
    await expect(api.changePassword("Staff#Pass1234", "short")).rejects.toMatchObject({ status: 400 });
    await api.changePassword("Staff#Pass1234", "LongEnoughPass1");
    await expect(api.login("staff@example.test", "LongEnoughPass1")).resolves.toBeTruthy();
  });
});

describe("mock API campaigns", () => {
  it("follows draft, submitted, approved", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");
    const { campaign: draft } = await api.createCampaign(CAMPAIGN_INPUT);
    expect(draft.status).toBe("draft");

    // Created with its member list (as the backend), so it can be submitted straight away.
    const submitted = await api.submitCampaign(draft.id);
    expect(submitted.status).toBe("submitted");
    // The list the Admin approves is fixed from here on.
    await expect(api.buildCampaignMembers(draft.id)).rejects.toMatchObject({ status: 409 });

    await signInAs(api, "admin@example.test");
    const approved = await api.approveCampaign(draft.id);
    expect(approved.status).toBe("approved");
  });

  it("stops a coordinator from approving or sending back", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");

    await expect(api.approveCampaign("c-2")).rejects.toMatchObject({ status: 403 });
    await expect(api.sendBackCampaign("c-2", "No")).rejects.toMatchObject({ status: 403 });
  });

  it("refuses changes that do not fit the current status with 409", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    await expect(api.approveCampaign("c-3")).rejects.toMatchObject({ status: 409 }); // draft
    await expect(api.updateCampaign("c-1", CAMPAIGN_INPUT)).rejects.toMatchObject({ status: 409 }); // running
    await expect(api.submitCampaign("c-2")).rejects.toMatchObject({ status: 409 }); // already submitted
  });

  it("requires a reason to send back and stores it", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    await expect(api.sendBackCampaign("c-2", "   ")).rejects.toMatchObject({ status: 422 });
    const sentBack = await api.sendBackCampaign("c-2", "Window too early");

    // The database has no "sent back" status: the campaign returns to draft with a reason.
    expect(sentBack).toMatchObject({ status: "draft", sendBackReason: "Window too early" });
  });

  it("clears the send-back reason when the campaign is submitted again", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");

    await api.buildCampaignMembers("c-4"); // a sent-back draft can have its list rebuilt
    const resubmitted = await api.submitCampaign("c-4");

    expect(resubmitted).toMatchObject({ status: "submitted", sendBackReason: null });
  });

  it("returns 404 for an unknown campaign", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    const error = await api.getCampaign("nope").catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404 });
  });
});

describe("mock API worklist", () => {
  it("lets a coordinator assign, reassign and unassign an item, only to people who work the worklist", async () => {
    const api = createMockApi();
    await signInAs(api, "coordinator@example.test");

    const people = await api.listWorklistAssignees();
    expect(people.map((person) => person.id)).toContain("u-staff");
    expect(people.some((person) => person.role === "campaign_coordinator")).toBe(false);

    // The id says who holds it; the name is only for display (two people can share a name).
    const assigned = await api.assignWorklistItem("w-2", "u-staff");
    expect(assigned).toMatchObject({ status: "assigned", assignedTo: "Sam Staff", assignedToId: "u-staff", assignmentSource: "manual" });
    expect(await api.assignWorklistItem("w-2", "u-coordinator")).toMatchObject({ assignedToId: "u-coordinator" });
    expect(await api.assignWorklistItem("w-2", null)).toMatchObject({ assignedTo: null, assignedToId: null });
    await expect(api.assignWorklistItem("w-2", "u-planner")).rejects.toMatchObject({ status: 422 });
  });

  it("resolves an item with notes, and not twice", async () => {
    const api = createMockApi();
    await signInAs(api, "coordinator@example.test");

    await expect(api.resolveWorklistItem("w-3", "   ")).rejects.toMatchObject({ status: 422 });

    const resolved = await api.resolveWorklistItem("w-3", "  Called the clinic  ");
    expect(resolved).toMatchObject({ status: "resolved", resolvedBy: "Carlos Coordinator", resolutionNotes: "Called the clinic" });
    await expect(api.setWorklistCallback("w-3", "2026-11-05T10:00:00.000Z")).rejects.toMatchObject({ status: 409 });
    await expect(api.resolveWorklistItem("w-3", "again")).rejects.toMatchObject({ status: 409 });
    await expect(api.assignWorklistItem("w-3", "u-staff")).rejects.toMatchObject({ status: 409 });
  });
});

describe("mock API rules that match the backend", () => {
  it("names the patient and who booked on a booked slot, and frees it on cancel", async () => {
    const api = createMockApi();
    await signInAs(api, "coordinator@example.test");
    // A campaign member with an open care gap that has a free slot at the right clinic.
    let choice: { memberId: string; patientToken: string; careGapId: string; slot: Slot } | null = null;
    for (const member of await api.listCampaignMembers("c-1")) {
      for (const gap of await api.listCareGaps(member.patientToken)) {
        const [free] = gap.status === "open" ? await api.listOpenSlots(gap.code) : [];
        if (free && !choice) choice = { memberId: member.id, patientToken: member.patientToken, careGapId: gap.id, slot: free };
      }
    }
    expect(choice).not.toBeNull();
    const { memberId, patientToken, careGapId, slot } = choice!;
    const week = { fromDate: slot.date, toDate: slot.date, service: slot.service };
    const booked = await api.bookAppointment({ memberId, careGapId, slotId: slot.id, visitMode: "in_person" });

    const entry = (await api.listSlots(week)).find((row) => row.id === slot.id);
    expect(entry).toMatchObject({ status: "booked", patientToken, bookedBy: "staff" });

    await api.setAppointmentStatus(booked.id, "cancelled");
    const after = (await api.listSlots(week)).find((row) => row.id === slot.id);
    expect(after).toMatchObject({ status: "available" });
    expect(after?.patientToken ?? null).toBeNull();
  });

  it("refuses attended or no-show before the visit time, but allows cancelling", async () => {
    const api = createMockApi();
    await signInAs(api, "coordinator@example.test"); // the mock visit ap-1 is on 3 Dec 2026
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-11-20T12:00:00Z") });
    try {
      await expect(api.setAppointmentStatus("ap-1", "completed")).rejects.toMatchObject({ status: 409 });
      await expect(api.setAppointmentStatus("ap-1", "no_show")).rejects.toMatchObject({ status: 409 });
      await expect(api.setAppointmentStatus("ap-1", "cancelled")).resolves.toMatchObject({ status: "cancelled" });
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps a draft's member list matching its care gap when it is edited", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");
    const draft = await api.getCampaign("c-3");
    const input = {
      name: "Renamed",
      description: "",
      careGapCodes: draft.careGapCodes,
      startDate: draft.startDate,
      endDate: draft.endDate,
      callingWindowStart: draft.callingWindowStart,
      callingWindowEnd: draft.callingWindowEnd,
      maxAttempts: draft.maxAttempts,
      dailyCallLimit: draft.dailyCallLimit,
    };
    const memberTokens = async () => (await api.listCampaignMembers("c-3")).map((m) => m.patientToken).sort();
    const kidney = (await api.previewEligiblePatients("KED")).map((row) => row.patientToken);

    // An edit rebuilds the list for the care gap and keeps the patients already chosen.
    await api.updateCampaign("c-3", input);
    const first = await memberTokens();
    expect(first.length).toBeGreaterThan(0);
    expect(first.every((token) => kidney.includes(token))).toBe(true);
    await api.updateCampaign("c-3", { ...input, name: "Renamed again" });
    expect(await memberTokens()).toEqual(first);

    // A new care gap needs a new selection.
    await expect(api.updateCampaign("c-3", { ...input, careGapCodes: ["Eye"] })).rejects.toMatchObject({ status: 422 });
  });

  it("creates a campaign only with at least one selected patient, each checked again", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");
    await expect(api.createCampaign({ ...CAMPAIGN_INPUT, patientIds: [] })).rejects.toMatchObject({
      status: 422,
      message: "Select at least one eligible patient before creating the campaign.",
    });
    // MRN-001 is already in the running HbA1c campaign: refused, while MRN-005 is taken.
    const saved = await api.createCampaign({ ...CAMPAIGN_INPUT, patientIds: ["MRN-005", "MRN-001"] });
    expect(saved.selectedCount).toBe(1);
    expect(saved.rejected).toEqual([{ patientToken: "MRN-001", reason: "already_enrolled" }]);
    const preview = await api.previewEligiblePatients("A1c");
    expect(preview.find((row) => row.patientToken === "MRN-001")).toMatchObject({
      selectable: false,
      enrolledIn: "Overdue HbA1c Test Outreach",
    });
  });

  it("adds patients only while appointment capacity is left, checked again on the server", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");
    const { campaign } = await api.createCampaign({ ...CAMPAIGN_INPUT, startDate: "2026-11-01", endDate: "2026-12-31" });
    const capacity = await api.getCampaignCapacity(campaign.id);
    expect(capacity.remainingCapacity).toBe(5); // 6 HbA1c slots free, 1 needed by MRN-005
    const candidates = (await api.listCampaignCandidates(campaign.id)).filter((row) => row.selectable && !row.isMember);
    // Every other HbA1c patient is in the running campaign, except MRN-025 (excluded there).
    expect(candidates.map((row) => row.patientToken)).toEqual(["MRN-025"]);
    // Only the Admin adds patients.
    await expect(api.addCampaignPatients(campaign.id, ["MRN-025"])).rejects.toMatchObject({ status: 403 });
    await signInAs(api, "admin@example.test");
    await expect(api.addCampaignPatients(campaign.id, ["MRN-025", "MRN-001"])).resolves.toMatchObject({
      added: 1,
      rejected: [{ patientToken: "MRN-001", reason: "already_enrolled" }],
      remainingCapacity: 4,
    });
  });

  it("creates a draft with its member list, and lets only an Admin approve or reject it", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");
    const { campaign: draft } = await api.createCampaign({ ...CAMPAIGN_INPUT, description: " For eye exams " });
    expect(draft.description).toBe("For eye exams");
    expect((await api.listCampaignMembers(draft.id)).some((member) => member.status === "eligible")).toBe(true);
    await expect(api.approveAndStartCampaign(draft.id)).rejects.toMatchObject({ status: 403 });

    await signInAs(api, "admin@example.test");
    await expect(api.rejectCampaign(draft.id, " ")).rejects.toMatchObject({ status: 422 });
    expect(await api.rejectCampaign(draft.id, "Wrong dates")).toMatchObject({ status: "draft", sendBackReason: "Wrong dates" });
    expect(await api.approveAndStartCampaign(draft.id)).toMatchObject({ status: "running", sendBackReason: null });
    await expect(api.rejectCampaign(draft.id, "Too late")).rejects.toMatchObject({ status: 409 });
  });
});

describe("mock API audit log and data safety", () => {
  it("filters by user, action and date", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    expect(await api.listAuditLog({ userEmail: "coordinator" })).toHaveLength(2);
    expect(await api.listAuditLog({ action: "campaign" })).toHaveLength(3);
    expect(await api.listAuditLog({ action: "approve" })).toHaveLength(1);
    expect(await api.listAuditLog({ dateFrom: "2026-10-30", dateTo: "2026-10-30" })).toHaveLength(2);
  });

  it("records the actions people take", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");
    await api.setUserActive("u-staff", false);

    const entries = await api.listAuditLog({ action: "user.disable" });
    expect(entries).toHaveLength(1);
    expect(entries[0]).toMatchObject({ userEmail: "admin@example.test" });
  });

  it("returns copies, so changing a result cannot change the stored data", async () => {
    const api = createMockApi();
    await signInAs(api, "admin@example.test");

    const campaigns = await api.listCampaigns();
    campaigns[0]!.name = "Changed by accident";

    const again = await api.listCampaigns();
    expect(again[0]!.name).not.toBe("Changed by accident");
  });

  it("gives every createMockApi() its own fresh data", async () => {
    const first = createMockApi();
    const second = createMockApi();
    await signInAs(first, "admin@example.test");
    await first.setUserActive("u-staff", false);

    setAuthToken(null);
    await signInAs(second, "admin@example.test");
    const users = await second.listUsers();
    expect(users.find((user) => user.id === "u-staff")?.isActive).toBe(true);
  });
});

describe("mock agent call schedule", () => {
  it("gives every weekday 10-minute slots across the calling window, and weekends none", async () => {
    const api = createMockApi();
    await signInAs(api, "staff@example.test");
    const day = await api.getAgentDay("2030-01-07"); // a Monday
    expect(day.slotMinutes).toBe(10);
    const minutes = day.slots.map((slot) => new Date(slot.startsAt).getMinutes());
    expect(new Set(minutes)).toEqual(new Set([0, 10, 20, 30, 40, 50]));
    expect((await api.getAgentDay("2030-01-05")).slots).toEqual([]); // a Saturday
  });
});

describe("mock: only the Admin selects and unselects patients", () => {
  it("lets the Admin change a submitted campaign's list and remove patients once it runs", async () => {
    const api = createMockApi();
    await signInAs(api, "planner@example.test");
    const { campaign } = await api.createCampaign({ ...CAMPAIGN_INPUT, startDate: "2026-11-01", endDate: "2026-12-31" });
    await expect(api.setCampaignSelection(campaign.id, ["MRN-005"])).rejects.toMatchObject({ status: 403 });

    await signInAs(api, "admin@example.test");
    await expect(api.setCampaignSelection(campaign.id, [])).rejects.toMatchObject({ status: 422 });
    expect((await api.setCampaignSelection(campaign.id, ["MRN-005"])).selectedCount).toBe(1);
    await api.approveAndStartCampaign(campaign.id);
    await expect(api.setCampaignSelection(campaign.id, ["MRN-005"])).rejects.toMatchObject({ status: 409 });
    // The last patient stays: complete the campaign instead.
    await expect(api.removeCampaignPatients(campaign.id, ["MRN-005"])).rejects.toMatchObject({ status: 422 });
    await api.addCampaignPatients(campaign.id, ["MRN-025"]);
    expect(await api.removeCampaignPatients(campaign.id, ["MRN-005"])).toBe(1);
    const gone = (await api.listCampaignMembers(campaign.id)).find((member) => member.patientToken === "MRN-005");
    expect(gone).toMatchObject({ status: "excluded", exclusionReason: "removed_by_admin" });
  });
});