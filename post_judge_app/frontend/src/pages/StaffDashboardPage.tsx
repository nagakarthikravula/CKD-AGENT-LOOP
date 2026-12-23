import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, ArrowRight, Database, ShieldCheck } from "lucide-react";

import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { getDatabaseReadiness, getHealth } from "../services/api";

export function StaffDashboardPage() {
  const { user } = useAuth();
  const [apiVersion, setApiVersion] = useState("—");
  const [dbReady, setDbReady] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([getHealth(), getDatabaseReadiness()])
      .then(([h, db]) => {
        if (active) {
          setApiVersion(h.version);
          setDbReady(db.schema_ready);
        }
      })
      .catch(() => {
        if (active) setDbReady(false);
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
            Authenticated Clinical Staff workspace. Patient management, assessments, and longitudinal trends will be activated in Package 3.
          </p>
        </div>
        <StatusBadge tone="warning">Predictions Disabled</StatusBadge>
      </div>

      <AlertBanner tone="info">
        This research prototype operates exclusively with synthetic data. Approved ML model serving remains disabled until upstream authorization.
      </AlertBanner>

      <div className="stats-grid">
        <div className="card stat-card">
          <div className="stat-icon">
            <Activity size={20} />
          </div>
          <div>
            <div className="stat-label">Backend Service</div>
            <div className="stat-value" style={{ fontSize: "1.1rem" }}>
              Connected (v{apiVersion})
            </div>
          </div>
        </div>

        <div className="card stat-card">
          <div className="stat-icon">
            <Database size={20} />
          </div>
          <div>
            <div className="stat-label">Database Readiness</div>
            <div style={{ marginTop: "4px" }}>
              <StatusBadge tone={dbReady ? "success" : "warning"}>
                {dbReady === null ? "Checking" : dbReady ? "Ready" : "Unavailable"}
              </StatusBadge>
            </div>
          </div>
        </div>

        <div className="card stat-card">
          <div className="stat-icon">
            <ShieldCheck size={20} />
          </div>
          <div>
            <div className="stat-label">Approved Model</div>
            <div style={{ marginTop: "4px" }}>
              <StatusBadge tone="warning">Unavailable</StatusBadge>
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Upcoming Clinical Modules (Package 3)</h3>
        </div>
        <p style={{ color: "var(--color-text-muted)", marginTop: 0 }}>
          Navigation shells are available in the sidebar for Patients, New Assessment, Assessment History, Health Trends, Worklist, Analytics, and Reports.
        </p>
        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
          <Link to="/staff/patients" className="btn btn-secondary btn-sm">
            Patients <ArrowRight size={14} />
          </Link>
          <Link to="/staff/profile" className="btn btn-primary btn-sm">
            Profile & Password Settings
          </Link>
        </div>
      </div>
    </AppShellLayout>
  );
}
