import { fireEvent, screen, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import type { ApiClient } from "../api/client";
import { ApiError } from "../api/http";
import { createMockApi } from "../api/mock/mockApi";

export const ACCOUNTS = {
  admin: { email: "admin@example.test", password: "Admin#Pass1234" },
  coordinator: { email: "coordinator@example.test", password: "Coord#Pass1234" },
  planner: { email: "planner@example.test", password: "Plan#Pass1234" },
  staff: { email: "staff@example.test", password: "Staff#Pass1234" },
  newHire: { email: "newhire@example.test", password: "Temp-Pass-0001" },
  disabled: { email: "disabled@example.test", password: "Disabled#Pass1" },
} as const;

/** Fills in and submits the login form that is on screen. */
export async function signIn(user: UserEvent, account: { email: string; password: string }) {
  await user.type(await screen.findByLabelText("Email"), account.email);
  await user.type(screen.getByLabelText("Password"), account.password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

/** Date and time inputs are set directly because typing into them is unreliable in jsdom. */
export function setInput(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

/** The link texts in the main menu. */
export function menuLinks(): string[] {
  const menu = screen.getByRole("navigation", { name: "Main" });
  return within(menu)
    .getAllByRole("link")
    .map((link) => link.textContent ?? "");
}

/** A mock API where the named calls are replaced. Everything else behaves normally. */
export function apiWith(overrides: Partial<ApiClient>): ApiClient {
  return { ...createMockApi(), ...overrides };
}

/** Wraps one call so it fails on its first use and then works, to test "Try again". */
export function failOnce<K extends keyof ApiClient>(api: ApiClient, method: K): ApiClient {
  const original = api[method] as (...args: unknown[]) => Promise<unknown>;
  let failed = false;
  const wrapped = (...args: unknown[]) => {
    if (!failed) {
      failed = true;
      return Promise.reject(new ApiError(500, "The server had a problem."));
    }
    return original.apply(api, args);
  };
  return { ...api, [method]: wrapped } as ApiClient;
}
