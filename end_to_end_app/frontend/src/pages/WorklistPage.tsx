import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Plus, RefreshCw, Search, Trash2 } from "lucide-react";

import {
  AlertBanner,
  Button,
  StatusBadge,
} from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import {
  ApiClientError,
  addWorklistItem,
  getPatients,
  listWorklistItems,
  removeWorklistItem,
  updateWorklistCapacity,
  updateWorklistItem,
} from "../services/api";
import {
  formatWorkflowStatus,
  type PatientRecord,
  type WorklistCapacity,
  type WorklistItem,
  type WorklistReviewStatus,
} from "../types/clinical";

const STATUS_LABELS: Record<WorklistReviewStatus, string> = {
  QUEUED: "Pending Review",
  IN_REVIEW: "In Progress",
  REVIEWED: "Reviewed",
  DEFERRED: "Deferred",
};

const STATUS_TONE: Record<
  WorklistReviewStatus,
  "info" | "warning" | "success" | "danger"
> = {
  QUEUED: "info",
  IN_REVIEW: "warning",
  REVIEWED: "success",
  DEFERRED: "danger",
};

export function WorklistPage() {
  const [items, setItems] = useState<WorklistItem[]>([]);
  const [total, setTotal] = useState(0);
  const [capacity, setCapacity] = useState<WorklistCapacity>({
    capacity: 100,
    occupied: 0,
    remaining: 100,
    utilization_percent: 0,
    allowed_capacities: [100, 200, 300],
  });

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [sortBy, setSortBy] = useState<
    "created_at" | "updated_at" | "patient_code" | "review_status"
  >("created_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [offset, setOffset] = useState(0);
  const limit = 20;

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [savingCap, setSavingCap] = useState(false);

  const [showAdd, setShowAdd] = useState(false);
  const [patientSearch, setPatientSearch] = useState("");
  const [patients, setPatients] = useState<PatientRecord[]>([]);
  const [loadingPatients, setLoadingPatients] = useState(false);
  const [selectedPatientId, setSelectedPatientId] = useState("");
  const [addNotes, setAddNotes] = useState("");
  const [adding, setAdding] = useState(false);

  const [removeTarget, setRemoveTarget] = useState<WorklistItem | null>(null);
  const [removing, setRemoving] = useState(false);

  const loadWorklist = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await listWorklistItems({
        search: search.trim() || undefined,
        status: statusFilter || undefined,
        sort_by: sortBy,
        sort_dir: sortDir,
        limit,
        offset,
      });
      setItems(res.items);
      setTotal(res.total);
      setCapacity(res.capacity);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to load worklist."
      );
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, sortBy, sortDir, offset]);

  useEffect(() => {
    let active = true;
    listWorklistItems({
      search: search.trim() || undefined,
      status: statusFilter || undefined,
      sort_by: sortBy,
      sort_dir: sortDir,
      limit,
      offset,
    })
      .then((res) => {
        if (active) {
          setItems(res.items);
          setTotal(res.total);
          setCapacity(res.capacity);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof ApiClientError
              ? err.message
              : "Unable to load worklist."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [search, statusFilter, sortBy, sortDir, offset]);

  useEffect(() => {
    if (!showAdd) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setLoadingPatients(true);
      getPatients({
        status: "active",
        search: patientSearch.trim() || undefined,
        limit: 50,
      })
        .then((res) => {
          if (!active) return;
          setPatients(res.items);
          setSelectedPatientId((prev) =>
            res.items.some((p) => p.id === prev) ? prev : (res.items[0]?.id ?? "")
          );
        })
        .catch((err) => {
          if (active) {
            setError(
              err instanceof ApiClientError
                ? err.message
                : "Unable to load active patients."
            );
          }
        })
        .finally(() => {
          if (active) setLoadingPatients(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [showAdd, patientSearch]);

  function openAddModal() {
    setPatientSearch("");
    setShowAdd(true);
    setError("");
  }

  async function handleAddSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selectedPatientId) return;
    setAdding(true);
    setError("");
    setNotice("");
    try {
      const added = await addWorklistItem({
        patient_id: selectedPatientId,
        notes: addNotes.trim() || null,
      });
      setNotice(`Added ${added.patient_code} to your operational worklist.`);
      setAddNotes("");
      setShowAdd(false);
      await loadWorklist();
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to add patient to worklist."
      );
    } finally {
      setAdding(false);
    }
  }

  async function handleCapacityChange(newCap: number) {
    if (newCap === capacity.capacity) return;
    setSavingCap(true);
    setError("");
    setNotice("");
    try {
      const updated = await updateWorklistCapacity(newCap);
      setCapacity(updated);
      setNotice(`Worklist capacity updated to ${updated.capacity} active slots.`);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to update worklist capacity."
      );
    } finally {
      setSavingCap(false);
    }
  }

  async function handleStatusUpdate(
    item: WorklistItem,
    nextStatus: WorklistReviewStatus
  ) {
    setError("");
    setNotice("");
    try {
      await updateWorklistItem(item.id, { review_status: nextStatus });
      setNotice(
        `Updated ${item.patient_code} operational status to ${STATUS_LABELS[nextStatus]}.`
      );
      await loadWorklist();
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to update worklist item."
      );
    }
  }

  async function confirmRemove() {
    if (!removeTarget) return;
    setRemoving(true);
    setError("");
    setNotice("");
    try {
      await removeWorklistItem(removeTarget.id);
      setNotice(
        `Removed ${removeTarget.patient_code} from worklist. Patient records remain preserved.`
      );
      setRemoveTarget(null);
      await loadWorklist();
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to remove worklist item."
      );
    } finally {
      setRemoving(false);
    }
  }

  return (
    <AppShellLayout title="Operational Worklist">
      <AlertBanner tone="info">
        <strong>Operational Queue Only:</strong> Worklist ordering and capacity (100 / 200 / 300) manage manual review slots for synthetic patients. They do not represent clinical risk ranking or automated CKD triage.
      </AlertBanner>

      {error && <AlertBanner tone="error">{error}</AlertBanner>}
      {notice && <AlertBanner tone="success">{notice}</AlertBanner>}

      {capacity.remaining === 0 && (
        <AlertBanner tone="warning">
          Worklist capacity reached ({capacity.occupied} / {capacity.capacity}). Remove an item or increase capacity before adding more patients.
        </AlertBanner>
      )}

      <div className="stats-grid">
        <div className="card stat-card">
          <div>
            <div className="stat-label">Configured Capacity</div>
            <div className="stat-value">{capacity.capacity}</div>
          </div>
        </div>
        <div className="card stat-card">
          <div>
            <div className="stat-label">Active Occupancy</div>
            <div className="stat-value">{capacity.occupied}</div>
          </div>
        </div>
        <div className="card stat-card">
          <div>
            <div className="stat-label">Available Slots</div>
            <div className="stat-value">{capacity.remaining}</div>
          </div>
        </div>
        <div className="card stat-card">
          <div>
            <div className="stat-label">Utilization</div>
            <div className="stat-value">{capacity.utilization_percent}%</div>
          </div>
        </div>
      </div>

      <section className="card">
        <div className="card-header" style={{ flexWrap: "wrap", gap: "10px" }}>
          <div>
            <h3 className="card-title">Capacity &amp; Queue Controls</h3>
            <p className="muted-text" style={{ margin: "4px 0 0" }}>
              Select maximum active unique patient slots for your personal worklist.
            </p>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
            <label htmlFor="capacity-selector" style={{ fontWeight: 600, fontSize: "0.9rem" }}>
              Capacity:
            </label>
            <select
              id="capacity-selector"
              aria-label="Worklist capacity"
              className="form-select"
              style={{ width: "auto" }}
              value={capacity.capacity}
              disabled={savingCap}
              onChange={(e) => void handleCapacityChange(Number(e.target.value))}
            >
              <option value={100}>100 patients</option>
              <option value={200}>200 patients</option>
              <option value={300}>300 patients</option>
            </select>
            <Button size="sm" onClick={() => void openAddModal()}>
              <Plus size={15} /> Add Patient
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void loadWorklist()}
              disabled={loading}
            >
              <RefreshCw size={14} /> Refresh
            </Button>
          </div>
        </div>

        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginBottom: "14px" }}>
          <div style={{ position: "relative", flex: "1 1 220px" }}>
            <Search
              size={15}
              style={{ position: "absolute", left: "10px", top: "11px", color: "#64748b" }}
            />
            <input
              type="search"
              className="form-input"
              style={{ paddingLeft: "32px" }}
              placeholder="Search patient ID, name, or notes..."
              aria-label="Search worklist"
              value={search}
              onChange={(e) => {
                setOffset(0);
                setSearch(e.target.value);
              }}
            />
          </div>

          <select
            className="form-select"
            style={{ width: "auto" }}
            aria-label="Filter by operational status"
            value={statusFilter}
            onChange={(e) => {
              setOffset(0);
              setStatusFilter(e.target.value);
            }}
          >
            <option value="">All Operational Statuses</option>
            <option value="QUEUED">Pending Review</option>
            <option value="IN_REVIEW">In Progress</option>
            <option value="REVIEWED">Reviewed</option>
            <option value="DEFERRED">Deferred</option>
          </select>

          <select
            className="form-select"
            style={{ width: "auto" }}
            aria-label="Sort worklist by"
            value={`${sortBy}:${sortDir}`}
            onChange={(e) => {
              const [by, dir] = e.target.value.split(":") as [
                "created_at" | "updated_at" | "patient_code" | "review_status",
                "asc" | "desc",
              ];
              setSortBy(by);
              setSortDir(dir);
            }}
          >
            <option value="created_at:desc">Newest Added</option>
            <option value="created_at:asc">Oldest Added</option>
            <option value="patient_code:asc">Patient ID (A–Z)</option>
            <option value="review_status:asc">Operational Status</option>
          </select>
        </div>

        {loading ? (
          <p className="muted-text">Loading operational worklist...</p>
        ) : items.length === 0 ? (
          <div style={{ padding: "24px", textAlign: "center" }}>
            <p className="muted-text">No patients currently on your operational worklist.</p>
            <Button size="sm" onClick={() => void openAddModal()}>
              <Plus size={15} /> Add Synthetic Patient
            </Button>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Patient</th>
                  <th>Patient Details</th>
                  <th>Operational Status (Manual)</th>
                  <th>Latest Assessment</th>
                  <th>Prediction</th>
                  <th>Notes</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <Link
                        to={`/staff/patients/${item.patient_id}`}
                        style={{ fontWeight: 600, color: "#0f4d3a", whiteSpace: "nowrap" }}
                      >
                        {item.patient_code}
                      </Link>
                      <div style={{ fontSize: "0.85rem", color: "#475569" }}>
                        {item.patient_display_name}
                      </div>
                    </td>
                    <td>
                      {item.synthetic_age_years ?? "—"} yrs /{" "}
                      {item.synthetic_sex ?? "—"}
                    </td>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                        <StatusBadge tone={STATUS_TONE[item.review_status]}>
                          {STATUS_LABELS[item.review_status]}
                        </StatusBadge>
                        <select
                          aria-label={`Operational status for ${item.patient_code}`}
                          className="form-select"
                          style={{ width: "auto", padding: "4px 8px", fontSize: "0.82rem" }}
                          value={item.review_status}
                          onChange={(e) =>
                            void handleStatusUpdate(
                              item,
                              e.target.value as WorklistReviewStatus
                            )
                          }
                        >
                          <option value="QUEUED">Pending Review</option>
                          <option value="IN_REVIEW">In Progress</option>
                          <option value="REVIEWED">Reviewed</option>
                          <option value="DEFERRED">Deferred</option>
                        </select>
                      </div>
                    </td>
                    <td>
                      {item.latest_assessment_status ? (
                        <StatusBadge tone="info">
                          {formatWorkflowStatus(item.latest_assessment_status)}
                        </StatusBadge>
                      ) : (
                        <span className="muted-text">None</span>
                      )}
                    </td>
                    <td>
                      <StatusBadge tone="warning">Not executed</StatusBadge>
                    </td>
                    <td style={{ maxWidth: "180px", fontSize: "0.86rem" }}>
                      {item.notes ?? "—"}
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: "6px" }}>
                        <Link
                          to={`/staff/patients/${item.patient_id}`}
                          className="btn btn-secondary btn-sm"
                        >
                          View
                        </Link>
                        <Button
                          size="sm"
                          variant="danger"
                          aria-label={`Remove ${item.patient_code}`}
                          onClick={() => setRemoveTarget(item)}
                        >
                          <Trash2 size={14} />
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {total > limit && (
          <div style={{ display: "flex", justifyContent: "space-between", marginTop: "12px" }}>
            <Button
              size="sm"
              variant="secondary"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - limit))}
            >
              Previous
            </Button>
            <span className="muted-text">
              Showing {offset + 1}–{Math.min(offset + limit, total)} of {total}
            </span>
            <Button
              size="sm"
              variant="secondary"
              disabled={offset + limit >= total}
              onClick={() => setOffset(offset + limit)}
            >
              Next
            </Button>
          </div>
        )}
      </section>

      {showAdd && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Add Patient to Worklist"
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(15, 23, 42, 0.55)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 50,
            padding: "16px",
          }}
        >
          <div className="card" style={{ maxWidth: "460px", width: "100%", marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>Add Synthetic Patient to Worklist</h3>
            <form onSubmit={(e) => void handleAddSubmit(e)}>
              <div className="form-field">
                <label className="form-label" htmlFor="worklist-patient-search">
                  Search Active Patients
                </label>
                <input
                  id="worklist-patient-search"
                  type="search"
                  className="form-input"
                  value={patientSearch}
                  onChange={(e) => setPatientSearch(e.target.value)}
                  placeholder="Search by patient code or name..."
                />
              </div>
              <div className="form-field">
                <label className="form-label" htmlFor="worklist-patient-select">
                  Active Synthetic Patient {loadingPatients ? "(Searching...)" : ""}
                </label>
                <select
                  id="worklist-patient-select"
                  className="form-select"
                  value={selectedPatientId}
                  onChange={(e) => setSelectedPatientId(e.target.value)}
                  required
                >
                  {patients.length === 0 ? (
                    <option value="">No active patients match your search</option>
                  ) : (
                    patients.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.patient_code} — {p.display_name}
                      </option>
                    ))
                  )}
                </select>
              </div>
              <div className="form-field">
                <label className="form-label" htmlFor="worklist-add-notes">
                  Operational Notes (Optional)
                </label>
                <textarea
                  id="worklist-add-notes"
                  className="form-textarea"
                  rows={3}
                  maxLength={500}
                  value={addNotes}
                  onChange={(e) => setAddNotes(e.target.value)}
                  placeholder="Administrative follow-up note..."
                />
              </div>
              <div style={{ display: "flex", gap: "8px", justifyContent: "flex-end" }}>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setShowAdd(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={adding || !selectedPatientId}>
                  {adding ? "Adding..." : "Add to Worklist"}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {removeTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Remove from Worklist"
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(15, 23, 42, 0.55)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 50,
            padding: "16px",
          }}
        >
          <div className="card" style={{ maxWidth: "460px", width: "100%", marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>Remove from Worklist</h3>
            <p>
              Remove <strong>{removeTarget.patient_code}</strong> from your operational worklist? Underlying patient, observation, assessment, and report records will be preserved.
            </p>
            <div style={{ display: "flex", gap: "8px", justifyContent: "flex-end" }}>
              <Button
                type="button"
                variant="secondary"
                onClick={() => setRemoveTarget(null)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="danger"
                disabled={removing}
                onClick={() => void confirmRemove()}
              >
                {removing ? "Removing..." : "Remove Item"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </AppShellLayout>
  );
}
