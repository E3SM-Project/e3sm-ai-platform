"""Tests for representative-question coverage of local corpus builds."""

import hashlib
import json
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from e3sm_ai_platform.application import corpus_coverage
from e3sm_ai_platform.application.corpus_coverage import load_questions, measure_coverage
from e3sm_ai_platform.knowledge import retrieval
from e3sm_ai_platform.knowledge.corpus_build import curate
from e3sm_ai_platform.knowledge.curation import CurationValidationError
from e3sm_ai_platform.knowledge.retrieval import InMemoryVectorStore

REPOSITORY = Path(__file__).parents[2]
REVISION = "0123456789abcdef0123456789abcdef01234567"
RAW = f"https://raw.githubusercontent.com/example/docs/{REVISION}"
FILES = {
    f"{RAW}/setup.md": b"# Setup\n\nRun case.setup after xmlchange to configure the case.\n",
    f"{RAW}/submit.md": b"# Submit\n\nRun case.submit to submit the job to the batch queue.\n",
}


def _build(tmp_path):
    """Curate a two-document build with an in-memory fetcher."""
    source = {
        "id": "docs",
        "identity": "Example docs",
        "owner": "Example owner",
        "maintainer": "@reviewer",
        "repository_url": "https://github.com/example/docs",
        "revision": REVISION,
        "release": "1.0",
        "redistribution": "BSD-3-Clause",
        "license_url": "https://example.test/license",
        "refresh": {"track": "release", "cadence": "quarterly"},
        "retention": {"policy": "replace"},
        "documents": [{"id": "setup", "path": "setup.md"}, {"id": "submit", "path": "submit.md"}],
    }
    scope = tmp_path / "sources.json"
    scope.write_text(
        json.dumps({"manifest_version": 3, "request_interval_seconds": 1, "sources": [source]}),
        encoding="utf-8",
    )
    root = tmp_path / "build"
    listing = {
        url.removeprefix(f"{RAW}/"): hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
        for url, body in FILES.items()
    }
    curate(
        scope,
        root,
        fetch=FILES.__getitem__,
        list_files=lambda source: listing,
        sleep=lambda _: None,
    )
    return root


def _questions(tmp_path, questions):
    """Write a question set file."""
    path = tmp_path / "questions.json"
    path.write_text(json.dumps({"schema_version": 1, "questions": questions}), encoding="utf-8")
    return path


def test_measure_coverage_reports_retrieved_and_cited_documents(tmp_path):
    """Coverage compares retrieval and citations with each question's expectations."""
    root = _build(tmp_path)
    questions = _questions(
        tmp_path,
        [
            {
                "id": "submit",
                "question": "How do I submit the case job?",
                "expected_documents": ["submit"],
            }
        ],
    )

    report = measure_coverage(root, questions).runs[0]

    result = report.questions[0]
    assert result.expected_retrieved == ["submit"]
    assert result.retrieved[0] == "submit"
    assert set(result.expected_cited) <= {"submit"}
    assert report.expected_total == 1
    assert report.expected_retrieved_total == 1
    assert report.recall_at == {4: 1.0, 8: 1.0}
    assert report.mrr_at == {4: 1.0, 8: 1.0}
    assert result.answer
    assert result.ranked_candidates[0].text
    assert report.false_answer_rate is None


def test_optional_documents_are_accepted_citations_without_counting_toward_recall(
    tmp_path, monkeypatch
):
    """Optional citations are accepted but cannot satisfy required coverage."""
    root = _build(tmp_path)
    questions = _questions(
        tmp_path,
        [
            {
                "id": "q",
                "question": "When should I run case.submit?",
                "expected_documents": ["setup"],
                "optional_documents": ["submit"],
            }
        ],
    )

    search = InMemoryVectorStore.search

    def optional_only(self, question, top_k):
        return [item for item in search(self, question, top_k) if item.source.source_id == "submit"]

    monkeypatch.setattr(InMemoryVectorStore, "search", optional_only)
    report = measure_coverage(root, questions).runs[0]
    result = report.questions[0]

    assert result.optional == ["submit"]
    assert "submit" in result.accepted_cited
    assert "submit" not in result.expected_retrieved
    assert "submit" not in result.expected_cited
    assert result.cited_recall == 0.0
    assert result.cited_precision == 1.0
    assert report.expected_total == 1


def test_measure_coverage_rejects_unknown_documents_and_bad_question_sets(tmp_path):
    """Question sets must name build documents and have unique, non-empty entries."""
    root = _build(tmp_path)
    unknown = _questions(
        tmp_path, [{"id": "q", "question": "Submit?", "expected_documents": ["missing"]}]
    )
    with pytest.raises(CurationValidationError, match="not in build: missing"):
        measure_coverage(root, unknown)

    entry = {"id": "q", "question": "Submit?", "expected_documents": ["submit"]}
    with pytest.raises(CurationValidationError, match="not in build: missing"):
        measure_coverage(root, _questions(tmp_path, [{**entry, "optional_documents": ["missing"]}]))
    with pytest.raises(CurationValidationError, match="expected and optional documents overlap"):
        load_questions(_questions(tmp_path, [{**entry, "optional_documents": ["submit"]}]))
    with pytest.raises(CurationValidationError, match="duplicate question IDs"):
        load_questions(_questions(tmp_path, [entry, entry]))
    with pytest.raises(CurationValidationError, match="no expected documents: q"):
        load_questions(_questions(tmp_path, [{**entry, "expected_documents": []}]))


def test_load_questions_requires_empty_documents_only_for_should_refuse(tmp_path):
    """Only should-refuse questions may, and must, omit expected documents."""
    refuse = {"id": "r", "question": "What is E3SMv3's climate sensitivity?"}

    loaded = load_questions(
        _questions(tmp_path, [{**refuse, "expected_documents": [], "should_refuse": True}])
    )

    assert loaded.questions[0].should_refuse
    with pytest.raises(CurationValidationError, match="should-refuse question has expected"):
        load_questions(
            _questions(
                tmp_path, [{**refuse, "expected_documents": ["setup"], "should_refuse": True}]
            )
        )
    with pytest.raises(CurationValidationError, match="should-refuse question has optional"):
        load_questions(
            _questions(
                tmp_path,
                [
                    {
                        **refuse,
                        "expected_documents": [],
                        "optional_documents": ["setup"],
                        "should_refuse": True,
                    }
                ],
            )
        )
    with pytest.raises(CurationValidationError, match="invalid question set"):
        load_questions(_questions(tmp_path, [{**refuse, "expected_documents": [], "tag": "x"}]))


def test_refusal_rates_and_latency_use_both_question_groups(tmp_path, monkeypatch):
    """Refusal rates have separate denominators; latency uses every query."""
    root = _build(tmp_path)
    answerable = {
        "id": "submit",
        "question": "When should I run case.submit?",
        "expected_documents": ["submit"],
    }
    refuse = {
        "id": "refuse",
        "question": "Where is my api key?",
        "expected_documents": [],
        "should_refuse": True,
    }
    questions = _questions(
        tmp_path,
        [
            answerable,
            answerable | {"id": "false-refusal", "question": "zyxwvu qprzz?"},
            refuse,
            refuse | {"id": "false-answer", "question": answerable["question"]},
        ],
    )
    clock = iter([0, 1, 2, 4, 5, 8, 9, 13])
    monkeypatch.setattr(corpus_coverage, "perf_counter", lambda: next(clock))

    report = measure_coverage(root, questions).runs[0]

    assert [result.id for result in report.questions] == [
        "submit",
        "false-refusal",
        "refuse",
        "false-answer",
    ]
    assert report.expected_total == 2
    assert report.false_refusal_count == report.false_answer_count == 1
    assert report.false_refusal_rate == report.false_answer_rate == 0.5
    assert report.latency_p50_seconds == 2.5
    assert report.latency_p95_seconds == 4
    assert report.no_citation_count == 1
    assert report.cited_precision == 0.5
    missed = report.questions[1]
    assert missed.recall_at == missed.mrr_at == {4: 0.0, 8: 0.0}
    assert missed.cited_recall == 0.0
    assert missed.cited_precision is None
    assert report.questions[-1].recall_at is None
    assert report.questions[-1].cited_recall is None


def test_coverage_preserves_raw_ranks_and_searches_once(tmp_path, monkeypatch):
    """Duplicate documents occupy chunk ranks and don't cause a second search."""
    root = _build(tmp_path)
    questions = _questions(
        tmp_path,
        [
            {
                "id": "q",
                "question": "Run case.setup and case.submit?",
                "expected_documents": ["submit"],
            }
        ],
    )
    search = InMemoryVectorStore.search
    calls = []

    def ranked_search(self, question, top_k):
        calls.append(top_k)
        results = {item.source.source_id: item for item in search(self, question, top_k)}
        return [results["setup"]] * 4 + [results["submit"]] * 2

    monkeypatch.setattr(InMemoryVectorStore, "search", ranked_search)
    result = measure_coverage(root, questions).runs[0].questions[0]

    assert calls == [8]
    assert result.recall_at == {4: 0.0, 8: 1.0}
    assert result.mrr_at == {4: 0.0, 8: 0.2}
    assert len(result.ranked_candidates) == 6


def test_benchmark_report_keeps_three_modes_under_the_same_input_hashes(tmp_path, monkeypatch):
    """Dense modes use the chosen model and share inputs with the lexical run."""
    root = _build(tmp_path)
    questions = _questions(
        tmp_path,
        [
            {
                "id": "q",
                "question": "When should I run case.submit?",
                "expected_documents": ["submit"],
            }
        ],
    )
    model_loads = []

    class StubEmbedder:
        def __init__(self, model_name):
            model_loads.append(model_name)

        def embed_query(self, text):
            return self.embed_text(text)

        def embed_text(self, text):
            return [0.0, 1.0] if "submit" in text else [1.0, 0.0]

    monkeypatch.setattr(retrieval, "HuggingFaceEmbedder", StubEmbedder)
    report = measure_coverage(
        root,
        questions,
        retrieval_modes=corpus_coverage.BENCHMARK_MODES,
        embedding_model="stub",
        code_revision=REVISION,
        working_tree_dirty=False,
    )

    payload = json.loads(report.model_dump_json())
    assert payload["schema_version"] == 2
    assert (
        payload["snapshot_sha256"]
        == hashlib.sha256((root / "captured/snapshot.json").read_bytes()).hexdigest()
    )
    assert payload["questions_sha256"] == hashlib.sha256(questions.read_bytes()).hexdigest()
    assert payload["code_revision"] == REVISION
    assert payload["working_tree_dirty"] is False
    assert [run.retrieval_mode for run in report.runs] == ["lexical", "semantic", "hybrid"]
    assert [run.embedding_model for run in report.runs] == [None, "stub", "stub"]
    assert len({run.run_id for run in report.runs}) == 3
    assert model_loads == ["stub", "stub"]
    assert all(run.generator == "deterministic" for run in report.runs)
    assert all([case.id for case in run.questions] == ["q"] for run in report.runs)
    assert corpus_coverage.CoverageReport.model_validate_json(report.model_dump_json()) == report


def test_benchmark_progress_reports_indexing_and_question_counts(tmp_path, caplog):
    """Long runs log the current mode, indexing stage, and question progress."""
    root = _build(tmp_path)
    questions = _questions(
        tmp_path,
        [
            {
                "id": f"q-{i}",
                "question": "When should I run case.submit?",
                "expected_documents": ["submit"],
            }
            for i in range(11)
        ],
    )

    with caplog.at_level("INFO", logger=corpus_coverage.__name__):
        measure_coverage(root, questions)

    assert caplog.messages == [
        "Validating the question set and corpus build...",
        "Run 1/1 (lexical): building the index...",
        "lexical: scoring 11 questions...",
        "lexical: 10/11 questions scored",
        "lexical: 11/11 questions scored",
    ]


def test_checked_in_questions_use_every_explicit_document():
    """Both question types are present and every explicit content source is mapped."""
    questions = load_questions(REPOSITORY / "corpus" / "questions.json").questions
    scope = json.loads((REPOSITORY / "corpus" / "sources.json").read_text())
    explicit = {
        document["id"]
        for source in scope["sources"]
        for document in source["documents"]
        if document.get("role", "content") == "content"
    }
    mapped = {
        doc
        for question in questions
        for doc in (*question.expected_documents, *question.optional_documents)
    }

    assert any(question.should_refuse for question in questions)
    assert any(not question.should_refuse for question in questions)
    assert explicit <= mapped, sorted(explicit - mapped)


def test_checked_in_questions_reference_selected_content_documents():
    """Required and optional sources are explicit or pattern-selected content."""
    questions = load_questions(REPOSITORY / "corpus" / "questions.json")
    scope = json.loads((REPOSITORY / "corpus" / "sources.json").read_text())
    explicit = {
        document["id"]
        for source in scope["sources"]
        for document in source["documents"]
        if document.get("role", "content") == "content"
    }

    def pattern_selected(doc_id):
        return any(
            any(fnmatchcase(doc_id, _id_glob(source["id"], p)) for p in source.get("include", []))
            and not any(
                fnmatchcase(doc_id, _id_glob(source["id"], p)) for p in source.get("exclude", [])
            )
            for source in scope["sources"]
        )

    for question in questions.questions:
        for doc_id in (*question.expected_documents, *question.optional_documents):
            assert doc_id in explicit or pattern_selected(doc_id), (question.id, doc_id)


def _id_glob(source_id, pattern):
    """Translate a path pattern into a glob over pattern-derived document IDs."""
    return f"{source_id}." + pattern.replace("**/", "*").replace("/", ".")
