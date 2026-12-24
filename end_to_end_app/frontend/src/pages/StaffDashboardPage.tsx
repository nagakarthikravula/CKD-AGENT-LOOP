import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ClipboardList,
  FilePlus2,
  FileText,
  UserPlus,
  Users,
} from "lucide-react";

import { AlertBanner, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, getClinicalDashboard } from "../services/api";
import type { ClinicalDashboardResponse } from "../types/clinical";
import { getDashboardAssessmentDisplay } from "../utils/clinicalText";

export function StaffDashboardPage() {
  const { user } = useAuth();
  const [dashboard, setDashboard] = useState<ClinicalDashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getClinicalDashboard()
      .then((data) => {
        if (active) {
          setDashboard(data);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError
              ? err.message
              : "Failed to load clinical dashboard."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <AppShellLayout title="Clinical Staff Dashboard">
      <div className="welcome-banner">
        <div>
          <h2>
            {(() => {
              const hr = new Date().getHours();
              const greet = hr < 12 ? "Good morning" : hr < 17 ? "Good afternoon" : "Good evening";
              return `${greet}, ${user?.display_name ?? "Clinician"}`;
            })()}
          </h2>
          <p>Manage patient records, assessments and follow-up activities.</p>
        </div>
      </div>

      {loading && (
        <StateNotice
          loading
          title="Loading clinical dashboard"
          message="Retrieving database-backed patient, observation, and assessment counts..."
        />
      )}

      {!loading && error && <AlertBanner tone="error">{error}</AlertBanner>}

      {!loading && dashboard && (
        <>
          <div className="stats-grid">
            <div className="card stat-card">
              <div className="stat-icon">
                <Users size={22} />
              </div>
              <div>
                <div className="stat-label">Active Synthetic Patients</div>
                <div className="stat-value">
                  {dashboard.active_patients}
                  <span style={{ fontSize: "0.82rem", fontWeight: 500, color: "var(--color-text-muted)", marginLeft: "6px" }}>
                    / {dashboard.total_patients} total
                  </span>
                </div>
              </div>
            </div>

            <div className="card stat-card">
              <div className="stat-icon">
                <Activity size={22} />
              </div>
              <div>
                <div className="stat-label">Clinical Observations</div>
                <div className="stat-value">{dashboard.total_observations}</div>
              </div>
            </div>

            <div className="card stat-card">
              <div className="stat-icon">
                <ClipboardList size={22} />
              </div>
              <div>
                <div className="stat-label">Saved Assessments</div>
                <div className="stat-value">{dashboard.total_assessments}</div>
                <div className="muted-text" style={{ fontSize: "0.78rem", marginTop: "2px" }}>
                  {dashboard.completed_assessments ?? 0} completed ·{" "}
                  {dashboard.saved_without_prediction ?? 0} without prediction
                </div>
              </div>
            </div>

            <div className="card stat-card">
              <div className="stat-icon">
                <FilePlus2 size={22} />
              </div>
              <div>
                <div className="stat-label">Draft Assessments</div>
                <div className="stat-value">{dashboard.draft_assessments}</div>
              </div>
            </div>
          </div>

          <div className="card" style={{ marginBottom: "20px" }}>
            <div className="card-header">
              <h3 className="card-title">Quick Clinical Actions</h3>
            </div>
            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              <Link to="/staff/assessments/new" className="btn btn-primary btn-sm">
                <FilePlus2 size={15} /> New Assessment
              </Link>
              <Link to="/staff/patients/new" className="btn btn-secondary btn-sm">
                <UserPlus size={15} /> Register Patient
              </Link>
              <Link to="/staff/worklist" className="btn btn-secondary btn-sm">
                <ClipboardList size={15} /> Patient Worklist
              </Link>
              <Link to="/staff/reports" className="btn btn-secondary btn-sm">
                <FileText size={15} /> Reports
              </Link>
            </div>
          </div>

          <div className="grid-two-col">
            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Recent Synthetic Patients</h3>
                <Link to="/staff/patients" className="btn btn-secondary btn-sm">
                  View Directory
                </Link>
              </div>
              {dashboard.recent_patients.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)", margin: 0 }}>
                  No synthetic patients registered yet.
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Patient Code</th>
                        <th>Name</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.recent_patients.map((p) => (
                        <tr key={p.id}>
                          <td>
                            <Link to={`/staff/patients/${p.id}`} style={{ fontWeight: 600 }}>
                              {p.patient_code}
                            </Link>
                          </td>
                          <td>{p.display_name}</td>
                          <td>
                            <StatusBadge tone={p.is_active ? "success" : "warning"}>
                              {p.is_active ? "Active" : "Archived"}
                            </StatusBadge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Recent Assessments</h3>
                <Link to="/staff/assessments" className="btn btn-secondary btn-sm">
                  History
                </Link>
              </div>
              {dashboard.recent_assessments.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)", margin: 0 }}>
                  No assessment records created yet.
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Patient</th>
                        <th>Status</th>
                        <th>Prediction</th>
                        <th>Risk</th>
                        <th>Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.recent_assessments.map((a) => {
                        const display = getDashboardAssessmentDisplay(a);
                        return (
                          <tr key={a.id}>
                            <td>
                              <Link
                                to={`/staff/assessments/${a.id}`}
                                style={{ fontWeight: 600, display: "block" }}
                              >
                                {a.patient_name ?? "Synthetic Patient"}
                              </Link>
                              <span className="muted-text" style={{ fontSize: "0.78rem" }}>
                                {a.patient_code ?? a.id.slice(0, 8)}
                              </span>
                            </td>
                            <td>
                              <StatusBadge tone={display.statusTone}>
                                {display.statusLabel}
                              </StatusBadge>
                            </td>
                            <td style={{ fontWeight: a.has_research_prediction ? 600 : 400 }}>
                              {display.predictionText}
                            </td>
                            <td>
                              {display.riskTone ? (
                                <StatusBadge tone={display.riskTone}>
                                  {display.riskLabel}
                                </StatusBadge>
                              ) : (
                                display.riskLabel
                              )}
                            </td>
                            <td>{new Date(a.updated_at).toLocaleDateString()}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </AppShellLayout>
  );
}
