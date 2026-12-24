import { useState, type InputHTMLAttributes, type ReactNode } from "react";
import { AlertCircle, CheckCircle2, Eye, EyeOff, Info, Loader2 } from "lucide-react";

export function Button({
  variant = "primary",
  size = "md",
  children,
  className = "",
  ...props
}: {
  variant?: "primary" | "secondary" | "danger";
  size?: "md" | "sm";
  children: ReactNode;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const sizeClass = size === "sm" ? "btn-sm" : "";
  return (
    <button
      className={`btn btn-${variant} ${sizeClass} ${className}`.trim()}
      {...props}
    >
      {children}
    </button>
  );
}

export function TextField({
  id,
  label,
  error,
  type = "text",
  ...props
}: {
  id: string;
  label: string;
  error?: string;
} & InputHTMLAttributes<HTMLInputElement>) {
  const [showPassword, setShowPassword] = useState(false);
  const isPassword = type === "password";
  const resolvedType = isPassword ? (showPassword ? "text" : "password") : type;

  return (
    <div className="form-field">
      <label className="form-label" htmlFor={id}>
        {label}
      </label>
      <div className="input-wrapper">
        <input
          id={id}
          type={resolvedType}
          className="form-input"
          aria-invalid={Boolean(error)}
          style={isPassword ? { paddingRight: "40px" } : undefined}
          {...props}
        />
        {isPassword && (
          <button
            type="button"
            className="password-toggle"
            aria-label={showPassword ? `Hide ${label}` : `Show ${label}`}
            onClick={() => setShowPassword((prev) => !prev)}
          >
            {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
          </button>
        )}
      </div>
      {error && <span className="field-error">{error}</span>}
    </div>
  );
}

export function StatusBadge({
  tone,
  children,
}: {
  tone: "success" | "warning" | "danger" | "info";
  children: ReactNode;
}) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function AlertBanner({
  tone,
  children,
}: {
  tone: "error" | "success" | "info" | "warning";
  children: ReactNode;
}) {
  const Icon =
    tone === "success" ? CheckCircle2 : tone === "info" ? Info : AlertCircle;
  return (
    <div className={`alert alert-${tone}`} role={tone === "error" ? "alert" : "status"}>
      <Icon size={18} style={{ flexShrink: 0, marginTop: "2px" }} />
      <div>{children}</div>
    </div>
  );
}

export function StateNotice({
  title,
  message,
  loading = false,
  action,
}: {
  title: string;
  message: string;
  loading?: boolean;
  action?: ReactNode;
}) {
  return (
    <div className="card" style={{ textAlign: "center", padding: "36px 24px" }}>
      {loading && (
        <Loader2
          size={28}
          style={{ marginBottom: "10px", color: "var(--color-accent)" }}
        />
      )}
      <h3 style={{ margin: "0 0 6px", color: "var(--color-primary)" }}>{title}</h3>
      <p style={{ margin: "0 0 14px", color: "var(--color-text-muted)" }}>{message}</p>
      {action}
    </div>
  );
}

export function ModalDialog({
  open,
  title,
  children,
  onClose,
  wide = false,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  if (!open) return null;
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label={title}>
      <div className={wide ? "modal-panel modal-panel-wide" : "modal-panel"}>
        <div className="card-header" style={{ marginBottom: "12px" }}>
          <h3 className="card-title">{title}</h3>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onClose}
            aria-label="Close dialog"
          >
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
