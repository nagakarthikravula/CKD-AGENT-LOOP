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
  completed_assessments?: number;
  saved_without_prediction?: number;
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
    patient_code?: string | null;
    patient_name?: string | null;
    assessment_status: AssessmentStatus;
    prediction_status: "UNAVAILABLE" | "NOT_EXECUTED";
    has_research_prediction?: boolean;
    research_prediction_score_percent?: number | null;
    research_risk_category?: string | null;
    research_executed_at?: string | null;
    assessment_cutoff_at: string;
    updated_at: string;
  }>;
  model_available: boolean;
  prediction_enabled: boolean;
  synthetic_only: boolean;
}

export type HistoryResponse = "YES" | "NO" | "UNKNOWN";
export type PatientOperationalStatus = "ACTIVE" | "INACTIVE" | "ARCHIVED";
export type RegistrationStatus = "COMPLETE" | "INCOMPLETE";

export interface PatientRecord {
  id: string;
  patient_code: string;
  display_name: string;
  synthetic_age_years: number | null;
  synthetic_sex: SyntheticSex | null;
  is_synthetic: boolean;
  is_active: boolean;
  registration_status?: RegistrationStatus;
  diabetes_history?: HistoryResponse;
  hypertension_history?: HistoryResponse;
  operational_status?: PatientOperationalStatus;
  status_source?: "SYSTEM" | "MANUAL";
  status_reason?: string | null;
  status_changed_at?: string | null;
  last_meaningful_activity_at?: string | null;
  inactivity_reviewed_at?: string | null;
  days_since_last_activity?: number | null;
  inactivity_review_required?: boolean;
  inactivity_review_days?: number;
  missing_registration_fields?: string[];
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
  description?: string;
  category?: string;
  data_type?: string;
  canonical_unit?: string;
  supported_units?: string[];
  conversion_notes?: Record<string, string>;
  display_precision?: number;
  min_value?: number;
  max_value?: number;
  bounds_inclusive?: boolean;
  missing_policy?: string;
  observation_required?: boolean;
  assessment_required?: boolean;
  prediction_requirement_status?: string;
  rule_source?: string;
  rule_revision?: string;
  limitations?: string;
}

export interface ObservationRecord {
  id: string;
  patient_id: string;
  observation_type: string;
  observed_at: string;
  numeric_value: number | null;
  is_missing: boolean;
  unit: string | null;
  original_value?: number | null;
  original_unit?: string | null;
  conversion_rule_version?: string | null;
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
  original_value?: number | null;
  original_unit?: string | null;
}

export interface PreviousObservationItem {
  observation_id: string;
  observation_type: string;
  numeric_value: number | null;
  unit: string | null;
  original_value: number | null;
  original_unit: string | null;
  observed_at: string;
}

export interface PreviousObservationsResponse {
  patient_id: string;
  as_of: string;
  items: Record<string, PreviousObservationItem>;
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
  patient_code?: string | null;
  patient_name?: string | null;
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
  archived_at?: string | null;
  is_synthetic: boolean;
  created_at: string;
  updated_at: string;
  prediction_executed: boolean;
  model_available: boolean;
  status_notice: string;
  has_research_prediction?: boolean;
  research_gradient_boosting_probability?: number | null;
  research_logistic_regression_probability?: number | null;
  research_prediction_score_percent?: number | null;
  research_risk_category?: string | null;
  research_risk_band_version?: string | null;
  research_executed_at?: string | null;
}

export interface AssessmentListResponse {
  items: AssessmentRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface SnapshotPatientInfo {
  id: string;
  patient_code: string;
  synthetic_age_years: number | null;
  synthetic_sex: string | null;
  is_synthetic: boolean;
}

export interface SnapshotObservationItem {
  id: string;
  observation_type: string;
  observed_at: string;
  numeric_value: number | null;
  is_missing: boolean;
  unit: string | null;
}

export interface CurrentPatientSummary {
  id: string;
  patient_code: string;
  display_name: string;
  synthetic_age_years: number | null;
  synthetic_sex: string | null;
  is_active: boolean;
}

export interface AssessmentResultResponse {
  assessment_id: string;
  patient_id: string;
  assessment_status: AssessmentStatus;
  prediction_status: "UNAVAILABLE" | "NOT_EXECUTED";
  input_schema_version: string;
  synthetic_provenance: string;
  assessment_cutoff_at: string;
  created_at: string;
  submitted_at: string | null;
  cancelled_at: string | null;
  responsible_staff_name: string | null;
  clinical_notes: string | null;
  snapshot_available: boolean;
  snapshot_patient: SnapshotPatientInfo | null;
  snapshot_observations: SnapshotObservationItem[];
  current_patient: CurrentPatientSummary;
  report_eligible: boolean;
  model_available: false;
  prediction_executed: false;
  explanation_available: false;
  status_notice: string;
}

export interface ExplanationAvailabilityResponse {
  assessment_id: string;
  assessment_status: string;
  prediction_executed: false;
  explanation_available: false;
  model_available: false;
  reason_code:
    | "MODEL_UNAVAILABLE"
    | "PREDICTION_NOT_EXECUTED"
    | "EXPLANATION_UNAVAILABLE"
    | "ASSESSMENT_NOT_SUBMITTED";
  message: string;
  predicted_outcome: null;
  feature_contributions: null;
  explanation_summary: null;
  model_version: null;
  explanation_method: null;
}

export interface AssessmentReportRecord {
  id: string;
  assessment_id: string;
  patient_id: string;
  patient_code: string;
  generated_by_user_id: string | null;
  report_type: string;
  template_version: string;
  report_version: number;
  lifecycle_status: "GENERATED" | "FAILED" | "UNAVAILABLE";
  content_sha256: string;
  assessment_snapshot_sha256: string;
  content_size_bytes: number;
  is_synthetic: boolean;
  archived_at?: string | null;
  created_at: string;
}

export interface AssessmentReportListResponse {
  items: AssessmentReportRecord[];
  total: number;
  limit: number;
  offset: number;
}

export type WorklistReviewStatus = "QUEUED" | "IN_REVIEW" | "REVIEWED" | "DEFERRED";

export interface WorklistCapacity {
  capacity: number;
  occupied: number;
  remaining: number;
  utilization_percent: number;
  allowed_capacities: number[];
}

export interface WorklistItem {
  id: string;
  owner_user_id: string;
  patient_id: string;
  patient_code: string;
  patient_display_name: string;
  synthetic_age_years: number | null;
  synthetic_sex: string | null;
  patient_is_active: boolean;
  review_status: WorklistReviewStatus;
  notes: string | null;
  latest_assessment_id: string | null;
  latest_assessment_status: string | null;
  latest_assessment_at: string | null;
  prediction_executed: boolean;
  created_at: string;
  updated_at: string;
}

export interface WorklistListResponse {
  items: WorklistItem[];
  total: number;
  limit: number;
  offset: number;
  capacity: WorklistCapacity;
}

export interface WorklistSummaryResponse {
  capacity: WorklistCapacity;
  status_counts: Record<string, number>;
  prediction_executed: boolean;
  is_synthetic_only: boolean;
}

export interface DateCountPoint {
  date: string;
  count: number;
}

export interface OperationalAnalyticsResponse {
  range_label: string;
  date_from: string | null;
  date_to: string | null;
  patients: {
    total: number;
    active: number;
    archived: number;
    by_sex: Record<string, number>;
    registrations_trend: DateCountPoint[];
  };
  observations: {
    total: number;
    recorded_count: number;
    missing_count: number;
    patients_with_observations: number;
    trend: DateCountPoint[];
  };
  assessments: {
    total: number;
    draft: number;
    validated: number;
    submitted_awaiting_model: number;
    completed_with_prediction?: number;
    saved_without_prediction?: number;
    cancelled: number;
    trend: DateCountPoint[];
  };
  reports: {
    total_report_versions: number;
    distinct_assessments_reported: number;
    trend: DateCountPoint[];
  };
  worklist: {
    capacity: number;
    occupied: number;
    remaining: number;
    utilization_percent: number;
    status_counts: Record<string, number>;
  };
  model_analytics_available: boolean;
  prediction_executed: boolean;
  is_synthetic_only: boolean;
  notice: string;
}

export interface UserSettingsResponse {
  worklist_capacity: number;
  default_page_size: number;
  compact_density: boolean;
  allowed_capacities: number[];
  allowed_page_sizes: number[];
  updated_at: string;
}

export type RecordQualityCategory =
  | "RECORDS_AVAILABLE"
  | "RECORDS_REQUIRE_REVIEW"
  | "NO_CLINICAL_RECORDS"
  | "CLINICAL_INFORMATION_INCOMPLETE";

export interface PatientMedicalHistorySummary {
  diabetes_status: HistoryResponse;
  hypertension_status: HistoryResponse;
  smoking_status: HistoryResponse;
  cvd_history_status: HistoryResponse;
  ckd_history_status: HistoryResponse;
  prior_aki_status: HistoryResponse;
  family_history_kidney_disease: HistoryResponse;
}

export interface PreparedParameterMeasurement {
  observation_type: string;
  label: string;
  category: string;
  canonical_unit: string;
  observation_id: string | null;
  numeric_value: number | null;
  is_missing: boolean;
  original_value: number | null;
  original_unit: string | null;
  observed_at: string | null;
  record_count_as_of_cutoff: number;
  has_same_timestamp_conflict: boolean;
  out_of_range: boolean;
  is_required_for_registration: boolean;
}

export interface HistoricalAvailabilitySummary {
  total_observations_as_of_cutoff: number;
  total_observations_all_time: number;
  excluded_future_observations: number;
  earliest_observed_at: string | null;
  latest_observed_at: string | null;
  parameters_with_records: number;
  parameters_with_repeated_measurements: number;
  has_longitudinal_records: boolean;
  parameter_counts: Record<string, number>;
}

export interface RecordQualityIssue {
  code: string;
  severity: "info" | "warning";
  observation_type: string | null;
  message: string;
}

export interface RecordQualitySummary {
  category: RecordQualityCategory;
  summary_message: string;
  model_eligibility_status: string;
  model_eligibility_notice: string;
  issues: RecordQualityIssue[];
}

export interface AssessmentPreparationResponse {
  patient: PatientRecord;
  medical_history: PatientMedicalHistorySummary;
  cutoff_at: string;
  is_archived_patient: boolean;
  latest_measurements: PreparedParameterMeasurement[];
  historical_summary: HistoricalAvailabilitySummary;
  record_quality: RecordQualitySummary;
  prepared_observation_ids: string[];
  source_digest: string;
  research_eligible?: boolean;
  research_missing_inputs?: string[];
  research_model_available?: boolean;
}

export interface ResearchModelStatusResponse {
  available: boolean;
  connectivity: "CONNECTED" | "UNREACHABLE" | "DISABLED" | "HASH_MISMATCH";
  classification: string;
  judge_approved: boolean;
  clinically_validated: boolean;
  approved_clinical_model_available: boolean;
  model_family: string;
  primary_model_identity?: string;
  risk_band_version?: string;
  bundle_identity: string | null;
  bundle_sha256: string | null;
  target: string;
  feature_count: number;
  inference_url: string;
  last_verified_at_utc: string;
  notice: string;
}

export interface ResearchReadinessResponse {
  assessment_id: string;
  patient_id: string;
  patient_code: string;
  is_synthetic_patient: boolean;
  eligible_for_research_inference: boolean;
  research_model_available: boolean;
  missing_inputs: string[];
  mapped_inputs: Record<string, unknown>;
  source_observation_ids: string[];
  feature_count: number;
  classification: string;
  notice: string;
}

export interface ResearchPredictionResultResponse {
  prediction_executed: boolean;
  execution_mode: string;
  judge_approved: boolean;
  clinically_validated: boolean;
  assessment_id: string;
  patient_id: string;
  patient_code: string;
  target: string;
  horizon_months: number;
  model_family: string;
  model_bundle_identity: string;
  model_bundle_sha256: string;
  gradient_boosting_probability: number;
  gradient_boosting_class: number;
  logistic_regression_probability: number;
  logistic_regression_class: number;
  primary_model_identity: string;
  primary_model_probability: number;
  prediction_score_percent: number;
  risk_category: "Low Risk" | "Moderate Risk" | "High Risk";
  risk_band_code: "LOW" | "MODERATE" | "HIGH";
  risk_band_version: string;
  derived_features: Record<string, unknown>;
  source_observation_ids: string[];
  assessment_cutoff_at: string;
  predicted_at_utc: string;
  limitations: string;
}

export function formatWorkflowStatus(status: string | null | undefined): string {
  switch (status) {
    case "SUBMITTED_AWAITING_MODEL":
      return "Awaiting model";
    case "DRAFT":
      return "Draft";
    case "VALIDATED":
      return "Validated";
    case "CANCELLED":
      return "Cancelled";
    case "NOT_EXECUTED":
      return "Not executed";
    default:
      return status ?? "—";
  }
}
