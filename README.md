# E3SM AI Platform

E3SM AI Platform is a shared, provider-independent AI backend for E3SM knowledge retrieval, LLM access, and agentic workflows in scientific applications. Its current prototype powers **E3SM Assist**, a chat application that answers E3SM questions using curated documentation.

Answers include citations and source provenance. When the available evidence is insufficient, the application explicitly says so.

> [!NOTE]
> This prototype is actively evolving as project needs and evaluation findings inform its scope and design. It is not yet a complete E3SM documentation service or a production operational assistant.

## Quickstart

### Prerequisites

- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- Node.js 22 and npm

### Start the application

From the repository root, install dependencies, configure the backend environment, and start the API:

```bash
make sync
make backend-env
make backend-start
```

In a second terminal, start the web client:

```bash
make frontend-start
```

Open the local URL printed by Vite.

To query the API directly:

```bash
curl -X POST http://localhost:8000/query \
  -H 'Content-Type: application/json' \
  -d '{"question":"How do I choose an E3SM compset?"}'
```

After dependencies are installed, the default backend and its tests run offline with the bundled corpus, lexical retrieval, and deterministic responses. The [response-contract suite](evaluation/README.md) downloads a pinned corpus release.

`make backend-env` creates `backend/.env` from `backend/.env.example` when it
does not already exist. It never overwrites an existing local configuration.

See [Developer setup](docs/dev/setup.md) for optional retrieval modes and LLM provider configuration (any OpenAI-compatible gateway such as LivAI or GitHub Copilot, plus Argo at ANL).

## Features

### E3SM Assist frontend

- **Chat interface:** React/TypeScript UI with loading and error states.
- **Answer inspection:** Citations, expandable evidence, and route/source debugging.

### Backend and inference

- **Query API:** FastAPI `POST /query` endpoint with deterministic routing.
- **Response generation:** Deterministic generation by default and as a fallback, with optional backend-only LLM providers: any OpenAI-compatible gateway (LivAI, GitHub Copilot, Azure OpenAI, vLLM) or Argo (ANL) through its gateway API.
- **Insufficient-evidence handling:** Explicit responses when the available evidence cannot support an answer.
- **Extensible interfaces:** Provider-independent retrieval and generation, with extension points for future web and operational connectors. Live connectors are not bundled.

### Knowledge and retrieval

- **Curated corpus:** The bundled default covers E3SM setup and run guidance, EAM, EAMxx, ELM, E3SM Diagnostics, and E3SM-Unified. The [expanded corpus](corpus/README.md), loadable via `CORPUS_PATH`, adds CIME and MPAS documentation, E3SM Data Docs, tools such as zppy, zstash, and xCDAT, and selected run scripts, machine configurations, and NCO manual excerpts.
- **Retrieval modes:** Deterministic lexical retrieval by default, with optional semantic and hybrid modes using LlamaIndex and Hugging Face embeddings.
- **Evidence checks:** Relevance filtering, source provenance, and citations.

### Evaluation and observability

- **Behavior validation:** Deterministic pytest fixtures check routing, evidence, and citations.
- **Request monitoring:** Structured JSON logs, request IDs, and OpenTelemetry tracing with privacy-preserving defaults.
- **Local trace inspection:** Optional OpenTelemetry Collector and Jaeger stack.

## How it works

The frontend sends questions to `POST /query`. During development, Vite proxies these requests to the backend.

```mermaid
flowchart TD
    UI["E3SM Assist frontend"] -->|POST /query| API["FastAPI backend"]
    API --> Router["Deterministic routing"]
    Router --> Retrieval["Retrieval and evidence checks"]
    Corpus["Local curated corpus"] --> Retrieval
    Router --> Insufficient["Insufficient-evidence response"]
    Retrieval -->|Accepted evidence| Generation["Response generation"]
    Retrieval -->|Insufficient evidence| Insufficient
    Generation -. Optional .-> OpenAI["OpenAI-compatible gateway"]
    Generation -. Optional .-> Argo["Argo (ANL) gateway"]
    Generation --> Answer["Answer with citations and provenance"]
    Answer --> UI
    Insufficient --> UI
```

For supported documentation questions, the backend:

1. Retrieves and ranks passages from the curated corpus.
2. Applies relevance and coherence checks to select acceptable evidence.
3. Generates a response using the deterministic generator or an optional LLM provider (OpenAI-compatible or Argo).
4. Returns the answer with citations, provenance, and route/debug metadata.

Unsupported questions or questions without adequate evidence receive an explicit insufficient-evidence response.

The default `lexical` mode does not initialize or download an embedding model. Optional `semantic` mode uses dense embeddings; `hybrid` mode combines lexical and semantic relevance.

Ingestion runs separately from queries: source records are normalized, chunked, and stored for retrieval, with embeddings handled through an abstraction. The application does not fetch documentation at request time.

See [Architecture](docs/dev/architecture.md) for routing, ingestion, retrieval scoring, and evidence thresholds.

## Development commands

| Task                                                                 | Command                                                              |
| -------------------------------------------------------------------- | -------------------------------------------------------------------- |
| Synchronize all Python and frontend dependencies                     | `make sync`                                                          |
| Create `backend/.env` from the example when absent                   | `make backend-env`                                                   |
| Synchronize backend Python dependencies only                         | `make backend-sync`                                                  |
| Synchronize frontend dependencies only                               | `make frontend-sync`                                                 |
| Run backend and evaluation tests, lint, and type checks              | `make check`                                                         |
| Run frontend tests, lint, type checks, and production build          | `make frontend-test frontend-lint frontend-typecheck frontend-build` |
| Start the API                                                        | `make backend-start`                                                 |
| Start the web client                                                 | `make frontend-start`                                                |
| Remove generated builds, retrieval data, caches, and Python bytecode | `make clean`                                                         |
| Build the local corpus from `corpus/sources.json` (uses the network) | `make corpus-curate`                                                 |
| Rebuild the local corpus reusing unchanged files from an earlier build | `make corpus-curate CACHE_FROM=<dir>`                               |
| Report upstream updates per source refresh policy (uses the network) | `make corpus-check-updates`                                          |
| Compare a baseline build with the local build and write `changes.json` | `make corpus-diff BASELINE=<dir>`                                   |
| Validate the local corpus build offline                              | `make corpus-validate`                                               |
| Report representative-question coverage of the local corpus          | `make corpus-coverage`                                               |
| Record review approval on the verified local corpus build            | `make corpus-approve`                                                |
| Export the local corpus for `CORPUS_PATH` in `backend/.env`          | `make corpus-export`                                                 |
| Write full and runtime archives for an approved corpus build         | `make corpus-package VERSION=<label>`                                |
| Check the packaged corpus archives and checksums offline             | `make corpus-verify-release VERSION=<label>`                         |
| Start the local tracing stack                                        | `make observability-up`                                              |
| Check tracing stack status                                           | `make observability-status`                                          |
| View tracing stack logs                                              | `make observability-logs`                                            |
| Stop the tracing stack                                               | `make observability-down`                                            |

The optional tracing stack uses Docker Compose. See [Observability](docs/dev/observability.md) for setup.

## Project layout

| Directory               | Contents                                                                               |
| ----------------------- | -------------------------------------------------------------------------------------- |
| `backend/`              | FastAPI service, ingestion, retrieval, routing, generation, and integration interfaces |
| `frontend/`             | React, TypeScript, and Vite chat client                                                |
| `evaluation/`           | Deterministic question fixtures and scoring checks                                     |
| `deploy/observability/` | Local OpenTelemetry Collector and Jaeger configuration                                 |
| `docs/`                 | User and developer documentation, prototype status, and roadmap                        |

## Limitations

- The [curated corpus](docs/corpus/curation.md) covers selected E3SM components and tools at pinned revisions, not all tools or the latest upstream documentation. Answer quality depends on coverage, chunking, and retrieval configuration.
- Web and operational connectors are extension points without bundled live production implementations.
- Authentication, access control, and persistent conversation history are not implemented.
- The optional OpenAI-compatible provider requires a backend-only API key and base URL; optional Argo requires an ANL username and the ANL network. Never place secrets in the frontend or commit them. See [Developer setup](docs/dev/setup.md).

## Documentation

- [Documentation index](docs/README.md)
- [Usage guide](docs/user/usage.md)
- [Developer setup](docs/dev/setup.md)
- [Architecture](docs/dev/architecture.md)
- [Evaluation](evaluation/README.md)
- [Observability](docs/dev/observability.md)
- [Corpus curation](docs/corpus/curation.md)
- [Corpus release workflow](docs/corpus/release.md)
