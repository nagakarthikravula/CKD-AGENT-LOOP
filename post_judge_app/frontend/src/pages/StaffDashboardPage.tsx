import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ClipboardList,
  FilePlus2,
  Search,
  UserPlus,
  Users,
} from "lucide-react";

import { AlertBanner, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, getClinicalDashboard, getResearchModelStatus } from "../services/api";
import type { ClinicalDashboardResponse, ResearchModelStatusResponse } from "../types/clinical";

export function StaffDashboardPage() {
  const { user } = useAuth();
  const [dashboard, setDashboard] = useState<ClinicalDashboardResponse | null>(null);
  const [researchModel, setResearchModel] = useState<ResearchModelStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([
      getClinicalDashboard(),
      getResearchModelStatus().catch(() => null),
    ])
      .then(([data, resModel]) => {
        if (active) {
          setDashboard(data);
          setResearchModel(resModel);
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
          <h2>Welcome back, {user?.display_name ?? "Clinician"}</h2>
          <p>
            Manage synthetic patients, record longitudinal clinical observations, and prepare structured CKD assessments.
          </p>
        </div>
        <StatusBadge tone={researchModel?.available ? "info" : "warning"}>
          {researchModel?.available
            ? "Published Research Model — Available (Research Only) · Approved Model Unavailable"
            : "Model Unavailable · Predictions Disabled"}
        </StatusBadge>
      </div>

      <AlertBanner tone="info">
        {researchModel?.available
          ? "Published synthetic research predictions (not clinically validated and not Judge-approved) are available on synthetic assessments. Approved clinical predictions remain disabled."
          : "Synthetic-data development prototype — not clinically validated and not for clinical use. Approved clinical predictions remain disabled."}
      </AlertBanner>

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
              <Link to="/staff/patients?register=1" className="btn btn-primary btn-sm">
                <UserPlus size={15} /> Register Synthetic Patient
              </Link>
              <Link to="/staff/patients" className="btn btn-secondary btn-sm">
                <Search size={15} /> Find Patient
              </Link>
              <Link to="/staff/assessments/new" className="btn btn-primary btn-sm">
                <FilePlus2 size={15} /> Create Assessment
              </Link>
              <Link to="/staff/patients" className="btn btn-secondary btn-sm">
                <Activity size={15} /> Record Clinical Observation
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
                        <th>Status</th>
                        <th>Prediction</th>
                        <th>Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.recent_assessments.map((a) => (
                        <tr key={a.id}>
                          <td>
                            <Link to={`/staff/assessments/${a.id}`}>
                              <StatusBadge
                                tone={
                                  a.assessment_status === "SUBMITTED_AWAITING_MODEL"
                                    ? "success"
                                    : a.assessment_status === "CANCELLED"
                                      ? "danger"
                                      : "warning"
                                }
                              >
                                {a.assessment_status}
                              </StatusBadge>
                            </Link>
                          </td>
                          <td>{a.prediction_status}</td>
                          <td>{new Date(a.updated_at).toLocaleDateString()}</td>
                        </tr>
                      ))}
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
