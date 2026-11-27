import { Navigate, Outlet, useLocation } from "react-router-dom";
import { ForbiddenPage } from "../../components/ForbiddenPage";
import { can, type Capability } from "../../lib/permissions";
import { useAuth, useCurrentUser } from "./AuthContext";

/** Sends signed-out people to the login page, and first-time users to change their password. */
export function RequireAuth() {
  const { user, signedOutByChoice } = useAuth();
  const location = useLocation();

  if (!user) {
    // Remember the page so sign-in can return to it, unless the person just pressed Sign out.
    const from = signedOutByChoice ? undefined : location.pathname + location.search;
    return <Navigate to="/login" replace state={{ from }} />;
  }
  if (user.mustChangePassword && location.pathname !== "/change-password") {
    return <Navigate to="/change-password" replace />;
  }
  return <Outlet />;
}

/** Shows the page only when the signed-in role has the capability. */
/** Shows the route when the user has the capability (with a list: any one of them). */
export function RequireCapability({ capability }: { capability: Capability | readonly Capability[] }) {
  const user = useCurrentUser();
  const needed: readonly Capability[] = typeof capability === "string" ? [capability] : capability;
  return needed.some((one) => can(user.role, one)) ? <Outlet /> : <ForbiddenPage />;
}
