import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { setAuthToken } from "../../api/http";
import { createMockApi } from "../../api/mock/mockApi";
import { renderApp } from "../../test/render";

/**
 * Seed (src/api/mock/seedData.ts): every item was assigned by the system from its concern. General
 * callbacks went to Sam Staff, escalations and follow-ups to Carlos Coordinator (Staff
 * Coordinator); one callback (w-8) found nobody and waits unassigned.
 */
describe("Worklist", () => {
  it("groups items by type with counts, showing what is still to do unless asked for done ones", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff_coordinator" });

    const tabs = await screen.findByRole("tablist", { name: "Worklist type" });
    expect(within(tabs).getByRole("tab", { name: "Escalations 2" })).toBeInTheDocument();
    expect(within(tabs).getByRole("tab", { name: "Follow-ups 3" })).toBeInTheDocument();
    expect(screen.getByLabelText("Showing")).toHaveTextContent("Showing everyone's items · still to do");
    await user.selectOptions(screen.getByLabelText("Progress"), "all");
    expect(within(tabs).getByRole("tab", { name: "Follow-ups 4" })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Progress"), "done");
    expect(within(tabs).getByRole("tab", { name: "Follow-ups 1" })).toBeInTheDocument();
    await user.click(within(tabs).getByRole("tab", { name: "Follow-ups 1" }));
    expect(screen.getByRole("article", { name: /Transport barrier/ })).toHaveTextContent("Resolved");
  });

  it("shows no priority on items, even to a coordinator", async () => {
    renderApp({ route: "/worklist", role: "staff_coordinator" });

    const card = await screen.findByRole("article", { name: /Clinical question for a nurse/ });
    expect(within(card).queryByLabelText(/Priority/)).not.toBeInTheDocument();
    expect(within(card).queryByText(/^P[0-3]$/)).not.toBeInTheDocument();
  });

  it("shows each item assigned automatically by its concern, to a person and a role", async () => {
    renderApp({ route: "/worklist", role: "staff_coordinator" });
    const card = await screen.findByRole("article", { name: /Clinical question for a nurse for MRN-003/ });
    expect(card).toHaveTextContent("Clinical or medication question");
    expect(card).toHaveTextContent("assigned automatically");
    expect(card).toHaveTextContent("Assigned toCarlos Coordinator (Staff Coordinator)");
    // Assigned automatically: shown as text, with no dropdown to change it.
    expect(within(card).queryByLabelText(/^Assigned to, for/)).not.toBeInTheDocument();
  });

  it("has no Claim at all: no button, no claimed filter, no claim help", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff" });
    await user.click(await screen.findByRole("tab", { name: /Callbacks/ }));
    const card = await screen.findByRole("article", { name: /Busy, call back later/ });
    expect(within(card).queryByRole("button", { name: "Claim" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Show only my claimed items/)).not.toBeInTheDocument();
    expect(screen.queryByText(/What happens when I claim/)).not.toBeInTheDocument();
    const whose = screen.getByLabelText("Whose items");
    expect(within(whose).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Everyone's items",
      "Only items assigned to me",
      "Items not assigned to anyone yet",
    ]);
    expect(card).toHaveTextContent("General callback");
    expect(card).toHaveTextContent("Assigned toSam Staff (Staff");
  });

  it("lets a coordinator assign only an item nobody could be given, from the unassigned queue", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff_coordinator" });
    await user.click(await screen.findByRole("tab", { name: /Callbacks/ }));

    const card = await screen.findByRole("article", { name: /Wants to talk to family first/ });
    const assign = await within(card).findByLabelText(/^Assigned to, for/);
    await within(assign).findByRole("option", { name: /Sam Staff/ });
    await user.selectOptions(assign, "u-staff");
    expect(await screen.findByText("Assigned to Sam Staff.")).toBeInTheDocument();
    // Once someone holds it, it is text like every other item.
    const assigned = screen.getByRole("article", { name: /Wants to talk to family first/ });
    expect(within(assigned).queryByLabelText(/^Assigned to, for/)).not.toBeInTheDocument();
    expect(assigned).toHaveTextContent("Assigned toSam Staff");
  });

  it("shows staff only their own items; they start and resolve them, and cannot set callbacks", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    setAuthToken("mock-token-u-coordinator");
    await api.assignWorklistItem("w-3", "u-staff");
    renderApp({ route: "/worklist", role: "staff", api });

    const card = await screen.findByRole("article", { name: /Clinical question for a nurse for MRN-003/ });
    expect(within(card).queryByLabelText(/^Assigned to, for/)).not.toBeInTheDocument(); // text, not a dropdown
    expect(card).toHaveTextContent("Assigned toSam Staff");
    expect(within(card).queryByLabelText("Call back at")).not.toBeInTheDocument();
    // Another person's item is not even listed for Staff.
    expect(screen.queryByRole("article", { name: /Patient asked for a person/ })).not.toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: "Start Work" }));
    expect(await screen.findByText("Work started: the item is in progress.")).toBeInTheDocument();
    const started = screen.getByRole("article", { name: /Clinical question for a nurse for MRN-003/ });
    expect(started).toHaveTextContent("In Progress");
    expect(within(started).queryByRole("button", { name: "Start Work" })).not.toBeInTheDocument();

    await user.click(within(started).getByRole("button", { name: "Resolve" }));
    await user.type(within(started).getByLabelText("What was done"), "Nurse answered; patient wants the visit");
    await user.click(within(started).getByLabelText("Call this patient again"));
    await user.click(within(started).getByRole("button", { name: "Mark resolved" }));
    expect(await screen.findByText("Item resolved. The patient is back in the daily calls.")).toBeInTheDocument();
  });

  it("filters to the items assigned to me, or to items nobody has yet", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff_coordinator" });
    const tabs = await screen.findByRole("tablist", { name: "Worklist type" });
    await user.selectOptions(screen.getByLabelText("Whose items"), "mine");
    // Both escalations went to the coordinator; callbacks went to Staff.
    expect(within(tabs).getByRole("tab", { name: "Escalations 2" })).toBeInTheDocument();
    expect(within(tabs).getByRole("tab", { name: "Callbacks 0" })).toBeInTheDocument();
    await user.click(within(tabs).getByRole("tab", { name: "Callbacks 0" }));
    expect(screen.getByText("No callbacks here: only items assigned to me, still to do.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Whose items"), "unassigned");
    expect(within(tabs).getByRole("tab", { name: "Escalations 0" })).toBeInTheDocument();
    expect(within(tabs).getByRole("tab", { name: "Callbacks 1" })).toBeInTheDocument();
  });

  it("alerts the Admin to items nobody could be assigned, and opens that queue", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "admin" });
    const alert = await screen.findByText(
      /One Worklist item could not be assigned because no active authorized user was available\./,
    );
    await user.click(within(alert.closest(".banner") ?? alert.parentElement!).getByRole("button", { name: "Show the unassigned queue" }));
    expect(screen.getByLabelText("Whose items")).toHaveValue("unassigned");
    await user.click(screen.getByRole("tab", { name: "Callbacks 1" }));
    const card = screen.getByRole("article", { name: /Wants to talk to family first/ });
    expect(card).toHaveTextContent("Unassigned");
    expect(card).toHaveTextContent(/no active Staff Coordinator is\s*available/);
  });

  it("opens the item a link points to (e.g. from the chat), on its tab", async () => {
    renderApp({ route: "/worklist?item=w-2", role: "staff_coordinator" });
    const card = await screen.findByRole("article", { name: /Busy, call back later/ });
    expect(card).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("tab", { name: /Callbacks/ })).toHaveAttribute("aria-selected", "true");
  });

  it("tells staff when a linked item is assigned to someone else", async () => {
    renderApp({ route: "/worklist?item=w-3", role: "staff" });
    expect(await screen.findByText(/That worklist item is not one you can open/)).toBeInTheDocument();
  });

  it("lets a coordinator book an appointment from an item", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff_coordinator" });

    const card = await screen.findByRole("article", { name: /Clinical question for a nurse for MRN-003/ });
    await user.click(within(card).getByRole("button", { name: "Book appointment" }));
    const form = await within(card).findByRole("region", { name: "Book an appointment for MRN-003" });
    // Only a date and a time: the care gap comes from the campaign, and there is no visit type.
    expect(await within(form).findByLabelText("Date")).toBeInTheDocument();
    expect(within(form).queryByLabelText("Care gap")).not.toBeInTheDocument();
    expect(within(form).queryByLabelText("Visit type")).not.toBeInTheDocument();
    expect(form).toHaveTextContent("the campaign's care gap");

    const time = within(form).getByLabelText("Time");
    expect(time).toBeDisabled(); // the date comes first
    const date = within(form).getByLabelText("Date");
    const [firstDay] = within(date).getAllByRole("option", { name: /^\w{3}, \w{3} \d{1,2}, \d{4}$/ }); // day and date only
    await user.selectOptions(date, firstDay!);
    expect(time).toBeEnabled();
    const offered = within(time).getAllByRole("option", { name: /\d:\d\d (AM|PM)/ });
    expect(offered.length).toBeGreaterThan(0);
    expect(time).not.toHaveTextContent(/Northside|Dr\. Chen/); // no clinic name
    await user.selectOptions(time, offered[0]!);
    await user.click(within(form).getByRole("button", { name: "Book appointment" }));

    expect(await screen.findByText(/Appointment booked. Confirmation CONF-/)).toBeInTheDocument();
  });

  it("Start Chat, next to Book appointment, opens the Chat page on behalf of the item and starts there", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff_coordinator" });
    const card = await screen.findByRole("article", { name: /Clinical question for a nurse for MRN-003/ });
    const actions = within(card).getAllByRole("button").concat(within(card).getAllByRole("link"));
    expect(actions.some((el) => el.textContent === "Book appointment")).toBe(true);
    await user.click(within(card).getByRole("link", { name: /Start Chat/ }));

    // The Chat page, with one line saying whose behalf the chat is on.
    expect(await screen.findByRole("heading", { name: "Chat", level: 1 })).toBeInTheDocument();
    expect(await screen.findByRole("note")).toHaveTextContent(/Chat on behalf of Worklist item WL-.+ · /);
    // The conversation has started by itself: the agent speaks first.
    const live = await screen.findByRole("list", { name: "Live conversation" });
    await vi.waitFor(() => expect(within(live).getAllByText("Agent").length).toBeGreaterThan(0));
    expect(screen.getByLabelText("What the patient says")).toBeEnabled();
  });

  it("shows the campaign coordinator the worklist without any actions", async () => {
    renderApp({ route: "/worklist", role: "campaign_coordinator" });

    const card = await screen.findByRole("article", { name: /Clinical question for a nurse/ });
    expect(screen.getByText(/Staff and Staff Coordinators work these items/)).toBeInTheDocument();
    expect(within(card).queryByLabelText(/^Assigned to, for/)).not.toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Resolve" })).not.toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Book appointment" })).not.toBeInTheDocument();
    expect(within(card).queryByLabelText("Call back at")).not.toBeInTheDocument();
  });
});
