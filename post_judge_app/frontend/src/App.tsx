import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { HomeRedirect, ProtectedRoute } from "./components/RouteGuards";
import { AuthProvider } from "./context/AuthContext";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { RegistrationStatusPage } from "./pages/RegistrationStatusPage";

const AdminAuditPage = lazy(() =>
  import("./pages/AdminAuditPage").then((m) => ({ default: m.AdminAuditPage }))
);
const AdminDashboardPage = lazy(() =>
  import("./pages/AdminDashboardPage").then((m) => ({ default: m.AdminDashboardPage }))
);
const AdminRequestsPage = lazy(() =>
  import("./pages/AdminRequestsPage").then((m) => ({ default: m.AdminRequestsPage }))
);
const AdminStaffPage = lazy(() =>
  import("./pages/AdminStaffPage").then((m) => ({ default: m.AdminStaffPage }))
);
const AnalyticsPage = lazy(() =>
  import("./pages/AnalyticsPage").then((m) => ({ default: m.AnalyticsPage }))
);
const AssessmentDetailPage = lazy(() =>
  import("./pages/AssessmentDetailPage").then((m) => ({ default: m.AssessmentDetailPage }))
);
const AssessmentHistoryPage = lazy(() =>
  import("./pages/AssessmentHistoryPage").then((m) => ({ default: m.AssessmentHistoryPage }))
);
const HealthTrendsPage = lazy(() =>
  import("./pages/HealthTrendsPage").then((m) => ({ default: m.HealthTrendsPage }))
);
const NewAssessmentPage = lazy(() =>
  import("./pages/NewAssessmentPage").then((m) => ({ default: m.NewAssessmentPage }))
);
const PatientDetailPage = lazy(() =>
  import("./pages/PatientDetailPage").then((m) => ({ default: m.PatientDetailPage }))
);
const PatientsPage = lazy(() =>
  import("./pages/PatientsPage").then((m) => ({ default: m.PatientsPage }))
);
const RegisterPatientPage = lazy(() =>
  import("./pages/RegisterPatientPage").then((m) => ({ default: m.RegisterPatientPage }))
);
const ProfileSettingsPage = lazy(() =>
  import("./pages/ProfileSettingsPage").then((m) => ({ default: m.ProfileSettingsPage }))
);
const ReportPreviewPage = lazy(() =>
  import("./pages/ReportPreviewPage").then((m) => ({ default: m.ReportPreviewPage }))
);
const ReportsPage = lazy(() =>
  import("./pages/ReportsPage").then((m) => ({ default: m.ReportsPage }))
);
const StaffAboutPage = lazy(() =>
  import("./pages/StaffAboutPage").then((m) => ({ default: m.StaffAboutPage }))
);
const StaffDashboardPage = lazy(() =>
  import("./pages/StaffDashboardPage").then((m) => ({ default: m.StaffDashboardPage }))
);
const SystemStatusPage = lazy(() =>
  import("./pages/SystemStatusPage").then((m) => ({ default: m.SystemStatusPage }))
);
const WorklistPage = lazy(() =>
  import("./pages/WorklistPage").then((m) => ({ default: m.WorklistPage }))
);

function RouteLoadingFallback() {
  return (
    <div style={{ padding: "32px", textAlign: "center", color: "#475569" }}>
      Loading module...
    </div>
  );
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Suspense fallback={<RouteLoadingFallback />}>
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
              path="/staff/patients/new"
              element={
                <ProtectedRoute allowedRole="CLINICAL_STAFF">
                  <RegisterPatientPage />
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
                  <WorklistPage />
                </ProtectedRoute>
              }
            />
            <Route
              path="/staff/analytics"
              element={
                <ProtectedRoute allowedRole="CLINICAL_STAFF">
                  <AnalyticsPage />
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
              path="/staff/system-status"
              element={
                <ProtectedRoute allowedRole="CLINICAL_STAFF">
                  <SystemStatusPage />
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
        </Suspense>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
