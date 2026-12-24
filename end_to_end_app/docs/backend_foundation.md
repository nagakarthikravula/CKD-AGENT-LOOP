
# APP-A03 — Backend Foundation

## Objective

Establish a modular, configurable and testable FastAPI backend for the Jatayuu – CKD application.

## Architecture

API routes call application services. Shared infrastructure is maintained in the core package. Future persistence and external integration responsibilities remain separated.

## Implemented modules

- Centralized environment configuration.
- Development-mode configuration validation.
- Structured JSON logging.
- Unique request identifiers.
- Application startup and shutdown lifecycle.
- Structured error responses.
- Versioned API routing.
- Backward-compatible health endpoint.
- Model availability service.

## API endpoints

| Method | Endpoint                | Expected behaviour            |
| ------ | ----------------------- | ----------------------------- |
| GET    | /                       | Application information       |
| GET    | /api/health             | Application health            |
| GET    | /api/v1/health          | Versioned application health  |
| GET    | /api/models/approved    | HTTP 503 — Model unavailable |
| GET    | /api/v1/models/approved | HTTP 503 — Model unavailable |
| GET    | /docs                   | OpenAPI documentation         |

## Configuration

Settings are loaded from application defaults, the optional root .env file and process environment variables.

Process environment variables take precedence.

Only development mode is supported.

Prediction activation is rejected.

## Logging

Application and request logs use structured JSON. Request logs contain a unique request ID, HTTP method, response status and execution duration.

Request bodies and sensitive patient information are not intentionally logged.

## Safety boundary

No trained model is loaded.

No predictions are generated.

No Agent or Judge components are executed.

No approved-model evidence is fabricated.

The model availability endpoint returns an explicit unavailable response.

## Testing

The regression target consists of seven existing application tests and twelve additional backend foundation tests.

Actual test results must be recorded after local execution.

## Limitations

Database connectivity, authentication, authorization, approved-model verification, actual inference and clinical assessment functionality remain outside the current implementation scope.

This application is a synthetic-data research prototype and is not clinically validated.
