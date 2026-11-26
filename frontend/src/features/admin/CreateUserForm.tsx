import { useState, type FormEvent } from "react";
import { useApi } from "../../api/ApiContext";
import { APP_ROLES, type AppRole, type CreatedUser } from "../../api/types";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { useAction } from "../../hooks/useAction";
import { roleLabel } from "../../lib/format";
import { isValidEmail } from "../../lib/validation";

interface CreateUserFormProps {
  onCreated: (created: CreatedUser) => void;
}

interface Errors {
  email?: string;
  name?: string;
}

export function CreateUserForm({ onCreated }: CreateUserFormProps) {
  const api = useApi();
  const { pending, error, run } = useAction();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<AppRole>("staff");
  const [errors, setErrors] = useState<Errors>({});

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const found: Errors = {};
    if (!email.trim()) found.email = "Enter an email address.";
    else if (!isValidEmail(email)) found.email = "Enter a valid email address.";
    if (!name.trim()) found.name = "Enter the person's name.";
    setErrors(found);
    if (found.email || found.name) return;

    const created = await run(() => api.createUser({ email: email.trim(), name: name.trim(), role }));
    if (created) {
      setEmail("");
      setName("");
      setRole("staff");
      onCreated(created);
    }
  }

  return (
    <form className="card" onSubmit={handleSubmit} noValidate aria-label="Create user">
      <h2>Create user</h2>
      <p className="muted">The new user gets a temporary password and must change it at first sign-in.</p>
      {error && <Banner variant="error">{error}</Banner>}
      <div className="form-grid">
        <FormField label="Email" error={errors.email}>
          {(props) => (
            <input {...props} type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
          )}
        </FormField>
        <FormField label="Name" error={errors.name}>
          {(props) => (
            <input {...props} type="text" value={name} onChange={(event) => setName(event.target.value)} />
          )}
        </FormField>
        <FormField label="Role">
          {(props) => (
            <select {...props} value={role} onChange={(event) => setRole(event.target.value as AppRole)}>
              {APP_ROLES.map((value) => (
                <option key={value} value={value}>
                  {roleLabel(value)}
                </option>
              ))}
            </select>
          )}
        </FormField>
      </div>
      <div className="form-footer">
        <button type="submit" className="btn btn-primary" disabled={pending}>
          {pending ? "Creating…" : "Create user"}
        </button>
      </div>
    </form>
  );
}
