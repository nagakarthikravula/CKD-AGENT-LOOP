import type { AssessmentStatus } from "../types/clinical";

export function formatAssessmentStatusLabel(status: AssessmentStatus | string): string {
  switch (status) {
    case "DRAFT":
      return "Draft";
    case "VALIDATED":
      return "Ready to Submit";
    case "SUBMITTED_AWAITING_MODEL":
      return "Awaiting results";
    case "CANCELLED":
      return "Cancelled";
    case "UNAVAILABLE":
      return "Unavailable";
    default:
      return status;
  }
}

export function formatPredictionStatusLabel(status: string): string {
  if (status === "NOT_EXECUTED" || status === "UNAVAILABLE") {
    return "Results unavailable";
  }
  return status;
}

export interface DashboardAssessmentDisplay {
  statusLabel: string;
  statusTone: "success" | "warning" | "danger" | "info";
  predictionText: string;
  riskLabel: string;
  riskTone: "success" | "warning" | "danger" | "info" | null;
}

export function getDashboardAssessmentDisplay(item: {
  assessment_status: AssessmentStatus | string;
  prediction_status?: string;
  has_research_prediction?: boolean;
  research_prediction_score_percent?: number | null;
  research_risk_category?: string | null;
}): DashboardAssessmentDisplay {
  if (
    item.has_research_prediction &&
    item.research_prediction_score_percent != null
  ) {
    const risk = item.research_risk_category ?? "Low Risk";
    const lowered = risk.toLowerCase();
    const riskTone: "success" | "warning" | "danger" = lowered.includes("high")
      ? "danger"
      : lowered.includes("mod")
        ? "warning"
        : "success";
    return {
      statusLabel: "Completed",
      statusTone: "success",
      predictionText: `${item.research_prediction_score_percent.toFixed(2)}%`,
      riskLabel: risk,
      riskTone,
    };
  }

  let statusLabel: string;
  let statusTone: "success" | "warning" | "danger" | "info";
  switch (item.assessment_status) {
    case "VALIDATED":
      statusLabel = "Ready for Assessment";
      statusTone = "info";
      break;
    case "DRAFT":
      statusLabel = "Draft";
      statusTone = "warning";
      break;
    case "CANCELLED":
      statusLabel = "Cancelled";
      statusTone = "danger";
      break;
    case "UNAVAILABLE":
      statusLabel = "Prediction Unavailable";
      statusTone = "danger";
      break;
    case "SUBMITTED_AWAITING_MODEL":
      if (item.prediction_status === "UNAVAILABLE") {
        statusLabel = "Prediction Unavailable";
        statusTone = "danger";
      } else {
        statusLabel = "Saved Without Prediction";
        statusTone = "warning";
      }
      break;
    default:
      statusLabel = "Additional Information Required";
      statusTone = "warning";
      break;
  }

  return {
    statusLabel,
    statusTone,
    predictionText: "—",
    riskLabel: "—",
    riskTone: null,
  };
}

export function formatClinicalErrorMessage(rawMessage?: string): string {
  if (!rawMessage) {
    return "Unable to complete this action. Please try again.";
  }
  const lower = rawMessage.toLowerCase();
  if (
    lower.includes("model") ||
    lower.includes("prediction") ||
    lower.includes("pipeline") ||
    lower.includes("feature vector") ||
    lower.includes("traceback") ||
    lower.includes("sqlite")
  ) {
    return "Assessment results are currently unavailable.";
  }
  return rawMessage;
}
