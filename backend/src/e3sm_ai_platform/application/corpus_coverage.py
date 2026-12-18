"""Deterministic retrieval, citation, and refusal scoring for a local corpus build."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from math import ceil
from pathlib import Path
from statistics import fmean, median
from time import perf_counter
from typing import Literal
from uuid import uuid4

from llama_index.core.evaluation.retrieval.metrics import MRR, Recall
from pydantic import BaseModel, ConfigDict

from e3sm_ai_platform.application.generation import generate_response
from e3sm_ai_platform.application.service import MIN_SEARCH_K, AssistService
from e3sm_ai_platform.domain.models import Citation, Evidence, QueryRequest
from e3sm_ai_platform.infrastructure.settings import DEFAULT_EMBEDDING_MODEL, Settings
from e3sm_ai_platform.knowledge.corpus_build import runtime_entries
from e3sm_ai_platform.knowledge.curation import SCHEMA_VERSION, CurationValidationError

SEARCH_K = MIN_SEARCH_K
ANSWER_TOP_K = 4
RETRIEVAL_CUTOFFS = (4, SEARCH_K)
BENCHMARK_MODES = ("lexical", "semantic", "hybrid")
_PROGRESS_INTERVAL = 10
_logger = logging.getLogger(__name__)


class CoverageQuestion(BaseModel):
    """A representative question and the documents that should support it.

    Attributes
    ----------
    id : str
        Unique question identifier.
    question : str
        Question text as a user would ask it.
    expected_documents : list of str
        Build document IDs that answer the question; empty only when
        ``should_refuse`` is true.
    optional_documents : list of str
        Supporting build document IDs accepted as citations but not required.
    feature, scenario, persona : str or None
        Optional test-design tags (topic area, question type, user type).
    origin : str or None
        Optional provenance label, such as ``"synthetic-37"``.
    should_refuse : bool
        Whether no corpus document answers the question.
    needs_review : bool
        Whether a person should confirm the expected documents or tags.
    review_note : str
        Why the question needs review.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    question: str
    expected_documents: list[str]
    optional_documents: list[str] = []
    feature: str | None = None
    scenario: str | None = None
    persona: str | None = None
    origin: str | None = None
    should_refuse: bool = False
    needs_review: bool = False
    review_note: str = ""


class QuestionSet(BaseModel):
    """Versioned representative questions for coverage checks."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    questions: list[CoverageQuestion]


class QuestionCoverage(BaseModel):
    """Response, evidence, and deterministic scores for one question."""

    id: str
    question: str
    should_refuse: bool
    answer: str
    insufficient_evidence: bool
    route: str
    ranked_candidates: list[Evidence]
    citations: list[Citation]
    latency_seconds: float
    recall_at: dict[int, float] | None
    mrr_at: dict[int, float] | None
    cited_recall: float | None
    cited_precision: float | None
    expected: list[str]
    retrieved: list[str]
    cited: list[str]
    expected_retrieved: list[str]
    expected_cited: list[str]
    optional: list[str] = []
    accepted_cited: list[str] = []


class CoverageRun(BaseModel):
    """Coverage results and effective settings for one retrieval configuration."""

    run_id: str
    retrieval_mode: str
    embedding_model: str | None
    generator: Literal["deterministic"] = "deterministic"
    reranker: None = None
    lexical_min_coverage: float
    lexical_min_score: float
    semantic_min_score: float
    lexical_weight: float
    semantic_weight: float
    search_k: int = SEARCH_K
    answer_top_k: int = ANSWER_TOP_K
    expected_total: int
    expected_retrieved_total: int
    questions_citing_expected: int
    answerable_count: int
    should_refuse_count: int
    false_refusal_count: int
    false_answer_count: int
    no_citation_count: int
    recall_at: dict[int, float | None]
    mrr_at: dict[int, float | None]
    cited_recall: float | None
    cited_precision: float | None
    false_refusal_rate: float | None
    false_answer_rate: float | None
    latency_p50_seconds: float | None
    latency_p95_seconds: float | None
    questions: list[QuestionCoverage]


class CoverageReport(BaseModel):
    """Versioned benchmark report with shared inputs and one entry per run."""

    schema_version: Literal[2] = 2
    snapshot_sha256: str
    questions_sha256: str
    code_revision: str | None
    working_tree_dirty: bool | None
    runs: list[CoverageRun]


def load_questions(path: Path | str) -> QuestionSet:
    """Load a question set and reject duplicate or empty entries.

    Parameters
    ----------
    path : Path or str
        Question set JSON, such as ``corpus/questions.json``.

    Returns
    -------
    QuestionSet
        The validated question set.

    Raises
    ------
    CurationValidationError
        If the file is invalid or has duplicate IDs, blank questions,
        answerable questions without expected documents, or should-refuse
        questions with expected documents.
    """
    return _read_questions(path)[0]


def measure_coverage(
    build_root: Path | str,
    questions_path: Path | str,
    *,
    retrieval_modes: Sequence[str] = ("lexical",),
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    code_revision: str | None = None,
    working_tree_dirty: bool | None = None,
) -> CoverageReport:
    """Run both question groups against a build and report deterministic scores.

    Parameters
    ----------
    build_root : Path or str
        Verified build directory written by ``curate``.
    questions_path : Path or str
        Question set JSON, such as ``corpus/questions.json``.
    retrieval_modes : sequence of str
        Configurations to benchmark, in run order.
    embedding_model : str
        Hugging Face model ID or local model directory for dense retrieval.
    code_revision : str or None
        Git revision to record in the report.
    working_tree_dirty : bool or None
        Whether local changes may affect reproducibility.

    Returns
    -------
    CoverageReport
        Shared input hashes and per-run results.

    Raises
    ------
    CurationValidationError
        If benchmark inputs are invalid or the questions name absent documents.
    """
    if not retrieval_modes or any(mode not in BENCHMARK_MODES for mode in retrieval_modes):
        raise CurationValidationError("select at least one valid retrieval mode")
    _logger.info("Validating the question set and corpus build...")
    questions, questions_sha256 = _read_questions(questions_path)
    root = Path(build_root)
    entries = runtime_entries(root)
    snapshot_sha256 = hashlib.sha256((root / "captured" / "snapshot.json").read_bytes()).hexdigest()
    known = {entry.source_id for entry in entries}
    labeled = {
        doc
        for question in questions.questions
        for doc in (*question.expected_documents, *question.optional_documents)
    }
    missing = sorted(labeled - known)
    if missing:
        raise CurationValidationError(f"question documents not in build: {', '.join(missing)}")

    runs = []
    question_count = len(questions.questions)
    for index, mode in enumerate(retrieval_modes, start=1):
        _logger.info("Run %d/%d (%s): building the index...", index, len(retrieval_modes), mode)
        settings = Settings(retrieval_mode=mode, embedding_model=embedding_model)
        service = AssistService(generator=generate_response, settings=settings, entries=entries)
        _logger.info("%s: scoring %d questions...", mode, question_count)
        results = []
        for completed, question in enumerate(questions.questions, start=1):
            results.append(_measure(service, question))
            if completed % _PROGRESS_INTERVAL == 0 or completed == question_count:
                _logger.info("%s: %d/%d questions scored", mode, completed, question_count)
        runs.append(_summarize(settings, results))

    return CoverageReport(
        snapshot_sha256=snapshot_sha256,
        questions_sha256=questions_sha256,
        code_revision=code_revision,
        working_tree_dirty=working_tree_dirty,
        runs=runs,
    )


def _read_questions(path: Path | str) -> tuple[QuestionSet, str]:
    try:
        payload = Path(path).read_bytes()
        questions = QuestionSet.model_validate_json(payload)
    except (OSError, ValueError) as error:
        raise CurationValidationError(f"invalid question set: {error}") from error
    ids = [question.id for question in questions.questions]
    failures = ["duplicate question IDs"] if len(ids) != len(set(ids)) else []
    for question in questions.questions:
        if not question.question.strip():
            failures.append(f"blank question: {question.id}")
        if question.should_refuse and question.expected_documents:
            failures.append(f"should-refuse question has expected documents: {question.id}")
        if not question.should_refuse and not question.expected_documents:
            failures.append(f"no expected documents: {question.id}")
        if question.should_refuse and question.optional_documents:
            failures.append(f"should-refuse question has optional documents: {question.id}")
        if set(question.expected_documents).intersection(question.optional_documents):
            failures.append(f"expected and optional documents overlap: {question.id}")
    if failures:
        raise CurationValidationError("; ".join(failures))

    return questions, hashlib.sha256(payload).hexdigest()


def _measure(service: AssistService, question: CoverageQuestion) -> QuestionCoverage:
    request = QueryRequest(question=question.question, top_k=ANSWER_TOP_K)
    started = perf_counter()
    response, candidates = service.query_with_candidates(request)
    elapsed = perf_counter() - started

    ranked = [item.source.source_id for item in candidates[:SEARCH_K]]
    retrieved = list(dict.fromkeys(ranked))
    cited = sorted({citation.source_id for citation in response.citations})
    expected = sorted(set(question.expected_documents))
    optional = sorted(set(question.optional_documents))
    accepted = set(expected).union(optional)
    expected_cited = sorted(set(expected).intersection(cited))
    accepted_cited = sorted(accepted.intersection(cited))
    recall_at, mrr_at = _retrieval_scores(expected, ranked) if expected else (None, None)

    return QuestionCoverage(
        id=question.id,
        question=question.question,
        should_refuse=question.should_refuse,
        answer=response.answer,
        insufficient_evidence=response.insufficient_evidence,
        route=response.route.value,
        ranked_candidates=candidates[:SEARCH_K],
        citations=response.citations,
        latency_seconds=elapsed,
        recall_at=recall_at,
        mrr_at=mrr_at,
        cited_recall=len(expected_cited) / len(expected) if expected else None,
        cited_precision=len(accepted_cited) / len(cited) if expected and cited else None,
        expected=expected,
        retrieved=retrieved,
        cited=cited,
        expected_retrieved=sorted(set(expected).intersection(retrieved)),
        expected_cited=expected_cited,
        optional=optional,
        accepted_cited=accepted_cited,
    )


def _retrieval_scores(
    expected: list[str], ranked: list[str]
) -> tuple[dict[int, float], dict[int, float]]:
    recall = Recall()
    mrr = MRR()
    return (
        {
            k: recall.compute(expected_ids=expected, retrieved_ids=ranked[:k]).score
            if ranked
            else 0.0
            for k in RETRIEVAL_CUTOFFS
        },
        {
            k: mrr.compute(expected_ids=expected, retrieved_ids=ranked[:k]).score if ranked else 0.0
            for k in RETRIEVAL_CUTOFFS
        },
    )


def _summarize(settings: Settings, results: list[QuestionCoverage]) -> CoverageRun:
    answerable = [result for result in results if not result.should_refuse]
    should_refuse = [result for result in results if result.should_refuse]
    false_refusals = sum(result.insufficient_evidence for result in answerable)
    false_answers = sum(not result.insufficient_evidence for result in should_refuse)
    times = sorted(result.latency_seconds for result in results)

    return CoverageRun(
        run_id=uuid4().hex,
        retrieval_mode=settings.retrieval_mode,
        embedding_model=settings.embedding_model if settings.retrieval_mode != "lexical" else None,
        lexical_min_coverage=settings.retrieval_lexical_min_coverage,
        lexical_min_score=settings.retrieval_lexical_min_score,
        semantic_min_score=settings.retrieval_semantic_min_score,
        lexical_weight=settings.retrieval_lexical_weight,
        semantic_weight=settings.retrieval_semantic_weight,
        expected_total=sum(len(result.expected) for result in answerable),
        expected_retrieved_total=sum(len(result.expected_retrieved) for result in answerable),
        questions_citing_expected=sum(bool(result.expected_cited) for result in answerable),
        answerable_count=len(answerable),
        should_refuse_count=len(should_refuse),
        false_refusal_count=false_refusals,
        false_answer_count=false_answers,
        no_citation_count=sum(not result.cited for result in answerable),
        recall_at={
            k: _mean([r.recall_at[k] for r in answerable if r.recall_at is not None])
            for k in RETRIEVAL_CUTOFFS
        },
        mrr_at={
            k: _mean([r.mrr_at[k] for r in answerable if r.mrr_at is not None])
            for k in RETRIEVAL_CUTOFFS
        },
        cited_recall=_mean([r.cited_recall for r in answerable if r.cited_recall is not None]),
        cited_precision=_mean(
            [r.cited_precision for r in answerable if r.cited_precision is not None]
        ),
        false_refusal_rate=false_refusals / len(answerable) if answerable else None,
        false_answer_rate=false_answers / len(should_refuse) if should_refuse else None,
        latency_p50_seconds=median(times) if times else None,
        latency_p95_seconds=times[ceil(0.95 * len(times)) - 1] if times else None,
        questions=results,
    )


def _mean(values: list[float]) -> float | None:
    return fmean(values) if values else None
