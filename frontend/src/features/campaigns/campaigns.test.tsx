import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { setInput } from "../../test/helpers";
import { renderApp } from "../../test/render";
import { validateCampaign, EMPTY_CAMPAIGN } from "./campaignValidation";

describe("campaign validation", () => {
  it("asks for every required value and keeps the window ordered", () => {
    const errors = validateCampaign({ ...EMPTY_CAMPAIGN, callingWindowStart: "18:00", callingWindowEnd: "09:00", maxAttempts: "0" });
    expect(errors).toMatchObject({
      name: "Enter a campaign name.",
      careGapCodes: "Choose a care gap.",
      startDate: "Enter a start date.",
      callingWindowEnd: "The end time must be after the start time.",
      maxAttempts: "Enter a whole number from 1 to 10.",
    });
  });

  it("allows one care gap per campaign", () => {
    const values = { ...EMPTY_CAMPAIGN, name: "X", startDate: "2099-01-01", endDate: "2099-02-01" };
    expect(validateCampaign({ ...values, careGapCodes: ["Eye"] }).careGapCodes).toBeUndefined();
    expect(validateCampaign({ ...values, careGapCodes: ["Eye", "PCP"] }).careGapCodes).toBe(
      "Choose one care gap: one campaign per care gap.",
    );
  });

  it("refuses a start date in the past, except an edited draft's saved one", () => {
    const values = { ...EMPTY_CAMPAIGN, name: "X", careGapCodes: ["Eye"], startDate: "2026-11-01", endDate: "2026-12-31" };
    expect(validateCampaign(values, { today: "2026-11-17" }).startDate).toBe("The start date cannot be in the past.");
    expect(validateCampaign(values, { today: "2026-11-17", savedStartDate: "2026-11-01" }).startDate).toBeUndefined();
    expect(validateCampaign({ ...values, startDate: "2026-11-17" }, { today: "2026-11-17" }).startDate).toBeUndefined();
  });
});

describe("Campaigns screens", () => {
  it("lists campaigns with status and care-gap labels", async () => {
    renderApp({ route: "/campaigns", role: "staff" });
    const row = await screen.findByRole("row", { name: /Kidney Screening Outreach/ });
    expect(row).toHaveTextContent("Kidney screening");
    expect(row).toHaveTextContent("Draft");
    // Staff can look but not create.
    expect(screen.queryByRole("link", { name: "New campaign" })).not.toBeInTheDocument();
  });

  it("picks the care gap from one dropdown, not tick boxes", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    const select = await screen.findByLabelText("Care gap to close");
    expect(select.tagName).toBe("SELECT");
    expect(select).toHaveValue("");
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await user.selectOptions(select, "Eye");
    await user.selectOptions(select, "A1c");
    expect(select).toHaveValue("A1c"); // the new choice replaces the old one
  });

  it("starts a new campaign from the Admin's Settings", async () => {
    // Mock Settings: window 09:00-17:00, 200 calls a day, 3 calls per patient.
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    expect(await screen.findByLabelText("Calling window end")).toHaveValue("17:00");
    expect(screen.getByLabelText("Calling window start")).toHaveValue("09:00");
    expect(screen.queryByLabelText("Daily call limit")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Maximum calls per patient")).toHaveValue(3);
  });

  it("lets a coordinator create a draft for the ticked patients, and needs at least one", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });

    await user.click(await screen.findByRole("button", { name: "Create draft" }));
    expect(screen.getByText("Choose a care gap.")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Campaign name"), "Kidney screening follow-up");
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "KED");
    setInput("Start date", "2099-12-01");
    setInput("End date", "2099-12-31");
    const list = screen.getByRole("region", { name: "Eligible patients" });
    await within(list).findByRole("table", { name: "Eligible patients" });
    // Everyone starts ticked; untick them all to see that at least one is needed.
    await user.click(within(list).getByRole("checkbox", { name: "Select All" }));
    await user.click(screen.getByRole("button", { name: "Create draft" }));
    expect(within(list).getByRole("alert")).toHaveTextContent(
      "Select at least one eligible patient before creating the campaign.",
    );
    expect(screen.queryByRole("heading", { name: "Kidney screening follow-up" })).not.toBeInTheDocument();

    await user.click(within(list).getAllByRole("checkbox", { name: /^Select MRN-/ })[0]!);
    expect(within(list).queryByRole("alert")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create draft" }));

    expect(await screen.findByRole("heading", { name: "Kidney screening follow-up" })).toBeInTheDocument();
    const details = screen.getByRole("region", { name: "Campaign details" });
    await vi.waitFor(() => expect(details).toHaveTextContent("Kidney screening"));
    // Exactly the ticked patient is called.
    const members = screen.getByRole("region", { name: "Campaign members" });
    expect(await within(members).findByRole("tab", { name: /Patients 1/ })).toBeInTheDocument();
  });
  it("does not create a campaign that starts in the past", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    await user.type(await screen.findByLabelText("Campaign name"), "Late start");
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "Eye");
    setInput("Start date", "2020-01-06");
    setInput("End date", "2099-12-31");
    await user.click(screen.getByRole("button", { name: "Create draft" }));
    expect(screen.getByText("The start date cannot be in the past.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Late start" })).not.toBeInTheDocument();
  });

  it("changes an edited draft's care gap, and who is called with it", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/c-3/edit", role: "campaign_coordinator" });
    expect(await screen.findByText(/Changing it changes who is called/)).toBeInTheDocument();
    expect(screen.getByLabelText("Care gap to close")).toHaveValue("KED");
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "A1c");
    // A new care gap starts with everyone who can be called ticked; untick the ones not to call.
    const list = screen.getByRole("region", { name: "Eligible patients" });
    const boxes = await within(list).findAllByRole("checkbox", { name: /^Select MRN-/ });
    const enabled = boxes.filter((box) => !(box as HTMLInputElement).disabled);
    expect(enabled.every((box) => (box as HTMLInputElement).checked)).toBe(true);
    await user.click(within(list).getByRole("checkbox", { name: "Select All" }));
    await user.click(within(list).getByRole("checkbox", { name: /^Select MRN-005/ }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    const details = await screen.findByRole("region", { name: "Campaign details" });
    await vi.waitFor(() => expect(details).toHaveTextContent("HbA1c test"));
  });

  it("does not let a patient already in another active campaign for the care gap be ticked", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    await user.selectOptions(await screen.findByLabelText("Care gap to close"), "A1c");
    const list = screen.getByRole("region", { name: "Eligible patients" });
    const enrolled = await within(list).findByRole("checkbox", { name: /^Select MRN-001/ });
    expect(enrolled).toBeDisabled();
    expect(enrolled.closest("tr")).toHaveTextContent("already in “Overdue HbA1c Test Outreach”");
    // Everyone starts ticked, but only the patients who can be called.
    const ticked = within(list)
      .getAllByRole("checkbox", { name: /^Select MRN-/ })
      .filter((box) => (box as HTMLInputElement).checked)
      .map((box) => box.getAttribute("aria-label")!.split(" ")[1]);
    expect(ticked).toEqual(["MRN-005", "MRN-025"]);
    expect(enrolled).not.toBeChecked();
  });
  it("lays out the new campaign form as agreed, with the eligible patients and a search box", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    const name = await screen.findByLabelText("Campaign name");
    const description = screen.getByLabelText("Campaign description");
    const gap = screen.getByLabelText("Care gap to close");
    const start = screen.getByLabelText("Start date");
    const list = screen.getByRole("region", { name: "Eligible patients" });
    const inOrder = [name, description, gap, start, list];
    for (let i = 1; i < inOrder.length; i++) {
      expect(inOrder[i - 1]!.compareDocumentPosition(inOrder[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(list).toHaveTextContent("Choose the care gap to see the patients");

    await user.selectOptions(gap, "KED");
    const table = await within(list).findByRole("table", { name: "Eligible patients" });
    const count = within(table).getAllByRole("row").length - 1;
    expect(count).toBeGreaterThan(1);
    // Select All is ticked by default; the user unticks whoever should not be called.
    expect(list).toHaveTextContent(`${count} of ${count} eligible patients selected.`);
    expect(within(list).getByRole("checkbox", { name: "Select All" })).toBeChecked();
    await user.click(within(list).getByRole("checkbox", { name: "Select All" }));
    expect(list).toHaveTextContent(`0 of ${count} eligible patients selected.`);
    await user.click(within(list).getByRole("checkbox", { name: "Select All" }));
    expect(list).toHaveTextContent(`${count} of ${count} eligible patients selected.`);
    await user.click(within(table).getAllByRole("checkbox", { name: /^Select MRN-/ })[0]!);
    expect(list).toHaveTextContent(`${count - 1} of ${count} eligible patients selected.`);

    const someone = within(table).getAllByRole("row")[2]!.querySelectorAll("td")[1]!.textContent!; // the MRN
    await user.type(within(list).getByLabelText("Search patients"), someone);
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    expect(table).toHaveTextContent(someone);
  });

  it("gives a coordinator Create draft only, and an Admin Create draft and Start campaign", async () => {
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    expect(await screen.findByRole("button", { name: "Create draft" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start campaign" })).not.toBeInTheDocument();
  });

  it("lets an Admin create and start a campaign in one go", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "admin" });
    await user.type(await screen.findByLabelText("Campaign name"), "Eye exams now");
    await user.type(screen.getByLabelText("Campaign description"), "Overdue retinal exams");
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "KED");
    setInput("Start date", "2099-12-01");
    setInput("End date", "2099-12-31");
    const list = screen.getByRole("region", { name: "Eligible patients" });
    expect(await within(list).findByRole("checkbox", { name: "Select All" })).toBeChecked(); // all ticked already
    await user.click(screen.getByRole("button", { name: "Start campaign" }));

    expect(await screen.findByRole("heading", { name: "Eye exams now" })).toBeInTheDocument();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Campaign details" })).toHaveTextContent("Overdue retinal exams");
  });

  it("shows a coordinator Edit on a draft, and that it waits for an Admin", async () => {
    renderApp({ route: "/campaigns/c-3", role: "campaign_coordinator" });
    expect(await screen.findByRole("link", { name: "Edit" })).toHaveAttribute("href", "/campaigns/c-3/edit");
    expect(screen.getByText(/Waiting for an Admin to approve this campaign/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
  });

  it("lets an Admin approve a draft, which starts it", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/c-3", role: "admin" });
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/Campaign approved: it is running/)).toBeInTheDocument();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("lets an Admin reject a draft with a reason, shown on the campaign", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/c-3", role: "admin" });
    await user.click(await screen.findByRole("button", { name: "Reject" }));
    const form = screen.getByRole("form", { name: "Reject" });
    await user.click(within(form).getByRole("button", { name: "Reject the campaign" }));
    expect(within(form).getByText("Say why the campaign is rejected.")).toBeInTheDocument();

    await user.type(within(form).getByLabelText("Reason for rejecting"), "Dates clash with the clinic closure");
    await user.click(within(form).getByRole("button", { name: "Reject the campaign" }));
    expect(await screen.findByText(/Rejected by an Admin: Dates clash with the clinic closure/)).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
  });

  it("shows neither Approved by nor a dashboard link in the campaign details", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin" });
    const details = await screen.findByRole("region", { name: "Campaign details" });
    expect(details).not.toHaveTextContent("Approved by");
    expect(within(details).queryByRole("link", { name: "View its dashboard" })).not.toBeInTheDocument();
    expect(within(details).getByRole("link", { name: "View this campaign's conversations" })).toBeInTheDocument();
    expect(details).toHaveTextContent("Created by");
  });

  it("has no Actions section: the page shows the details, the slots and the members", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin" });
    const details = await screen.findByRole("region", { name: "Campaign details" });
    const slots = screen.getByRole("region", { name: "Schedule availability" });
    expect(details.compareDocumentPosition(slots) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Campaign actions" })).not.toBeInTheDocument();
    for (const name of ["Build member list", "Submit for approval", "Approve", "Start calling", "Run a calling batch", "Mark completed", "Send back", "Reopen"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    // The dates are in the header only, not repeated in the slot panel.
    expect(within(slots).queryByText("Time duration")).not.toBeInTheDocument();
  });

  it("previews free slots at the one clinic, minus what running campaigns need", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/new", role: "campaign_coordinator" });
    await screen.findByLabelText("Start date");
    setInput("Start date", "2026-11-23");
    setInput("End date", "2026-11-27");
    const preview = await screen.findByRole("region", { name: "Schedule availability" });
    expect(await within(preview).findByText(/Choose the care gap to see/)).toBeInTheDocument();

    // November mock slots: 5 for each care gap, side by side in the one hospital. Kidney
    // screening has its own 5; the HbA1c slots are all needed by the running HbA1c campaign.
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "KED");
    await vi.waitFor(() =>
      expect(preview).toHaveTextContent("5 free appointment slots at the clinic for this care gap, Nov 23, 2026 – Nov 27, 2026."),
    );
    expect(preview).not.toHaveTextContent("Running campaigns already need");

    await user.selectOptions(screen.getByLabelText("Care gap to close"), "A1c");
    const list = screen.getByRole("region", { name: "Eligible patients" });
    expect(await within(list).findByRole("checkbox", { name: "Select All" })).toBeChecked();
    await vi.waitFor(() =>
      expect(preview).toHaveTextContent("Running campaigns already need 5 of them, so 0 are left for this campaign."),
    );
    await vi.waitFor(() => expect(preview).toHaveTextContent(/\d+ selected patients, 0 slots: no patient can be added/));
    expect(preview).toHaveTextContent("ask an Admin to add slots");

    // Kidney screening: 5 slots for more patients than that, so only the first 5 are added.
    await user.selectOptions(screen.getByLabelText("Care gap to close"), "KED");
    await vi.waitFor(() =>
      expect(preview).toHaveTextContent(/\d+ selected patients, 5 slots: only the first 5 will be added and the other \d+ will not/),
    );
    // The agent call plan is for the 5 who will be added, not for everyone ticked.
    const plan = screen.getByRole("region", { name: "Agent call plan" });
    await vi.waitFor(() =>
      expect(plan).toHaveTextContent(/Planned for the 5 patients the free appointment slots allow, of the \d+ ticked/),
    );
    await vi.waitFor(() => expect(within(plan).getByText("Patients still to call").nextSibling).toHaveTextContent("5"));
  });

  it("puts Add Patients on the right of the patients tab, not in the page header", async () => {
    renderApp({ route: "/campaigns/c-1", role: "admin" });
    const members = await screen.findByRole("region", { name: "Campaign members" });
    const tabs = await within(members).findByRole("tablist", { name: "Members" });
    const control = within(members).getByLabelText("Add patients");
    expect(tabs.parentElement).toBe(control.closest(".tabs-actions")!.parentElement); // the same line
    expect(within(control).getByRole("button", { name: /Add Patients|Change patients/ })).toBeInTheDocument();
    const header = screen.getByRole("heading", { level: 1 }).closest("header") ?? document.body;
    expect(header.querySelector(".header-actions .add-patients")).toBeNull();
  });

  it("keeps the daily call limit off the campaign page, as on the form and in Settings", async () => {
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator" });
    const details = await screen.findByRole("region", { name: "Campaign details" });
    expect(details).not.toHaveTextContent("Daily call limit");
  });


  it("shows only the patients the campaign calls, never the excluded ones", async () => {
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator" });

    const tabs = await screen.findByRole("tablist", { name: "Members" });
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Patients 32"]);
    expect(screen.queryByRole("tab", { name: /Excluded/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Prefers mail")).not.toBeInTheDocument();
  });

  it("lets the Admin delete a campaign after confirming, and no one else", async () => {
    const user = userEvent.setup();
    const { api } = renderApp({ route: "/campaigns/c-1", role: "admin" });
    await user.click(await screen.findByRole("button", { name: "Delete" }));
    const confirm = screen.getByRole("region", { name: "Delete the campaign" });
    expect(confirm).toHaveTextContent("It can't be undone.");
    await user.click(within(confirm).getByRole("button", { name: "Delete the campaign" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Campaigns" })).toBeInTheDocument();
    expect((await api.listCampaigns()).some((campaign) => campaign.id === "c-1")).toBe(false);
  });

  it("does not offer Delete to coordinators", async () => {
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator" });
    await screen.findByRole("region", { name: "Campaign details" });
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });


  it("says once, inside the slot panel, that slots are short", async () => {
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator" });
    const slots = await screen.findByRole("region", { name: "Schedule availability" });
    expect(await within(slots).findByText("2 patients have no slot.")).toBeInTheDocument();
    expect(screen.getAllByText(/no slot\./)).toHaveLength(1);
    expect(screen.getAllByText(/Ask an Admin to add slots/)).toHaveLength(1);
    expect(screen.queryByText("Not enough slots.")).not.toBeInTheDocument();
  });

});
