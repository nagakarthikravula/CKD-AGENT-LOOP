import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { HomeRedirect, ProtectedRoute } from "./components/RouteGuards";
import { AuthProvider } from "./context/AuthContext";
import { AdminAuditPage } from "./pages/AdminAuditPage";
import { AdminDashboardPage } from "./pages/AdminDashboardPage";
import { AdminRequestsPage } from "./pages/AdminRequestsPage";
import { AdminStaffPage } from "./pages/AdminStaffPage";
import { AssessmentDetailPage } from "./pages/AssessmentDetailPage";
import { AssessmentHistoryPage } from "./pages/AssessmentHistoryPage";
import { HealthTrendsPage } from "./pages/HealthTrendsPage";
import { LoginPage } from "./pages/LoginPage";
import { NewAssessmentPage } from "./pages/NewAssessmentPage";
import { PatientDetailPage } from "./pages/PatientDetailPage";
import { PatientsPage } from "./pages/PatientsPage";
import { PendingModulePage } from "./pages/PendingModulePage";
import { ProfileSettingsPage } from "./pages/ProfileSettingsPage";
import { RegisterPage } from "./pages/RegisterPage";
import { RegistrationStatusPage } from "./pages/RegistrationStatusPage";
import { ReportPreviewPage } from "./pages/ReportPreviewPage";
import { ReportsPage } from "./pages/ReportsPage";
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
                <PatientsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/patients/:patientId"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <PatientDetailPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/assessments/new"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <NewAssessmentPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/assessments"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <AssessmentHistoryPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/assessments/:assessmentId"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <AssessmentDetailPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/assessments/:assessmentId/results"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <AssessmentDetailPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/trends"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <HealthTrendsPage />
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
                <ReportsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/reports/:reportId"
            element={
              <ProtectedRoute allowedRole="CLINICAL_STAFF">
                <ReportPreviewPage />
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
