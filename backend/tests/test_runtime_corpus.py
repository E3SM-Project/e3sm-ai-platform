"""Tests for selecting the runtime corpus with CORPUS_PATH."""

import json

import pytest

from e3sm_ai_platform import evaluation
from e3sm_ai_platform.application.service import AssistService
from e3sm_ai_platform.infrastructure.settings import Settings, load_settings

ENTRY = {
    "source_id": "local-guide",
    "title": "Local guide",
    "url": "https://example.test/guide",
    "section": "guide.md",
    "component": "docs",
    "version": "1.0",
    "provenance": "test corpus",
    "text": "Run case.submit to submit the job to the batch queue.",
}


def test_corpus_path_setting_selects_runtime_corpus(tmp_path, monkeypatch):
    """CORPUS_PATH loads a JSON-array corpus; unset keeps the packaged corpus."""
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps([ENTRY]), encoding="utf-8")
    monkeypatch.setenv("CORPUS_PATH", str(corpus))

    settings = load_settings(load_dotenv_file=False)

    assert settings.corpus_path == str(corpus)
    assert [entry.source_id for entry in AssistService(settings=settings).entries] == [
        "local-guide"
    ]
    assert len(AssistService(settings=Settings()).entries) > 1


def test_corpus_snapshot_id_identifies_loaded_content(tmp_path):
    """The snapshot ID identifies loaded content, not file formatting."""
    compact, indented, changed = (tmp_path / name for name in ("a.json", "b.json", "c.json"))
    compact.write_text(json.dumps([ENTRY]), encoding="utf-8")
    indented.write_text(json.dumps([ENTRY], indent=4), encoding="utf-8")
    changed.write_text(json.dumps([{**ENTRY, "text": "Changed."}]), encoding="utf-8")

    def snapshot(path):
        return AssistService(settings=Settings(corpus_path=str(path))).corpus_snapshot_id

    assert snapshot(compact).startswith("sha256:")
    assert snapshot(compact) == snapshot(indented)
    assert snapshot(compact) != snapshot(changed)
    assert AssistService(settings=Settings()).corpus_snapshot_id != snapshot(compact)


def test_evaluator_ignores_corpus_path(tmp_path, monkeypatch):
    """The bundled-corpus adapter ignores the API corpus override."""
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps([ENTRY]), encoding="utf-8")
    monkeypatch.setenv("CORPUS_PATH", str(corpus))
    evaluation._service.cache_clear()
    try:
        source_ids = {entry.source_id for entry in evaluation._service().entries}
    finally:
        evaluation._service.cache_clear()

    assert "local-guide" not in source_ids
    assert "user-guide:compsets" in source_ids


def test_curated_evaluator_uses_only_the_evaluation_corpus(tmp_path, monkeypatch):
    """The release evaluator ignores local runtime, provider, and retrieval settings."""
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps([ENTRY]), encoding="utf-8")
    monkeypatch.setenv("EVALUATION_CORPUS_PATH", str(corpus))
    monkeypatch.setenv("CORPUS_PATH", str(tmp_path / "wrong.json"))
    monkeypatch.setenv("INFERENCE_BACKEND", "argo")
    monkeypatch.setenv("ARGO_USER", "testuser")
    monkeypatch.setenv("RETRIEVAL_MODE", "invalid")

    result = evaluation.evaluate_curated("How do I submit a case using case.submit?")

    assert result["route"] == "curated"
    assert {item["source_id"] for item in result["retrieved_evidence"]} == {"local-guide"}
    assert {item["source_id"] for item in result["citations"]} == {"local-guide"}


def test_curated_evaluator_requires_the_evaluation_corpus(tmp_path, monkeypatch):
    """Missing staging configuration or files must not fall back to packaged data."""
    monkeypatch.delenv("EVALUATION_CORPUS_PATH", raising=False)
    with pytest.raises(RuntimeError, match="EVALUATION_CORPUS_PATH"):
        evaluation.evaluate_curated("How do I submit a case?")

    monkeypatch.setenv("EVALUATION_CORPUS_PATH", str(tmp_path / "missing.json"))
    with pytest.raises(FileNotFoundError, match="missing.json"):
        evaluation.evaluate_curated("How do I submit a case?")
