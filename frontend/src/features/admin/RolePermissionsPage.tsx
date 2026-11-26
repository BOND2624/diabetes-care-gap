import { useCallback, useState, type FormEvent } from "react";
import { useApi } from "../../api/ApiContext";
import type { PermissionOption, User, UserPermissions } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import { roleLabel } from "../../lib/format";

/**
 * Admin: choose a person and tick what they may do. Everyone starts with their role's
 * defaults; the backend enforces the saved list on every request. Admins always have
 * everything, and the Admin-only screens (users, permissions, audit log, settings, approving
 * campaigns) are never given away here.
 */
export function RolePermissionsPage() {
  const api = useApi();
  const load = useCallback(() => api.listUsers(), [api]);
  const { state, reload } = useAsync(load);

  return (
    <>
      <PageHeader
        title="Role permissions"
        description="Choose a person and tick what they may do. Unticked actions are blocked by the server too."
      />
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading users">
        {(users) => <PermissionsEditor users={users.filter((user) => user.isActive)} />}
      </AsyncView>
    </>
  );
}

function PermissionsEditor({ users }: { users: User[] }) {
  const api = useApi();
  const [userId, setUserId] = useState(() => users.find((user) => user.role !== "admin")?.id ?? users[0]?.id ?? "");
  const load = useCallback(() => (userId ? api.getUserPermissions(userId) : Promise.resolve(null)), [api, userId]);
  const { state, reload } = useAsync(load);

  return (
    <>
      <div className="card filter-bar">
        <FormField label="Choose user">
          {(props) => (
            <select {...props} value={userId} onChange={(event) => setUserId(event.target.value)}>
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.name} ({roleLabel(user.role)})
                </option>
              ))}
            </select>
          )}
        </FormField>
      </div>
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading permissions">
        {(view) => (view ? <PermissionsForm key={view.userId} view={view} /> : null)}
      </AsyncView>
    </>
  );
}

function groupsOf(catalog: PermissionOption[]): [string, PermissionOption[]][] {
  const groups = new Map<string, PermissionOption[]>();
  for (const option of catalog) groups.set(option.group, [...(groups.get(option.group) ?? []), option]);
  return [...groups.entries()];
}

function PermissionsForm({ view: initial }: { view: UserPermissions }) {
  const api = useApi();
  const { pending, error, run } = useAction();
  const [view, setView] = useState(initial);
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(initial.permissions));
  const [notice, setNotice] = useState<string | null>(null);

  function toggle(key: string, checked: boolean) {
    setNotice(null);
    setChosen((current) => {
      const next = new Set(current);
      if (checked) next.add(key);
      else next.delete(key);
      return next;
    });
  }

  async function save(permissions: string[] | null, message: string) {
    setNotice(null);
    const saved = await run(() => api.setUserPermissions(view.userId, permissions));
    if (saved) {
      setView(saved);
      setChosen(new Set(saved.permissions)); // the server's answer is the truth
      setNotice(message);
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    void save([...chosen].sort(), "Permissions saved. They apply from the person's next action.");
  }

  return (
    <form className="card" onSubmit={handleSubmit} aria-label="Module permissions" noValidate>
      <h2>Module permissions</h2>
      {!view.editable && (
        <Banner variant="info">Admins always have every permission. Choose another person to change theirs.</Banner>
      )}
      {view.editable && (
        <p className="muted">
          {view.isCustom ? "Custom permissions set by an Admin." : `Using the ${roleLabel(view.role)} role defaults.`}
        </p>
      )}
      {error && <Banner variant="error">{error}</Banner>}
      {notice && <Banner variant="success">{notice}</Banner>}
      <div className="permission-grid">
        {groupsOf(view.catalog).map(([group, options]) => (
          <fieldset key={group}>
            <legend>{group}</legend>
            {options.map((option) => (
              <label key={option.key} className="check">
                <input
                  type="checkbox"
                  checked={chosen.has(option.key)}
                  disabled={!view.editable || pending}
                  onChange={(event) => toggle(option.key, event.target.checked)}
                />
                {option.label}
              </label>
            ))}
          </fieldset>
        ))}
      </div>
      {view.editable && (
        <div className="form-footer">
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? "Saving…" : "Save permissions"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={pending || !view.isCustom}
            onClick={() => void save(null, "Back to the role defaults.")}
          >
            Reset to role defaults
          </button>
        </div>
      )}
    </form>
  );
}
