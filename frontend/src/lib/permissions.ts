import type { AppRole, PermissionOption } from "../api/types";

export type Capability =
  | "viewCampaigns"
  | "editCampaigns"
  | "approveCampaigns"
  | "runCampaigns"
  | "viewWorklist"
  | "workWorklist"
  | "actOnWorklist"
  | "viewCallHistory"
  | "viewPatients"
  | "addPatients"
  | "editCareGaps"
  | "viewConversations"
  | "viewAppointments"
  | "manageAppointments"
  | "viewDashboard"
  | "manageUsers"
  | "viewAuditLog"
  | "manageSettings";

/**
 * The backend's permission list (backend/app/access/permissions.py). An Admin can grant or
 * remove each of these per person on the Role Permissions screen.
 */
export const PERMISSION_CATALOG: readonly PermissionOption[] = [
  { key: "view_dashboard", group: "Dashboard", label: "View dashboard" },
  { key: "view_campaigns", group: "Campaign", label: "View campaigns" },
  { key: "edit_campaigns", group: "Campaign", label: "Create, edit and submit campaigns" },
  { key: "run_campaigns", group: "Campaign", label: "Build, start, run and complete campaigns" },
  { key: "view_patients", group: "Patient", label: "View patients" },
  { key: "add_patients", group: "Patient", label: "Add patients and care gaps" },
  { key: "update_care_gaps", group: "Patient", label: "Update care-gap status" },
  { key: "view_conversations", group: "Conversation", label: "View conversations" },
  { key: "view_worklist", group: "Worklist", label: "View worklist" },
  // The key name is kept for stored permissions; there is no claiming any more (items are assigned).
  { key: "claim_worklist", group: "Worklist", label: "Be assigned worklist items and resolve them" },
  { key: "manage_worklist", group: "Worklist", label: "Assign items, add items, set callbacks, resolve any item" },
  { key: "view_appointments", group: "Appointments", label: "View appointments" },
  { key: "manage_appointments", group: "Appointments", label: "Book and update appointments" },
];

const VIEW_ALL = PERMISSION_CATALOG.map((p) => p.key).filter((key) => key.startsWith("view_"));

/** Each role's defaults, the same as the backend's ROLE_DEFAULTS. */
export const ROLE_DEFAULT_PERMISSIONS: Record<AppRole, readonly string[]> = {
  admin: PERMISSION_CATALOG.map((p) => p.key),
  campaign_coordinator: [...VIEW_ALL, "edit_campaigns", "run_campaigns", "add_patients"],
  staff_coordinator: [...VIEW_ALL, "update_care_gaps", "claim_worklist", "manage_worklist", "manage_appointments"],
  staff: [...VIEW_ALL, "claim_worklist"],
};

/** Which permission each screen capability needs. Admin-only ones are not editable. */
const NEEDS: Record<Capability, string | "admin"> = {
  viewDashboard: "view_dashboard",
  viewCampaigns: "view_campaigns",
  editCampaigns: "edit_campaigns",
  runCampaigns: "run_campaigns",
  approveCampaigns: "admin",
  viewPatients: "view_patients",
  viewCallHistory: "view_patients",
  addPatients: "add_patients",
  editCareGaps: "update_care_gaps",
  viewConversations: "view_conversations",
  viewWorklist: "view_worklist",
  workWorklist: "claim_worklist",
  actOnWorklist: "manage_worklist",
  viewAppointments: "view_appointments",
  manageAppointments: "manage_appointments",
  manageUsers: "admin",
  viewAuditLog: "admin",
  manageSettings: "admin",
};

// The signed-in user's permissions, set by AuthContext. Null: use the role's defaults.
let signedInPermissions: ReadonlySet<string> | null = null;

export function setSignedInPermissions(permissions: readonly string[] | null | undefined): void {
  signedInPermissions = permissions ? new Set(permissions) : null;
}

/**
 * Whether the signed-in user may see or do something. This only decides which buttons and menu
 * items to show; the API checks the same permission on every call and is the real authority.
 */
export function can(role: AppRole, capability: Capability): boolean {
  const needed = NEEDS[capability];
  if (needed === "admin") return role === "admin";
  if (role === "admin") return true;
  const granted = signedInPermissions ?? new Set(ROLE_DEFAULT_PERMISSIONS[role]);
  return granted.has(needed);
}

/** Where each user lands after signing in: the dashboard, or their first allowed screen. */
export function homePath(role: AppRole): string {
  if (can(role, "viewDashboard")) return "/dashboard";
  const screens: [Capability, string][] = [
    ["viewCampaigns", "/campaigns"],
    ["viewPatients", "/patients"],
    ["viewConversations", "/conversations"],
    ["viewWorklist", "/worklist"],
    ["viewAppointments", "/appointments"],
  ];
  return screens.find(([capability]) => can(role, capability))?.[1] ?? "/change-password";
}
