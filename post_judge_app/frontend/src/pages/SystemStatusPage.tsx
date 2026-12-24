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
              <div className="stat-label">Application</div>
              <StatusBadge tone="success">Operational</StatusBadge>
            </div>
          </div>

          <div className="card stat-card">
            <div className="stat-icon">
              <Server size={20} />
            </div>
            <div>
              <div className="stat-label">Server</div>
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
              <div className="stat-label">Database</div>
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
              <div className="stat-label">Prediction Service</div>
              <StatusBadge tone={loading ? "info" : researchModel?.available ? "success" : "warning"}>
                {loading ? "Checking" : researchModel?.available ? "Online" : "Offline"}
              </StatusBadge>
            </div>
          </div>
        </div>

        <details style={{ marginTop: "18px", fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
          <summary style={{ cursor: "pointer", fontWeight: 600, color: "var(--color-primary)" }}>
            Advanced Technical Details (Administrator Only)
          </summary>
          <div style={{ marginTop: "10px", display: "grid", gap: "6px" }}>
            <div><strong>Runtime Version:</strong> {health?.version ?? "—"} · <strong>Mode:</strong> {health?.mode ?? "development"}</div>
            <div><strong>Primary Research Model:</strong> {researchModel?.primary_model_identity ?? "GradientBoostingClassifier (55 trees, published POC)"}</div>
            <div><strong>Bundle Identity:</strong> {researchModel?.bundle_identity ?? "—"} · <strong>Bundle SHA-256:</strong> <code>{researchModel?.bundle_sha256 ?? "—"}</code></div>
            <div><strong>Feature Contract:</strong> {researchModel?.feature_count ?? 23} features · <strong>Target:</strong> <code>{researchModel?.target ?? "simulated_decline_5pct_12m"}</code></div>
            <div><strong>Risk-Band Configuration:</strong> <code>{researchModel?.risk_band_version ?? "demo-bands-v1"}</code></div>
            <div><strong>Last Verified:</strong> {researchModel?.last_verified_at_utc ? new Date(researchModel.last_verified_at_utc).toLocaleString() : "—"}</div>
            <div><strong>Approved Clinical Model Status:</strong> Unavailable (PREDICTION_ENABLED=false; clinical deployment pending independent Judge approval)</div>
          </div>
        </details>
      </div>
    </AppShellLayout>
  );
}
