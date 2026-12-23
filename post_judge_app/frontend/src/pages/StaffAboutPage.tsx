import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";

export function StaffAboutPage() {
  return (
    <AppShellLayout title="About Jatayuu – CKD">
      <div className="card" style={{ maxWidth: "760px" }}>
        <div className="card-header">
          <h3 className="card-title">Jatayuu – CKD Research Prototype</h3>
          <StatusBadge tone="info">Synthetic Data Only</StatusBadge>
        </div>

        <p style={{ marginTop: 0 }}>
          Jatayuu – CKD is an independent post-Judge clinical decision-support research application for Chronic Kidney Disease workflows.
        </p>

        <AlertBanner tone="warning">
          <strong>Research Use Only:</strong> This system is a proof-of-concept developed for academic and research purposes using synthetic data. It is not a medical device and must not be used for clinical diagnosis or treatment decisions.
        </AlertBanner>
      </div>
    </AppShellLayout>
  );
}
