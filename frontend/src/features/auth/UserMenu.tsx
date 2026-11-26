import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Icon } from "../../components/Icon";
import { roleLabel } from "../../lib/format";
import { can } from "../../lib/permissions";
import { useAuth, useCurrentUser } from "./AuthContext";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const letters = parts.length > 1 ? `${parts[0]?.[0] ?? ""}${parts[parts.length - 1]?.[0] ?? ""}` : (parts[0] ?? "?").slice(0, 2);
  return letters.toUpperCase();
}

/** The user icon in the header. Clicking it opens the account menu: change password, settings
 * (Admin) and sign out. */
export function UserMenu() {
  const user = useCurrentUser();
  const { logout } = useAuth();
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return undefined;
    function onPointerDown(event: PointerEvent) {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const close = () => setOpen(false);

  return (
    <div className="user-box" ref={boxRef}>
      <button
        ref={buttonRef}
        type="button"
        className="user-icon"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={`Account menu for ${user.name}`}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="avatar" aria-hidden="true">
          {initials(user.name)}
        </span>
        <span className="user-icon-text" aria-hidden="true">
          <span className="user-icon-name">{user.name}</span>
          <span className="user-icon-role">{roleLabel(user.role)}</span>
        </span>
        <Icon name="chevronRight" size={14} className="icon user-icon-chevron" />
      </button>
      {open && (
        <div id={menuId} className="user-menu" role="group" aria-label="Account">
          <div className="user-menu-profile">
            <span className="avatar avatar-lg" aria-hidden="true">
              {initials(user.name)}
            </span>
            <strong>{user.name}</strong>
            <span className="muted">{user.email}</span>
            <span className="badge">{roleLabel(user.role)}</span>
          </div>
          {/* My Profile and Help / Support were removed on review. */}
          <Link to="/change-password" onClick={close}>
            <Icon name="key" />
            Change password
          </Link>
          {can(user.role, "manageSettings") && (
            <Link to="/admin/settings" onClick={close}>
              <Icon name="settings" />
              Settings
            </Link>
          )}
          <button
            type="button"
            className="btn"
            onClick={() => {
              close();
              logout();
            }}
          >
            <Icon name="logout" />
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
