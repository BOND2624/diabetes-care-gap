import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { planCalls, type PlanInputCampaign } from "../../api/mock/mockCallPlan";
import { createMockApi } from "../../api/mock/mockApi";
import type { CallPlan } from "../../api/types";
import { renderApp } from "../../test/render";

/** 09:00-12:00, six calls an hour: 18 slots a day, 4 kept back, 14 for first calls. */
const SETTINGS = { callingWindowStart: "09:00", callingWindowEnd: "12:00", agentCallsPerHour: 6 };

function nextMonday(): Date {
  const day = new Date();
  day.setDate(day.getDate() + 7 - ((day.getDay() + 6) % 7));
  day.setHours(8, 0, 0, 0);
  return day;
}
const MONDAY = nextMonday();
const iso = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
const plusDays = (days: number) => {
  const date = new Date(MONDAY);
  date.setDate(date.getDate() + days);
  return iso(date);
};

function campaign(id: string, patients: number, endDays = 25, overrides: Partial<PlanInputCampaign> = {}): PlanInputCampaign {
  return {
    id,
    name: id,
    startDate: iso(MONDAY),
    endDate: plusDays(endDays),
    callingWindowStart: "09:00",
    callingWindowEnd: "12:00",
    dailyCallLimit: 100,
    patients: Array.from({ length: patients }, (_, i) => `${id}-${String(i).padStart(3, "0")}`),
    ...overrides,
  };
}

const onMonday = (plan: CallPlan) => plan.days.find((day) => day.day === iso(MONDAY));

describe("the mock agent call planner (same rules as the backend)", () => {
  it("gives a lone campaign every slot but the reserve", () => {
    const plan = planCalls([campaign("A", 30)], "A", SETTINGS, MONDAY);
    expect(onMonday(plan)?.firstCalls).toBe(14);
    expect(onMonday(plan)?.reserve).toBe(4);
    expect(plan.planned).toBe(30);
    expect(plan.sharingWith).toEqual([]);
  });

  it("shares each day when a second campaign comes, by patients per day left", () => {
    const a = campaign("A", 30, 11);
    const b = campaign("B", 10, 11);
    const forA = planCalls([a, b], "A", SETTINGS, MONDAY);
    const forB = planCalls([a, b], "B", SETTINGS, MONDAY);
    expect((onMonday(forA)?.firstCalls ?? 0) + (onMonday(forB)?.firstCalls ?? 0)).toBe(14);
    expect(onMonday(forB)?.firstCalls).toBeGreaterThan(0);
    expect(onMonday(forA)?.firstCalls).toBeGreaterThan(onMonday(forB)?.firstCalls ?? 0);
    expect(forA.sharingWith.map((s) => s.campaignName)).toEqual(["B"]);
  });

  it("keeps a campaign's daily call limit and gives the rest to the others", () => {
    const plan = planCalls([campaign("A", 20, 25, { dailyCallLimit: 3 }), campaign("B", 20)], "B", SETTINGS, MONDAY);
    expect(onMonday(plan)?.firstCalls).toBe(11);
    expect(onMonday(plan)?.others).toBe(3);
  });

  it("counts the patients that will not fit before the end date, using the reserve on the last day", () => {
    const plan = planCalls([campaign("A", 40, 1)], "A", SETTINGS, MONDAY);
    expect(plan.planned).toBe(14 + 18);
    expect(plan.wontFit).toBe(40 - 32);
  });
});

describe("the Agent call plan panel", () => {
  it("shows the campaign's plan with a day's calls on the campaign page", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const plan = planCalls([campaign("c-1", 20), campaign("Eye exams", 20)], "c-1", SETTINGS, MONDAY);
    renderApp({ route: "/campaigns/c-1", role: "admin", api: { ...api, getCampaignCallPlan: async () => plan } });
    const panel = await screen.findByRole("region", { name: "Agent call plan" });
    expect(await within(panel).findByText(/Shared with Eye exams/)).toBeInTheDocument();
    expect(await within(panel).findByText("Patients still to call")).toBeInTheDocument();
    const days = within(panel).getByRole("list", { name: "The agent's days, slot by slot" });
    // One row per working day, read out as what happens in it.
    const monday = within(days).getAllByRole("listitem")[0]!;
    expect(monday.getAttribute("aria-label")).toMatch(/first calls planned, \d+ for other campaigns/);
    const [firstDay] = within(days).getAllByRole("button");
    await user.click(firstDay!);
    expect(firstDay).toHaveAttribute("aria-expanded", "true");
    expect(await within(panel).findByLabelText(/^Calls on /)).toBeInTheDocument();
  });

  it("marks the slots of today that passed with no call", () => {
    const afternoon = new Date(MONDAY);
    afternoon.setHours(10, 5);
    const plan = planCalls([campaign("A", 2)], "A", SETTINGS, afternoon);
    const today = onMonday(plan)!;
    expect(today.states.slice(0, 6)).toEqual(["missed", "missed", "missed", "missed", "missed", "missed"]);
    expect(today.states.slice(6, 8)).toEqual(["first", "first"]);
    expect(today.missed).toBe(6);
  });

  it("shows a warning when patients will not fit", async () => {
    const api = createMockApi();
    const full: CallPlan = {
      ...planCalls([campaign("x", 1)], "x", SETTINGS, MONDAY),
      wontFit: 7,
    };
    renderApp({ route: "/campaigns/c-1", role: "admin", api: { ...api, getCampaignCallPlan: async () => full } });
    const panel = await screen.findByRole("region", { name: "Agent call plan" });
    expect(await within(panel).findByRole("alert")).toHaveTextContent("7 patients do not fit");
  });

  it("says when there is nothing to plan", async () => {
    const api = createMockApi();
    const empty = planCalls([], "c-1", SETTINGS, MONDAY);
    renderApp({ route: "/campaigns/c-1", role: "admin", api: { ...api, getCampaignCallPlan: async () => empty } });
    expect(await screen.findByText(/No calls to plan/)).toBeInTheDocument();
  });

  it("says when the plan cannot be loaded", async () => {
    const api = createMockApi();
    renderApp({
      route: "/campaigns/c-1",
      role: "admin",
      api: { ...api, getCampaignCallPlan: async () => Promise.reject(new Error("down")) },
    });
    expect(await screen.findByText(/Could not load the call plan/)).toBeInTheDocument();
  });
});
