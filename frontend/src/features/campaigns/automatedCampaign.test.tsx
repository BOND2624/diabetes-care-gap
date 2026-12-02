import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { scenarioMix } from "../../api/mock/mockScenarios";
import { setInput } from "../../test/helpers";
import { renderApp } from "../../test/render";

describe("automated campaigns", () => {
  it("mixes scenarios exactly as the backend does", () => {
    // app/outreach/scenarios.py mix(16)
    expect(scenarioMix(16)).toEqual([
      "books",
      "callback_then_books",
      "no_answer_then_books",
      "clinical_question",
      "books",
      "transport_barrier",
      "cost_barrier",
      "wants_a_person",
      "books",
      "declines",
      "never_answers",
      "opt_out",
      "books",
      "already_done",
      "callback_then_books",
      "no_answer_then_books",
    ]);
    expect(scenarioMix(5, 5)).toEqual(scenarioMix(10).slice(5));
  });

  it("lets the Admin start an automated campaign whose patients get scenarios that can be changed", async () => {
    const user = userEvent.setup();
    const { api } = renderApp({ route: "/campaigns/new", role: "admin" });

    await user.type(await screen.findByLabelText("Campaign name"), "Simulated kidney follow-up");
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "KED");
    setInput("Start date", "2099-12-01");
    setInput("End date", "2099-12-31");
    const list = screen.getByRole("region", { name: "Eligible patients" });
    await within(list).findByRole("table", { name: "Eligible patients" });
    expect(screen.getByRole("radio", { name: "Normal" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "Automated (simulation)" }));
    await user.click(screen.getByRole("button", { name: "Start campaign" }));

    expect(await screen.findByRole("heading", { name: "Simulated kidney follow-up" })).toBeInTheDocument();
    const details = screen.getByRole("region", { name: "Campaign details" });
    await vi.waitFor(() => expect(details).toHaveTextContent("Automated (simulated patients)"));
    expect(screen.getByText(/the agent talks on its own to a simulated patient/)).toBeInTheDocument();

    const members = screen.getByRole("region", { name: "Campaign members" });
    const selects = await within(members).findAllByRole("combobox", { name: /^Scenario for MRN-/ });
    expect(selects.length).toBeGreaterThan(0);
    expect((selects[0] as HTMLSelectElement).value).toBe("books");

    await user.selectOptions(selects[0]!, "crisis");
    await vi.waitFor(async () => {
      const campaigns = await api.listCampaigns();
      const created = campaigns.find((c) => c.name === "Simulated kidney follow-up")!;
      const saved = await api.listCampaignMembers(created.id);
      expect(saved.some((member) => member.scenario === "crisis")).toBe(true);
    });
  });

  it("shows no scenario column on a normal campaign", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin" });
    const members = await screen.findByRole("region", { name: "Campaign members" });
    await within(members).findByRole("table");
    expect(within(members).queryByRole("columnheader", { name: "Scenario" })).not.toBeInTheDocument();
  });
});
