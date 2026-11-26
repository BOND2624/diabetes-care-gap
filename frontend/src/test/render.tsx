import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ApiProvider } from "../api/ApiContext";
import type { ApiClient } from "../api/client";
import { createMockApi } from "../api/mock/mockApi";
import { SEED_USERS } from "../api/mock/seedData";
import type { AppRole } from "../api/types";
import { AppRoutes } from "../AppRoutes";
import { AuthProvider, type Session } from "../features/auth/AuthContext";

/** A signed-in session for the seeded user of this role (works with createMockApi). */
export function sessionFor(role: AppRole): Session {
  const seeded = SEED_USERS.find((candidate) => candidate.role === role && candidate.isActive && !candidate.mustChangePassword);
  if (!seeded) throw new Error(`No seeded user for role ${role}`);
  const { password: _password, ...user } = seeded;
  return { token: `mock-token-${user.id}`, user };
}

interface RenderAppOptions {
  route?: string;
  /** Start signed in as this role. Leave out to start signed out. */
  role?: AppRole;
  /** Start signed in with this exact session (overrides role), e.g. a first-login user. */
  session?: Session;
  /** Defaults to a fresh mock API. Pass a modified copy to simulate failures. */
  api?: ApiClient;
}

/** Renders the whole app (routes, guards, layout) at an address, like a browser would. */
export function renderApp({ route = "/", role, session, api = createMockApi() }: RenderAppOptions = {}) {
  const initialSession = session ?? (role ? sessionFor(role) : null);
  render(
    <ApiProvider api={api}>
      <AuthProvider initialSession={initialSession}>
        <MemoryRouter initialEntries={[route]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    </ApiProvider>,
  );
  return { api };
}
