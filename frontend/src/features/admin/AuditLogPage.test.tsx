import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMockApi } from "../../api/mock/mockApi";
import { apiWith, failOnce, setInput } from "../../test/helpers";
import { renderApp } from "../../test/render";

async function openAuditLog(api = createMockApi()) {
  renderApp({ route: "/admin/audit-log", role: "admin", api });
  await screen.findByRole("table", { name: "Audit log entries" });
  return api;
}

function bodyRows() {
  return within(screen.getByRole("table", { name: "Audit log entries" })).getAllByRole("row").slice(1);
}

describe("AuditLogPage", () => {
  it("lists all entries with when, user, action and details", async () => {
    await openAuditLog();

    expect(bodyRows()).toHaveLength(6);
    expect(screen.getByText("Approved campaign Overdue HbA1c Test Outreach")).toBeInTheDocument();
    expect(screen.getAllByText("admin@example.test").length).toBeGreaterThan(0);
  });

  it("filters by user", async () => {
    const user = userEvent.setup();
    await openAuditLog();

    await user.type(screen.getByLabelText("User"), "coordinator");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));

    await screen.findByText("Created campaign Overdue HbA1c Test Outreach");
    expect(bodyRows()).toHaveLength(2);
  });

  it("filters by action", async () => {
    const user = userEvent.setup();
    await openAuditLog();

    await user.type(screen.getByLabelText("Action"), "campaign");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));

    await screen.findByText("Submitted campaign Overdue HbA1c Test Outreach");
    expect(bodyRows()).toHaveLength(3);
  });

  it("filters by date range", async () => {
    const user = userEvent.setup();
    await openAuditLog();

    setInput("From date", "2026-10-30");
    setInput("To date", "2026-10-30");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));

    await screen.findByText("Changed daily call limit to 200");
    expect(bodyRows()).toHaveLength(2);
  });

  it("does not change the list until Apply is pressed", async () => {
    const user = userEvent.setup();
    const api = await openAuditLog();
    const list = vi.spyOn(api, "listAuditLog");

    await user.type(screen.getByLabelText("User"), "coordinator");

    expect(list).not.toHaveBeenCalled();
    expect(bodyRows()).toHaveLength(6);
  });

  it("refuses a date range that ends before it starts, without asking the server", async () => {
    const user = userEvent.setup();
    const api = await openAuditLog();
    const list = vi.spyOn(api, "listAuditLog");

    setInput("From date", "2026-10-31");
    setInput("To date", "2026-10-01");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));

    expect(screen.getByText("The start date must be on or before the end date.")).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });

  it("shows a message when nothing matches", async () => {
    const user = userEvent.setup();
    await openAuditLog();

    await user.type(screen.getByLabelText("User"), "nobody@nowhere");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));

    expect(await screen.findByText("No audit entries match these filters.")).toBeInTheDocument();
  });

  it("resets the filters and shows everything again", async () => {
    const user = userEvent.setup();
    await openAuditLog();
    await user.type(screen.getByLabelText("User"), "coordinator");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    await screen.findByText("Created campaign Overdue HbA1c Test Outreach");

    await user.click(screen.getByRole("button", { name: "Reset" }));

    await screen.findByText("Approved campaign Overdue HbA1c Test Outreach");
    expect(bodyRows()).toHaveLength(6);
    expect(screen.getByLabelText("User")).toHaveValue("");
  });

  it("shows an error and recovers with Try again", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/admin/audit-log", role: "admin", api: failOnce(createMockApi(), "listAuditLog") });

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("table", { name: "Audit log entries" })).toBeInTheDocument();
  });

  it("shows an empty state when the log is empty", async () => {
    renderApp({
      route: "/admin/audit-log",
      role: "admin",
      api: apiWith({ listAuditLog: () => Promise.resolve([]) }),
    });

    expect(await screen.findByRole("heading", { name: "No entries" })).toBeInTheDocument();
  });
});
