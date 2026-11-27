import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../test/render";

/** The changes asked for in the mentor review. Mock data: see src/api/mock/seedData.ts. */

describe("Role permissions screen", () => {
  it("lets an Admin tick and save permissions for one person, then reset them", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/admin/permissions", role: "admin" });

    const form = await screen.findByRole("form", { name: "Module permissions" });
    expect(within(form).getByText(/^Using the .* role defaults\.$/)).toBeInTheDocument();
    const addPatients = within(form).getByRole("checkbox", { name: "Add patients and care gaps" });
    const wasTicked = (addPatients as HTMLInputElement).checked;
    await user.click(addPatients);
    await user.click(within(form).getByRole("button", { name: "Save permissions" }));

    expect(await within(form).findByText(/Permissions saved/)).toBeInTheDocument();
    expect(within(form).getByText("Custom permissions set by an Admin.")).toBeInTheDocument();
    expect(within(form).getByRole("checkbox", { name: "Add patients and care gaps" })).toHaveProperty("checked", !wasTicked);

    await user.click(within(form).getByRole("button", { name: "Reset to role defaults" }));
    expect(await within(form).findByText("Back to the role defaults.")).toBeInTheDocument();
  });

  it("is only for Admins", async () => {
    renderApp({ route: "/admin/permissions", role: "staff_coordinator" });
    expect(await screen.findByRole("heading", { name: "Not authorized" })).toBeInTheDocument();
  });
});

describe("User icon dropdown", () => {
  it("opens with the profile, change password, settings and sign out", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "admin" });

    const icon = await screen.findByRole("button", { name: /Account menu for/ });
    expect(screen.queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
    await user.click(icon);
    const menu = screen.getByRole("group", { name: "Account" });
    expect(within(menu).getByRole("link", { name: "Change password" })).toBeInTheDocument();
    expect(within(menu).getByRole("link", { name: "Settings" })).toBeInTheDocument();
    expect(within(menu).getByRole("button", { name: "Sign out" })).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("group", { name: "Account" })).not.toBeInTheDocument();
  });
});

describe("Campaign schedule availability", () => {
  it("compares patients still needing a visit with free slots of that kind, and lets an Admin add slots", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/campaigns/c-1", role: "admin" });

    const panel = await screen.findByRole("region", { name: "Schedule availability" });
    // The running HbA1c campaign: 7 patients still need a primary-care visit, 5 such slots are free.
    const row = await within(panel).findByRole("row", { name: /HbA1c test/ });
    expect(row).toHaveTextContent("HbA1c test7502");
    await user.click(within(row).getByRole("button", { name: "Add 2 HbA1c test slots" }));

    expect(await within(panel).findByText("2 HbA1c test slots added.")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /^Add / })).not.toBeInTheDocument();
  });

  it("marks each eligible member as having a slot, no slot, or no visit needed", async () => {
    renderApp({ route: "/campaigns/c-1", role: "staff" });
    const members = await screen.findByRole("table", { name: "Eligible members" });
    expect((await within(members).findAllByText("Slot available")).length).toBe(5);
    expect(within(members).getAllByText("No slot")).toHaveLength(2);
  });

  it("asks a non-admin to get an Admin to add slots", async () => {
    renderApp({ route: "/campaigns/c-1", role: "campaign_coordinator" });
    const panel = await screen.findByRole("region", { name: "Schedule availability" });
    expect(await within(panel).findByText(/Ask an Admin to add slots/)).toBeInTheDocument();
  });
});

describe("Names, MRNs and hospitals on the screens", () => {
  it("shows the conversation list as patient name, MRN, campaign and status, without Verified", async () => {
    renderApp({ route: "/conversations", role: "admin" });
    const table = await screen.findByRole("table", { name: "Conversations" });
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers.slice(0, 4)).toEqual(["Patient name", "MRN", "Campaign", "Conversation status"]);
    expect(headers).not.toContain("Verified");
  });

  it("shows the patient's name on appointments", async () => {
    renderApp({ route: "/appointments", role: "admin" });
    const table = await screen.findByRole("table", { name: "Appointments" });
    expect(within(table).getByRole("columnheader", { name: "Patient Name" })).toBeInTheDocument();
    expect(within(table).getByText("Alex Lee")).toBeInTheDocument();
  });

  it("shows full name, hospital, care gap and an available slot on worklist items", async () => {
    renderApp({ route: "/worklist", role: "staff_coordinator" });
    const card = await screen.findByRole("article", { name: /Clinical question for a nurse for MRN-003/ });
    expect(within(card).getByText("Taylor Garcia")).toBeInTheDocument();
    expect(within(card).getByText("Riverside General Hospital")).toBeInTheDocument();
    expect(within(card).getByText("Available slot")).toBeInTheDocument();
    expect(within(card).getByText(/2026 · \d{1,2}:\d{2} (AM|PM)/)).toBeInTheDocument();
  });

  it("has more mock callbacks and follow-ups, and a filter for the items assigned to me", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/worklist", role: "staff_coordinator" });
    const tabs = await screen.findByRole("tablist", { name: "Worklist type" });
    expect(within(tabs).getByRole("tab", { name: "Callbacks 5" })).toBeInTheDocument();
    expect(within(tabs).getByRole("tab", { name: "Follow-ups 3" })).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Whose items"), "mine");
    expect(within(tabs).getByRole("tab", { name: "Callbacks 0" })).toBeInTheDocument();
  });

  it("shows full name and hospital on the patient record, and ongoing campaigns in their own card", async () => {
    renderApp({ route: "/patients/MRN-001", role: "admin" });
    const details = await screen.findByRole("region", { name: "Patient details" });
    expect(within(details).getByText("Alex Lee")).toBeInTheDocument();
    expect(within(details).getByText("MRN-001")).toBeInTheDocument();
    expect(within(details).getByText("Northside Medical Center")).toBeInTheDocument();
    // Not repeated in the details (removed on review): the Campaigns card lists them.
    expect(details).not.toHaveTextContent("Ongoing campaigns");
    // Nor the care gaps: the Care gaps card lists them with due date and status.
    expect(details).not.toHaveTextContent("Care gaps");
    expect(screen.getByRole("region", { name: "Care gaps" })).toBeInTheDocument();
    const current = screen.getByRole("region", { name: "Campaigns" });
    expect(within(current).getByRole("link", { name: "Overdue HbA1c Test Outreach" })).toBeInTheDocument();
  });
});

describe("Patient screens without contact preference or voice consent (removed)", () => {
  it("shows neither on the list nor on the record, and uses short MRNs", async () => {
    renderApp({ route: "/patients", role: "admin" });
    const table = await screen.findByRole("table", { name: "Patients" });
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["MRN", "Full name", "Hospital"]); // no language: English only
    expect(within(table).getByRole("link", { name: "MRN-001" })).toBeInTheDocument();
  });

  it("keeps them off the patient record", async () => {
    renderApp({ route: "/patients/MRN-001", role: "admin" });
    const details = await screen.findByRole("region", { name: "Patient details" });
    expect(details).not.toHaveTextContent("Contact preference");
    expect(details).not.toHaveTextContent("Voice consent");
  });
});

describe("Dashboard numbers", () => {
  it("shows total calls made and the average calls per day with its days defined", async () => {
    renderApp({ route: "/dashboard", role: "staff" });
    expect(await screen.findByRole("region", { name: "Calls made" })).toHaveTextContent("170");
    expect(screen.getByRole("region", { name: "Average calls per day" })).toHaveTextContent(/on a typical day over the last 14 days/);
    expect(screen.queryByText(/vs\. prior/)).not.toBeInTheDocument();
  });
});
