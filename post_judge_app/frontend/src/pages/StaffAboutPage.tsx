import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";

export function StaffAboutPage() {
  return (
    <AppShellLayout title="About Jatayuu – CKD">
      <div className="card" style={{ maxWidth: "820px" }}>
        <div className="card-header">
          <h3 className="card-title">Jatayuu – CKD Research Prototype (v0.1.0)</h3>
          <StatusBadge tone="info">Synthetic Data Only</StatusBadge>
        </div>

        <p style={{ marginTop: 0 }}>
          Jatayuu – CKD is an independent post-Judge clinical decision-support research application for Chronic Kidney Disease workflows.
          It operates strictly on synthetic data in a local development environment.
        </p>

        <div className="grid-two-col" style={{ marginBottom: "16px" }}>
          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0 }}>Implemented Standalone Modules</h4>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.92rem", lineHeight: 1.6 }}>
              <li>Staff registration, Argon2id authentication &amp; Admin approval</li>
              <li>Synthetic patient registry &amp; longitudinal clinical observations</li>
              <li>Assessment draft, validation &amp; immutable snapshot submission</li>
              <li>Synthetic PDF assessment reporting with SHA-256 verification</li>
              <li>Personal operational worklists (100/200/300 capacity) &amp; descriptive analytics</li>
            </ul>
          </div>
          <div className="card" style={{ marginBottom: 0 }}>
            <h4 style={{ marginTop: 0 }}>Boundary &amp; Model Availability</h4>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "0.92rem", lineHeight: 1.6 }}>
              <li><strong>Prediction Execution:</strong> Disabled (<code>PREDICTION_ENABLED=false</code>)</li>
              <li><strong>Approved Model Status:</strong> Unavailable (<code>HTTP 503</code>)</li>
              <li><strong>Explainability:</strong> Inactive until an approved model is integrated</li>
              <li><strong>Upstream Agent/Judge:</strong> Not active in standalone mode</li>
            </ul>
          </div>
        </div>

        <AlertBanner tone="warning">
          <strong>Research Use Only — Not For Clinical Use:</strong> This system is an academic research prototype using synthetic data. It is not a certified medical device, does not diagnose CKD, and must not be used for clinical decisions.
        </AlertBanner>
      </div>
    </AppShellLayout>
  );
}
