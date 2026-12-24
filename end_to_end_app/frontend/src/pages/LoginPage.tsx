import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { AlertBanner, Button, TextField } from "../components/ui/Primitives";
import { useAuth } from "../context/AuthContext";
import { AuthLayout } from "../layouts/AuthLayout";
import { ApiClientError } from "../services/api";

export function LoginPage() {
  const { user, loginAction } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (user) {
    return (
      <Navigate
        to={user.role === "ADMIN" ? "/admin/dashboard" : "/staff/dashboard"}
        replace
      />
    );
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (!password) {
      setError("Please enter your password.");
      return;
    }

    setSubmitting(true);
    try {
      const authenticated = await loginAction({
        email: trimmedEmail,
        password,
      });
      navigate(
        authenticated.role === "ADMIN" ? "/admin/dashboard" : "/staff/dashboard",
        { replace: true }
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(err.message);
      } else {
        setError("Unable to sign in. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout>
      <h2 style={{ margin: "0 0 16px", textAlign: "center", color: "var(--color-primary)" }}>
        Sign In
      </h2>

      {error && <AlertBanner tone="error">{error}</AlertBanner>}

      <form onSubmit={(e) => void handleSubmit(e)} noValidate>
        <TextField
          id="login-email"
          label="Email Address"
          type="email"
          autoComplete="email"
          placeholder="name@hospital.org"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          disabled={submitting}
        />

        <TextField
          id="login-password"
          label="Password"
          type="password"
          autoComplete="current-password"
          placeholder="Enter your password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          disabled={submitting}
        />

        <Button
          type="submit"
          disabled={submitting}
          style={{ width: "100%", marginTop: "6px" }}
        >
          {submitting ? "Signing In..." : "Sign In"}
        </Button>
      </form>

      <p style={{ marginTop: "18px", textAlign: "center", fontSize: "0.9rem", color: "var(--color-text-muted)" }}>
        Need clinical staff access?{" "}
        <Link to="/register" style={{ fontWeight: 600 }}>
          Register as Staff
        </Link>
      </p>
    </AuthLayout>
  );
}
