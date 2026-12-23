import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { HomeRedirect, ProtectedRoute } from "./components/RouteGuards";
import { AuthProvider } from "./context/AuthContext";
import { AdminAuditPage } from "./pages/AdminAuditPage";
import { AdminDashboardPage } from "./pages/AdminDashboardPage";
import { AdminRequestsPage } from "./pages/AdminRequestsPage";
import { AdminStaffPage } from "./pages/AdminStaffPage";
import { LoginPage } from "./pages/LoginPage";
import { PendingModulePage } from "./pages/PendingModulePage";
import { ProfileSettingsPage } from "./pages/ProfileSettingsPage";
import { RegisterPage } from "./pages/RegisterPage";
import { RegistrationStatusPage } from "./pages/RegistrationStatusPage";
import { StaffAboutPage } from "./pages/StaffAboutPage";
import { StaffDashboardPage } from "./pages/StaffDashboardPage";
import { SystemStatusPage } from "./pages/SystemStatusPage";

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<HomeRedirect />} />

          {/* Public authentication routes */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/registration-status" element={<RegistrationStatusPage />} />

          {/* Administrator routes */}
          <Route
            path="/admin/dashboard"
            element={
              <ProtectedRoute allowedRole="ADMIN">
                <AdminDashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/staff/requests"
            element={
              <ProtectedRoute allowedRole="ADMIN">
                <AdminRequestsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/staff"
            element={
              <ProtectedRoute allowedRole="ADMIN">
                <AdminStaffPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/audit"
            element={
              <ProtectedRoute allowedRole="ADMIN">
                <AdminAuditPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/system-status"
            element={
              <ProtectedRoute allowedRole="ADMIN">
                <SystemStatusPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/profile"
            element={
              <ProtectedRoute allowedRole="ADMIN">
                <ProfileSettingsPage />
              </ProtectedRoute>
            }
          />

          {/* Clinical Staff routes */}
          <Route
            path="/staff/dashboard"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <StaffDashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/patients"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="Patients"
                  description="Synthetic patient directory and longitudinal observation management will be implemented in Package 3."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/assessments/new"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="New Assessment"
                  description="Clinical assessment intake and validation workflows will be implemented in Package 3."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/assessments"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="Assessment History"
                  description="Historical assessment review will be implemented in Package 3."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/trends"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="Health Trends"
                  description="Longitudinal parameter trend visualizations will be implemented in Package 3."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/worklist"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="Worklist"
                  description="Review queue management (100/200/300 capacity) will be implemented in a subsequent package."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/analytics"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="Analytics"
                  description="Cohort analytics will be implemented once authorized model outputs are available."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/reports"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PendingModulePage
                  title="Reports"
                  description="Assessment report generation will be implemented in a subsequent package."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/profile"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <ProfileSettingsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/about"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <StaffAboutPage />
              </ProtectedRoute>
            }
          />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
