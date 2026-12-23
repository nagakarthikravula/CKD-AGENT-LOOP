import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { AlertBanner, Button, TextField } from "../components/ui/Primitives";
import { AuthLayout } from "../layouts/AuthLayout";
import { ApiClientError, registerStaff } from "../services/api";

export function RegisterPage() {
  const navigate = useNavigate();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");

    if (fullName.trim().length < 2) {
      setError("Full name must be at least 2 characters.");
      return;
    }
    if (!email.trim().includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (password.length < 8 || password.length > 128) {
      setError("Password must be between 8 and 128 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const response = await registerStaff({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        confirm_password: confirmPassword,
      });
      navigate("/registration-status", {
        replace: true,
        state: {
          email: response.email,
          displayName: response.display_name,
          message: response.message,
        },
      });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(err.message);
      } else {
        setError("Unable to submit registration request.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout subtitle="Create Staff Account">
      <h2 style={{ margin: "0 0 12px", textAlign: "center", color: "var(--color-primary)" }}>
        Request Clinical Staff Access
      </h2>

      <AlertBanner tone="info">
        New accounts are created with <strong>Clinical Staff</strong> role and require administrator approval before sign-in.
      </AlertBanner>

      {error && <AlertBanner tone="error">{error}</AlertBanner>}

      <form onSubmit={(e) => void handleSubmit(e)} noValidate>
        <TextField
          id="register-name"
          label="Full Name"
          placeholder="Dr. Priya Nair"
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          disabled={submitting}
        />

        <TextField
          id="register-email"
          label="Official Email Address"
          type="email"
          autoComplete="email"
          placeholder="name@hospital.org"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          disabled={submitting}
        />

        <TextField
          id="register-password"
          label="Password"
          type="password"
          autoComplete="new-password"
          placeholder="Minimum 8 characters"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          disabled={submitting}
        />

        <TextField
          id="register-confirm-password"
          label="Confirm Password"
          type="password"
          autoComplete="new-password"
          placeholder="Re-enter your password"
          value={confirmPassword}
          onChange={(e) => setConfirmPassword(e.target.value)}
          disabled={submitting}
        />

        <Button
          type="submit"
          disabled={submitting}
          style={{ width: "100%", marginTop: "6px" }}
        >
          {submitting ? "Submitting Request..." : "Register (Request Access)"}
        </Button>
      </form>

      <p style={{ marginTop: "18px", textAlign: "center", fontSize: "0.9rem", color: "var(--color-text-muted)" }}>
        Already have an approved account?{" "}
        <Link to="/login" style={{ fontWeight: 600 }}>
          Sign In
        </Link>
      </p>
    </AuthLayout>
  );
}
