import { useCallback, useState } from "react";
import { useApi } from "../../api/ApiContext";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { PageHeader } from "../../components/PageHeader";
import { useAsync } from "../../hooks/useAsync";
import { useCurrentUser } from "../auth/AuthContext";
import { CreateUserForm } from "./CreateUserForm";
import { UserRow } from "./UserRow";

interface TemporaryPasswordNotice {
  email: string;
  password: string;
}

export function UsersPage() {
  const api = useApi();
  const currentUser = useCurrentUser();
  const load = useCallback(() => api.listUsers(), [api]);
  const { state, reload, refresh } = useAsync(load);
  const [notice, setNotice] = useState<TemporaryPasswordNotice | null>(null);

  return (
    <>
      <PageHeader title="Users" description="Create people, assign roles, reset passwords and disable accounts." />

      {notice && (
        <Banner variant="success">
          Temporary password for {notice.email}: <code>{notice.password}</code>. Share it securely. It is
          shown only now.
        </Banner>
      )}

      <CreateUserForm
        onCreated={(created) => {
          setNotice({ email: created.user.email, password: created.temporaryPassword });
          refresh();
        }}
      />

      <AsyncView
        state={state}
        onRetry={reload}
        loadingLabel="Loading users"
        isEmpty={(users) => users.length === 0}
        emptyTitle="No users"
        emptyMessage="There are no users yet."
      >
        {(users) => (
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Users</caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Email</th>
                  <th scope="col">Role</th>
                  <th scope="col">Status</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => (
                  <UserRow
                    key={user.id}
                    user={user}
                    isSelf={user.id === currentUser.id}
                    onChanged={refresh}
                    onTemporaryPassword={(email, password) => setNotice({ email, password })}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </AsyncView>
    </>
  );
}
