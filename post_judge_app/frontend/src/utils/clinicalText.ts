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
