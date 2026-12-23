export type SyntheticSex = "FEMALE" | "MALE" | "OTHER" | "UNKNOWN";

export type AssessmentStatus =
  | "DRAFT"
  | "VALIDATED"
  | "SUBMITTED_AWAITING_MODEL"
  | "CANCELLED"
  | "UNAVAILABLE"
  | "READY_FOR_MODEL"
  | "COMPLETED";

export interface ClinicalDashboardResponse {
  total_patients: number;
  active_patients: number;
  archived_patients: number;
  total_observations: number;
  total_assessments: number;
  draft_assessments: number;
  submitted_assessments: number;
  recent_patients: Array<{
    id: string;
    patient_code: string;
    display_name: string;
    is_active: boolean;
    created_at: string;
  }>;
  recent_observations: Array<{
    id: string;
    patient_id: string;
    observation_type: string;
    observed_at: string;
    numeric_value: number | null;
    is_missing: boolean;
    unit: string | null;
  }>;
  recent_assessments: Array<{
    id: string;
    patient_id: string;
    assessment_status: AssessmentStatus;
    prediction_status: "UNAVAILABLE" | "NOT_EXECUTED";
    assessment_cutoff_at: string;
    updated_at: string;
  }>;
  model_available: boolean;
  prediction_enabled: boolean;
  synthetic_only: boolean;
}

export interface PatientRecord {
  id: string;
  patient_code: string;
  display_name: string;
  synthetic_age_years: number | null;
  synthetic_sex: SyntheticSex | null;
  is_synthetic: boolean;
  is_active: boolean;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PatientListResponse {
  items: PatientRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface PatientSummaryResponse {
  patient: PatientRecord;
  observation_count: number;
  latest_observed_at: string | null;
  assessment_count: number;
  draft_assessment_count: number;
  submitted_assessment_count: number;
}

export interface ObservationCatalogItem {
  observation_type: string;
  label: string;
  unit: string;
}

export interface ObservationRecord {
  id: string;
  patient_id: string;
  observation_type: string;
  observed_at: string;
  numeric_value: number | null;
  is_missing: boolean;
  unit: string | null;
  source: string;
  is_synthetic: boolean;
  created_at: string;
}

export interface ObservationListResponse {
  items: ObservationRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface TrendPoint {
  observation_id: string;
  observed_at: string;
  numeric_value: number | null;
  is_missing: boolean;
}

export interface ObservationTrendSeries {
  observation_type: string;
  label: string;
  unit: string;
  points: TrendPoint[];
  latest_value: number | null;
  latest_observed_at: string | null;
}

export interface PatientTrendsResponse {
  patient_id: string;
  series: ObservationTrendSeries[];
}

export interface AssessmentRecord {
  id: string;
  patient_id: string;
  created_by_user_id: string | null;
  assessment_cutoff_at: string;
  assessment_status: AssessmentStatus;
  prediction_status: "UNAVAILABLE" | "NOT_EXECUTED";
  input_schema_version: string;
  synthetic_provenance: string;
  clinical_notes: string | null;
  selected_observation_ids: string[];
  input_snapshot: Record<string, unknown> | null;
  submitted_at: string | null;
  submitted_by_user_id: string | null;
  cancelled_at: string | null;
  is_synthetic: boolean;
  created_at: string;
  updated_at: string;
  prediction_executed: boolean;
  model_available: boolean;
  status_notice: string;
}

export interface AssessmentListResponse {
  items: AssessmentRecord[];
  total: number;
  limit: number;
  offset: number;
}
