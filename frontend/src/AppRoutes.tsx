import { Navigate, Route, Routes } from "react-router-dom";
import { NotFoundPage } from "./components/NotFoundPage";
import { AppointmentsPage } from "./features/appointments/AppointmentsPage";
import { AuditLogPage } from "./features/admin/AuditLogPage";
import { RolePermissionsPage } from "./features/admin/RolePermissionsPage";
import { SettingsPage } from "./features/admin/SettingsPage";
import { UsersPage } from "./features/admin/UsersPage";
import { AppLayout } from "./features/auth/AppLayout";
import { useCurrentUser } from "./features/auth/AuthContext";
import { ChangePasswordPage } from "./features/auth/ChangePasswordPage";
import { LoginPage } from "./features/auth/LoginPage";
import { RequireAuth, RequireCapability } from "./features/auth/RouteGuards";
import { CampaignDetailPage } from "./features/campaigns/CampaignDetailPage";
import { CampaignFormPage } from "./features/campaigns/CampaignFormPage";
import { CampaignsPage } from "./features/campaigns/CampaignsPage";
import { BrowserCallPage } from "./features/browserCall/BrowserCallPage";
import { ChatPage } from "./features/chat/ChatPage";
import { ConversationDetailPage } from "./features/conversations/ConversationDetailPage";
import { ConversationsPage } from "./features/conversations/ConversationsPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { PatientDetailPage } from "./features/patients/PatientDetailPage";
import { PatientsPage } from "./features/patients/PatientsPage";
import { WorklistPage } from "./features/worklist/WorklistPage";
import { homePath } from "./lib/permissions";

/** "/" opens the dashboard, or the first screen this user's permissions allow. */
function HomeRedirect() {
  const user = useCurrentUser();
  return <Navigate to={homePath(user.role)} replace />;
}

/** Every address in the app, and the permission needed to open it. */
export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<RequireAuth />}>
        <Route path="/change-password" element={<ChangePasswordPage />} />

        <Route element={<AppLayout />}>
          <Route path="/" element={<HomeRedirect />} />

          <Route element={<RequireCapability capability="viewDashboard" />}>
            <Route path="/dashboard" element={<DashboardPage />} />
          </Route>
          <Route element={<RequireCapability capability="viewCampaigns" />}>
            <Route path="/campaigns" element={<CampaignsPage />} />
            <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
          </Route>
          <Route element={<RequireCapability capability="editCampaigns" />}>
            <Route path="/campaigns/new" element={<CampaignFormPage />} />
            <Route path="/campaigns/:campaignId/edit" element={<CampaignFormPage />} />
          </Route>
          <Route element={<RequireCapability capability="viewPatients" />}>
            <Route path="/patients" element={<PatientsPage />} />
            <Route path="/patients/:patientToken" element={<PatientDetailPage />} />
          </Route>
          <Route element={<RequireCapability capability="viewConversations" />}>
            <Route path="/conversations" element={<ConversationsPage />} />
            <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
          </Route>
          <Route element={<RequireCapability capability="viewWorklist" />}>
            <Route path="/worklist" element={<WorklistPage />} />
          </Route>
          <Route element={<RequireCapability capability="viewAppointments" />}>
            <Route path="/appointments" element={<AppointmentsPage />} />
          </Route>
          {/* Worklist workers open one patient's thread from their item (Open Chat). */}
          <Route element={<RequireCapability capability={["runCampaigns", "workWorklist"]} />}>
            <Route path="/chat" element={<ChatPage />} />
            {/* The Patient call page became Chat (persistent threads, saved message by message). */}
            <Route path="/patient-call" element={<Navigate to="/chat" replace />} />
          </Route>
          {/* Browser calls: only people who run campaigns (the server checks the same). */}
          <Route element={<RequireCapability capability="runCampaigns" />}>
            <Route path="/chat/call" element={<BrowserCallPage />} />
          </Route>

          <Route element={<RequireCapability capability="manageUsers" />}>
            <Route path="/admin/users" element={<UsersPage />} />
            <Route path="/admin/permissions" element={<RolePermissionsPage />} />
          </Route>
          <Route element={<RequireCapability capability="viewAuditLog" />}>
            <Route path="/admin/audit-log" element={<AuditLogPage />} />
          </Route>
          <Route element={<RequireCapability capability="manageSettings" />}>
            <Route path="/admin/settings" element={<SettingsPage />} />
          </Route>

          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
