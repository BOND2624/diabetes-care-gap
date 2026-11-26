import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError } from "../../api/http";
import { createMockApi } from "../../api/mock/mockApi";
import { apiWith, failOnce } from "../../test/helpers";
import { renderApp } from "../../test/render";

async function openUsers(api = createMockApi()) {
  renderApp({ route: "/admin/users", role: "admin", api });
  await screen.findByRole("table", { name: "Users" });
  return api;
}

function rowFor(name: string) {
  return screen.getByRole("row", { name: new RegExp(name) });
}

describe("UsersPage", () => {
  it("lists every user with role and status", async () => {
    await openUsers();

    expect(screen.getAllByRole("row")).toHaveLength(7); // header + 6 users
    expect(within(rowFor("Sam Staff")).getByText("Active")).toBeInTheDocument();
    expect(within(rowFor("Dee Disabled")).getByText("Disabled")).toBeInTheDocument();
    expect(within(rowFor("Nia New-Hire")).getByText("Must change password")).toBeInTheDocument();
  });

  it("does not let an admin change their own role or disable themselves", async () => {
    await openUsers();

    expect(screen.getByLabelText("Role for Asha Admin")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Disable Asha Admin" })).toBeDisabled();
    expect(screen.getByLabelText("Role for Sam Staff")).toBeEnabled();
  });

  describe("creating a user", () => {
    it("asks for an email and a name", async () => {
      await openUsers();

      await userEvent.click(screen.getByRole("button", { name: "Create user" }));

      expect(screen.getByText("Enter an email address.")).toBeInTheDocument();
      expect(screen.getByText("Enter the person's name.")).toBeInTheDocument();
    });

    it("rejects a badly formed email", async () => {
      const user = userEvent.setup();
      await openUsers();

      await user.type(screen.getByLabelText("Email"), "nope");
      await user.type(screen.getByLabelText("Name"), "Pat");
      await user.click(screen.getByRole("button", { name: "Create user" }));

      expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    });

    it("creates the user, shows the temporary password once, and adds the row", async () => {
      const user = userEvent.setup();
      await openUsers();

      await user.type(screen.getByLabelText("Email"), "pat@example.test");
      await user.type(screen.getByLabelText("Name"), "Pat Planner");
      await user.selectOptions(screen.getByLabelText("Role"), "staff_coordinator");
      await user.click(screen.getByRole("button", { name: "Create user" }));

      const notice = await screen.findByRole("status");
      expect(notice).toHaveTextContent("Temporary password for pat@example.test");
      expect(await screen.findByRole("row", { name: /Pat Planner/ })).toBeInTheDocument();
      expect(screen.getByLabelText("Role for Pat Planner")).toHaveValue("staff_coordinator");
      // The form is cleared for the next user.
      expect(screen.getByLabelText("Email")).toHaveValue("");
    });

    it("shows the server message for a duplicate email and keeps what was typed", async () => {
      const user = userEvent.setup();
      await openUsers();

      await user.type(screen.getByLabelText("Email"), "staff@example.test");
      await user.type(screen.getByLabelText("Name"), "Copycat");
      await user.click(screen.getByRole("button", { name: "Create user" }));

      expect(await screen.findByRole("alert")).toHaveTextContent("A user with this email already exists.");
      expect(screen.getByLabelText("Name")).toHaveValue("Copycat");
    });
  });

  describe("changing users", () => {
    it("changes a role", async () => {
      const user = userEvent.setup();
      const api = await openUsers();
      const changeRole = vi.spyOn(api, "changeUserRole");

      await user.selectOptions(screen.getByLabelText("Role for Sam Staff"), "staff_coordinator");

      expect(changeRole).toHaveBeenCalledWith("u-staff", "staff_coordinator");
      expect(await screen.findByLabelText("Role for Sam Staff")).toHaveValue("staff_coordinator");
    });

    it("disables and re-enables a user", async () => {
      const user = userEvent.setup();
      await openUsers();

      await user.click(screen.getByRole("button", { name: "Disable Sam Staff" }));
      expect(await screen.findByRole("button", { name: "Enable Sam Staff" })).toBeInTheDocument();
      expect(within(rowFor("Sam Staff")).getByText("Disabled")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Enable Sam Staff" }));
      expect(await screen.findByRole("button", { name: "Disable Sam Staff" })).toBeInTheDocument();
    });

    it("resets a password and shows the new temporary password", async () => {
      const user = userEvent.setup();
      await openUsers();

      await user.click(screen.getByRole("button", { name: "Reset password for Sam Staff" }));

      expect(await screen.findByRole("status")).toHaveTextContent("Temporary password for staff@example.test");
      expect(await within(rowFor("Sam Staff")).findByText("Must change password")).toBeInTheDocument();
    });

    it("shows an error in the row when a change fails and leaves the value unchanged", async () => {
      const user = userEvent.setup();
      const api = apiWith({
        changeUserRole: () => Promise.reject(new ApiError(500, "The server had a problem.")),
      });
      await openUsers(api);

      await user.selectOptions(screen.getByLabelText("Role for Sam Staff"), "staff_coordinator");

      expect(await within(rowFor("Sam Staff")).findByRole("alert")).toHaveTextContent("The server had a problem.");
      expect(screen.getByLabelText("Role for Sam Staff")).toHaveValue("staff");
    });

    it("disables a row's buttons while its change is in progress", async () => {
      const user = userEvent.setup();
      await openUsers(createMockApi({ latencyMs: 40 }));

      await user.click(screen.getByRole("button", { name: "Disable Sam Staff" }));

      expect(screen.getByRole("button", { name: "Disable Sam Staff" })).toBeDisabled();
      expect(screen.getByRole("button", { name: "Reset password for Sam Staff" })).toBeDisabled();
      expect(screen.getByRole("button", { name: "Disable Carlos Coordinator" })).toBeEnabled();
      await screen.findByRole("button", { name: "Enable Sam Staff" });
    });
  });

  describe("loading, empty and error states", () => {
    it("shows a loading message first", () => {
      renderApp({ route: "/admin/users", role: "admin" });

      expect(screen.getByRole("status")).toHaveTextContent("Loading users");
    });

    it("shows an empty state when there are no users", async () => {
      renderApp({ route: "/admin/users", role: "admin", api: apiWith({ listUsers: () => Promise.resolve([]) }) });

      expect(await screen.findByRole("heading", { name: "No users" })).toBeInTheDocument();
    });

    it("shows an error and recovers with Try again", async () => {
      const user = userEvent.setup();
      renderApp({ route: "/admin/users", role: "admin", api: failOnce(createMockApi(), "listUsers") });

      expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem.");
      await user.click(screen.getByRole("button", { name: "Try again" }));

      expect(await screen.findByRole("table", { name: "Users" })).toBeInTheDocument();
    });
  });
});
