import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { UserPlus } from "lucide-react";

import {
  AlertBanner,
  Button,
  ModalDialog,
  StateNotice,
  StatusBadge,
  TextField,
} from "../components/ui/Primitives";
import { AppShellLayout } from "../layouts/AppShellLayout";
import { ApiClientError, createPatient, getPatients } from "../services/api";
import type { PatientRecord, SyntheticSex } from "../types/clinical";

const PAGE_SIZE = 10;

export function PatientsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"active" | "archived" | "all">("active");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<PatientRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [successMsg, setSuccessMsg] = useState("");

  const [registerOpen, setRegisterOpen] = useState(searchParams.get("register") === "1");
  const [code, setCode] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [age, setAge] = useState("");
  const [sex, setSex] = useState<SyntheticSex | "">("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState("");

  const refreshList = useCallback(async () => {
    setError("");
    try {
      const res = await getPatients({
        search: search.trim() || undefined,
        status: statusFilter,
        limit: PAGE_SIZE,
        offset,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to load patients."
      );
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, offset]);

  useEffect(() => {
    let active = true;
    getPatients({
      search: search.trim() || undefined,
      status: statusFilter,
      limit: PAGE_SIZE,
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
  }, [search, statusFilter, offset]);

  function closeModal() {
    setRegisterOpen(false);
    setFormError("");
    if (searchParams.has("register")) {
      searchParams.delete("register");
      setSearchParams(searchParams, { replace: true });
    }
  }

  async function handleRegister(event: FormEvent) {
    event.preventDefault();
    setFormError("");
    setSuccessMsg("");

    const trimmedCode = code.trim().toUpperCase();
    const trimmedName = displayName.trim();
    if (!/^[A-Z0-9][A-Z0-9-]{2,63}$/.test(trimmedCode)) {
      setFormError("Patient code must be 3–64 uppercase alphanumeric or hyphen characters.");
      return;
    }
    if (trimmedName.length < 2) {
      setFormError("Display name must be at least 2 characters.");
      return;
    }
    let parsedAge: number | null = null;
    if (age.trim() !== "") {
      parsedAge = Number(age);
      if (!Number.isInteger(parsedAge) || parsedAge < 0 || parsedAge > 120) {
        setFormError("Age must be a whole number between 0 and 120.");
        return;
      }
    }

    setSubmitting(true);
    try {
      const created = await createPatient({
        patient_code: trimmedCode,
        display_name: trimmedName,
        synthetic_age_years: parsedAge,
        synthetic_sex: sex || null,
      });
      setSuccessMsg(`Registered synthetic patient ${created.patient_code}.`);
      setCode("");
      setDisplayName("");
      setAge("");
      setSex("");
      closeModal();
      setOffset(0);
      await refreshList();
    } catch (err) {
      setFormError(
        err instanceof ApiClientError ? err.message : "Failed to register patient."
      );
    } finally {
      setSubmitting(false);
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;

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
              style={{ width: "160px" }}
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value as "active" | "archived" | "all");
                setOffset(0);
              }}
              aria-label="Filter patient status"
            >
              <option value="active">Active</option>
              <option value="archived">Archived</option>
              <option value="all">All</option>
            </select>
          </div>

          <Button onClick={() => setRegisterOpen(true)}>
            <UserPlus size={16} /> Register Synthetic Patient
          </Button>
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
                    <th>Age</th>
                    <th>Sex</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr key={p.id}>
                      <td><strong>{p.patient_code}</strong></td>
                      <td>{p.display_name}</td>
                      <td>{p.synthetic_age_years ?? "—"}</td>
                      <td>{p.synthetic_sex ?? "—"}</td>
                      <td>
                        <StatusBadge tone={p.is_active ? "success" : "warning"}>
                          {p.is_active ? "Active" : "Archived"}
                        </StatusBadge>
                      </td>
                      <td>
                        <Link to={`/staff/patients/${p.id}`} className="btn btn-secondary btn-sm">
                          View Profile
                        </Link>
                      </td>
                    </tr>
                  ))}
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
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </div>

      <ModalDialog
        open={registerOpen}
        title="Register Synthetic Patient"
        onClose={closeModal}
      >
        <AlertBanner tone="info">
          Enter synthetic demonstration identifiers only. Do not enter real patient information.
        </AlertBanner>
        {formError && <AlertBanner tone="error">{formError}</AlertBanner>}

        <form onSubmit={(e) => void handleRegister(e)} noValidate>
          <TextField
            id="patient-code"
            label="Synthetic Patient Code"
            placeholder="SYN-CKD-0021"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            disabled={submitting}
          />
          <TextField
            id="patient-name"
            label="Synthetic Display Name"
            placeholder="Synthetic Patient 21"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            disabled={submitting}
          />
          <TextField
            id="patient-age"
            label="Synthetic Age (Years)"
            type="number"
            min={0}
            max={120}
            placeholder="54"
            value={age}
            onChange={(e) => setAge(e.target.value)}
            disabled={submitting}
          />
          <div className="form-field">
            <label className="form-label" htmlFor="patient-sex">
              Synthetic Sex
            </label>
            <select
              id="patient-sex"
              className="form-select"
              value={sex}
              onChange={(e) => setSex(e.target.value as SyntheticSex | "")}
              disabled={submitting}
            >
              <option value="">Unspecified</option>
              <option value="FEMALE">FEMALE</option>
              <option value="MALE">MALE</option>
              <option value="OTHER">OTHER</option>
              <option value="UNKNOWN">UNKNOWN</option>
            </select>
          </div>
          <div className="modal-actions">
            <Button type="button" variant="secondary" onClick={closeModal}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "Registering..." : "Register Patient"}
            </Button>
          </div>
        </form>
      </ModalDialog>
    </AppShellLayout>
  );
}
