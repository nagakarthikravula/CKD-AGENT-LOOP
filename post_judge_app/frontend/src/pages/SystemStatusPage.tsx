import { useCallback, useEffect, useState } from "react";
import { Activity, Database, RefreshCw, Server, ShieldCheck } from "lucide-react";

import { AlertBanner, Button, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  getDatabaseReadiness,
  getHealth,
  getResearchModelStatus,
  type DatabaseReadinessResponse,
} from "../services/api";
import type { ResearchModelStatusResponse } from "../types/clinical";
import type { HealthResponse } from "../types/health";

export function SystemStatusPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [dbStatus, setDbStatus] = useState<DatabaseReadinessResponse | null>(null);
  const [researchModel, setResearchModel] = useState<ResearchModelStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const checkAll = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [h, db, rm] = await Promise.all([
        getHealth(),
        getDatabaseReadiness(),
        getResearchModelStatus().catch(() => null),
      ]);
      setHealth(h);
      setDbStatus(db);
      setResearchModel(rm);
    } catch {
      setError("Unable to reach one or more backend health endpoints.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      getHealth(),
      getDatabaseReadiness(),
      getResearchModelStatus().catch(() => null),
    ])
      .then(([h, db, rm]) => {
        if (active) {
          setHealth(h);
          setDbStatus(db);
          setResearchModel(rm);
          setError("");
        }
      })
      .catch(() => {
        if (active) {
          setError("Unable to reach one or more backend health endpoints.");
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
    <AppShellLayout title="System Status">
      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Platform Readiness & Safety Boundaries</h3>
          <Button size="sm" variant="secondary" onClick={() => void checkAll()} disabled={loading}>
            <RefreshCw size={14} /> {loading ? "Checking..." : "Refresh"}
          </Button>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}

        <div className="stats-grid" style={{ marginBottom: 0 }}>
          <div className="card stat-card">
            <div className="stat-icon">
              <Activity size={20} />
            </div>
            <div>
              <div className="stat-label">Frontend</div>
              <StatusBadge tone="success">Operational</StatusBadge>
            </div>
          </div>

          <div className="card stat-card">
            <div className="stat-icon">
              <Server size={20} />
            </div>
            <div>
              <div className="stat-label">Backend API ({health?.version ?? "—"})</div>
              <StatusBadge tone={health ? "success" : "danger"}>
                {health ? "Connected" : "Disconnected"}
              </StatusBadge>
            </div>
          </div>

          <div className="card stat-card">
            <div className="stat-icon">
              <Database size={20} />
            </div>
            <div>
              <div className="stat-label">SQLite Database</div>
              <StatusBadge tone={dbStatus?.schema_ready ? "success" : "warning"}>
                {dbStatus?.schema_ready ? "Ready" : "Unavailable"}
              </StatusBadge>
            </div>
          </div>

          <div className="card stat-card">
            <div className="stat-icon">
              <ShieldCheck size={20} />
            </div>
            <div>
              <div className="stat-label">Published Research Model</div>
              <StatusBadge tone={researchModel?.available ? "success" : "warning"}>
                {researchModel?.available ? "Available (Research Only)" : "Unavailable"}
              </StatusBadge>
              {researchModel && (
                <div className="muted-text" style={{ fontSize: "0.78rem", marginTop: "6px" }}>
                  Primary: {researchModel.primary_model_identity ?? "GradientBoostingClassifier"} · Risk Bands:{" "}
                  <code>{researchModel.risk_band_version ?? "demo-bands-v1"}</code>
                </div>
              )}
            </div>
          </div>

          <div className="card stat-card">
            <div className="stat-icon">
              <ShieldCheck size={20} />
            </div>
            <div>
              <div className="stat-label">Approved Clinical Model</div>
              <StatusBadge tone="warning">Unavailable (Disabled)</StatusBadge>
            </div>
          </div>
        </div>
      </div>
    </AppShellLayout>
  );
}
