from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid4())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('ADMIN', 'CLINICAL_STAFF')",
            name="valid_user_role",
        ),
        CheckConstraint(
            "account_status IN ('PENDING', 'APPROVED', 'REJECTED', 'DISABLED', 'ARCHIVED')",
            name="valid_account_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    account_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )
    token_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    approved_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class StaffAccessRequest(Base):
    __tablename__ = "staff_access_requests"
    __table_args__ = (
        CheckConstraint(
            "request_status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')",
            name="valid_request_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    requesting_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reviewer_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    request_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint(
            "synthetic_age_years IS NULL OR (synthetic_age_years >= 0 AND synthetic_age_years <= 120)",
            name="valid_synthetic_age",
        ),
        CheckConstraint(
            "synthetic_sex IS NULL OR synthetic_sex IN ('FEMALE', 'MALE', 'OTHER', 'UNKNOWN')",
            name="valid_synthetic_sex",
        ),
        CheckConstraint("is_synthetic = true", name="synthetic_only_patient"),
        CheckConstraint(
            "registration_status IN ('COMPLETE', 'INCOMPLETE')",
            name="valid_registration_status",
        ),
        CheckConstraint(
            "diabetes_history IN ('YES', 'NO', 'UNKNOWN')",
            name="valid_diabetes_history",
        ),
        CheckConstraint(
            "hypertension_history IN ('YES', 'NO', 'UNKNOWN')",
            name="valid_hypertension_history",
        ),
        CheckConstraint(
            "operational_status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name="valid_operational_status",
        ),
        CheckConstraint(
            "status_source IN ('SYSTEM', 'MANUAL')",
            name="valid_status_source",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    patient_code: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    synthetic_age_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    synthetic_sex: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    registration_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="COMPLETE", server_default="COMPLETE"
    )
    diabetes_history: Mapped[str] = mapped_column(
        String(16), nullable=False, default="UNKNOWN", server_default="UNKNOWN"
    )
    hypertension_history: Mapped[str] = mapped_column(
        String(16), nullable=False, default="UNKNOWN", server_default="UNKNOWN"
    )
    operational_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE", server_default="ACTIVE", index=True
    )
    status_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="SYSTEM", server_default="SYSTEM"
    )
    status_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status_changed_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status_changed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_meaningful_activity_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    inactivity_reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inactivity_reviewed_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    archived_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    observations: Mapped[list["ClinicalObservation"]] = relationship(
        back_populates="patient",
        passive_deletes=True,
    )
    assessments: Mapped[list["Assessment"]] = relationship(
        back_populates="patient",
        passive_deletes=True,
    )


class ClinicalObservation(Base):
    __tablename__ = "clinical_observations"
    __table_args__ = (
        CheckConstraint(
            "(is_missing = true AND numeric_value IS NULL) OR (is_missing = false)",
            name="missing_observation_has_no_value",
        ),
        CheckConstraint("is_synthetic = true", name="synthetic_only_observation"),
        Index(
            "ix_clinical_observations_patient_type_time",
            "patient_id",
            "observation_type",
            "observed_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    patient_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    observation_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    numeric_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    original_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    original_unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    conversion_rule_version: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )
    source: Mapped[str] = mapped_column(
        String(64), nullable=False, default="synthetic_fixture"
    )
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    recorded_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    patient: Mapped["Patient"] = relationship(back_populates="observations")


class Assessment(Base):
    __tablename__ = "assessments"
    __table_args__ = (
        CheckConstraint(
            "assessment_status IN ('DRAFT', 'VALIDATED', 'SUBMITTED_AWAITING_MODEL', 'CANCELLED', 'UNAVAILABLE', 'READY_FOR_MODEL', 'COMPLETED')",
            name="valid_assessment_status",
        ),
        CheckConstraint(
            "prediction_status IN ('UNAVAILABLE', 'NOT_EXECUTED')",
            name="valid_prediction_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    patient_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assessment_cutoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    assessment_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DRAFT"
    )
    prediction_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNAVAILABLE", server_default="UNAVAILABLE"
    )
    input_schema_version: Mapped[str] = mapped_column(
        String(64), nullable=False, default="provisional-v0"
    )
    synthetic_provenance: Mapped[str] = mapped_column(
        String(120), nullable=False, default="synthetic_development_fixture"
    )
    clinical_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    selected_observation_ids_json: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    input_snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    archived_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    patient: Mapped["Patient"] = relationship(back_populates="assessments")
    prediction: Mapped[Optional["Prediction"]] = relationship(
        back_populates="assessment",
        uselist=False,
        passive_deletes=True,
    )


class ModelMetadata(Base):
    """Local metadata placeholder for future upstream-approved models.

    This table does not confer serving authorization.
    """

    __tablename__ = "model_metadata"
    __table_args__ = (
        UniqueConstraint("model_name", "model_version", name="uq_model_name_version"),
        CheckConstraint(
            "local_registration_status IN ('UNVERIFIED', 'PENDING_VERIFICATION', 'REVOKED')",
            name="valid_local_registration_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_uri: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    approval_authority_ref: Mapped[Optional[str]] = mapped_column(
        String(120), nullable=True
    )
    local_registration_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNVERIFIED"
    )
    provenance_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        CheckConstraint(
            "probability >= 0.0 AND probability <= 1.0",
            name="probability_unit_interval",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    assessment_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("assessments.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
        index=True,
    )
    model_metadata_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("model_metadata.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    model_identity: Mapped[str] = mapped_column(String(120), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    probability: Mapped[float] = mapped_column(Float, nullable=False)
    prediction_horizon: Mapped[str] = mapped_column(String(64), nullable=False)
    prediction_cutoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    run_provenance: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    assessment: Mapped["Assessment"] = relationship(back_populates="prediction")
    explanations: Mapped[list["Explanation"]] = relationship(
        back_populates="prediction",
        passive_deletes=True,
    )


class Explanation(Base):
    __tablename__ = "explanations"
    __table_args__ = (
        UniqueConstraint(
            "prediction_id",
            "explanation_method",
            "feature_name",
            name="uq_prediction_method_feature",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    prediction_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("predictions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    explanation_method: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_name: Mapped[str] = mapped_column(String(120), nullable=False)
    signed_contribution: Mapped[float] = mapped_column(Float, nullable=False)
    contribution_scale: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    prediction: Mapped["Prediction"] = relationship(back_populates="explanations")


class WorklistItem(Base):
    __tablename__ = "worklist_items"
    __table_args__ = (
        CheckConstraint(
            "queue_capacity IN (100, 200, 300)",
            name="valid_queue_capacity",
        ),
        CheckConstraint(
            "review_status IN ('QUEUED', 'IN_REVIEW', 'REVIEWED', 'DEFERRED')",
            name="valid_review_status",
        ),
        CheckConstraint(
            "queue_position IS NULL OR queue_position >= 1",
            name="valid_queue_position",
        ),
        Index(
            "uq_worklist_active_owner_patient",
            "assigned_to_user_id",
            "patient_id",
            unique=True,
            sqlite_where=text("is_active = 1"),
            postgresql_where=text("is_active = true"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    patient_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assessment_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("assessments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assigned_to_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    queue_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="QUEUED"
    )
    queue_position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class PatientSequence(Base):
    """Concurrency-safe monotonic sequence for automatic synthetic patient codes."""

    __tablename__ = "patient_sequences"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=21)


class UserSetting(Base):
    """Per-user operational preferences and authoritative worklist capacity."""

    __tablename__ = "user_settings"
    __table_args__ = (
        CheckConstraint(
            "worklist_capacity IN (100, 200, 300)",
            name="valid_user_worklist_capacity",
        ),
        CheckConstraint(
            "default_page_size IN (10, 20, 50)",
            name="valid_user_default_page_size",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    worklist_capacity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default="100"
    )
    default_page_size: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20, server_default="20"
    )
    compact_density: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('SUCCESS', 'FAILURE', 'DENIED')",
            name="valid_audit_outcome",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    actor_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True
    )
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True
    )
    summary: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )


class AssessmentReport(Base):
    __tablename__ = "assessment_reports"
    __table_args__ = (
        UniqueConstraint(
            "assessment_id",
            "report_version",
            name="uq_assessment_report_version",
        ),
        CheckConstraint(
            "lifecycle_status IN ('GENERATED', 'FAILED', 'UNAVAILABLE')",
            name="valid_report_lifecycle_status",
        ),
        CheckConstraint(
            "content_size_bytes > 0",
            name="positive_report_size",
        ),
        CheckConstraint("is_synthetic = true", name="synthetic_only_report"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    assessment_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("assessments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    generated_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    report_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="SYNTHETIC_ASSESSMENT_SUMMARY"
    )
    template_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="p4-v1"
    )
    report_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    lifecycle_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="GENERATED"
    )
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    assessment_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    pdf_content: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    archived_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class UpstreamIntegrationRecord(Base):
    """Minimal read-only integration storage for upstream experiment/Agent/Judge metadata."""

    __tablename__ = "upstream_integration_records"
    __table_args__ = (
        CheckConstraint(
            "record_category IN ('EXPERIMENT_METADATA', 'AGENT_EVENT', 'JUDGE_DECISION')",
            name="valid_record_category",
        ),
        UniqueConstraint(
            "record_category",
            "upstream_run_id",
            "upstream_source",
            name="uq_upstream_record_identity",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    record_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    upstream_run_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    upstream_source: Mapped[str] = mapped_column(String(120), nullable=False)
    event_timestamp: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    payload_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_authoritative_upstream: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class ResearchPrediction(Base):
    """Segregated persistence for synthetic published-model research predictions."""

    __tablename__ = "research_predictions"
    __table_args__ = (
        UniqueConstraint(
            "assessment_id",
            "source_digest",
            "model_bundle_sha256",
            name="uq_research_pred_assessment_digest_bundle",
        ),
        CheckConstraint(
            "classification = 'SYNTHETIC_RESEARCH_INFERENCE_ONLY'",
            name="valid_research_classification",
        ),
        CheckConstraint(
            "gradient_boosting_probability >= 0.0 AND gradient_boosting_probability <= 1.0",
            name="valid_gb_prob",
        ),
        CheckConstraint(
            "logistic_regression_probability >= 0.0 AND logistic_regression_probability <= 1.0",
            name="valid_lr_prob",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    assessment_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("assessments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    patient_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("patients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    executed_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    model_bundle_identity: Mapped[str] = mapped_column(String(160), nullable=False)
    model_bundle_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    model_family: Mapped[str] = mapped_column(String(160), nullable=False)
    feature_contract_version: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    derived_features_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_observation_ids_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    gradient_boosting_probability: Mapped[float] = mapped_column(Float, nullable=False)
    gradient_boosting_class: Mapped[int] = mapped_column(Integer, nullable=False)
    logistic_regression_probability: Mapped[float] = mapped_column(Float, nullable=False)
    logistic_regression_class: Mapped[int] = mapped_column(Integer, nullable=False)
    primary_model_identity: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
        default="GradientBoostingClassifier (55 trees, published POC)",
    )
    primary_model_probability: Mapped[float] = mapped_column(Float, nullable=False)
    prediction_score_percent: Mapped[float] = mapped_column(Float, nullable=False)
    risk_category: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_band_version: Mapped[str] = mapped_column(
        String(64), nullable=False, default="demo-bands-v1"
    )
    prediction_target: Mapped[str] = mapped_column(String(100), nullable=False)
    prediction_horizon_months: Mapped[int] = mapped_column(Integer, nullable=False)
    classification: Mapped[str] = mapped_column(
        String(64), nullable=False, default="SYNTHETIC_RESEARCH_INFERENCE_ONLY"
    )
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    assessment_cutoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
