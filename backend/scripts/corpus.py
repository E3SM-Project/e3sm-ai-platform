"""Curation CLI for acquisition scopes, local captures, and corpus artifacts.

``validate-sources`` validates an upstream acquisition scope (for example,
``corpus/sources.json``).  ``curate`` downloads every selected document in a
scope at its pinned revision and builds a validated local corpus, reusing raw
files from an earlier build given ``--cache-from``.  ``check-updates`` asks
GitHub where each source's refresh policy points and can write a proposed scope;
with ``curate`` these are the only commands that use the network.  ``diff``
compares two builds document by document and writes ``changes.json`` for
reviewers and downstream indexes.  ``capture`` and ``refresh`` instead require a
separate pinned local capture manifest with local Markdown content.  ``approve``
records a reviewer's decision on a build whose hashes match the reviewed
candidate.  ``package`` writes full and runtime archives for an approved build
without uploading them, and ``verify-release`` checks those archives as a
consumer would.  ``coverage`` reports retrieval, citation, refusal, and latency
metrics; dense modes may download an embedding model.  ``export`` writes a build
as a runtime corpus JSON array for ``CORPUS_PATH``.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path

from e3sm_ai_platform.application.corpus_coverage import (
    BENCHMARK_MODES,
    RETRIEVAL_CUTOFFS,
    CoverageReport,
    measure_coverage,
)
from e3sm_ai_platform.infrastructure.settings import DEFAULT_EMBEDDING_MODEL
from e3sm_ai_platform.knowledge.corpus_build import (
    approve,
    curate,
    export_runtime_corpus,
    package,
    validate_approved_capture,
    verify_build,
    verify_release,
)
from e3sm_ai_platform.knowledge.corpus_refresh import (
    check_updates,
    diff_builds,
    propose_scope,
    render_changes,
    render_updates,
)
from e3sm_ai_platform.knowledge.curation import (
    CurationValidationError,
    capture,
    refresh,
    validate_corpus,
    validate_source_scope,
)


def main() -> int:
    """Run the corpus curation and benchmark command line interface."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture_parser = commands.add_parser(
        "capture", help="capture a separate pinned local manifest into a corpus root"
    )
    capture_parser.add_argument("manifest", type=Path)
    capture_parser.add_argument("output", type=Path)
    refresh_parser = commands.add_parser(
        "refresh", help="write a separate candidate corpus and changes.json"
    )
    refresh_parser.add_argument(
        "snapshot", type=Path, help="existing corpus root containing snapshot.json"
    )
    refresh_parser.add_argument("manifest", type=Path)
    refresh_parser.add_argument("output", type=Path)
    validate_parser = commands.add_parser(
        "validate", help="validate corpus artifacts without network access"
    )
    validate_parser.add_argument("root", type=Path)
    validate_parser.add_argument(
        "--require-approved", action="store_true", help="require a hash-bound approved review"
    )
    source_scope_parser = commands.add_parser(
        "validate-sources", help="validate an offline acquisition scope, not a capture manifest"
    )
    source_scope_parser.add_argument(
        "path", type=Path, help="acquisition scope JSON, e.g. corpus/sources.json"
    )
    curate_parser = commands.add_parser(
        "curate", help="download selected scope documents and build a validated local corpus"
    )
    curate_parser.add_argument("scope", type=Path, help="acquisition scope JSON")
    curate_parser.add_argument("output", type=Path, help="build directory")
    curate_parser.add_argument(
        "--overwrite", action="store_true", help="replace a previous build at output"
    )
    curate_parser.add_argument(
        "--cache-from",
        type=Path,
        help="earlier build or unpacked full archive whose unchanged raw files are reused",
    )
    updates_parser = commands.add_parser(
        "check-updates", help="report where each source's refresh policy points; never publishes"
    )
    updates_parser.add_argument("scope", type=Path, help="acquisition scope JSON")
    updates_parser.add_argument("--output", type=Path, help="write the report as JSON here")
    updates_parser.add_argument(
        "--propose", type=Path, help="write a scope moving proposable sources to their targets"
    )
    updates_parser.add_argument("--markdown", type=Path, help="write a Markdown summary here")
    diff_parser = commands.add_parser(
        "diff", help="compare two builds document by document and write changes.json"
    )
    diff_parser.add_argument("baseline", type=Path, help="earlier build directory")
    diff_parser.add_argument("candidate", type=Path, help="newer build directory")
    diff_parser.add_argument(
        "--scope", type=Path, help="scope the candidate was built from, for retention policies"
    )
    diff_parser.add_argument("--output", type=Path, help="write changes.json here")
    diff_parser.add_argument("--markdown", type=Path, help="write a Markdown summary here")
    verify_parser = commands.add_parser(
        "verify-build", help="check a curate build's raw hashes, fidelity, and artifacts offline"
    )
    verify_parser.add_argument("root", type=Path, help="build directory from curate")
    verify_parser.add_argument(
        "--scope", type=Path, help="current source scope; fail if the build is out of date"
    )
    approve_parser = commands.add_parser(
        "approve", help="record review approval on a verified build; never rebuilds"
    )
    approve_parser.add_argument("root", type=Path, help="build directory from curate")
    approve_parser.add_argument(
        "--snapshot-sha256", help="refuse unless review.json has this snapshot_sha256"
    )
    approve_parser.add_argument(
        "--acquisition-sha256", help="refuse unless review.json has this acquisition_sha256"
    )
    package_parser = commands.add_parser(
        "package", help="write full and runtime archives with checksums; never uploads"
    )
    package_parser.add_argument("root", type=Path, help="build directory from curate")
    package_parser.add_argument("output", type=Path, help="directory for the archive")
    package_parser.add_argument("--version", required=True, help="release label")
    release_parser = commands.add_parser(
        "verify-release", help="check packaged archives and checksums as a consumer would"
    )
    release_parser.add_argument("output", type=Path, help="directory written by package")
    release_parser.add_argument("--version", required=True, help="release label")
    release_parser.add_argument(
        "--manifest", type=Path, help="write the verified release description as JSON here"
    )
    export_parser = commands.add_parser(
        "export", help="write a build as a runtime corpus JSON array for CORPUS_PATH"
    )
    export_parser.add_argument("root", type=Path, help="build directory from curate")
    export_parser.add_argument("output", type=Path, help="runtime corpus JSON file")
    coverage_parser = commands.add_parser(
        "coverage", help="benchmark retrieval, citations, refusals, and latency"
    )
    coverage_parser.add_argument("root", type=Path, help="build directory from curate")
    coverage_parser.add_argument("questions", type=Path, help="question set JSON")
    coverage_parser.add_argument(
        "--retrieval-mode", choices=(*BENCHMARK_MODES, "all"), default="lexical"
    )
    coverage_parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    coverage_parser.add_argument("--output", type=Path, help="write the JSON benchmark report here")
    args = parser.parse_args()
    try:
        if args.command == "curate":
            snapshot = curate(
                args.scope,
                args.output,
                overwrite=args.overwrite,
                cache_from=args.cache_from,
                log=print,
            )
            print(f"captured {len(snapshot.records)} documents in {args.output}")
            record = json.loads((args.output / "acquisition.json").read_text(encoding="utf-8"))
            if unresolved := record["unresolved_includes"]:
                print(f"{len(unresolved)} RST includes point to files outside the corpus:")
                print("\n".join(f"  {item}" for item in unresolved))
        elif args.command == "check-updates":
            report = check_updates(args.scope)
            summary = render_updates(report)
            print(summary, end="")
            _write_text(args.output, report.model_dump_json(indent=2) + "\n")
            _write_text(args.markdown, summary)
            if args.propose is not None:
                _write_text(args.propose, propose_scope(args.scope, report))
                print(f"proposed scope written to {args.propose}")
        elif args.command == "diff":
            changes = diff_builds(args.baseline, args.candidate, args.scope)
            summary = render_changes(changes)
            print(summary, end="")
            _write_text(args.output, changes.model_dump_json(indent=2) + "\n")
            _write_text(args.markdown, summary)
        elif args.command == "verify-build":
            failures = verify_build(args.root, args.scope)
            if failures:
                parser.error("; ".join(failures))
        elif args.command == "export":
            count = export_runtime_corpus(args.root, args.output)
            print(f"exported {count} entries; set CORPUS_PATH={args.output.resolve()}")
        elif args.command == "coverage":
            logging.basicConfig(format="%(message)s")
            logging.getLogger(measure_coverage.__module__).setLevel(logging.INFO)
            modes = BENCHMARK_MODES if args.retrieval_mode == "all" else (args.retrieval_mode,)
            revision, dirty = _code_revision()
            report = measure_coverage(
                args.root,
                args.questions,
                retrieval_modes=modes,
                embedding_model=args.embedding_model,
                code_revision=revision,
                working_tree_dirty=dirty,
            )
            _print_coverage(report, args.output)
        elif args.command == "approve":
            review = approve(
                args.root,
                snapshot_sha256=args.snapshot_sha256,
                acquisition_sha256=args.acquisition_sha256,
            )
            print(f"approved snapshot {review.snapshot_sha256}")
            print(f"acquisition {review.acquisition_sha256}")
        elif args.command == "package":
            archive = package(args.root, args.output, args.version)
            print(archive)
            print(archive.with_name(archive.name.replace(".tar.gz", "-runtime.tar.gz")))
        elif args.command == "verify-release":
            manifest = verify_release(args.output, args.version)
            for archive in (manifest.full_archive, manifest.runtime_archive):
                print(f"{archive.sha256}  {archive.name}")
            print(f"snapshot {manifest.snapshot_sha256}")
            print(f"{manifest.document_count} documents; runtime {manifest.runtime_snapshot_id}")
            if args.manifest is not None:
                args.manifest.parent.mkdir(parents=True, exist_ok=True)
                args.manifest.write_text(
                    manifest.model_dump_json(indent=2) + "\n", encoding="utf-8"
                )
        elif args.command == "capture":
            capture(args.manifest, args.output)
        elif args.command == "refresh":
            refresh(args.snapshot, args.manifest, args.output)
        elif args.command == "validate-sources":
            failures = validate_source_scope(args.path)
            if failures:
                parser.error("; ".join(failures))
        else:
            failures = (
                validate_approved_capture(args.root)
                if args.require_approved
                else validate_corpus(args.root)
            )
            if failures:
                parser.error("; ".join(failures))
    except CurationValidationError as error:
        parser.error(str(error))
    return 0


def _code_revision() -> tuple[str, bool]:
    repository = Path(__file__).resolve().parents[2]
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True)
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=repository, text=True
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise CurationValidationError(f"could not read benchmark code revision: {error}") from error

    return revision.strip(), bool(status.strip())


def _print_coverage(report: CoverageReport, output: Path | None) -> None:
    for run in report.runs:
        print(f"{run.retrieval_mode} ({run.run_id})")
        for cutoff in RETRIEVAL_CUTOFFS:
            print(
                f"  Recall@{cutoff}: {_score(run.recall_at[cutoff])}; MRR@{cutoff}: {_score(run.mrr_at[cutoff])}"
            )
        print(f"  Pooled top-8 coverage: {run.expected_retrieved_total}/{run.expected_total}")
        print(
            f"  Cited recall: {_score(run.cited_recall)}; cited precision: {_score(run.cited_precision)} "
            f"({run.no_citation_count} without citations)"
        )
        print(
            f"  False refusals: {run.false_refusal_count}/{run.answerable_count}; "
            f"false answers: {run.false_answer_count}/{run.should_refuse_count}"
        )
        print(
            f"  Latency (seconds): p50 {_score(run.latency_p50_seconds)}; "
            f"p95 {_score(run.latency_p95_seconds)}"
        )
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(f"Wrote benchmark report to {output}", file=sys.stderr)


def _score(value: float | None) -> str:
    return f"{value:.3f}" if value is not None else "unavailable"


def _write_text(path: Path | None, text: str) -> None:
    """Write text to a path when one was given, creating parent directories."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
