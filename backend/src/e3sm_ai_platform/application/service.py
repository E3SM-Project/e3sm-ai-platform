"""Application service for retrieval-backed E3SM Assist responses."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from opentelemetry import trace

from e3sm_ai_platform.application.generation import generate_response
from e3sm_ai_platform.application.routing import DeterministicRouter
from e3sm_ai_platform.domain.models import (
    CorpusEntry,
    Evidence,
    QueryRequest,
    QueryResponse,
    RouteName,
)
from e3sm_ai_platform.infrastructure.settings import Settings, load_settings
from e3sm_ai_platform.integrations.argo import build_generator as build_argo_generator
from e3sm_ai_platform.integrations.openai_compatible import (
    build_generator as build_openai_compatible_generator,
)
from e3sm_ai_platform.knowledge.corpus import (
    chunk_corpus,
    corpus_snapshot_id,
    corpus_summary,
    load_corpus,
)
from e3sm_ai_platform.knowledge.interfaces import VectorStore
from e3sm_ai_platform.knowledge.retrieval import build_retriever

MIN_SEARCH_K = 8


class Generator(Protocol):
    """Callable interface for generating query responses."""

    def __call__(
        self,
        question: str,
        route: RouteName,
        evidence: list[Evidence],
        include_evidence: bool,
        reason: str,
    ) -> QueryResponse:
        """Generate a response from an accepted route and evidence."""


def build_provider_generator(settings: Settings) -> Generator | None:
    """Return the configured provider generator, or None for deterministic output.

    Exactly one provider can be active because ``INFERENCE_BACKEND`` names a
    single value. Each builder re-checks its own enablement, so an unset or
    unrecognized value falls through to deterministic generation rather than
    failing a request.
    """
    return build_openai_compatible_generator(settings) or build_argo_generator(settings)


class AssistService:
    """Application service wiring retrieval, routing, and response generation."""

    def __init__(
        self,
        retriever: VectorStore | None = None,
        router: DeterministicRouter | None = None,
        generator: Generator | None = None,
        settings: Settings | None = None,
        entries: list[CorpusEntry] | None = None,
    ) -> None:
        self.settings = settings or load_settings()
        corpus_path = self.settings.corpus_path
        self.entries = (
            entries
            if entries is not None
            else load_corpus(Path(corpus_path) if corpus_path else None)
        )
        self.corpus_snapshot_id = corpus_snapshot_id(self.entries)
        self.chunks = chunk_corpus(self.entries)
        self.store = retriever or build_retriever(self.settings)
        if retriever is None:
            self.store.add(self.chunks)
        self.router = router or DeterministicRouter()
        self.generator = generator or build_provider_generator(self.settings) or generate_response

    def query(self, request: QueryRequest) -> QueryResponse:
        """Answer a request using retrieval, routing, and generation."""
        response, _ = self.query_with_candidates(request)

        return response

    def query_with_candidates(self, request: QueryRequest) -> tuple[QueryResponse, list[Evidence]]:
        """Answer a request and return the raw ranked candidates for offline scoring.

        Parameters
        ----------
        request : QueryRequest
            Question and evidence limit.

        Returns
        -------
        tuple[QueryResponse, list[Evidence]]
            The response and the candidates before evidence acceptance.
        """
        tracer = trace.get_tracer(__name__)
        with tracer.start_as_current_span("assist.query") as query_span:
            query_span.set_attribute("assist.top_k", request.top_k)
            query_span.set_attribute("rag.corpus_snapshot_id", self.corpus_snapshot_id)
            query_span.set_attribute("assist.include_evidence", request.include_evidence)
            with tracer.start_as_current_span("rag.retrieve") as retrieve_span:
                candidates = self.store.search(request.question, max(request.top_k, MIN_SEARCH_K))
                retrieve_span.set_attribute("rag.candidate_count", len(candidates))
                if candidates:
                    retrieve_span.set_attribute("rag.top_score", candidates[0].score)
            with tracer.start_as_current_span("rag.accept") as accept_span:
                accepted = self._accepted_evidence(request.question, candidates, request.top_k)
                accept_span.set_attribute("rag.accepted_count", len(accepted))
                if accepted:
                    accept_span.set_attribute("rag.accepted_top_score", accepted[0].score)
            with tracer.start_as_current_span("assist.route") as route_span:
                decision = self.router.route(request.question, accepted)
                route_span.set_attribute("assist.route", decision.route.value)
            evidence = accepted if decision.route.value == "curated" else candidates
            with tracer.start_as_current_span("generation.generate") as generate_span:
                response = self.generator(
                    question=request.question,
                    route=decision.route,
                    evidence=evidence,
                    include_evidence=request.include_evidence,
                    reason=decision.reason,
                )
                generate_span.set_attribute("generation.route", response.route.value)
                generate_span.set_attribute("generation.mode", response.generation_mode.value)
                generate_span.set_attribute(
                    "generation.provider_fallback",
                    bool(
                        response.debug.get("provider_fallback")
                        or response.debug.get("argo_fallback")
                    ),
                )
                generate_span.set_attribute(
                    "generation.provider_used",
                    bool(response.debug.get("provider_used") or response.debug.get("argo_used")),
                )

            return response, candidates

    def health(self) -> dict[str, object]:
        """Return service health and loaded corpus statistics and snapshot ID."""
        corpus = {**corpus_summary(self.entries), "snapshot_id": self.corpus_snapshot_id}
        return {"status": "ok", "corpus": corpus, "chunks": len(self.chunks)}

    def _accepted_evidence(
        self,
        question: str,
        candidates: list[Evidence],
        top_k: int,
    ) -> list[Evidence]:
        accepted = getattr(self.store, "accepted", None)
        if callable(accepted):
            result = accepted(question, candidates, top_k)
            if isinstance(result, list):
                return result
        return candidates[:top_k]
