import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../../test/render";

describe("User icon dropdown menu", () => {
  it("has no My Profile or Help / Support (removed on review), only the working items", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "admin" });

    await user.click(await screen.findByRole("button", { name: /Account menu for/ }));
    const menu = screen.getByRole("group", { name: "Account" });
    expect(within(menu).queryByText(/My Profile/)).not.toBeInTheDocument();
    expect(within(menu).queryByText(/Help \/ Support/)).not.toBeInTheDocument();
    expect(within(menu).getByRole("link", { name: "Change password" })).toHaveAttribute("href", "/change-password");
    expect(within(menu).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/admin/settings");
  });

  it("closes when clicking outside", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "staff" });

    await user.click(await screen.findByRole("button", { name: /Account menu for/ }));
    expect(screen.getByRole("group", { name: "Account" })).toBeInTheDocument();
    await user.click(screen.getByRole("heading", { name: "Dashboard" }));
    expect(screen.queryByRole("group", { name: "Account" })).not.toBeInTheDocument();
  });

  it("opens and closes from the keyboard, returning focus to the icon", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "staff" });

    const icon = await screen.findByRole("button", { name: /Account menu for/ });
    icon.focus();
    await user.keyboard("{Enter}");
    expect(icon).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("group", { name: "Account" })).not.toBeInTheDocument();
    expect(icon).toHaveFocus();
  });

  it("still signs the user out", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/dashboard", role: "staff" });

    await user.click(await screen.findByRole("button", { name: /Account menu for/ }));
    await user.click(within(screen.getByRole("group", { name: "Account" })).getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("does not change the main navigation", async () => {
    renderApp({ route: "/dashboard", role: "staff" });
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link").map((link) => link.textContent)).toEqual([
      "Dashboard",
      "Patients",
      "Campaigns",
      "Conversations",
      "Worklist",
      "Appointments",
    ]);
  });
});
