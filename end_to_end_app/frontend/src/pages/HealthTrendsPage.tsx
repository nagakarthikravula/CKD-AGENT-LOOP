import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { AlertBanner, StateNotice, StatusBadge } from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  getObservationCatalog,
  getPatientTrends,
  getPatients,
} from "../services/api";
import type {
  ObservationCatalogItem,
  PatientRecord,
  PatientTrendsResponse,
} from "../types/clinical";

export function HealthTrendsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [patients, setPatients] = useState<PatientRecord[]>([]);
  const [catalog, setCatalog] = useState<ObservationCatalogItem[]>([]);
  const [patientId, setPatientId] = useState(searchParams.get("patientId") ?? "");
  const [obsType, setObsType] = useState("serum_creatinine");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [trends, setTrends] = useState<PatientTrendsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([getPatients({ status: "all", limit: 100 }), getObservationCatalog()])
      .then(([pRes, cat]) => {
        if (active) {
          setPatients(pRes.items);
          setCatalog(cat);
          if (!patientId && pRes.items.length > 0) {
            setPatientId(pRes.items[0].id);
          }
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load patient list."
          );
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [patientId]);

  useEffect(() => {
    if (!patientId) return;
    let active = true;
    getPatientTrends(patientId, {
      observation_type: obsType,
      date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
      date_to: dateTo ? new Date(dateTo).toISOString() : undefined,
    })
      .then((res) => {
        if (active) {
          setTrends(res);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load health trends."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [patientId, obsType, dateFrom, dateTo]);

  const series = trends?.series[0] ?? null;
  const nonMissingPoints =
    series?.points.filter((pt) => !pt.is_missing && pt.numeric_value !== null) ?? [];
  const firstRecorded = nonMissingPoints.length > 0 ? nonMissingPoints[0] : null;
  const latestRecorded =
    nonMissingPoints.length > 0 ? nonMissingPoints[nonMissingPoints.length - 1] : null;
  const observedChange =
    firstRecorded &&
    latestRecorded &&
    nonMissingPoints.length >= 2 &&
    firstRecorded.numeric_value !== null &&
    latestRecorded.numeric_value !== null
      ? Number((latestRecorded.numeric_value - firstRecorded.numeric_value).toFixed(3))
      : null;

  const chartData =
    series?.points.map((pt) => ({
      dateLabel: new Date(pt.observed_at).toLocaleDateString(),
      observedAtFull: new Date(pt.observed_at).toLocaleString(),
      value: pt.is_missing ? null : pt.numeric_value,
      isMissing: pt.is_missing,
    })) ?? [];

  return (
    <AppShellLayout title="Longitudinal Health Trends">
      <div className="card" style={{ marginBottom: "20px" }}>
        <div className="toolbar" style={{ marginBottom: 0 }}>
          <div>
            <label className="form-label" htmlFor="trend-patient">
              Patient
            </label>
            <select
              id="trend-patient"
              className="form-select"
              style={{ width: "240px" }}
              value={patientId}
              onChange={(e) => {
                setPatientId(e.target.value);
                setSearchParams({ patientId: e.target.value }, { replace: true });
              }}
            >
              {patients.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.patient_code} — {p.display_name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="form-label" htmlFor="trend-param">
              Parameter
            </label>
            <select
              id="trend-param"
              className="form-select"
              style={{ width: "240px" }}
              value={obsType}
              onChange={(e) => setObsType(e.target.value)}
            >
              {catalog.map((c) => (
                <option key={c.observation_type} value={c.observation_type}>
                  {c.label} ({c.unit})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="form-label" htmlFor="trend-from">
              From
            </label>
            <input
              id="trend-from"
              type="date"
              className="form-input"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
            />
          </div>

          <div>
            <label className="form-label" htmlFor="trend-to">
              To
            </label>
            <input
              id="trend-to"
              type="date"
              className="form-input"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
            />
          </div>
        </div>
      </div>

      {error && <AlertBanner tone="error">{error}</AlertBanner>}

      {loading ? (
        <StateNotice loading title="Loading trends" message="Preparing longitudinal measurements..." />
      ) : !series || series.points.length === 0 ? (
        <StateNotice
          title="No recorded measurements"
          message="No observations match the selected patient, parameter, and date range."
          action={
            patientId ? (
              <Link to={`/staff/patients/${patientId}`} className="btn btn-primary btn-sm">
                Record Clinical Observations
              </Link>
            ) : undefined
          }
        />
      ) : (
        <div className="stack" style={{ gap: "16px" }}>
          {nonMissingPoints.length === 1 && (
            <AlertBanner tone="info">
              Only one recorded measurement is available for this parameter. A longitudinal trend has not yet been established.
            </AlertBanner>
          )}

          <div className="grid-two-col">
            <section className="card">
              <div className="card-header" style={{ flexWrap: "wrap", gap: "8px" }}>
                <h3 className="card-title">
                  {series.label} ({series.unit})
                </h3>
                <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
                  Latest:{" "}
                  <strong>
                    {series.latest_value !== null
                      ? `${series.latest_value} ${series.unit}`
                      : "None"}
                  </strong>
                </span>
              </div>

              {nonMissingPoints.length > 0 && (
                <div
                  className="form-grid-equal"
                  style={{ marginBottom: "14px", fontSize: "0.86rem", color: "var(--color-text-muted)" }}
                >
                  <div>
                    <strong>Measurements:</strong> {nonMissingPoints.length}
                  </div>
                  <div>
                    <strong>First Recorded:</strong>{" "}
                    {firstRecorded ? `${firstRecorded.numeric_value} ${series.unit}` : "—"}
                  </div>
                  <div>
                    <strong>Latest Date:</strong>{" "}
                    {latestRecorded
                      ? new Date(latestRecorded.observed_at).toLocaleDateString()
                      : "—"}
                  </div>
                  <div>
                    <strong>Observed Change:</strong>{" "}
                    {observedChange !== null
                      ? `${observedChange > 0 ? "+" : ""}${observedChange} ${series.unit}`
                      : "Requires >= 2 measurements"}
                  </div>
                </div>
              )}

              <div style={{ width: "100%", height: "300px" }} aria-label={`${series.label} longitudinal chart`}>
                <ResponsiveContainer>
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#d9e6dd" />
                    <XAxis dataKey="dateLabel" stroke="#4e6b5d" fontSize={12} />
                    <YAxis stroke="#4e6b5d" fontSize={12} />
                    <Tooltip />
                    <Line
                      type="monotone"
                      dataKey="value"
                      name={`${series.label} (${series.unit})`}
                      stroke="#2f7d62"
                      strokeWidth={2.5}
                      connectNulls={false}
                      dot={{ r: 4, fill: "#0f4d3a" }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <p style={{ margin: "10px 0 0", fontSize: "0.8rem", color: "var(--color-text-muted)" }}>
                Descriptive plot of actual recorded measurements only. Missing measurements are left unplotted rather than interpolated or replaced with zero.
              </p>
            </section>

            <section className="card">
              <div className="card-header">
                <h3 className="card-title">Measurement History</h3>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Observed At</th>
                      <th>Value ({series.unit})</th>
                    </tr>
                  </thead>
                  <tbody>
                    {series.points.map((pt) => (
                      <tr key={pt.observation_id}>
                        <td>{new Date(pt.observed_at).toLocaleString()}</td>
                        <td>
                          {pt.is_missing ? (
                            <StatusBadge tone="warning">Missing</StatusBadge>
                          ) : (
                            <>
                              {pt.numeric_value}
                              {pt.original_unit &&
                                pt.original_unit !== series.unit &&
                                pt.original_value !== null &&
                                pt.original_value !== undefined && (
                                  <span style={{ marginLeft: "6px", fontSize: "0.78rem", color: "var(--color-text-muted)" }}>
                                    (Entered: {pt.original_value} {pt.original_unit})
                                  </span>
                                )}
                            </>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </div>
      )}
    </AppShellLayout>
  );
}
