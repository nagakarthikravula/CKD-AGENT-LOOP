export interface HealthResponse {
  status: "healthy";
  application: string;
  version: string;
  mode: "development";
  model_status: "unavailable";
  prediction_enabled: boolean;
  synthetic_only: boolean;
}
