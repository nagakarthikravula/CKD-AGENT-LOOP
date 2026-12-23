
# Jatayuu – CKD Application Architecture

## Objective

Develop an independent full-stack application for the CKD Agent Loop project, capable of future integration with an independently approved machine-learning model.

## Architecture

The application follows a modular monolith architecture.

React Frontend → FastAPI Backend → Application Services → Database and Integration Adapters.

## Technology Stack

- Python 3.12
- FastAPI and Pydantic
- React and TypeScript
- Vite
- SQLite and SQLAlchemy (planned)
- Pytest
- Git and GitHub

## Development Boundary

The application can be developed independently of the ML pipeline, autonomous Agent and deterministic Judge.

No model training, optimization, evaluation, champion selection or approval occurs within the current application.

## Model Serving Boundary

Predictions remain disabled until an authorized model artifact, authoritative feature schema, fitted preprocessing pipeline and final approval evidence are available.

Missing or invalid approval evidence must prevent model activation.

## User Roles

- Administrator
- Clinical Staff

Authentication and authorization will be implemented in subsequent phases.

## Visual Design

The uploaded green-themed Jatayuu – CKD UI suite is the primary visual design reference.

## Data Restrictions

Only synthetic data is permitted for application development and demonstration.

The application is a research prototype and is not clinically validated.

## Current Phase

APP-A02 — Project Architecture, Repository Initialization and Application Scaffolding.

## Open Integration Decisions

- Approved-model artifact format
- Authoritative feature schema
- Python inference compatibility
- Risk classification thresholds
- Explanation output contract
- Agent and Judge event schemas
