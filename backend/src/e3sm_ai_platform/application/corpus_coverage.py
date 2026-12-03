"""Deterministic retrieval, citation, and refusal scoring for a local corpus build."""

from __future__ import annotations

import hashlib
from math import ceil
from pathlib import Path
from statistics import fmean, median
from time import perf_counter

from llama_index.core.evaluation.retrieval.metrics import MRR, Recall
from pydantic import BaseModel, ConfigDict

from e3sm_ai_platform.application.generation import generate_response
from e3sm_ai_platform.application.service import MIN_SEARCH_K, AssistService
from e3sm_ai_platform.domain.models import Citation, Evidence, QueryRequest
from e3sm_ai_platform.infrastructure.settings import Settings
from e3sm_ai_platform.knowledge.corpus_build import runtime_entries
from e3sm_ai_platform.knowledge.curation import SCHEMA_VERSION, CurationValidationError

SEARCH_K = MIN_SEARCH_K
ANSWER_TOP_K = 4
RETRIEVAL_CUTOFFS = (4, SEARCH_K)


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


class CoverageReport(BaseModel):
    """Coverage results for every question against one corpus build."""

    schema_version: int = SCHEMA_VERSION
    snapshot_sha256: str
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
    try:
        questions = QuestionSet.model_validate_json(Path(path).read_bytes())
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

    return questions


def measure_coverage(build_root: Path | str, questions_path: Path | str) -> CoverageReport:
    """Run both question groups against a build and report deterministic scores.

    Parameters
    ----------
    build_root : Path or str
        Build directory written by ``curate``.
    questions_path : Path or str
        Question set JSON, such as ``corpus/questions.json``.

    Returns
    -------
    CoverageReport
        Per-question retrieved and cited documents and overall totals.

    Raises
    ------
    CurationValidationError
        If the question set is invalid or names documents absent from the build.
    """
    root = Path(build_root)
    questions = load_questions(questions_path).questions
    entries = runtime_entries(root)
    known = {entry.source_id for entry in entries}
    labeled = {
        doc
        for question in questions
        for doc in (*question.expected_documents, *question.optional_documents)
    }
    missing = sorted(labeled - known)
    if missing:
        raise CurationValidationError(f"question documents not in build: {', '.join(missing)}")

    service = AssistService(generator=generate_response, settings=Settings(), entries=entries)
    results = [_measure(service, question) for question in questions]

    return _summarize(_sha256_file(root / "captured" / "snapshot.json"), results)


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


def _summarize(snapshot_sha256: str, results: list[QuestionCoverage]) -> CoverageReport:
    answerable = [result for result in results if not result.should_refuse]
    should_refuse = [result for result in results if result.should_refuse]
    false_refusals = sum(result.insufficient_evidence for result in answerable)
    false_answers = sum(not result.insufficient_evidence for result in should_refuse)
    times = sorted(result.latency_seconds for result in results)

    return CoverageReport(
        snapshot_sha256=snapshot_sha256,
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


def _sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()
