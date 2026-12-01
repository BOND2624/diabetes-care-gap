import { createHttpApi } from "./httpApi";

/**
 * Pins the client to the real backend contract (backend/app/api/routers, under /api/v1) and
 * checks that snake_case wire data becomes the camelCase shapes the screens use.
 */

const fetchMock = vi.fn();

const WIRE_CAMPAIGN = {
  campaign_id: "c1",
  campaign_name: "Fall outreach",
  start_date: "2026-11-01",
  end_date: "2026-11-30",
  calling_window_start: "09:00:00",
  calling_window_end: "17:30:00",
  max_attempts: 3,
  daily_call_limit: 50,
  status: "draft",
  gap_codes: ["Eye"],
  created_by: "u-1",
  created_by_name: "Priya Raman",
  approved_by: null,
  approved_by_name: null,
  send_back_reason: "Start later",
};
const WIRE_USER = {
  user_id: "u1",
  email: "a@b.co",
  full_name: "Ann",
  role: "staff",
  must_change_password: false,
  is_active: true,
};
const WIRE_WORKLIST = {
  worklist_item_id: "w1",
  campaign_member_id: "m1",
  item_type: "escalation",
  status: "open",
  reason: "Clinical question",
  callback_at: null,
  assigned_to: null,
  assigned_to_name: null,
  resolved_by: null,
  resolved_by_name: null,
  resolution_notes: null,
  source_conversation_id: "cv1",
  updated_at: "2026-11-01T10:00:00Z",
  patient_id: "MRN-001",
  campaign_id: "c1",
  campaign_name: "Fall outreach",
};
const WIRE_APPOINTMENT = {
  appointment_id: "ap1",
  campaign_member_id: "m1",
  care_gap_id: "g1",
  slot_id: "s1",
  appointment_start: "2026-12-01T15:00:00Z",
  visit_mode: "in_person",
  status: "booked",
  confirmation_id: "CONF-1",
  booked_in_conversation_id: null,
  patient_id: "MRN-001",
  campaign_name: "Fall outreach",
  care_gap_code: "Eye",
  provider_name: "Dr. Chen",
  location: "Northside Primary Care, 45 Oak Avenue",
};
const WIRE_PATIENT = {
  patient_id: "MRN-001",
  first_name: "Alex",
  phone_number: "+15550000001",
  date_of_birth: "1960-01-02",
  zip_code: "10001",
  preferred_language: "en",
  contact_preference: "voice",
  in_diabetes_program: true,
  calling_window_start: "16:00:00",
  calling_window_end: "20:00:00",
};
const WIRE_CONVERSATION = {
  conversation_id: "cv1",
  attempt_id: "a1",
  started_at: "2026-11-01T10:00:00Z",
  ended_at: "2026-11-01T10:03:00Z",
  verification_passed_at: "2026-11-01T10:01:00Z",
  summary: "Outcome: escalated.",
  outcome_status: "escalated",
  next_action: "Nurse to respond today",
  ai_avg_latency_ms: 12,
  prompt_tokens: 40,
  completion_tokens: 200,
  tokens_estimated: true,
  safety_check_passed: true,
  patient_id: "MRN-001",
  campaign_id: "c1",
  campaign_name: "Fall outreach",
};
const page = (items: unknown[]) => ({ items, total: items.length, page: 1, page_size: 50 });

/** A minimal valid backend answer for each endpoint, so every mapping runs for real. */
function wireFor(method: string, url: string): unknown {
  const path = url.split("?")[0] ?? "";
  if (path.includes("/call-schedule/day")) return { day: "2026-12-07", slot_minutes: 10, slots: [] };
  if (path.endsWith("/call-plan") || path.includes("/campaign-call-plan")) {
    return {
      patients_to_call: 3,
      planned: 3,
      first_calls: 2,
      retries: 1,
      wont_fit: 0,
      later: 0,
      first_call_day: "2026-12-07",
      last_call_day: "2026-12-08",
      calls_per_day: 1.5,
      share_of_agent: 0.25,
      days: [
        {
          day: "2026-12-07",
          slots: 18,
          first_slot: "2026-12-07T03:30:00Z",
          states: ["first", "first", "free"],
          past: 0,
          reserve: 4,
          made: 0,
          callbacks: 0,
          first_calls: 2,
          retries: 0,
          others: 5,
          free: 11,
          missed: 0,
          in_campaign: true,
          is_past: false,
        },
      ],
      upcoming: [{ starts_at: "2026-12-07T09:00:00Z", kind: "retry", patient_id: "MRN-001" }],
      sharing_with: [{ campaign_id: "c2", campaign_name: "Eye exams", planned: 5 }],
    };
  }
  if (path.endsWith("/auth/login")) {
    return { access_token: "tok", must_change_password: true, user_id: "u1", full_name: "Ann", role: "admin" };
  }
  if (path.endsWith("/auth/refresh")) return { access_token: "fresh" };
  if (path.endsWith("/users/invite")) {
    return { user_id: "u2", email: "n@b.co", username: "New", role: "staff", must_change_password: true, temporary_password: "Temp123456" };
  }
  if (path.endsWith("/reset-password")) return { temporary_password: "Temp987654" };
  if (path === "/api/v1/users") return page([WIRE_USER]);
  if (/\/users\/[^/]+$/.test(path)) return WIRE_USER;
  if (path.endsWith("/care-gap-types")) return [{ care_gap_code: "Eye", label: "Retinal examination", is_active: true }];
  if (path.endsWith("/build-members")) return { eligible: 5, excluded: 1 };
  if (path.endsWith("/run-batch")) return { queued: 2, processed: 2, skipped: {} };
  if (path.endsWith("/members")) {
    return [{ campaign_member_id: "m1", campaign_id: "c1", patient_id: "MRN-002", eligibility_status: "excluded", member_status: "contact_preference_mail", workflow_status: "open" }];
  }
  if (path.includes("/campaign-members/")) {
    return { campaign_member_id: "m1", campaign_id: "c1", patient_id: "MRN-002", eligibility_status: "eligible", member_status: "not_contacted", workflow_status: "paused" };
  }
  if (path === "/api/v1/campaigns" && method === "GET") return page([WIRE_CAMPAIGN]);
  if (path.startsWith("/api/v1/campaigns")) return WIRE_CAMPAIGN;
  if (path.endsWith("/call-history")) {
    return [{ attempt_id: "a1", dialed_at: "2026-11-01T10:00:00Z", campaign_id: "c1", campaign_name: "Fall outreach", call_result: "connected", outcome_status: "escalated", primary_outcome_code: "CLINICAL_ESCALATED", primary_outcome_label: "Clinical question escalated", conversation_id: "cv1", verified: true, summary: null, next_action: "Nurse", barriers: ["Cost"], escalations: ["Clinical question for a nurse"] }];
  }
  if (path.endsWith("/care-gaps")) return [{ care_gap_id: "g1", patient_id: "MRN-001", care_gap_code: "Eye", status: "open", due_date: null }];
  if (path.startsWith("/api/v1/care-gaps/")) return { care_gap_id: "g1", patient_id: "MRN-001", care_gap_code: "Eye", status: "closed", due_date: null };
  if (path === "/api/v1/patients") return page([WIRE_PATIENT]);
  if (path.startsWith("/api/v1/patients/")) return WIRE_PATIENT;
  if (path === "/api/v1/conversations") return page([WIRE_CONVERSATION]);
  if (path.startsWith("/api/v1/conversations/")) {
    return {
      ...WIRE_CONVERSATION,
      turns: [{ turn_id: "t1", sequence_number: 1, patient_utterance: "[REDACTED]", agent_utterance: "Hello", safety_flag: "clinical" }],
      outcomes: [{ call_outcome_id: "o1", attempt_id: "a1", conversation_id: "cv1", care_gap_id: null, outcome_code: "CLINICAL_ESCALATED", label: "Clinical question escalated", category: "outcome", stated_summary: null, next_action: "Nurse", is_primary: true }],
    };
  }
  if (path === "/api/v1/worklist") return page([WIRE_WORKLIST]);
  if (path === "/api/v1/worklist/assignees") return [{ user_id: "u1", full_name: "Sam Staff", role: "staff" }];
  if (path.startsWith("/api/v1/worklist/")) return WIRE_WORKLIST;
  if (path === "/api/v1/appointments" && method === "GET") return [WIRE_APPOINTMENT];
  if (path.startsWith("/api/v1/appointments")) return WIRE_APPOINTMENT;
  if (path.endsWith("/appointment-slots")) {
    return [{ slot_id: "s1", appointment_date: "2026-12-01", start_time: "10:00:00", end_time: "10:30:00", provider_name: "Dr. Chen", location: "Northside Primary Care, 45 Oak Avenue", slot_status: "available" }];
  }
  if (path.endsWith("/audit-events")) {
    return page([{ audit_id: "e1", actor_user_id: null, actor_email: null, action_type: "worklist.create", resource_type: "worklist_item", resource_id: "w1", change_description: "Clinical question", occurred_at: "2026-11-01T10:00:00Z" }]);
  }
  if (path.endsWith("/settings/health")) return [{ service: "Database", status: "healthy" }];
  if (path.endsWith("/settings")) {
    return [
      { setting_key: "calling_window_end", setting_value: "21:00" },
      { setting_key: "calling_window_start", setting_value: "08:00" },
      { setting_key: "daily_call_limit", setting_value: "100" },
      { setting_key: "max_attempts", setting_value: "3" },
      { setting_key: "retry_spacing_hours", setting_value: "24" },
      { setting_key: "agent_calls_per_hour", setting_value: "10" },
    ];
  }
  if (path.endsWith("/dashboard/summary")) {
    return { eligible: 10, excluded: 2, calls_made: 8, calls_connected: 6, connect_rate: 0.75, verified: 5, appointments_booked: 3, open_worklist: 4, gaps_by_type: { Eye: 7 } };
  }
  if (path.endsWith("/dashboard/outcomes")) return [{ outcome_code: "BARRIER_COST", category: "barrier", label: "Cost", count: 2 }];
  if (path.endsWith("/dashboard/ai-performance")) {
    return { conversations: 6, avg_latency_ms: 10.5, prompt_tokens: 300, completion_tokens: 900, safety_pass_rate: 1 };
  }
  if (path.endsWith("/dashboard/calls-per-day")) return [{ date: "2026-11-01", calls: 8, connected: 6 }];
  if (path.endsWith("/dashboard/capacity")) return { available: 10, reserved: 0, booked: 3 };
  return {};
}

function callOf(index = 0) {
  const [url, init] = fetchMock.mock.calls[index] as [string, RequestInit];
  return { url, method: init.method, body: init.body ? JSON.parse(init.body as string) : undefined };
}

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string, init: RequestInit) =>
    Promise.resolve(
      init.method === "POST" && url.endsWith("/change-password")
        ? new Response(null, { status: 204 })
        : new Response(JSON.stringify(wireFor(init.method ?? "GET", url)), { status: 200 }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("createHttpApi", () => {
  const api = createHttpApi();
  const campaign = {
    name: "n",
    description: "",
    careGapCodes: ["Eye"],
    startDate: "2026-11-01",
    endDate: "2026-11-30",
    callingWindowStart: "09:00",
    callingWindowEnd: "17:00",
    maxAttempts: 3,
    dailyCallLimit: 10,
  };
  const settings = { dailyCallLimit: 1, callingWindowStart: "09:00", callingWindowEnd: "17:00", maxAttempts: 1, retrySpacingHours: 1, agentCallsPerHour: 6 };

  it("calls the backend's method and path for every screen action", async () => {
    const calls: [() => Promise<unknown>, string, string][] = [
      [() => api.login("a@b.co", "b"), "POST", "/api/v1/auth/login"],
      [() => api.changePassword("a", "b"), "POST", "/api/v1/auth/change-password"],
      [() => api.refreshSession(), "POST", "/api/v1/auth/refresh"],
      [() => api.listUsers(), "GET", "/api/v1/users?page_size=200"],
      [() => api.createUser({ email: "a@b.co", name: "A", role: "staff" }), "POST", "/api/v1/users/invite"],
      [() => api.changeUserRole("u1", "staff"), "PATCH", "/api/v1/users/u1"],
      [() => api.resetUserPassword("u1"), "POST", "/api/v1/users/u1/reset-password"],
      [() => api.setUserActive("u1", true), "PATCH", "/api/v1/users/u1"],
      [() => api.getCampaignOptions(), "GET", "/api/v1/care-gap-types"],
      [() => api.getCampaignDefaults(), "GET", "/api/v1/settings"],
      [() => api.listCampaigns(), "GET", "/api/v1/campaigns?page_size=200"],
      [() => api.getCampaign("c1"), "GET", "/api/v1/campaigns/c1"],
      [() => api.createCampaign(campaign), "POST", "/api/v1/campaigns"],
      [() => api.updateCampaign("c1", campaign), "PATCH", "/api/v1/campaigns/c1"],
      [() => api.listCampaignMembers("c1"), "GET", "/api/v1/campaigns/c1/members"],
      [() => api.setMemberWorkflow("m1", "paused"), "PATCH", "/api/v1/campaign-members/m1"],
      [() => api.listPatients({ page: 2 }), "GET", "/api/v1/patients?page=2&page_size=25"],
      [() => api.getPatient("MRN-001"), "GET", "/api/v1/patients/MRN-001"],
      [() => api.listCareGaps("MRN-001"), "GET", "/api/v1/patients/MRN-001/care-gaps"],
      [() => api.setCareGapStatus("g1", "closed"), "PATCH", "/api/v1/care-gaps/g1"],
      [() => api.getCallHistory("MRN-001"), "GET", "/api/v1/patients/MRN-001/call-history"],
      [() => api.listConversations({}), "GET", "/api/v1/conversations?page=1&page_size=25"],
      [() => api.getConversation("cv1"), "GET", "/api/v1/conversations/cv1"],
      [() => api.listWorklist({}), "GET", "/api/v1/worklist?page_size=200"],
      [() => api.listWorklistAssignees(), "GET", "/api/v1/worklist/assignees"],
      [() => api.assignWorklistItem("w1", "u1"), "POST", "/api/v1/worklist/w1/assign"],
      [() => api.setWorklistCallback("w1", "t"), "PATCH", "/api/v1/worklist/w1"],
      [() => api.resolveWorklistItem("w1", "done"), "POST", "/api/v1/worklist/w1/resolve"],
      [() => api.listAppointments({}), "GET", "/api/v1/appointments"],
      [() => api.setAppointmentStatus("ap1", "completed"), "PATCH", "/api/v1/appointments/ap1"],
      [() => api.bookAppointment({ memberId: "m1", careGapId: "g1", slotId: "s1", visitMode: "in_person" }), "POST", "/api/v1/appointments"],
      [() => api.listAuditLog({}), "GET", "/api/v1/audit-events?page_size=200"],
      [() => api.getSettings(), "GET", "/api/v1/settings"],
      [() => api.updateSettings(settings), "PUT", "/api/v1/settings"],
      [() => api.getDashboard({}), "GET", "/api/v1/dashboard/summary"],
      [() => api.exportCallsCsv({}), "GET", "/api/v1/dashboard/export/calls.csv"],
      [() => api.getCampaignCallPlan("c1"), "GET", "/api/v1/campaigns/c1/call-plan"],
      [() => api.getAgentDay("2026-12-07", "c1"), "GET", "/api/v1/call-schedule/day?date=2026-12-07&campaign_id=c1"],
    ];

    for (const [call, method, url] of calls) {
      fetchMock.mockClear();
      await call();
      expect({ method: callOf().method, url: callOf().url }).toEqual({ method, url });
    }
  });

  it("maps the agent call plan and sends the form's preview as a query", async () => {
    const plan = await api.previewCampaignCallPlan({
      startDate: "2026-12-07",
      endDate: "2026-12-18",
      callingWindowStart: "09:00",
      callingWindowEnd: "12:00",
      dailyCallLimit: 50,
      maxAttempts: 3,
      patients: 3,
    });
    expect(callOf().url).toBe(
      "/api/v1/campaign-call-plan?start_date=2026-12-07&end_date=2026-12-18&calling_window_start=09%3A00" +
        "&calling_window_end=12%3A00&daily_call_limit=50&max_attempts=3&patients=3",
    );
    expect(plan.days[0]).toEqual({
      day: "2026-12-07",
      slots: 18,
      firstSlot: "2026-12-07T03:30:00Z",
      states: ["first", "first", "free"],
      past: 0,
      reserve: 4,
      made: 0,
      callbacks: 0,
      firstCalls: 2,
      retries: 0,
      others: 5,
      free: 11,
      missed: 0,
      inCampaign: true,
      isPast: false,
    });
    expect(plan.upcoming).toEqual([{ startsAt: "2026-12-07T09:00:00Z", kind: "retry", patientToken: "MRN-001" }]);
    expect(plan.sharingWith).toEqual([{ campaignId: "c2", campaignName: "Eye exams", planned: 5 }]);
    expect(plan.shareOfAgent).toBe(0.25);
  });

  it("maps the login answer to the signed-in user", async () => {
    const result = await api.login(" A@B.co ", "secret");
    expect(callOf().body).toEqual({ email: " A@B.co ", password: "secret" });
    expect(result).toEqual({
      token: "tok",
      user: { id: "u1", email: "a@b.co", name: "Ann", role: "admin", isActive: true, mustChangePassword: true },
    });
  });

  it("sends snake_case bodies the backend validates", async () => {
    await api.changePassword("old-password", "new-password1");
    await api.createUser({ email: "n@b.co", name: "New", role: "staff" });
    await api.createCampaign(campaign);
    await api.resolveWorklistItem("w1", "Called back");
    await api.bookAppointment({ memberId: "m1", careGapId: "g1", slotId: "s1", visitMode: "telehealth" });

    expect(callOf(0).body).toEqual({ current_password: "old-password", new_password: "new-password1" });
    expect(callOf(1).body).toEqual({ email: "n@b.co", username: "New", role: "staff" });
    expect(callOf(2).body).toEqual({
      campaign_name: "n",
      description: "",
      gap_codes: ["Eye"],
      start_date: "2026-11-01",
      end_date: "2026-11-30",
      calling_window_start: "09:00",
      calling_window_end: "17:00",
      max_attempts: 3,
      daily_call_limit: 10,
    });
    expect(callOf(3).body).toEqual({ resolution_notes: "Called back", resume_calls: false });
    expect(callOf(4).body).toEqual({ campaign_member_id: "m1", care_gap_id: "g1", slot_id: "s1", visit_mode: "telehealth" });
  });

  it("maps campaigns, including the send-back reason and HH:mm times", async () => {
    const [mapped] = await api.listCampaigns();
    expect(mapped).toMatchObject({
      id: "c1",
      name: "Fall outreach",
      careGapCodes: ["Eye"],
      callingWindowStart: "09:00",
      callingWindowEnd: "17:30",
      createdBy: "Priya Raman",
      sendBackReason: "Start later",
    });
  });

  it("shows an excluded member's reason", async () => {
    const [member] = await api.listCampaignMembers("c1");
    expect(member).toMatchObject({ patientToken: "MRN-002", status: "excluded", exclusionReason: "contact_preference_mail" });
  });

  it("maps worklist items with the patient and campaign", async () => {
    const [item] = await api.listWorklist({ status: "open" });
    expect(callOf().url).toBe("/api/v1/worklist?status=open&page_size=200");
    expect(item).toMatchObject({ id: "w1", type: "escalation", memberId: "m1", patientToken: "MRN-001" });
    expect(item).not.toHaveProperty("priority");
  });

  it("maps a patient's calling window to HH:mm, and no window to null", async () => {
    expect(await api.getPatient("MRN-001")).toMatchObject({ callingWindowStart: "16:00", callingWindowEnd: "20:00" });
    fetchMock.mockImplementationOnce(async () =>
      new Response(JSON.stringify({ ...WIRE_PATIENT, calling_window_start: null, calling_window_end: null }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    expect(await api.getPatient("MRN-001")).toMatchObject({ callingWindowStart: null, callingWindowEnd: null });
  });

  it("maps a conversation's transcript and findings", async () => {
    const detail = await api.getConversation("cv1");
    expect(detail).toMatchObject({ patientToken: "MRN-001", verified: true, outcome: "escalated", aiLatencyMs: 12, tokensEstimated: true });
    expect(detail.turns[0]).toEqual({ id: "t1", sequence: 1, patientText: "[REDACTED]", agentText: "Hello", safetyFlag: "clinical" });
    expect(detail.findings[0]).toMatchObject({ code: "CLINICAL_ESCALATED", label: "Clinical question escalated", isPrimary: true });
  });

  it("turns audit filters into the backend's parameters and labels system actions", async () => {
    const [entry] = await api.listAuditLog({ userEmail: " admin ", action: "campaign", dateFrom: "2026-10-30" });
    const url = new URL(callOf().url, "http://x");
    expect(url.searchParams.get("actor_email")).toBe("admin");
    expect(url.searchParams.get("action_contains")).toBe("campaign");
    expect(url.searchParams.get("from")).toBe(new Date("2026-10-30T00:00:00").toISOString());
    expect(entry).toMatchObject({ userEmail: "System", action: "worklist.create", resource: "worklist_item w1" });
  });

  it("reads and saves settings as one validated update, with health", async () => {
    const view = await api.updateSettings({ ...settings, retrySpacingHours: 12 });
    expect(callOf(0).body).toEqual({
      values: {
        daily_call_limit: "1",
        calling_window_start: "09:00",
        calling_window_end: "17:00",
        max_attempts: "1",
        retry_spacing_hours: "12",
        agent_calls_per_hour: "6",
      },
    });
    expect(callOf(1).url).toBe("/api/v1/settings/health");
    expect(view.settings).toEqual({ dailyCallLimit: 100, callingWindowStart: "08:00", callingWindowEnd: "21:00", maxAttempts: 3, retrySpacingHours: 24, agentCallsPerHour: 10 });
    expect(view.health).toEqual([{ service: "Database", status: "healthy" }]);
  });

  it("builds the dashboard from the backend's report endpoints", async () => {
    const data = await api.getDashboard({ campaignId: "c1" });
    const urls = fetchMock.mock.calls.map(([url]) => url as string);
    // Only the two reports the screen shows are fetched.
    expect(urls).toEqual([
      "/api/v1/dashboard/summary?campaign_id=c1",
      "/api/v1/dashboard/calls-per-day?campaign_id=c1&days=14",
    ]);
    expect(data.kpis).toMatchObject({ callsMade: 8, connected: 6, appointments: 3 });
    expect(data.trend).toEqual([{ date: "2026-11-01", calls: 8, connected: 6 }]);
  });

  it("sends every dashboard filter to every report endpoint and the CSV export", async () => {
    const filters = { campaignId: "c1", dateFrom: "2026-11-01", dateTo: "2026-11-03" };
    const query = "campaign_id=c1&date_from=2026-11-01&date_to=2026-11-03";
    await api.getDashboard(filters);
    const urls = fetchMock.mock.calls.map(([url]) => url as string);
    expect(urls).toContain(`/api/v1/dashboard/summary?${query}`);
    expect(urls).toContain(`/api/v1/dashboard/calls-per-day?${query}&days=14`);

    fetchMock.mockClear();
    const file = await api.exportCallsCsv(filters);
    expect(callOf().url).toBe(`/api/v1/dashboard/export/calls.csv?${query}`);
    expect(file.filename).toBe("calls.csv");
  });

  it("encodes ids placed in the path", async () => {
    await api.getCallHistory("PT 1/2");
    expect(callOf().url).toBe("/api/v1/patients/PT%201%2F2/call-history");
  });
});
