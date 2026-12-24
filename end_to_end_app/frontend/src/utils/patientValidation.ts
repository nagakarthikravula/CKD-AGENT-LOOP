export function validatePatientName(raw: string): string {
  // Reject control characters
  for (let i = 0; i < raw.length; i += 1) {
    const code = raw.charCodeAt(i);
    if (code < 32 || code === 127) {
      return "Enter a valid patient name.";
    }
  }
  const cleaned = raw.trim().replace(/\s+/g, " ");
  if (!cleaned) {
    return "Enter the patient's name.";
  }
  if (cleaned.length > 120) {
    return "The patient name exceeds the permitted length.";
  }
  const nonSpace = cleaned.replace(/\s+/g, "");
  if (nonSpace.length > 0 && /^\d+$/.test(nonSpace)) {
    return "Patient names cannot contain only numbers.";
  }
  const letters = cleaned.match(/\p{L}/gu) ?? [];
  if (letters.length < 2) {
    return "Enter a patient name containing at least two letters.";
  }
  return "";
}

export function validatePatientAge(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) {
    return "Enter the patient's age.";
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || !Number.isInteger(parsed)) {
    return "Enter a valid age using whole years.";
  }
  if (parsed < 0 || parsed > 120) {
    return "Age must be within the permitted range (0–120 years).";
  }
  return "";
}
