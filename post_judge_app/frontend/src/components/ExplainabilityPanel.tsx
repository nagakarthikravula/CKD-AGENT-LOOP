import { ShieldOff } from "lucide-react";

import { AlertBanner, StatusBadge } from "./ui/Primitives";
import type { ExplanationAvailabilityResponse } from "../types/clinical";

export function ExplainabilityPanel({
  explanations,
}: {
  explanations: ExplanationAvailabilityResponse;
}) {
  return (
    <section
      className="card"
      style={{ marginTop: "20px" }}
      aria-label="Prediction and Model Explainability Status"
    >
      <div className="card-header">
        <h3 className="card-title" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <ShieldOff size={18} /> Prediction & Model Explainability
        </h3>
        <StatusBadge tone="warning">{explanations.reason_code}</StatusBadge>
      </div>

      <AlertBanner tone="warning">{explanations.message}</AlertBanner>

      <div className="stats-grid" style={{ marginBottom: 0 }}>
        <div className="card" style={{ background: "var(--color-bg)" }}>
          <div className="stat-label">Predicted Outcome</div>
          <div style={{ fontWeight: 600, marginTop: "4px" }}>
            Unavailable (prediction not executed)
          </div>
        </div>

        <div className="card" style={{ background: "var(--color-bg)" }}>
          <div className="stat-label">Feature Contributions</div>
          <div style={{ fontWeight: 600, marginTop: "4px" }}>
            Unavailable (no SHAP values generated)
          </div>
        </div>

        <div className="card" style={{ background: "var(--color-bg)" }}>
          <div className="stat-label">Model Version & Method</div>
          <div style={{ fontWeight: 600, marginTop: "4px" }}>
            No approved model available
          </div>
        </div>
      </div>
    </section>
  );
}
