# How E3SM Assist works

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

See [Architecture](../dev/architecture.md) for routing, ingestion, retrieval scoring, and evidence thresholds.
