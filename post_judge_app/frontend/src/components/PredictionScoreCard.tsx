import { AlertBanner, StatusBadge } from "./ui/Primitives";
import type { ResearchPredictionResultResponse } from "../types/clinical";

function riskTone(code: ResearchPredictionResultResponse["risk_band_code"]): "success" | "warning" | "danger" {
  if (code === "LOW") return "success";
  if (code === "MODERATE") return "warning";
  return "danger";
}

function riskBarColor(code: ResearchPredictionResultResponse["risk_band_code"]): string {
  if (code === "LOW") return "#15803d";
  if (code === "MODERATE") return "#b45309";
  return "#b91c1c";
}

export function PredictionScoreCard({
  prediction,
}: {
  prediction: ResearchPredictionResultResponse;
}) {
  const pct = Math.max(0, Math.min(100, prediction.prediction_score_percent));
  const tone = riskTone(prediction.risk_band_code);
  const barColor = riskBarColor(prediction.risk_band_code);

  return (
    <section
      className="card"
      aria-label="Kidney Function Decline Prediction"
      style={{ background: "#ffffff", border: "1px solid var(--color-border)", textAlign: "left" }}
    >
      <div className="card-header" style={{ flexWrap: "wrap", gap: "8px" }}>
        <div>
          <h3 className="card-title">Kidney Function Decline Prediction</h3>
          <span className="muted-text" style={{ fontSize: "0.84rem" }}>
            Estimated probability of a 5% eGFR decline over {prediction.horizon_months} months
          </span>
        </div>
        <StatusBadge tone={tone}>{prediction.risk_category}</StatusBadge>
      </div>

      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: "12px",
          marginBottom: "12px",
        }}
      >
        <div>
          <div
            data-testid="prediction-score-percent"
            style={{
              fontSize: "2.2rem",
              fontWeight: 700,
              lineHeight: 1.1,
              color: barColor,
            }}
          >
            {pct.toFixed(2)}%
          </div>
          <div className="muted-text" style={{ fontSize: "0.84rem", marginTop: "4px" }}>
            Prediction horizon: <strong>{prediction.horizon_months} months</strong> · Result status:{" "}
            <strong>Saved successfully</strong>
          </div>
        </div>
        <div style={{ fontSize: "0.84rem", color: "var(--color-text-muted)" }}>
          <div>
            <strong>Assessment Date:</strong>{" "}
            {new Date(prediction.assessment_cutoff_at).toLocaleString()}
          </div>
          <div>
            <strong>Result Date:</strong>{" "}
            {new Date(prediction.predicted_at_utc).toLocaleString()}
          </div>
        </div>
      </div>

      {/* Accessible horizontal probability scale */}
      <div style={{ marginBottom: "14px" }}>
        <div
          role="progressbar"
          aria-valuenow={Number(pct.toFixed(2))}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={`Predicted probability ${pct.toFixed(2)} percent (${prediction.risk_category})`}
          style={{
            position: "relative",
            height: "14px",
            borderRadius: "999px",
            background: "linear-gradient(90deg, #dcfce7 0%, #dcfce7 30%, #fef3c7 30%, #fef3c7 70%, #fee2e2 70%, #fee2e2 100%)",
            border: "1px solid var(--color-border)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${pct}%`,
              height: "100%",
              background: barColor,
              transition: "width 0.25s ease",
            }}
          />
        </div>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            fontSize: "0.75rem",
            color: "var(--color-text-muted)",
            marginTop: "4px",
          }}
        >
          <span>0% (Low Risk &lt; 30%)</span>
          <span>30% – 70% (Moderate Risk)</span>
          <span>100% (High Risk &ge; 70%)</span>
        </div>
      </div>

      <AlertBanner tone="warning">
        <strong>
          SYNTHETIC RESEARCH INFERENCE ONLY · NOT JUDGE-APPROVED · NOT CLINICALLY VALIDATED · NOT INTENDED FOR DIAGNOSIS OR TREATMENT
        </strong>
        <br />
        Demonstration risk categories are for synthetic research only and are not a CKD diagnosis, CKD stage, or clinical risk threshold.
      </AlertBanner>
    </section>
  );
}
