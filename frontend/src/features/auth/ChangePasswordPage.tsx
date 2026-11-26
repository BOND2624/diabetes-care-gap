import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useApi } from "../../api/ApiContext";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { Icon } from "../../components/Icon";
import { useAction } from "../../hooks/useAction";
import { homePath } from "../../lib/permissions";
import { useCurrentUser, useAuth } from "./AuthContext";
import { MIN_PASSWORD_LENGTH, validatePasswordChange, type PasswordChangeErrors } from "./passwordValidation";

export function ChangePasswordPage() {
  const api = useApi();
  const navigate = useNavigate();
  const user = useCurrentUser();
  const { markPasswordChanged } = useAuth();
  const { pending, error, run } = useAction();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errors, setErrors] = useState<PasswordChangeErrors>({});

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const found = validatePasswordChange({ currentPassword, newPassword, confirmPassword });
    setErrors(found);
    if (Object.keys(found).length > 0) return;

    const result = await run(async () => {
      await api.changePassword(currentPassword, newPassword);
      return true;
    });
    if (result) {
      markPasswordChanged();
      navigate(homePath(user.role), { replace: true });
    }
  }

  return (
    <main className="auth-page auth-page-single">
      <div className="auth-panel">
        <form className="card auth-card" onSubmit={handleSubmit} noValidate>
          <span className="auth-card-icon" aria-hidden="true">
            <Icon name="key" size={22} />
          </span>
          <h1>Change password</h1>
          <p className="muted">Choose a new password for {user.email}.</p>
          {user.mustChangePassword && (
            <Banner variant="info">You must replace your temporary password before you continue.</Banner>
          )}
          {error && <Banner variant="error">{error}</Banner>}

          <FormField label="Current password" error={errors.currentPassword}>
            {(props) => (
              <input
                {...props}
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
              />
            )}
          </FormField>

          <FormField
            label="New password"
            hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
            error={errors.newPassword}
          >
            {(props) => (
              <input
                {...props}
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
              />
            )}
          </FormField>

          <FormField label="Confirm new password" error={errors.confirmPassword}>
            {(props) => (
              <input
                {...props}
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
              />
            )}
          </FormField>

          <div className="form-actions">
            <button type="submit" className="btn btn-primary" disabled={pending}>
              {pending ? "Saving…" : "Change password"}
            </button>
            {!user.mustChangePassword && <Link to={homePath(user.role)}>Cancel</Link>}
          </div>
        </form>
      </div>
    </main>
  );
}
