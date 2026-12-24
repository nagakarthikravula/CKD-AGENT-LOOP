import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";

export function StaffAboutPage() {
  return (
    <AppShellLayout title="About Chronic Kidney Disease">
      <div className="card" style={{ maxWidth: "960px", width: "100%", margin: "0 auto" }}>
        <div className="card-header" style={{ flexWrap: "wrap", gap: "10px" }}>
          <h3 className="card-title">Understanding Chronic Kidney Disease (CKD)</h3>
          <StatusBadge tone="info">Clinical Education</StatusBadge>
        </div>

        <p style={{ marginTop: 0, lineHeight: 1.65, maxWidth: "74ch" }}>
          Chronic Kidney Disease (CKD) is defined by KDIGO guidelines as abnormalities of kidney
          structure or function, present for at least <strong>three months</strong>, with implications for health.
          Because early-stage CKD frequently presents without noticeable symptoms, structured laboratory
          monitoring helps clinical teams follow changes in filtration and albuminuria over time.
        </p>

        <div className="grid-two-col" style={{ marginBottom: "16px", gap: "16px" }}>
          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>Common Risk Factors</h4>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.93rem", lineHeight: 1.65 }}>
              <li>Diabetes mellitus (elevated blood glucose and HbA1c)</li>
              <li>Hypertension (elevated systolic or diastolic blood pressure)</li>
              <li>Cardiovascular disease or family history of kidney disease</li>
              <li>Older age and prolonged exposure to nephrotoxic medications</li>
            </ul>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>
              Kidney Function &amp; Urine Albumin Measurements
            </h4>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.93rem", lineHeight: 1.65 }}>
              <li>
                <strong>Serum Creatinine &amp; eGFR:</strong> Reflect how effectively the kidneys filter waste from the blood.
              </li>
              <li>
                <strong>Urine Albumin-to-Creatinine Ratio (UACR):</strong> Detects albumin leakage in urine, an early marker of kidney damage.
              </li>
              <li>
                <strong>Electrolytes &amp; Metabolic Markers:</strong> Potassium, sodium, BUN, serum albumin, glucose, and uric acid support longitudinal review.
              </li>
            </ul>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>Importance of Regular Monitoring</h4>
            <p style={{ margin: 0, fontSize: "0.93rem", lineHeight: 1.65 }}>
              Consistent follow-up measurements allow clinical staff to track trends across visits,
              identify gaps in monitoring, and keep patient records up to date for physician review.
            </p>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>General Kidney Health Awareness</h4>
            <p style={{ margin: 0, fontSize: "0.93rem", lineHeight: 1.65 }}>
              General kidney health education emphasizes blood pressure awareness, glycemic control,
              medication reconciliation, and timely follow-up with qualified healthcare professionals.
            </p>
          </div>
        </div>

        <div className="card" style={{ marginBottom: "16px" }}>
          <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>Reliable Educational References</h4>
          <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.93rem", lineHeight: 1.75 }}>
            <li>
              <a href="https://kdigo.org/guidelines/ckd-evaluation-and-management/" target="_blank" rel="noreferrer">
                KDIGO — Kidney Disease: Improving Global Outcomes (CKD Evaluation &amp; Management)
              </a>
            </li>
            <li>
              <a href="https://www.niddk.nih.gov/health-information/kidney-disease/chronic-kidney-disease-ckd" target="_blank" rel="noreferrer">
                NIDDK — National Institute of Diabetes and Digestive and Kidney Diseases (CKD Overview)
              </a>
            </li>
            <li>
              <a href="https://www.kidney.org/kidney-topics/chronic-kidney-disease-ckd" target="_blank" rel="noreferrer">
                National Kidney Foundation (NKF) — Chronic Kidney Disease Information
              </a>
            </li>
          </ul>
        </div>

        <AlertBanner tone="warning">
          <strong>Synthetic Research Prototype — Not For Clinical Use:</strong> Jatayuu – CKD operates solely on synthetic data for research and educational workflows. It is not a medical device and must not be used for clinical diagnosis or patient treatment decisions.
        </AlertBanner>
      </div>
    </AppShellLayout>
  );
}
