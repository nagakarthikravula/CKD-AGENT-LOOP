import type { ReactNode } from "react";

import { BrandLogo } from "../components/BrandLogo";

export function AuthLayout({
  subtitle = "Clinical Decision-Support System for Chronic Kidney Disease",
  children,
}: {
  subtitle?: string;
  children: ReactNode;
}) {
  return (
    <div className="auth-page">
      <main className="auth-card">
        <header className="auth-brand">
          <BrandLogo size={52} />
          <h1>Jatayuu – CKD</h1>
          <p>{subtitle}</p>
        </header>
        {children}
      </main>
      <footer className="auth-footer-note">
        Synthetic-data research prototype. Not clinically validated. Not for clinical use. Model predictions remain disabled.
      </footer>
    </div>
  );
}
