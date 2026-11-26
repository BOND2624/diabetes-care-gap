import { APP_ROLES } from "../api/types";
import { can, type Capability } from "./permissions";

const ALL_CAPABILITIES: Capability[] = [
  "viewCampaigns",
  "editCampaigns",
  "approveCampaigns",
  "viewWorklist",
  "actOnWorklist",
  "viewCallHistory",
  "viewDashboard",
  "manageUsers",
  "viewAuditLog",
  "manageSettings",
];

const VIEW_CAPABILITIES: Capability[] = ["viewCampaigns", "viewWorklist", "viewCallHistory", "viewDashboard"];

describe("can", () => {
  it("lets admin do everything", () => {
    for (const capability of ALL_CAPABILITIES) {
      expect(can("admin", capability)).toBe(true);
    }
  });

  it("lets a staff coordinator supervise the worklist, but not create or run campaigns, approve or administer", () => {
    expect(can("staff_coordinator", "workWorklist")).toBe(true);
    expect(can("staff_coordinator", "actOnWorklist")).toBe(true);
    expect(can("staff_coordinator", "manageAppointments")).toBe(true);
    expect(can("staff_coordinator", "editCareGaps")).toBe(true);
    expect(can("staff_coordinator", "editCampaigns")).toBe(false);
    expect(can("staff_coordinator", "runCampaigns")).toBe(false);
    expect(can("staff_coordinator", "approveCampaigns")).toBe(false);
    expect(can("staff_coordinator", "manageUsers")).toBe(false);
    expect(can("staff_coordinator", "viewAuditLog")).toBe(false);
    expect(can("staff_coordinator", "manageSettings")).toBe(false);
  });

  it("lets a campaign coordinator plan and run campaigns, but not work the worklist, approve or administer", () => {
    expect(can("campaign_coordinator", "editCampaigns")).toBe(true);
    expect(can("campaign_coordinator", "runCampaigns")).toBe(true);
    expect(can("campaign_coordinator", "viewWorklist")).toBe(true);
    expect(can("campaign_coordinator", "workWorklist")).toBe(false);
    expect(can("campaign_coordinator", "actOnWorklist")).toBe(false);
    expect(can("campaign_coordinator", "manageAppointments")).toBe(false);
    expect(can("campaign_coordinator", "editCareGaps")).toBe(false);
    expect(can("campaign_coordinator", "approveCampaigns")).toBe(false);
    expect(can("campaign_coordinator", "manageUsers")).toBe(false);
  });

  it("gives staff view-only access", () => {
    for (const capability of ALL_CAPABILITIES) {
      expect(can("staff", capability)).toBe(VIEW_CAPABILITIES.includes(capability));
    }
  });

  it("lets every role view the dashboard, campaigns, worklist and call history", () => {
    for (const role of APP_ROLES) {
      for (const capability of VIEW_CAPABILITIES) {
        expect(can(role, capability)).toBe(true);
      }
    }
  });
});
