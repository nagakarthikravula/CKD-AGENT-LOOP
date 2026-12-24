import { useEffect, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { UserPlus } from "lucide-react";

import {
  AlertBanner,
  Button,
  StateNotice,
  StatusBadge,
} from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, getMySettings, getPatients } from "../services/api";
import type { PatientRecord } from "../types/clinical";
import { formatISTDateTime } from "../utils/datetime";

type PatientStatusFilter = "active" | "inactive" | "review_required" | "incomplete" | "archived" | "all";

export function PatientsPage() {
  const [searchParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<PatientStatusFilter>("active");
  const [pageSize, setPageSize] = useState(20);
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<PatientRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [successMsg] = useState("");

  useEffect(() => {
    let active = true;
    getMySettings()
      .then((s) => {
        if (active && s.default_page_size) setPageSize(s.default_page_size);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    getPatients({
      search: search.trim() || undefined,
      status: statusFilter,
      limit: pageSize,
      offset,
    })
      .then((res) => {
        if (active) {
          setItems(res.items);
          setTotal(res.total);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load patients."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [search, statusFilter, offset, pageSize]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const currentPage = Math.floor(offset / pageSize) + 1;

  if (searchParams.get("register") === "1") {
    return <Navigate to="/staff/patients/new" replace />;
  }

  return (
    <AppShellLayout title="Synthetic Patients">
      <div className="card">
        <div className="toolbar" style={{ justifyContent: "space-between" }}>
          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", alignItems: "center" }}>
            <input
              type="search"
              className="form-input"
              style={{ width: "260px" }}
              placeholder="Search patient code or name..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
              aria-label="Search synthetic patients"
            />
            <select
              className="form-select"
              style={{ width: "190px" }}
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value as PatientStatusFilter);
                setOffset(0);
              }}
              aria-label="Filter patient status"
            >
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
              <option value="review_required">Review Required</option>
              <option value="incomplete">Incomplete Registration</option>
              <option value="archived">Archived</option>
              <option value="all">All</option>
            </select>
          </div>

          <Link to="/staff/patients/new" className="btn btn-primary">
            <UserPlus size={16} /> Register Patient
          </Link>
        </div>

        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        {successMsg && <AlertBanner tone="success">{successMsg}</AlertBanner>}

        {loading ? (
          <StateNotice loading title="Loading patients" message="Retrieving synthetic patient directory..." />
        ) : items.length === 0 ? (
          <StateNotice
            title="No synthetic patients found"
            message="No patient records match your current search or filter."
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Patient Code</th>
                    <th>Display Name</th>
                    <th>Age / Sex</th>
                    <th>Operational Status</th>
                    <th>Last Activity (IST)</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => {
                    const opStatus = p.operational_status ?? (p.is_active ? "ACTIVE" : "ARCHIVED");
                    return (
                      <tr key={p.id}>
                        <td><strong>{p.patient_code}</strong></td>
                        <td>{p.display_name}</td>
                        <td>
                          {p.synthetic_age_years ?? "—"} / {p.synthetic_sex ?? "—"}
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                            <StatusBadge
                              tone={
                                opStatus === "ACTIVE"
                                  ? "success"
                                  : opStatus === "INACTIVE"
                                  ? "warning"
                                  : "info"
                              }
                            >
                              {opStatus === "ACTIVE"
                                ? "Active"
                                : opStatus === "INACTIVE"
                                ? "Inactive"
                                : "Archived"}
                            </StatusBadge>
                            {p.inactivity_review_required && (
                              <StatusBadge tone="warning">Review required</StatusBadge>
                            )}
                            {p.registration_status === "INCOMPLETE" && (
                              <StatusBadge tone="info">Incomplete</StatusBadge>
                            )}
                          </div>
                        </td>
                        <td style={{ fontSize: "0.84rem" }}>
                          {p.last_meaningful_activity_at
                            ? formatISTDateTime(p.last_meaningful_activity_at)
                            : "—"}
                          {p.days_since_last_activity !== null &&
                            p.days_since_last_activity !== undefined && (
                              <div className="muted-text" style={{ fontSize: "0.78rem" }}>
                                {p.days_since_last_activity}d ago
                              </div>
                            )}
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                            <Link to={`/staff/patients/${p.id}`} className="btn btn-secondary btn-sm">
                              View Profile
                            </Link>
                            {p.registration_status === "INCOMPLETE" && opStatus !== "ARCHIVED" && (
                              <Link
                                to={`/staff/patients/new?resume=${p.id}`}
                                className="btn btn-primary btn-sm"
                              >
                                Resume
                              </Link>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="toolbar" style={{ marginTop: "14px", marginBottom: 0, justifyContent: "space-between" }}>
              <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
                Showing {items.length} of {total} synthetic patients (Page {currentPage} of {totalPages})
              </span>
              <div style={{ display: "flex", gap: "8px" }}>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - pageSize))}
                >
                  Previous
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset + pageSize >= total}
                  onClick={() => setOffset(offset + pageSize)}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </div>
    </AppShellLayout>
  );
}
