import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError } from "../../api/http";
import { createMockApi } from "../../api/mock/mockApi";
import type { CampaignCapacity } from "../../api/types";
import { renderApp } from "../../test/render";

/**
 * Mock data (src/api/mock/seedData.ts): campaign c-1 targets HbA1c, a primary-care visit. 7 of
 * its eligible patients still need one, and only 5 primary-care slots are free in its dates.
 */

function capacityOf(needing: number, schedulable: number, overrides: Partial<CampaignCapacity> = {}): CampaignCapacity {
  return {
    canSchedule: true,
    eligible: needing + 3,
    needingVisit: needing,
    availableSlots: schedulable,
    schedulable,
    remaining: needing - schedulable,
    remainingCapacity: 0,
    totalSlots: schedulable + 2,
    bookedSlots: 0,
    reservedSlots: 0,
    services: [
      {
        service: "hba1c_lab",
        label: "HbA1c test",
        needing,
        freeSlots: schedulable + 2,
        neededByOtherCampaigns: 2,
        available: schedulable,
        schedulable,
        shortfall: needing - schedulable,
      },
    ],
    schedulableMemberIds: [],
    unscheduledMemberIds: [],
    ...overrides,
  };
}

describe("Campaign page loading indicators", () => {
  it("shows skeletons while the campaign loads and removes them once it has loaded", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin", api: createMockApi({ latencyMs: 50 }) });

    expect(screen.getByText("Loading campaign…")).toBeInTheDocument();
    expect(document.querySelectorAll(".skeleton-avatar").length).toBeGreaterThan(0);

    expect(await screen.findByRole("tablist", { name: "Members" })).toBeInTheDocument();
    expect(screen.queryByText("Loading campaign…")).not.toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Schedule availability" })).toBeInTheDocument();
    await screen.findByText(/5 of 7 patients still needing a visit can be booked/);
    expect(document.querySelectorAll(".skeleton").length).toBe(0);
  });

  it("shows skeleton rows in the schedule card while availability is checked", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () => new Promise(() => {}); // never answers
    renderApp({ route: "/campaigns/c-1", role: "admin", api });

    const panel = await screen.findByRole("region", { name: "Schedule availability" });
    expect(within(panel).getByText("Checking the time duration, call slots and patient list…")).toBeInTheDocument();
    expect(panel.querySelectorAll(".skeleton").length).toBeGreaterThan(0);
  });

  it("still shows the error and Try again when the campaign cannot load", async () => {
    const api = createMockApi();
    api.getCampaign = () => Promise.reject(new ApiError(500, "The server had a problem."));
    renderApp({ route: "/campaigns/c-1", role: "admin", api });

    expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByText("Loading campaign…")).not.toBeInTheDocument();
  });
});

describe("Schedule availability", () => {
  it("counts the one clinic's slots against the campaign, and the Admin adds slots there", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/c-1", role: "admin" });

    expect(await screen.findByText("2 patients have no slot.")).toBeInTheDocument();
    const panel = screen.getByRole("region", { name: "Schedule availability" });
    const row = within(panel).getByRole("row", { name: /HbA1c test/ });
    expect(row).toHaveTextContent("HbA1c test7502"); // need 7, free 5, held 0, short 2
    // One clinic offers every visit, so the panel has one row: no other clinic is offered here.
    expect(panel.querySelectorAll("tbody tr")).toHaveLength(1);

    await user.click(within(row).getByRole("button", { name: "Add 2 HbA1c test slots" }));

    expect(await screen.findByText("2 HbA1c test slots added.")).toBeInTheDocument();
    expect(await screen.findByText("Enough slots.")).toBeInTheDocument();
    expect(screen.queryByText(/no slot\./)).not.toBeInTheDocument();
  });

  it("marks each member: slot available, no slot, or no visit needed", async () => {
    renderApp({ route: "/campaigns/c-1", role: "staff" });
    const members = await screen.findByRole("region", { name: "Campaign members" });
    await within(members).findAllByText("Slot available");
    expect(within(members).getAllByText("Slot available")).toHaveLength(5);
    expect(within(members).getAllByText("No slot")).toHaveLength(2);
    // MRN-001's HbA1c visit is already booked, and most patients need a different visit.
    expect(within(members).getAllByText("No visit needed").length).toBeGreaterThan(0);
  });

  it("shows slots held for other campaigns and uses the singular for one patient", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(5, 4));
    renderApp({ route: "/campaigns/c-1", role: "staff", api });

    expect(await screen.findByText("1 patient has no slot.")).toBeInTheDocument();
    const row = screen.getByRole("row", { name: /HbA1c test/ });
    expect(row).toHaveTextContent("HbA1c test5621"); // need 5, free 6, held 2, short 1
    expect(screen.getByText(/Ask an Admin to add slots/)).toBeInTheDocument();
  });

  it("says when there are enough slots", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(3, 3));
    renderApp({ route: "/campaigns/c-1", role: "staff", api });

    expect(await screen.findByText("Enough slots.")).toBeInTheDocument();
    expect(screen.getByText(/All 3 patients still needing a visit can be booked/)).toBeInTheDocument();
  });

  it("shows nothing to warn about before anyone needs a visit", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(0, 0));
    renderApp({ route: "/campaigns/c-1", role: "staff", api });

    await screen.findAllByText("Short by");
    expect(screen.queryByText(/no slot\./)).not.toBeInTheDocument();
    expect(screen.queryByText("Enough slots.")).not.toBeInTheDocument();
  });

  it("does not warn about slots for a campaign whose dates have ended", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () =>
      Promise.resolve(capacityOf(9, 0, { canSchedule: false, services: [], remaining: 0, availableSlots: 0 }));
    const real = api.getCampaign;
    api.getCampaign = async (id) => ({ ...(await real(id)), endDate: "2020-01-31" });
    renderApp({ route: "/campaigns/c-1", role: "admin", api });

    const panel = await screen.findByRole("region", { name: "Schedule availability" });
    expect(await within(panel).findByText(/This campaign's dates have ended/)).toBeInTheDocument();
    expect(screen.queryByText(/no slot\./)).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /Add/ })).not.toBeInTheDocument();
    // Members say the campaign is over, not that they need no visit.
    const members = screen.getByRole("region", { name: "Campaign members" });
    expect((await within(members).findAllByText("Campaign over")).length).toBeGreaterThan(0);
    expect(within(members).queryByText("No visit needed")).not.toBeInTheDocument();
  });

  it("says a campaign closed early is completed, not over", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () =>
      Promise.resolve(capacityOf(9, 0, { canSchedule: false, services: [], remaining: 0, availableSlots: 0 }));
    const real = api.getCampaign;
    api.getCampaign = async (id) => ({ ...(await real(id)), status: "completed", endDate: "2099-01-08" });
    renderApp({ route: "/campaigns/c-1", role: "admin", api });

    const panel = await screen.findByRole("region", { name: "Schedule availability" });
    expect(
      await within(panel).findByText(
        "This campaign is completed, so no more visits are booked for it.",
      ),
    ).toBeInTheDocument();
    expect(within(panel).queryByText(/dates have ended/)).not.toBeInTheDocument();
    const members = screen.getByRole("region", { name: "Campaign members" });
    expect((await within(members).findAllByText("Campaign completed")).length).toBeGreaterThan(0);
    expect(within(members).queryByText("Campaign over")).not.toBeInTheDocument();
  });
});

describe("Add Patients", () => {
  it("is disabled, with the reason, when no appointment capacity is left", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin" });
    const control = await screen.findByLabelText("Add patients");
    await vi.waitFor(() => expect(control).toHaveTextContent("Remaining appointment capacity: 0"));
    expect(control).toHaveTextContent(/Patients selected: \d+/);
    const button = within(control).getByRole("button", { name: "Add Patients" });
    expect(button).toBeDisabled();
    expect(control).toHaveTextContent(
      "Additional patients cannot be added because no appointment slots are currently available for this care gap and campaign period.",
    );
  });

  it("adds patients up to the capacity left, and the server checks it again", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(3, 3, { remainingCapacity: 1 }));
    const sent: string[][] = [];
    api.listCampaignCandidates = () =>
      Promise.resolve(
        ["MRN-005", "MRN-025"].map((patientToken) => ({
          patientToken,
          fullName: patientToken,
          hospital: "",
          eligible: true,
          exclusionReason: null,
          selectable: true,
          enrolledIn: null,
          isMember: false,
        })),
      );
    api.addCampaignPatients = (_id, ids) => {
      sent.push(ids);
      return Promise.resolve({ added: ids.length, rejected: [], remainingCapacity: 0 });
    };
    renderApp({ route: "/campaigns/c-1", role: "admin", api });
    const control = await screen.findByLabelText("Add patients");
    const button = await within(control).findByRole("button", { name: "Add Patients" });
    await vi.waitFor(() => expect(button).toBeEnabled());
    await user.click(button);

    const panel = await screen.findByRole("region", { name: "Add patients to the campaign" });
    const first = await within(panel).findByRole("checkbox", { name: /Add MRN-005/ });
    const second = within(panel).getByRole("checkbox", { name: /Add MRN-025/ });
    await user.click(first);
    expect(second).toBeDisabled(); // one slot left: one patient
    await user.click(within(panel).getByRole("button", { name: "Add 1 patient" }));
    await vi.waitFor(() => expect(sent).toEqual([["MRN-005"]]));
  });

  it("refuses with the server's reason when capacity ran out meanwhile", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(3, 3, { remainingCapacity: 2 }));
    api.listCampaignCandidates = () =>
      Promise.resolve([
        { patientToken: "MRN-025", fullName: "MRN-025", hospital: "", eligible: true, exclusionReason: null, selectable: true, enrolledIn: null, isMember: false },
      ]);
    api.addCampaignPatients = () =>
      Promise.reject(
        new ApiError(409, "Additional patients cannot be added because no appointment slots are currently available for this care gap and campaign period."),
      );
    renderApp({ route: "/campaigns/c-1", role: "admin", api });
    const control = await screen.findByLabelText("Add patients");
    const button = await within(control).findByRole("button", { name: "Add Patients" });
    await vi.waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    const panel = await screen.findByRole("region", { name: "Add patients to the campaign" });
    await user.click(await within(panel).findByRole("checkbox", { name: /Add MRN-025/ }));
    await user.click(within(panel).getByRole("button", { name: "Add 1 patient" }));
    expect(await within(panel).findByText(/no appointment slots are currently available/)).toBeInTheDocument();
  });

  it("is the Admin's: a Campaign Coordinator sees the counts and who decides, with no button", async () => {
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator" });
    const control = await screen.findByLabelText("Add patients");
    await vi.waitFor(() => expect(control).toHaveTextContent(/Patients selected: \d+/));
    expect(within(control).queryByRole("button")).not.toBeInTheDocument();
    expect(control).toHaveTextContent("Only the Admin can select or unselect patients");
    const members = screen.getByRole("region", { name: "Campaign members" });
    expect(within(members).queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
  });
});

describe("Admin selects and unselects patients", () => {
  it("changes the coordinator's proposed list while reviewing", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const real = api.getCampaign;
    api.getCampaign = async (id) => ({ ...(await real(id)), status: "submitted" });
    api.listCampaignCandidates = () =>
      Promise.resolve(
        [
          ["MRN-001", true],
          ["MRN-005", false],
        ].map(([patientToken, isMember]) => ({
          patientToken: patientToken as string,
          fullName: patientToken as string,
          hospital: "",
          eligible: true,
          exclusionReason: null,
          selectable: true,
          enrolledIn: null,
          isMember: isMember as boolean,
        })),
      );
    const sent: string[][] = [];
    api.setCampaignSelection = async (id, ids) => {
      sent.push(ids);
      return { campaign: await real(id), selectedCount: ids.length, rejected: [] };
    };
    renderApp({ route: "/campaigns/c-1", role: "admin", api });
    await user.click(await screen.findByRole("button", { name: "Change patients" }));
    const panel = await screen.findByRole("region", { name: "Change the campaign's patients" });
    const proposed = await within(panel).findByRole("checkbox", { name: /MRN-001/ });
    expect(proposed).toBeChecked(); // the coordinator's proposal
    await user.click(proposed);
    expect(within(panel).getByRole("button", { name: /Save selection/ })).toBeDisabled(); // at least one
    await user.click(within(panel).getByRole("checkbox", { name: /MRN-005/ }));
    await user.click(within(panel).getByRole("button", { name: "Save selection (1 patient)" }));
    await vi.waitFor(() => expect(sent).toEqual([["MRN-005"]]));
  });

  it("removes a patient from a running campaign after a confirmation", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const removed: string[][] = [];
    api.removeCampaignPatients = (_id, ids) => {
      removed.push(ids);
      return Promise.resolve(ids.length);
    };
    renderApp({ route: "/campaigns/c-1", role: "admin", api });
    const members = await screen.findByRole("region", { name: "Campaign members" });
    const [first] = await within(members).findAllByRole("button", { name: /^Remove MRN-/ });
    const token = first!.getAttribute("aria-label")!.replace("Remove ", "");
    await user.click(first!);
    const confirm = within(members).getByRole("group", { name: `Confirm removing ${token}` });
    expect(confirm).toHaveTextContent("The agent will not call them again.");
    await user.click(within(confirm).getByRole("button", { name: "Yes, remove" }));
    await vi.waitFor(() => expect(removed).toEqual([[token]]));
  });
});

describe("Slots available alert", () => {
  it("tells the Admin how many slots are free and opens Add Patients from the alert", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(3, 3, { remainingCapacity: 3 }));
    renderApp({ route: "/campaigns/c-1", role: "admin", api });
    const alert = await screen.findByText(/3 appointment slots are available/);
    const banner = alert.closest(".banner") as HTMLElement;
    expect(banner).toHaveTextContent("You can add up to 3 more patients.");
    await user.click(within(banner).getByRole("button", { name: "Add patients now" }));
    expect(await screen.findByRole("region", { name: "Add patients to the campaign" })).toBeInTheDocument();
  });

  it("tells a Campaign Coordinator that only the Admin can add them", async () => {
    const api = createMockApi();
    api.getCampaignCapacity = () => Promise.resolve(capacityOf(3, 3, { remainingCapacity: 1 }));
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator", api });
    const alert = await screen.findByText(/1 appointment slot is available/);
    const banner = alert.closest(".banner") as HTMLElement;
    expect(banner).toHaveTextContent("Up to 1 more patient can be added; only the Admin can add them.");
    expect(within(banner).queryByRole("button")).not.toBeInTheDocument();
  });

  it("is not shown when no slot is free", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin" });
    const control = await screen.findByLabelText("Add patients");
    await vi.waitFor(() => expect(control).toHaveTextContent("Remaining appointment capacity: 0"));
    expect(screen.queryByText(/appointment slots? (is|are) available/)).not.toBeInTheDocument();
  });
});
