import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError } from "../../api/http";
import { createMockApi } from "../../api/mock/mockApi";
import { failOnce, setInput } from "../../test/helpers";
import { renderApp } from "../../test/render";

async function openSettings(api = createMockApi()) {
  renderApp({ route: "/admin/settings", role: "admin", api });
  await screen.findByRole("form", { name: "System settings" });
  return api;
}

describe("SettingsPage", () => {
  it("shows the current limits in the form", async () => {
    await openSettings();

    expect(screen.queryByLabelText("Daily call limit")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Calling window start")).toHaveValue("09:00");
    expect(screen.getByLabelText("Calling window end")).toHaveValue("17:00");
    expect(screen.getByLabelText("Maximum calls per patient")).toHaveValue(3);
    expect(screen.getByLabelText("Retry spacing (hours)")).toHaveValue(24);
  });

  it("does not show Azure service health on the screen", async () => {
    await openSettings();

    expect(screen.queryByRole("table", { name: "Azure service health" })).not.toBeInTheDocument();
    expect(screen.queryByText("Azure service health")).not.toBeInTheDocument();
  });

  it("explains each invalid value and does not save", async () => {
    const user = userEvent.setup();
    const api = await openSettings();
    const update = vi.spyOn(api, "updateSettings");

    setInput("Maximum calls per patient", "50");
    setInput("Retry spacing (hours)", "");
    setInput("Calling window end", "08:00");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    expect(screen.getByText("Enter a whole number from 1 to 10.")).toBeInTheDocument();
    expect(screen.getByText("Enter a whole number from 1 to 168.")).toBeInTheDocument();
    expect(screen.getByText("The end time must be after the start time.")).toBeInTheDocument();
    expect(update).not.toHaveBeenCalled();
  });

  it("saves valid changes as numbers and confirms", async () => {
    const user = userEvent.setup();
    const api = await openSettings();
    const update = vi.spyOn(api, "updateSettings");

    setInput("Calling window start", "10:00");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    expect(await screen.findByText("Settings saved.")).toBeInTheDocument();
    expect(update).toHaveBeenCalledWith({
      dailyCallLimit: 200, // kept as it was: no longer shown on the screen
      callingWindowStart: "10:00",
      callingWindowEnd: "17:00",
      maxAttempts: 3,
      retrySpacingHours: 24,
      agentCallsPerHour: 10,
    });
  });

  it("sets the voice agent's calls per hour", async () => {
    const user = userEvent.setup();
    const api = await openSettings();
    const update = vi.spyOn(api, "updateSettings");
    expect(screen.getByLabelText("Voice agent calls per hour")).toHaveValue(10);

    setInput("Voice agent calls per hour", "0");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect(screen.getByText("Enter a whole number from 1 to 500.")).toBeInTheDocument();

    setInput("Voice agent calls per hour", "12");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect(await screen.findByText("Settings saved.")).toBeInTheDocument();
    expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ agentCallsPerHour: 12 }));
  });

  it("hides the saved message again as soon as the form is edited", async () => {
    const user = userEvent.setup();
    await openSettings();
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await screen.findByText("Settings saved.");

    setInput("Retry spacing (hours)", "12");

    expect(screen.queryByText("Settings saved.")).not.toBeInTheDocument();
  });

  it("shows the server message when saving fails and keeps the typed values", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    api.updateSettings = () => Promise.reject(new ApiError(500, "The server had a problem."));
    await openSettings(api);

    setInput("Retry spacing (hours)", "12");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem.");
    expect(screen.getByLabelText("Retry spacing (hours)")).toHaveValue(12);
    expect(screen.queryByText("Settings saved.")).not.toBeInTheDocument();
  });

  it("shows an error and recovers with Try again", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/admin/settings", role: "admin", api: failOnce(createMockApi(), "getSettings") });

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("form", { name: "System settings" })).toBeInTheDocument();
  });
});
