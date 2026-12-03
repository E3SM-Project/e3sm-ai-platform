"""Synchronous E3SM Assist evaluator adapter."""

from __future__ import annotations

import os
from dataclasses import replace
from functools import lru_cache
from typing import Any

from e3sm_ai_platform.application.generation import generate_response
from e3sm_ai_platform.application.service import AssistService
from e3sm_ai_platform.domain.models import QueryRequest
from e3sm_ai_platform.infrastructure.settings import Settings, load_settings


def evaluate(question: str) -> dict[str, Any]:
    """Evaluate a question using the bundled corpus.

    Parameters
    ----------
    question : str
        Question to evaluate.

    Returns
    -------
    dict[str, Any]
        E3SM Assist evaluator mapping.
    """
    return _evaluate(_service(), question)


def evaluate_curated(question: str) -> dict[str, Any]:
    """Evaluate a question with the staged release corpus and lexical retrieval.

    Parameters
    ----------
    question : str
        Question to evaluate.

    Returns
    -------
    dict[str, Any]
        E3SM Assist evaluator mapping.

    Raises
    ------
    RuntimeError
        If ``EVALUATION_CORPUS_PATH`` is unset or empty.
    """
    corpus_path = os.environ.get("EVALUATION_CORPUS_PATH")
    if not corpus_path:
        raise RuntimeError("Set EVALUATION_CORPUS_PATH or run make evaluation-test")

    return _evaluate(_curated_service(corpus_path), question)


@lru_cache(maxsize=1)
def _service() -> AssistService:
    """Return the evaluator's cached application service without HTTP wiring.

    Generation is pinned to the deterministic generator regardless of
    ``INFERENCE_BACKEND``. The suite asserts routing, evidence, and citation
    behavior, none of which depend on provider wording, and a developer with
    any LLM provider configured in ``backend/.env`` would otherwise turn every
    run into live, non-reproducible, billable model calls. A local
    ``CORPUS_PATH`` must not change this adapter's bundled corpus.
    """
    settings = replace(load_settings(), corpus_path=None)
    return AssistService(generator=generate_response, settings=settings)


@lru_cache(maxsize=1)
def _curated_service(corpus_path: str) -> AssistService:
    return AssistService(generator=generate_response, settings=Settings(corpus_path=corpus_path))


def _evaluate(service: AssistService, question: str) -> dict[str, Any]:
    response = service.query(QueryRequest(question=question, top_k=6, include_evidence=True))
    evidence = [item.model_dump(mode="json") for item in response.retrieved_evidence]

    return {
        "answer": response.answer,
        "route": response.route.value,
        "retrieved_evidence": evidence,
        "citations": [item.model_dump(mode="json") for item in response.citations],
        "insufficient_evidence": response.insufficient_evidence,
    }
