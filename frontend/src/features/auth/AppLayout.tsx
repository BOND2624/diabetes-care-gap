import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { BrandMark, Icon, type IconName } from "../../components/Icon";
import { can, type Capability } from "../../lib/permissions";
import { useCurrentUser } from "./AuthContext";
import { SessionTimeout } from "./SessionTimeout";
import { UserMenu } from "./UserMenu";

interface NavItem {
  to: string;
  label: string;
  capability: Capability;
  icon: IconName;
  /** Active only on this exact page, not on the pages under it. */
  end?: boolean;
}

/**
 * The menu follows the work, top to bottom: the overview, who needs care, the campaign that
 * calls them, what was said, what people follow up, and whether the visit happened.
 */
const WORK_ITEMS: NavItem[] = [
  { to: "/dashboard", label: "Dashboard", capability: "viewDashboard", icon: "dashboard" },
  { to: "/patients", label: "Patients", capability: "viewPatients", icon: "patients" },
  { to: "/campaigns", label: "Campaigns", capability: "viewCampaigns", icon: "campaigns" },
  { to: "/conversations", label: "Conversations", capability: "viewConversations", icon: "conversations" },
  { to: "/worklist", label: "Worklist", capability: "viewWorklist", icon: "worklist" },
  { to: "/appointments", label: "Appointments", capability: "viewAppointments", icon: "appointments" },
  // Talk to the voice agent as a campaign's patient, one thread per patient. Every message goes
  // through the same agent and records as a call, so the other screens update as it goes.
  { to: "/chat", label: "Chat", capability: "runCampaigns", icon: "chat", end: true },
  // The same agent, out loud: a test patient talks to it through the microphone (nothing saved).
  { to: "/chat/call", label: "Browser call", capability: "runCampaigns", icon: "phone" },
];

/** Then the Admin's set-up: who can sign in, what they may do, what they did, the rules. */
const ADMIN_ITEMS: NavItem[] = [
  { to: "/admin/users", label: "Users", capability: "manageUsers", icon: "users" },
  { to: "/admin/permissions", label: "Permissions", capability: "manageUsers", icon: "permissions" },
  { to: "/admin/audit-log", label: "Audit log", capability: "viewAuditLog", icon: "audit" },
  { to: "/admin/settings", label: "Settings", capability: "manageSettings", icon: "settings" },
];

function NavItems({ items, onNavigate }: { items: NavItem[]; onNavigate: () => void }) {
  return items.map((item) => (
    <li key={item.to}>
      {/* The icon is aria-hidden and has no text, so the link's name stays exactly the label. */}
      <NavLink to={item.to} end={item.end} onClick={onNavigate}>
        <Icon name={item.icon} />
        <span>{item.label}</span>
      </NavLink>
    </li>
  ));
}

/** Which section the current address belongs to, for the top bar's context line (display only). */
function currentSection(pathname: string): { group: string; label: string } | null {
  const admin = ADMIN_ITEMS.find((item) => pathname.startsWith(item.to));
  if (admin) return { group: "Administration", label: admin.label };
  const work = WORK_ITEMS.find((item) => pathname.startsWith(item.to));
  return work ? { group: "Care workspace", label: work.label } : null;
}

/** Sidebar, top bar and the page area for every signed-in screen. */
export function AppLayout() {
  const user = useCurrentUser();
  const { pathname } = useLocation();
  const work = WORK_ITEMS.filter((item) => can(user.role, item.capability));
  const admin = ADMIN_ITEMS.filter((item) => can(user.role, item.capability));
  const section = currentSection(pathname);

  // Only used below 1024px, where the sidebar is an off-canvas drawer. Purely presentational.
  const [navOpen, setNavOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const closeNav = () => setNavOpen(false);

  useEffect(() => {
    if (!navOpen) return undefined;
    closeRef.current?.focus();
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setNavOpen(false);
        toggleRef.current?.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [navOpen]);

  return (
    <div className="layout" data-nav-open={navOpen}>
      <a href="#main" className="skip-link">
        Skip to main content
      </a>

      <aside className="sidebar" id="app-sidebar" aria-label="Application">
        <div className="sidebar-brand">
          <BrandMark />
          <span className="brand">
            <span className="brand-name">Care-Gap Outreach</span>
            <span className="brand-tagline">Diabetes care program</span>
          </span>
          <button
            ref={closeRef}
            type="button"
            className="icon-btn sidebar-close"
            aria-label="Close navigation"
            onClick={() => {
              closeNav();
              toggleRef.current?.focus();
            }}
          >
            <Icon name="close" />
          </button>
        </div>
        <nav aria-label="Main">
          <ul className="nav-list">
            {work.length > 0 && (
              <li className="nav-group-label" aria-hidden="true">
                Workspace
              </li>
            )}
            <NavItems items={work} onNavigate={closeNav} />
            {work.length > 0 && admin.length > 0 && <li className="nav-divider" aria-hidden="true" />}
            {admin.length > 0 && (
              <li className="nav-group-label" aria-hidden="true">
                Admin
              </li>
            )}
            <NavItems items={admin} onNavigate={closeNav} />
          </ul>
        </nav>
        <div className="sidebar-footer">
          <Icon name="shield" size={16} />
          <span>Synthetic patient data only</span>
        </div>
      </aside>
      {navOpen && (
        <button type="button" className="sidebar-backdrop" aria-label="Close navigation" tabIndex={-1} onClick={closeNav} />
      )}

      <div className="app-frame">
        <header className="app-header">
          <button
            ref={toggleRef}
            type="button"
            className="icon-btn menu-toggle"
            aria-label="Open navigation"
            aria-expanded={navOpen}
            aria-controls="app-sidebar"
            onClick={() => setNavOpen(true)}
          >
            <Icon name="menu" />
          </button>
          <span className="topbar-brand" aria-hidden="true">
            <BrandMark size={30} />
          </span>
          {section && (
            <div className="topbar-title" aria-hidden="true">
              <span className="topbar-eyebrow">{section.group}</span>
              <span className="topbar-org">{section.label}</span>
            </div>
          )}
          <UserMenu />
        </header>
        <main id="main" className="app-main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
      <SessionTimeout />
    </div>
  );
}
