import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { SEED_USERS } from "../../api/mock/seedData";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { BrandMark, Icon } from "../../components/Icon";
import { errorMessage } from "../../lib/errors";
import { homePath } from "../../lib/permissions";
import { isValidEmail } from "../../lib/validation";
import { useAuth } from "./AuthContext";

interface LoginErrors {
  email?: string;
  password?: string;
}

const SHOW_DEMO_ACCOUNTS = import.meta.env.VITE_USE_MOCK_API === "true";

export function LoginPage() {
  const { user, login, sessionExpired, signedOutIdle } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<LoginErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) {
    // Back to the page they came from, else their first screen (the dashboard if they may see it).
    const from = (location.state as { from?: string } | null)?.from ?? homePath(user.role);
    return <Navigate to={user.mustChangePassword ? "/change-password" : from} replace />;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const found: LoginErrors = {};
    if (!email.trim()) found.email = "Enter your email address.";
    else if (!isValidEmail(email)) found.email = "Enter a valid email address.";
    if (!password) found.password = "Enter your password.";
    setErrors(found);
    if (found.email || found.password) return;

    setSubmitting(true);
    setServerError(null);
    try {
      await login(email.trim(), password);
    } catch (caught) {
      setServerError(errorMessage(caught));
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-aside" aria-label="About this workspace">
        <div className="auth-brand">
          <BrandMark size={40} />
          <span>Care-Gap Outreach</span>
        </div>
        <div>
          <p className="auth-headline">Close diabetes care gaps with coordinated outreach.</p>
          <p className="auth-lead">
            One workspace for care coordinators and clinical staff: find patients due for care, run approved calling
            campaigns, and follow up on every escalation.
          </p>
          <ul className="auth-points">
            <li>
              <Icon name="patients" /> Patient records with open care gaps and call history
            </li>
            <li>
              <Icon name="campaigns" /> Campaigns reviewed and approved before any call
            </li>
            <li>
              <Icon name="worklist" /> A shared worklist for callbacks and escalations
            </li>
          </ul>
        </div>
        <div className="auth-compliance">
          <span>
            <Icon name="lock" size={13} /> Role-based access
          </span>
          <span>
            <Icon name="audit" size={13} /> Every action audited
          </span>
          <span>
            <Icon name="shield" size={13} /> Synthetic patient data
          </span>
        </div>
      </section>
      <div className="auth-panel">
        <form className="card auth-card" onSubmit={handleSubmit} noValidate>
          <h1>Care-Gap Outreach</h1>
          <p className="muted">Sign in with your work email.</p>

          {sessionExpired && <Banner variant="warning">Your session has expired. Sign in again.</Banner>}
          {signedOutIdle && !sessionExpired && (
            <Banner variant="info">
              You were signed out after 30 minutes without activity. Sign in again to continue where you were.
            </Banner>
          )}
          {serverError && <Banner variant="error">{serverError}</Banner>}

          <FormField label="Email" error={errors.email}>
            {(props) => (
              <input
                {...props}
                type="email"
                autoComplete="username"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            )}
          </FormField>

          <FormField label="Password" error={errors.password}>
            {(props) => (
              <input
                {...props}
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            )}
          </FormField>

          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </button>

          {SHOW_DEMO_ACCOUNTS && (
            <details className="demo-accounts">
              <summary>Demo accounts (mock API only)</summary>
              <ul>
                {SEED_USERS.slice(0, 3).map((account) => (
                  <li key={account.id}>
                    {account.role}: {account.email} / {account.password}
                  </li>
                ))}
              </ul>
            </details>
          )}
          <p className="auth-footnote">
            <Icon name="lock" size={13} /> Authorized personnel only
          </p>
        </form>
      </div>
    </main>
  );
}
