import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { AlertBanner, Button, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, getOperationalAnalytics } from "../services/api";
import type { OperationalAnalyticsResponse } from "../types/clinical";

export function AnalyticsPage() {
  const [range, setRange] = useState<"7d" | "30d" | "90d" | "all">("30d");
  const [data, setData] = useState<OperationalAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await getOperationalAnalytics({ range });
      setData(res);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to load operational analytics."
      );
    } finally {
      setLoading(false);
    }
  }, [range]);

  useEffect(() => {
    let active = true;
    getOperationalAnalytics({ range })
      .then((res) => {
        if (active) {
          setData(res);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError
              ? err.message
              : "Unable to load operational analytics."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [range]);

  const assessmentBreakdown = data
    ? [
        { status: "Draft", count: data.assessments.draft },
        { status: "Validated", count: data.assessments.validated },
        { status: "Submitted", count: data.assessments.submitted_awaiting_model },
        { status: "Cancelled", count: data.assessments.cancelled },
      ]
    : [];

  return (
    <AppShellLayout title="Operational Analytics">
      <AlertBanner tone="info">
        <strong>Descriptive Operational Analytics Only:</strong> Figures reflect synthetic records stored in the application database. No CKD risk distribution, diagnostic staging, or ML model performance metrics are computed.
      </AlertBanner>

      <div
        className="card"
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "12px",
        }}
      >
        <div>
          <strong>Reporting Window:</strong>{" "}
          <span className="muted-text">
            {range === "all" ? "All recorded synthetic activity" : `Last ${range}`}
          </span>
        </div>
        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
          <label htmlFor="analytics-range-select" style={{ fontWeight: 600 }}>
            Range:
          </label>
          <select
            id="analytics-range-select"
            aria-label="Analytics date range"
            className="form-select"
            style={{ width: "auto" }}
            value={range}
            onChange={(e) =>
              setRange(e.target.value as "7d" | "30d" | "90d" | "all")
            }
          >
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
            <option value="90d">Last 90 days</option>
            <option value="all">All time</option>
          </select>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void loadAnalytics()}
            disabled={loading}
          >
            Refresh
          </Button>
        </div>
      </div>

      {error && <AlertBanner tone="error">{error}</AlertBanner>}

      {loading ? (
        <div className="card">
          <p className="muted-text">Loading operational analytics...</p>
        </div>
      ) : data ? (
        <>
          <div className="stats-grid">
            <div className="card stat-card">
              <div>
                <div className="stat-label">Synthetic Patients</div>
                <div className="stat-value">{data.patients.total}</div>
                <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                  {data.patients.active} active / {data.patients.archived} archived
                </div>
              </div>
            </div>
            <div className="card stat-card">
              <div>
                <div className="stat-label">Observations Recorded</div>
                <div className="stat-value">{data.observations.total}</div>
                <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                  {data.observations.recorded_count} numeric / {data.observations.missing_count} missing
                </div>
              </div>
            </div>
            <div className="card stat-card">
              <div>
                <div className="stat-label">Assessments</div>
                <div className="stat-value">{data.assessments.total}</div>
                <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                  {data.assessments.submitted_awaiting_model} submitted awaiting model
                </div>
              </div>
            </div>
            <div className="card stat-card">
              <div>
                <div className="stat-label">PDF Reports</div>
                <div className="stat-value">{data.reports.total_report_versions}</div>
                <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                  Across {data.reports.distinct_assessments_reported} distinct assessments
                </div>
              </div>
            </div>
            <div className="card stat-card">
              <div>
                <div className="stat-label">Personal Worklist</div>
                <div className="stat-value">
                  {data.worklist.occupied} / {data.worklist.capacity}
                </div>
                <div className="muted-text" style={{ fontSize: "0.82rem" }}>
                  {data.worklist.utilization_percent}% utilization
                </div>
              </div>
            </div>
          </div>

          <div className="grid-two-col">
            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Assessment Workflow Distribution</h3>
                <StatusBadge tone="info">Operational Counts</StatusBadge>
              </div>
              <div style={{ width: "100%", height: 240 }}>
                <ResponsiveContainer>
                  <BarChart data={assessmentBreakdown}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="status" />
                    <YAxis allowDecimals={false} />
                    <Tooltip />
                    <Legend />
                    <Bar dataKey="count" name="Assessments" fill="#0f4d3a" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>

            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Observation Activity Trend</h3>
                <StatusBadge tone="info">Count by Date (UTC)</StatusBadge>
              </div>
              {data.observations.trend.length === 0 ? (
                <p className="muted-text">No observations recorded in this window.</p>
              ) : (
                <div style={{ width: "100%", height: 240 }}>
                  <ResponsiveContainer>
                    <LineChart data={data.observations.trend}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="date" />
                      <YAxis allowDecimals={false} />
                      <Tooltip />
                      <Legend />
                      <Line
                        type="monotone"
                        dataKey="count"
                        name="Observations"
                        stroke="#2f7d62"
                        strokeWidth={2}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>
          </div>

          <section className="card">
            <div className="card-header">
              <h3 className="card-title">Research Scope &amp; Operational Notes</h3>
              <StatusBadge tone="info">Research Prototype</StatusBadge>
            </div>
            <p className="muted-text" style={{ margin: 0 }}>
              {data.notice}
            </p>
          </section>
        </>
      ) : null}
    </AppShellLayout>
  );
}
