# E3SM AI Platform documentation

This directory is the documentation entry point for the current E3SM AI Platform
prototype, focused on E3SM Assist.

## User

- [Usage guide](user/usage.md): run the prototype locally and submit assistant
  questions.

## Development

- [Setup](dev/setup.md): install dependencies, configure local services, and
  run validation commands.
- [Architecture](dev/architecture.md): current backend, frontend, retrieval,
  routing, generation, and extension boundaries.
- [Observability](dev/observability.md): observability guidance and local
  tracing workflow.

## Corpus

- [Curation](corpus/curation.md): source scope, reproducible local corpus
  builds, question coverage, and opt-in runtime use.
- [Review checklist](corpus/review.md): steps to approve and package a corpus
  build.
- [Release workflow](corpus/release.md): reviewer-gated GitHub Actions
  publication of versioned corpus releases.
- [Refresh workflow](corpus/refresh.md): per-source refresh and retention
  policies, the scheduled update check, incremental rebuilds, and the
  `changes.json` contract for downstream indexes.

## Evaluation

- [Evaluation](../evaluation/README.md): contract tests, scoring, and synthetic questions.

## Repository areas

- `backend/`: FastAPI E3SM Assist service and packaged evaluator adapter.
- `frontend/`: React, TypeScript, and Vite chat UI.
- `evaluation/`: independent deterministic pytest suite for response-contract
  checks.
