import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";

export function StaffAboutPage() {
  return (
    <AppShellLayout title="About Chronic Kidney Disease">
      <div className="card" style={{ maxWidth: "860px" }}>
        <div className="card-header">
          <h3 className="card-title">Understanding Chronic Kidney Disease (CKD)</h3>
          <StatusBadge tone="info">Educational Reference</StatusBadge>
        </div>

        <p style={{ marginTop: 0 }}>
          Chronic Kidney Disease (CKD) is a long-term condition characterized by a gradual loss of kidney function over time.
          Because early CKD often has few or no symptoms, structured laboratory monitoring helps clinicians identify changes in kidney filtration and albuminuria.
        </p>

        <div className="grid-two-col" style={{ marginBottom: "16px" }}>
          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>Common Risk Factors</h4>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.92rem", lineHeight: 1.6 }}>
              <li>Diabetes mellitus (elevated blood glucose / HbA1c)</li>
              <li>Hypertension (elevated systolic or diastolic blood pressure)</li>
              <li>Cardiovascular disease or family history of kidney disease</li>
              <li>Older age and prolonged nephrotoxic exposure</li>
            </ul>
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>Key Laboratory Measurements</h4>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.92rem", lineHeight: 1.6 }}>
              <li><strong>Serum Creatinine &amp; eGFR:</strong> Reflects how effectively the kidneys filter waste from blood.</li>
              <li><strong>Urine Albumin-to-Creatinine Ratio (UACR):</strong> Detects albumin leakage in urine, an early marker of kidney damage.</li>
              <li><strong>Electrolytes &amp; Metabolic Markers:</strong> Potassium, sodium, BUN, serum albumin, glucose, and uric acid support longitudinal review.</li>
            </ul>
          </div>
        </div>

        <div className="card" style={{ marginBottom: "16px" }}>
          <h4 style={{ marginTop: 0, color: "var(--color-primary)" }}>Verified Clinical Reference Organizations</h4>
          <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.92rem", lineHeight: 1.7 }}>
            <li>
              <a href="https://kdigo.org/guidelines/ckd-evaluation-and-management/" target="_blank" rel="noreferrer">
                KDIGO — Kidney Disease: Improving Global Outcomes (CKD Guidelines)
              </a>
            </li>
            <li>
              <a href="https://www.niddk.nih.gov/health-information/kidney-disease/chronic-kidney-disease-ckd" target="_blank" rel="noreferrer">
                NIDDK — National Institute of Diabetes and Digestive and Kidney Diseases
              </a>
            </li>
            <li>
              <a href="https://www.kidney.org/kidney-topics/chronic-kidney-disease-ckd" target="_blank" rel="noreferrer">
                National Kidney Foundation (NKF) — CKD Awareness &amp; Education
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
