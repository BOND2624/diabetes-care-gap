import { useApi } from "../../api/ApiContext";
import { APP_ROLES, type AppRole, type User } from "../../api/types";
import { useAction } from "../../hooks/useAction";
import { roleLabel } from "../../lib/format";

interface UserRowProps {
  user: User;
  isSelf: boolean;
  onChanged: () => void;
  onTemporaryPassword: (email: string, password: string) => void;
}

export function UserRow({ user, isSelf, onChanged, onTemporaryPassword }: UserRowProps) {
  const api = useApi();
  const { pending, error, run } = useAction();

  async function changeRole(role: AppRole) {
    const updated = await run(() => api.changeUserRole(user.id, role));
    if (updated) onChanged();
  }

  async function resetPassword() {
    const result = await run(() => api.resetUserPassword(user.id));
    if (result) {
      onTemporaryPassword(user.email, result.temporaryPassword);
      onChanged();
    }
  }

  async function toggleActive() {
    const updated = await run(() => api.setUserActive(user.id, !user.isActive));
    if (updated) onChanged();
  }

  return (
    <tr>
      <td>
        <span className="user-cell">
          <span className="avatar" aria-hidden="true">
            {user.name
              .split(/\s+/)
              .filter(Boolean)
              .map((part) => part[0])
              .slice(0, 2)
              .join("")
              .toUpperCase()}
          </span>
          {user.name}
        </span>
      </td>
      <td>{user.email}</td>
      <td>
        {/* You cannot change your own role, so an admin can never lock themselves out. */}
        <select
          aria-label={`Role for ${user.name}`}
          value={user.role}
          disabled={pending || isSelf}
          onChange={(event) => void changeRole(event.target.value as AppRole)}
        >
          {APP_ROLES.map((value) => (
            <option key={value} value={value}>
              {roleLabel(value)}
            </option>
          ))}
        </select>
      </td>
      <td>
        <span className={`badge ${user.isActive ? "badge-active" : "badge-disabled"}`}>
          {user.isActive ? "Active" : "Disabled"}
        </span>
        {user.mustChangePassword && <span className="badge">Must change password</span>}
      </td>
      <td>
        <div className="row-actions">
          <button
            type="button"
            className="btn btn-sm"
            disabled={pending}
            aria-label={`Reset password for ${user.name}`}
            onClick={() => void resetPassword()}
          >
            Reset password
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={pending || isSelf}
            aria-label={`${user.isActive ? "Disable" : "Enable"} ${user.name}`}
            onClick={() => void toggleActive()}
          >
            {user.isActive ? "Disable" : "Enable"}
          </button>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </td>
    </tr>
  );
}
