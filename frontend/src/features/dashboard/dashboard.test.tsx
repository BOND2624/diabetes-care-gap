import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { menuLinks, setInput } from "../../test/helpers";
import { renderApp } from "../../test/render";

type User = ReturnType<typeof userEvent.setup>;

/** The filters live in one dropdown on the right: open it. */
async function openFilters(user: User) {
  await user.click(await screen.findByRole("button", { name: /^Filters/ }));
  return screen.getByRole("form", { name: "Dashboard filters" });
}

describe("Dashboard filters and export", () => {
  it("keeps every filter in one dropdown on the right, beside the CSV download", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "staff" });
    await screen.findByRole("region", { name: "Calls made" });

    // Closed at first: only the Filters button and the download sit beside the title.
    expect(screen.queryByRole("form", { name: "Dashboard filters" })).not.toBeInTheDocument();
    const filtersButton = screen.getByRole("button", { name: /^Filters/ });
    const download = screen.getByRole("button", { name: "Download calls (CSV)" });
    const actions = filtersButton.closest(".dashboard-actions")!;
    expect(actions.closest(".page-header")).not.toBeNull();
    expect(actions).toContainElement(download);

    const form = await openFilters(user);
    for (const label of ["Campaign", "From", "To"]) {
      expect(within(form).getByLabelText(label)).toBeInTheDocument();
    }
    // English only: there is no language to filter by.
    expect(within(form).queryByLabelText("Language")).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("form", { name: "Dashboard filters" })).not.toBeInTheDocument();
    expect(filtersButton).toHaveFocus();
  });

  it("narrows the numbers by date range, and says what is shown", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "staff" });
    const callsMade = async () => within(await screen.findByRole("region", { name: "Calls made" })).getByText(/^\d+$/);
    const showing = () => screen.getByLabelText("Showing");

    expect(await callsMade()).toHaveTextContent("170");
    expect(showing()).toHaveTextContent("Showing All campaigns · All dates");

    const form = await openFilters(user);
    setInput("From", "2026-11-01");
    setInput("To", "2026-11-03");
    expect(await callsMade()).toHaveTextContent("102");
    expect(showing()).toHaveTextContent("All campaigns · Nov 1, 2026 – Nov 3, 2026");
    expect(screen.getByRole("button", { name: /^Filters/ })).toHaveTextContent("Filters1");

    await user.click(within(form).getByRole("button", { name: "Clear filters" }));
    expect(await callsMade()).toHaveTextContent("170");
    expect(showing()).toHaveTextContent("All campaigns · All dates");
  });

  it("explains a backwards date range instead of loading", async () => {
    renderApp({ route: "/dashboard?from=2026-11-05&to=2026-11-01", role: "staff" });
    expect((await screen.findAllByRole("alert")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("region", { name: "Calls made" })).not.toBeInTheDocument();
    expect(screen.getAllByText("The start date must be on or before the end date.").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Download calls (CSV)" })).toBeDisabled();
  });

  it("downloads the filtered calls as a CSV file", async () => {
    const user = userEvent.setup();
    const createObjectURL = vi.fn(() => "blob:calls");
    const revokeObjectURL = vi.fn();
    Object.assign(URL, { createObjectURL, revokeObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    renderApp({ route: "/dashboard?from=2026-11-01", role: "staff" });
    await user.click(await screen.findByRole("button", { name: "Download calls (CSV)" }));

    expect(createObjectURL).toHaveBeenCalledTimes(1);
    // The file's columns and rows are checked in the backend tests; here: a CSV file was saved.
    const file = (createObjectURL.mock.calls[0] as unknown as [Blob])[0];
    expect(file.type).toBe("text/csv");
    expect(file.size).toBeGreaterThan(0);
    expect(click).toHaveBeenCalled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    click.mockRestore();
  });
});

describe("Dashboard and navigation", () => {
  it("is where every role lands: five key numbers with plain names, no charts", async () => {
    // Each box says in one sentence what its number counts.
    renderApp({ route: "/", role: "staff" });

    expect(await screen.findByRole("heading", { name: "Dashboard", level: 1 })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Calls made" })).getByText("170")).toBeInTheDocument();
    for (const name of ["Average calls per day", "Identity verified", "Appointments booked", "Worklist items waiting"]) {
      expect(screen.getByRole("region", { name })).toBeInTheDocument();
    }
    for (const name of ["Calls per day", "Outreach funnel", "Barriers patients raised", "Escalations", "AI performance", "Appointment capacity"]) {
      expect(screen.queryByRole("region", { name })).not.toBeInTheDocument();
    }
  });

  it("says in plain words what the average calls per day means, and which days", async () => {
    renderApp({ route: "/dashboard", role: "staff" });
    const average = await screen.findByRole("region", { name: "Average calls per day" });
    // Without dates: the last 14 days (days without calls count too).
    expect(average).toHaveTextContent(/\d+\.\d/);
    expect(average).toHaveTextContent(/How many calls the agent made on a typical day over the last 14 days \(.+ – .+\), quiet days included\./);
    expect(average).not.toHaveTextContent("÷");
  });

  it("uses the From–To dates for the average when they are set", async () => {
    renderApp({ route: "/dashboard?from=2026-11-01&to=2026-11-03", role: "staff" });
    const average = await screen.findByRole("region", { name: "Average calls per day" });
    expect(average).toHaveTextContent("on a typical day in the dates you chose (Nov 1, 2026 – Nov 3, 2026), quiet days included.");
  });

  it("shows each role only the screens it may open", async () => {
    renderApp({ route: "/dashboard", role: "staff" });
    await screen.findByRole("heading", { name: "Dashboard", level: 1 });
    // In work order: who needs care, then the campaign that calls them, then what follows.
    expect(menuLinks()).toEqual(["Dashboard", "Patients", "Campaigns", "Conversations", "Worklist", "Appointments"]);
    expect(screen.queryByText("Admin")).not.toBeInTheDocument();
  });

  it("gives admins the admin screens too, after a divider", async () => {
    renderApp({ route: "/dashboard", role: "admin" });
    await screen.findByRole("heading", { name: "Dashboard", level: 1 });
    expect(menuLinks()).toEqual([
      "Dashboard",
      "Patients",
      "Campaigns",
      "Conversations",
      "Worklist",
      "Appointments",
      "Chat",
      "Browser call",
      "Users",
      "Permissions",
      "Audit log",
      "Settings",
    ]);
    const menu = screen.getByRole("navigation", { name: "Main" });
    expect(within(menu).getByText("Admin")).toBeInTheDocument();
  });

  it("links each number to the screen with the details, keeping the campaign filter", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard?campaign=c-1", role: "admin" });

    const calls = await screen.findByRole("region", { name: "Calls made" });
    expect(within(calls).getByRole("link", { name: "View conversations →" })).toHaveAttribute(
      "href",
      "/conversations?campaign=c-1",
    );
    const appointments = screen.getByRole("region", { name: "Appointments booked" });
    expect(within(appointments).getByRole("link", { name: "View appointments →" })).toHaveAttribute("href", "/appointments");

    await user.click(within(screen.getByRole("region", { name: "Worklist items waiting" })).getByRole("link", { name: "Open the worklist →" }));
    expect(await screen.findByRole("heading", { name: "Worklist", level: 1 })).toBeInTheDocument();
  });

  it("blocks a staff member from creating a campaign by address", async () => {
    renderApp({ route: "/campaigns/new", role: "staff" });
    expect(await screen.findByRole("heading", { name: "Not authorized" })).toBeInTheDocument();
  });
});
