import { act, fireEvent, screen, within } from "@testing-library/react";
import { createMockApi } from "../../api/mock/mockApi";
import { renderApp } from "../../test/render";
import { IDLE_LIMIT_MS, RENEW_EVERY_MS, WARNING_MS } from "./SessionTimeout";

const MINUTE = 60_000;

/** The app signed in on the campaigns page, with the session clock under the test's control. */
async function signedIn() {
  const api = createMockApi();
  const refresh = vi.spyOn(api, "refreshSession");
  renderApp({ route: "/campaigns", role: "admin", api });
  await screen.findByRole("heading", { name: "Campaigns" });
  return { refresh };
}

function pass(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe("Session timeout", () => {
  // Only the session clock is faked; the mock API and the screen's waiting use real time.
  beforeEach(() => vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], shouldAdvanceTime: true }));
  afterEach(() => vi.useRealTimers());

  it("warns 2 minutes before signing out, and Stay signed in keeps the session", async () => {
    const { refresh } = await signedIn();
    pass(IDLE_LIMIT_MS - WARNING_MS - MINUTE);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();

    pass(MINUTE + 1000);
    const dialog = screen.getByRole("alertdialog", { name: "Are you still there?" });
    expect(dialog).toHaveTextContent(/You will be signed out in 1:5\d/);

    fireEvent.click(within(dialog).getByRole("button", { name: "Stay signed in" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("heading", { name: "Campaigns" })).toBeInTheDocument();
  });

  it("signs out after 30 minutes without activity and says why", async () => {
    await signedIn();
    pass(IDLE_LIMIT_MS + 1000);
    expect(await screen.findByText(/You were signed out after 30 minutes without activity/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("keeps an active person signed in well past an hour, renewing the session as they work", async () => {
    const { refresh } = await signedIn();
    for (let step = 0; step < 8; step += 1) {
      fireEvent.keyDown(window, { key: "Tab" }); // working: typing, clicking
      pass(9 * MINUTE);
    }
    // 72 minutes in: still signed in, never warned, and the token was renewed along the way.
    expect(screen.getByRole("heading", { name: "Campaigns" })).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(refresh.mock.calls.length).toBeGreaterThanOrEqual(5);
  });

  it("does not renew an idle session", async () => {
    const { refresh } = await signedIn();
    pass(RENEW_EVERY_MS * 2);
    expect(refresh).not.toHaveBeenCalled();
  });
});
