import { Clock } from "lucide-react";

import { AlertBanner, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";

export function PendingModulePage({
  title,
  description,
  targetPackage = "Package 3",
}: {
  title: string;
  description: string;
  targetPackage?: string;
}) {
  return (
    <AppShellLayout title={title}>
      <div className="card" style={{ maxWidth: "680px" }}>
        <div className="card-header">
          <h3 className="card-title" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <Clock size={18} /> {title}
          </h3>
          <StatusBadge tone="warning">Pending Implementation ({targetPackage})</StatusBadge>
        </div>

        <AlertBanner tone="info">{description}</AlertBanner>

        <p style={{ margin: 0, color: "var(--color-text-muted)", fontSize: "0.92rem" }}>
          This protected navigation shell is reserved for upcoming clinical functionality. No placeholder clinical metrics or fabricated risk scores are displayed.
        </p>
      </div>
    </AppShellLayout>
  );
}
