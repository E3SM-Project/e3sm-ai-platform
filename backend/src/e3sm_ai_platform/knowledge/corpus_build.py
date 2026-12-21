"""Reproducible local corpus builds from the approved acquisition scope.

:func:`curate` downloads every selected document in a source scope at its pinned
revision, checks its Git blob hash against the pinned tree, keeps the unchanged
bytes with their provenance, prepares one Markdown input per document, and
captures and validates the result with
:mod:`e3sm_ai_platform.knowledge.curation`. Upstream text is kept verbatim:
Markdown files are used as-is and other formats are fenced under a provenance
header, so fidelity is checked mechanically. Documents with the ``license`` role
are kept as raw companions, not captured as content. :func:`approve` records a
reviewer's decision on a build whose hashes match the ones they reviewed.
:func:`export_runtime_corpus` writes a build in the runtime JSON-array format,
:func:`package` turns an approved build into deterministic full and runtime
archives with checksums, and :func:`verify_release` checks those archives the way
a consumer would; none of them uploads anything.

Build layout::

    <root>/
      acquisition.json        # provenance and hashes for every acquired file
      raw/<source>/<revision>/<path>
      prepared/<document>.md
      capture-manifest.json
      captured/               # content, snapshot, catalog, and review
"""

from __future__ import annotations

import datetime
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field

from e3sm_ai_platform.domain.models import CorpusEntry
from e3sm_ai_platform.knowledge.corpus import corpus_snapshot_id, load_corpus
from e3sm_ai_platform.knowledge.curation import (
    SCHEMA_VERSION,
    AcquisitionSource,
    ApprovedSource,
    CurationValidationError,
    ReviewArtifact,
    ScopeDocument,
    Snapshot,
    SourceManifest,
    SourceScope,
    _normalize_markdown,
    _safe_child,
    _validate_corpus,
    capture,
    pattern_document_id,
    validate_corpus,
    validate_source_scope,
)

Fetcher = Callable[[str], bytes]
FileLister = Callable[[AcquisitionSource], dict[str, str]]

RELEASE_PREFIX = "e3sm-docs-corpus"
_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_NCO_MANUAL_URL = (
    "https://github.com/nco/nco/blob/b0de4bb1a14d085bbba811a95435919501a974f2/doc/nco.texi"
)
_NCO_EXCERPT_LINES = [(14, 21), (19685, 21956), (26475, 30520)]
_RST_INCLUDE = re.compile(r"^\s*\.\.\s+(?:literalinclude|include)::\s+(\S+)", re.MULTILINE)
_FENCE_LANGUAGES = {
    ".bash": "bash",
    ".cfg": "ini",
    ".ini": "ini",
    ".py": "python",
    ".rst": "rst",
    ".sh": "bash",
    ".texi": "texinfo",
    ".xml": "xml",
    ".yaml": "yaml",
    ".yml": "yaml",
}


class AcquiredDocument(BaseModel):
    """Provenance and integrity record for one acquired upstream file."""

    model_config = ConfigDict(extra="forbid")

    id: str
    source_id: str
    owner: str
    path: str
    revision: str
    release: str
    url: str
    raw_url: str
    license_url: str
    redistribution: str
    lines: list[tuple[int, int]] | None = None
    notes: str | None = None
    pattern: str | None = None
    raw_path: str
    byte_length: int
    sha256: str
    git_blob_sha1: str
    acquired_at: str
    captured: bool


class AcquisitionRecord(BaseModel):
    """All acquired files for one build, bound to the scope that selected them."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    scope_sha256: str
    documents: list[AcquiredDocument]
    unresolved_includes: list[str] = Field(default_factory=list)


BlobCache = dict[str, list[tuple[AcquiredDocument, Path]]]


class ReleaseArchive(BaseModel):
    """Name and checksum of one packaged release archive."""

    model_config = ConfigDict(extra="forbid")

    name: str
    sha256: str
    byte_length: int


class ReleaseManifest(BaseModel):
    """What a verified release contains, for release notes and downstream pins."""

    model_config = ConfigDict(extra="forbid")

    version: str
    tag: str
    full_archive: ReleaseArchive
    runtime_archive: ReleaseArchive
    snapshot_sha256: str
    acquisition_sha256: str
    runtime_snapshot_id: str
    document_count: int
    source_ids: list[str]


def curate(
    scope_path: Path | str,
    output_root: Path | str,
    *,
    overwrite: bool = False,
    cache_from: Path | str | None = None,
    fetch: Fetcher | None = None,
    list_files: FileLister | None = None,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] | None = None,
) -> Snapshot:
    """Build a validated local corpus from every document selected in a scope.

    Parameters
    ----------
    scope_path : Path or str
        Acquisition scope JSON, such as ``corpus/sources.json``.
    output_root : Path or str
        Build directory. It is written atomically: the build happens in a
        sibling ``.partial`` directory that replaces ``output_root`` on success.
    overwrite : bool, optional
        Replace an existing previous build at ``output_root``.
    cache_from : Path or str, optional
        Earlier build directory, or an unpacked full release archive, whose raw
        files are reused instead of downloaded when the pinned Git tree names
        the same blob. Reused files keep their original ``acquired_at``.
    fetch : callable, optional
        Function returning the bytes at a URL. Defaults to an HTTPS GET.
    list_files : callable, optional
        Function returning a mapping from file paths to Git blob SHA-1 hashes
        at a source's revision. Defaults to the GitHub tree API, which sends
        ``GITHUB_TOKEN`` when set.
    sleep : callable, optional
        Pause between requests, honoring each source's request interval.
    log : callable, optional
        Receives one progress line about cache reuse.

    Returns
    -------
    Snapshot
        The captured snapshot. Its review artifact is never approved here.

    Raises
    ------
    CurationValidationError
        If the scope is invalid, a download fails, the output already exists,
        or the finished build fails verification.
    """
    scope_file = Path(scope_path)
    root = Path(output_root)
    scope = _load_scope(scope_file)
    cache = _load_cache(Path(cache_from)) if cache_from is not None else {}
    if root.exists() and any(root.iterdir()):
        if not overwrite:
            raise CurationValidationError(f"{root} already exists; pass overwrite to replace it")
        if not (root / "acquisition.json").is_file():
            raise CurationValidationError(f"refusing to replace {root}: not a corpus build")
    partial = root.with_name(f"{root.name}.partial")
    if partial.exists():
        shutil.rmtree(partial)

    try:
        list_blobs = list_files or _list_github_files
        trees = {}
        for source in scope.sources:
            sleep(scope.request_interval_seconds)
            trees[source.id] = list_blobs(source)
        scope, patterns = _expand_patterns(scope, trees)
        record, reused = _acquire(
            scope, scope_file, partial, fetch or _fetch, sleep, patterns, trees, cache
        )
        if log is not None and cache_from is not None:
            log(f"reused {reused} of {len(record.documents)} raw files from {cache_from}")
        record.unresolved_includes = _prepare(scope, record, partial)
        (partial / "acquisition.json").write_text(
            record.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        snapshot = capture(partial / "capture-manifest.json", partial / "captured")
        _bind_acquisition(partial, record)
        failures = verify_build(partial)
        if failures:
            raise CurationValidationError("; ".join(failures))
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise

    if root.exists():
        previous = root.with_name(f"{root.name}.previous")
        if previous.exists():
            shutil.rmtree(previous)
        root.rename(previous)
        partial.rename(root)
        shutil.rmtree(previous)
    else:
        partial.rename(root)

    return snapshot


def approve(
    root: Path | str,
    *,
    snapshot_sha256: str | None = None,
    acquisition_sha256: str | None = None,
) -> ReviewArtifact:
    """Record approval on a verified build whose hashes match the reviewed ones.

    The review covers the exact build it was recorded on, so the build must
    verify before and after approval, and the expected hashes let a publisher
    refuse a build that differs from the candidate a reviewer looked at.

    Parameters
    ----------
    root : Path or str
        Build directory written by :func:`curate`.
    snapshot_sha256 : str, optional
        Expected ``snapshot_sha256`` from the reviewed ``review.json``.
    acquisition_sha256 : str, optional
        Expected ``acquisition_sha256`` from the reviewed ``review.json``.

    Returns
    -------
    ReviewArtifact
        The approved review as written.

    Raises
    ------
    CurationValidationError
        If the build fails verification, or an expected hash does not match.
    """
    root = Path(root)
    failures = verify_build(root)
    if failures:
        raise CurationValidationError("; ".join(failures))
    path = root / "captured" / "review.json"
    review = ReviewArtifact.model_validate_json(path.read_bytes())
    expected = {
        "snapshot_sha256": (snapshot_sha256, review.snapshot_sha256),
        "acquisition_sha256": (acquisition_sha256, review.acquisition_sha256),
    }
    mismatched = [
        name
        for name, (wanted, actual) in expected.items()
        if wanted is not None and wanted != actual
    ]
    if mismatched:
        raise CurationValidationError(
            f"build does not match the reviewed candidate: {', '.join(mismatched)} differ"
        )

    review.approved = True
    path.write_text(
        json.dumps(review.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    failures = verify_build(root, require_approved=True)
    if failures:
        raise CurationValidationError("; ".join(failures))

    return review


def validate_approved_capture(root: Path | str) -> list[str]:
    """Return approval failures for a standalone or acquired capture.

    Parameters
    ----------
    root : Path or str
        A standalone capture directory or a build's ``captured/`` directory.

    Returns
    -------
    list of str
        Capture and acquisition approval failures, if any.
    """
    captured = Path(root).resolve()
    failures, review = _validate_corpus(captured, require_approved=True)
    if review is not None and (
        review.acquisition_sha256 is not None
        or (captured.name == "captured" and (captured.parent / "acquisition.json").exists())
    ):
        _check_acquisition_review(captured.parent, review, failures)

    return failures


def verify_build(
    root: Path | str, scope_path: Path | str | None = None, *, require_approved: bool = False
) -> list[str]:
    """Return integrity and fidelity failures for a corpus build, offline.

    Checks the capture artifacts and their acquisition fingerprint, raw byte
    lengths and hashes, and that each captured document contains its normalized
    raw text unchanged.

    Parameters
    ----------
    root : Path or str
        Build directory written by :func:`curate`.
    scope_path : Path or str, optional
        Current source scope. When given, the build must have been curated from
        this exact scope file; otherwise it is reported as out of date.
    require_approved : bool, optional
        Also require an approved review.

    Returns
    -------
    list of str
        Failure messages; empty when the build is intact.
    """
    root = Path(root)
    failures, review = _validate_corpus(root / "captured", require_approved=require_approved)
    record = _check_acquisition_review(root, review, failures)
    if record is None:
        return failures
    if scope_path is not None and _sha256(Path(scope_path).read_bytes()) != record.scope_sha256:
        failures.append(f"build is out of date with {scope_path}; rerun curate")
    for document in record.documents:
        try:
            body = (root / document.raw_path).read_bytes()
        except OSError:
            failures.append(f"missing raw file for {document.id}")
            continue
        if len(body) != document.byte_length or _sha256(body) != document.sha256:
            failures.append(f"raw hash mismatch for {document.id}")
            continue
        if not document.captured:
            continue
        captured = root / "captured" / "content" / f"{document.id}.md"
        if not captured.is_file():
            failures.append(f"missing captured content for {document.id}")
            continue
        content = captured.read_text(encoding="utf-8")
        try:
            excerpts = _excerpts(document, body.decode("utf-8"))
        except (UnicodeDecodeError, CurationValidationError):
            excerpts = [(None, "\x00")]
        if any(_normalize_markdown(text).rstrip("\n") not in content for _, text in excerpts):
            failures.append(f"captured content differs from raw text for {document.id}")

    return failures


def runtime_entries(root: Path | str) -> list[CorpusEntry]:
    """Return one runtime corpus entry per captured document in a build.

    Parameters
    ----------
    root : Path or str
        Build directory written by :func:`curate`.

    Returns
    -------
    list of CorpusEntry
        Entries in snapshot order. Each entry's provenance states the pinned
        revision, whether the build's review is approved, and any curator notes.

    Raises
    ------
    CurationValidationError
        If the build fails :func:`verify_build`.
    """
    root = Path(root)
    failures = verify_build(root)
    if failures:
        raise CurationValidationError("; ".join(failures))
    record = AcquisitionRecord.model_validate_json((root / "acquisition.json").read_bytes())
    documents = {document.id: document for document in record.documents}
    snapshot = Snapshot.model_validate_json((root / "captured" / "snapshot.json").read_bytes())
    approved = not validate_corpus(root / "captured", require_approved=True)
    review = "review approved" if approved else "review not approved"
    entries = []
    for item in snapshot.records:
        document = documents[item.id]
        provenance = f"Verbatim upstream file at revision {item.revision}; {review}."
        if document.notes:
            provenance += f" Curator note: {document.notes}"
        entries.append(
            CorpusEntry(
                source_id=item.id,
                title=item.title or item.id,
                url=item.url,
                section=document.path,
                component=document.source_id,
                version=document.release,
                provenance=provenance,
                text=(root / "captured" / item.content_path).read_text(encoding="utf-8"),
            )
        )

    return entries


def export_runtime_corpus(root: Path | str, output: Path | str) -> int:
    """Write a build's captured documents as a runtime corpus JSON array.

    Parameters
    ----------
    root : Path or str
        Build directory written by :func:`curate`.
    output : Path or str
        JSON file for ``CORPUS_PATH``; the packaged corpus is never modified.

    Returns
    -------
    int
        Number of exported entries.
    """
    entries = runtime_entries(root)
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_runtime_json(entries))

    return len(entries)


def package(root: Path | str, output_dir: Path | str, version: str) -> Path:
    """Write deterministic full and runtime archives for an approved build.

    The full archive contains ``acquisition.json``, ``captured/``, and every
    raw file, so it passes :func:`verify_build` when unpacked. The runtime
    archive contains the JSON for ``CORPUS_PATH`` and upstream license files.
    Both include the applicable NCO notice and license and have separate
    checksums. Nothing is uploaded.

    Parameters
    ----------
    root : Path or str
        Build directory written by :func:`curate`.
    output_dir : Path or str
        Directory for ``e3sm-docs-corpus-<version>.tar.gz``, its ``-runtime``
        companion, and their ``.sha256`` files.
    version : str
        Release label; letters, digits, ``.``, ``_``, and ``-`` only.
        The suffix ``-runtime`` is reserved.

    Returns
    -------
    Path
        Path to the written archive.

    Raises
    ------
    CurationValidationError
        If the version is unsafe, the build fails verification, its review is
        not approved, or the captured NCO manual is outside the approved scope.
    """
    root = Path(root)
    name = _release_name(version)
    failures = verify_build(root, require_approved=True)
    if failures:
        raise CurationValidationError("; ".join(failures))

    record = AcquisitionRecord.model_validate_json((root / "acquisition.json").read_bytes())
    notices = _nco_release_files(record)
    paths = [root / "acquisition.json"]
    paths += [path for path in (root / "captured").rglob("*") if path.is_file()]
    paths += [root / document.raw_path for document in record.documents]
    members = {path.relative_to(root).as_posix(): path for path in paths}
    raw_root = root / "raw"
    licenses = {
        f"licenses/upstream/{(root / document.raw_path).relative_to(raw_root).as_posix()}": (
            root / document.raw_path
        )
        for document in record.documents
        if not document.captured
    }
    runtime = _runtime_json(runtime_entries(root))
    output = Path(output_dir)
    archive = _write_archive(output, name, {**members, **notices})
    _write_archive(
        output, f"{name}-runtime", {"runtime-corpus.json": runtime, **licenses, **notices}
    )

    return archive


def verify_release(output_dir: Path | str, version: str) -> ReleaseManifest:
    """Check packaged archives the way a consumer would and describe the release.

    Verifies each ``.sha256`` file against its archive, unpacks both archives
    into a temporary directory, requires the full archive to pass approved
    build verification, and requires the runtime archive to contain exactly the
    runtime JSON, upstream license files, and NCO notices derived from the full
    archive. Nothing is downloaded or uploaded.

    Parameters
    ----------
    output_dir : Path or str
        Directory written by :func:`package`.
    version : str
        Release label passed to :func:`package`.

    Returns
    -------
    ReleaseManifest
        Archive names and checksums, the reviewed build hashes, the runtime
        corpus ``snapshot_id`` reported by ``/health``, and document counts.

    Raises
    ------
    CurationValidationError
        If an archive or checksum is missing or wrong, the unpacked full build
        fails approved verification, or the runtime archive differs from the
        full archive's content.
    """
    output = Path(output_dir)
    name = _release_name(version)
    archives = {
        kind: _checked_archive(output / f"{name}{suffix}.tar.gz")
        for kind, suffix in (("full", ""), ("runtime", "-runtime"))
    }
    with tempfile.TemporaryDirectory() as scratch:
        unpacked = Path(scratch)
        for kind, archive in archives.items():
            with tarfile.open(output / archive.name) as bundle:
                members = bundle.getnames()
                prefix = f"{name}-runtime" if kind == "runtime" else name
                if any(not member.startswith(f"{prefix}/") for member in members):
                    raise CurationValidationError(f"{archive.name} has members outside {prefix}/")
                bundle.extractall(unpacked, filter="data")
        full_root = unpacked / name
        runtime_root = unpacked / f"{name}-runtime"
        failures = verify_build(full_root, require_approved=True)
        if failures:
            raise CurationValidationError("; ".join(failures))
        review = ReviewArtifact.model_validate_json(
            (full_root / "captured" / "review.json").read_bytes()
        )
        record = AcquisitionRecord.model_validate_json(
            (full_root / "acquisition.json").read_bytes()
        )
        entries = runtime_entries(full_root)
        runtime_path = runtime_root / "runtime-corpus.json"
        if not runtime_path.is_file():
            raise CurationValidationError(f"{archives['runtime'].name} has no runtime-corpus.json")
        if runtime_path.read_bytes() != _runtime_json(entries):
            raise CurationValidationError("runtime corpus does not match the full archive")
        loaded = load_corpus(runtime_path)
        if not loaded:
            raise CurationValidationError("runtime corpus is empty")
        expected = {
            f"licenses/upstream/{PurePosixPath(document.raw_path).relative_to('raw')}"
            for document in record.documents
            if not document.captured
        } | set(_nco_release_files(record))
        present = {
            path.relative_to(runtime_root).as_posix()
            for path in runtime_root.rglob("*")
            if path.is_file()
        } - {"runtime-corpus.json"}
        if present != expected:
            raise CurationValidationError(
                "runtime archive license files differ from the full archive: "
                f"missing {sorted(expected - present)}, unexpected {sorted(present - expected)}"
            )

    return ReleaseManifest(
        version=version,
        tag=f"corpus-v{version}",
        full_archive=archives["full"],
        runtime_archive=archives["runtime"],
        snapshot_sha256=review.snapshot_sha256,
        acquisition_sha256=review.acquisition_sha256 or "",
        runtime_snapshot_id=corpus_snapshot_id(loaded),
        document_count=len(loaded),
        source_ids=sorted({entry.component for entry in loaded}),
    )


def _release_name(version: str) -> str:
    """Return the archive prefix for a version, rejecting unsafe labels."""
    if version.lower().endswith("-runtime") or not _VERSION_RE.fullmatch(version):
        raise CurationValidationError(f"unsafe package version: {version!r}")

    return f"{RELEASE_PREFIX}-{version}"


def _checked_archive(path: Path) -> ReleaseArchive:
    """Return an archive's checksum after confirming its ``.sha256`` file matches."""
    checksum_path = path.with_name(f"{path.name}.sha256")
    try:
        data = path.read_bytes()
        checksum_line = checksum_path.read_text(encoding="utf-8")
    except OSError as error:
        raise CurationValidationError(f"missing release file: {error.filename}") from error
    digest = _sha256(data)
    if checksum_line != f"{digest}  {path.name}\n":
        raise CurationValidationError(f"checksum mismatch for {path.name}")

    return ReleaseArchive(name=path.name, sha256=digest, byte_length=len(data))


def _check_acquisition_review(
    root: Path, review: ReviewArtifact | None, failures: list[str]
) -> AcquisitionRecord | None:
    """Load the acquisition record and report a missing or mismatched approval binding."""
    try:
        record = AcquisitionRecord.model_validate_json((root / "acquisition.json").read_bytes())
    except (OSError, ValueError) as error:
        failures.append(f"invalid acquisition record: {error}")
        return None

    if review is not None:
        if review.acquisition_sha256 is None:
            failures.append(
                "review has no acquisition fingerprint; rerun make corpus-curate and review again"
            )
        elif review.acquisition_sha256 != _acquisition_sha256(record):
            failures.append("acquisition record does not match its review")

    return record


def _acquisition_sha256(record: AcquisitionRecord) -> str:
    """Hash every acquisition field except the download time, which varies per build."""
    data = record.model_dump(mode="json")
    for document in data["documents"]:
        del document["acquired_at"]

    return _sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _bind_acquisition(root: Path, record: AcquisitionRecord) -> None:
    """Record the acquisition hash in the review, leaving the snapshot hash unchanged."""
    path = root / "captured" / "review.json"
    review = json.loads(path.read_text(encoding="utf-8"))
    review["acquisition_sha256"] = _acquisition_sha256(record)
    path.write_text(
        json.dumps(review, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def _runtime_json(entries: list[CorpusEntry]) -> bytes:
    """Serialize entries without changing the runtime JSON array contract."""
    data = [entry.model_dump(mode="json") for entry in entries]
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _nco_release_files(record: AcquisitionRecord) -> dict[str, Path]:
    """Bundle the GFDL and notice only for the reviewed NCO manual selection."""
    manuals = [
        document
        for document in record.documents
        if document.path == "doc/nco.texi"
        and (document.source_id == "nco" or document.url.startswith("https://github.com/nco/nco/"))
    ]
    if not manuals:
        return {}
    if any(
        document.url != _NCO_MANUAL_URL
        or not document.captured
        or document.lines != _NCO_EXCERPT_LINES
        for document in manuals
    ):
        raise CurationValidationError("NCO manual is outside the approved release scope")
    data = Path(__file__).with_name("data") / "nco"

    return {f"licenses/nco/{name}": data / name for name in ("GFDL-1.3.txt", "NOTICE.md")}


def _load_scope(path: Path) -> SourceScope:
    """Load a valid scope whose sources are all GitHub-hosted."""
    failures = validate_source_scope(path)
    if failures:
        raise CurationValidationError("; ".join(failures))
    scope = SourceScope.model_validate_json(path.read_bytes())
    for source in scope.sources:
        _github_repository(source)

    return scope


def _expand_patterns(
    scope: SourceScope, trees: dict[str, dict[str, str]]
) -> tuple[SourceScope, dict[str, str]]:
    """Add pattern-selected files to each source and return the matching patterns."""
    sources = []
    patterns: dict[str, str] = {}
    for source in scope.sources:
        if not source.include:
            sources.append(source)
            continue
        explicit = {document.path for document in source.documents}
        documents = list(source.documents)
        for path, matched in _matched_paths(source, trees[source.id]).items():
            if path in explicit:
                continue
            document = ScopeDocument(id=pattern_document_id(source.id, path), path=path)
            documents.append(document)
            patterns[document.id] = matched
        sources.append(source.model_copy(update={"documents": documents}))
    expanded = scope.model_copy(update={"sources": sources})
    failures = validate_source_scope(expanded)
    if failures:
        raise CurationValidationError("; ".join(failures))

    return expanded, patterns


def _matched_paths(source: AcquisitionSource, tree: dict[str, str]) -> dict[str, str]:
    """Map each tree path selected by the source's patterns to the pattern that won."""
    matches: dict[str, str] = {}
    for path in sorted(tree):
        pure = PurePosixPath(path)
        matched = next((p for p in source.include if pure.full_match(p)), None)
        if matched is not None and not any(pure.full_match(p) for p in source.exclude):
            matches[path] = matched

    return matches


def _github_repository(source: AcquisitionSource) -> tuple[str, str]:
    """Return the owner and name of a GitHub-hosted source repository."""
    parsed = urlparse(source.repository_url)
    parts = parsed.path.strip("/").split("/")
    if parsed.scheme != "https" or parsed.netloc != "github.com" or len(parts) != 2:
        raise CurationValidationError(f"unsupported repository URL for {source.id}")

    return parts[0], parts[1]


def _raw_url(source: AcquisitionSource, document: ScopeDocument) -> str:
    """Return the pinned raw-file URL for a GitHub-hosted document."""
    owner, repo = _github_repository(source)
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{source.revision}/{document.path}"


def _list_github_files(source: AcquisitionSource) -> dict[str, str]:
    """Return the file paths and blob IDs in GitHub's pinned repository tree."""
    owner, repo = _github_repository(source)
    url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{source.revision}?recursive=1"
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    tree = json.loads(_fetch(url, headers=headers))
    if tree.get("truncated"):
        raise CurationValidationError(f"truncated repository file listing for {source.id}")

    return {item["path"]: item["sha"] for item in tree["tree"] if item["type"] == "blob"}


def _acquire(
    scope: SourceScope,
    scope_file: Path,
    root: Path,
    fetch: Fetcher,
    sleep: Callable[[float], None],
    patterns: dict[str, str],
    trees: dict[str, dict[str, str]],
    cache: BlobCache | None = None,
) -> tuple[AcquisitionRecord, int]:
    """Download every selected document unchanged and record its provenance.

    Returns the record and the number of files reused from ``cache`` instead of
    downloaded. Blobs are content-addressed, so a cached file is reused across
    revisions whenever its bytes still hash to the blob named by the pinned
    Git tree.
    """
    documents = []
    reused = 0
    first = True
    for source in scope.sources:
        for document in source.documents:
            expected_blob = trees[source.id].get(document.path)
            if expected_blob is None:
                raise CurationValidationError(
                    f"file absent from pinned Git tree: {source.id}:{document.path} at {source.revision}"
                )
            raw_url = _raw_url(source, document)
            cached = _cached_blob(cache or {}, expected_blob, source.id, document.path)
            if cached is not None:
                acquired_at, body = cached
                reused += 1
            else:
                if not first:
                    sleep(scope.request_interval_seconds)
                first = False
                acquired_at = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
                body = fetch(raw_url)
            git_blob_sha1 = hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
            if git_blob_sha1 != expected_blob:
                raise CurationValidationError(
                    f"Git blob SHA-1 mismatch for {source.id}:{document.path} at {source.revision}: "
                    f"expected {expected_blob}, got {git_blob_sha1}"
                )
            raw_path = Path("raw", source.id, source.revision, document.path)
            destination = root / raw_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(body)
            documents.append(
                AcquiredDocument(
                    id=document.id,
                    source_id=source.id,
                    owner=source.owner,
                    path=document.path,
                    revision=source.revision,
                    release=source.release,
                    url=source.document_url(document),
                    raw_url=raw_url,
                    license_url=source.license_reference or "",
                    redistribution=source.redistribution,
                    lines=document.lines,
                    notes=document.notes,
                    pattern=patterns.get(document.id),
                    raw_path=raw_path.as_posix(),
                    byte_length=len(body),
                    sha256=_sha256(body),
                    git_blob_sha1=git_blob_sha1,
                    acquired_at=acquired_at,
                    captured=document.role != "license",
                )
            )
    record = AcquisitionRecord(scope_sha256=_sha256(scope_file.read_bytes()), documents=documents)

    return record, reused


def _load_cache(root: Path) -> BlobCache:
    """Index an earlier build's acquired files by Git blob SHA-1."""
    path = root / "acquisition.json"
    if not path.is_file():
        raise CurationValidationError(f"cache has no acquisition record: {root}")
    try:
        record = AcquisitionRecord.model_validate_json(path.read_bytes())
    except ValueError as error:
        raise CurationValidationError(f"invalid cache acquisition record: {error}") from error
    cache: BlobCache = {}
    for document in record.documents:
        entry = (document, _safe_child(root, document.raw_path))
        cache.setdefault(document.git_blob_sha1, []).append(entry)

    return cache


def _cached_blob(
    cache: BlobCache, expected_blob: str, source_id: str, path: str
) -> tuple[str, bytes] | None:
    """Return the acquisition time and bytes of a cached blob that still verifies.

    The same source and path is preferred when several earlier documents share
    the blob, so the retained ``acquired_at`` describes that document's download.
    """
    candidates = cache.get(expected_blob, [])
    ordered = sorted(
        candidates, key=lambda item: (item[0].source_id, item[0].path) != (source_id, path)
    )
    for document, location in ordered:
        try:
            body = location.read_bytes()
        except OSError:
            continue
        if hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest() == expected_blob:
            return document.acquired_at, body

    return None


def _prepare(scope: SourceScope, record: AcquisitionRecord, root: Path) -> list[str]:
    """Write verbatim Markdown inputs and the capture manifest; return unresolved includes."""
    sources = {source.id: source for source in scope.sources}
    acquired = {(document.source_id, document.path) for document in record.documents}
    manifest = SourceManifest()
    unresolved = []
    for document in record.documents:
        if not document.captured:
            continue
        source = sources[document.source_id]
        try:
            text = (root / document.raw_path).read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise CurationValidationError(f"invalid UTF-8 content for {document.id}") from error
        title = f"{source.identity}: {document.path}"
        content_path = f"prepared/{document.id}.md"
        prepared = root / content_path
        prepared.parent.mkdir(parents=True, exist_ok=True)
        excerpts = _excerpts(document, text)
        prepared.write_text(_markdown(title, document, excerpts), encoding="utf-8", newline="\n")
        for target in _RST_INCLUDE.findall(text):
            if not _include_acquired(document, target, acquired):
                unresolved.append(f"{document.id}: {target}")
        manifest.sources.append(
            ApprovedSource(
                id=document.id,
                url=document.url,
                revision=document.revision,
                license=document.license_url,
                policy=document.redistribution,
                content_path=content_path,
                title=title,
            )
        )
    (root / "capture-manifest.json").write_text(
        manifest.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8"
    )

    return unresolved


def _include_acquired(
    document: AcquiredDocument, target: str, acquired: set[tuple[str, str]]
) -> bool:
    """Return whether an RST include target was acquired from the same source.

    Relative targets resolve against the including file; Sphinx root-relative
    targets (leading ``/``) match any acquired path that ends with them.
    """
    if target.startswith("/"):
        suffix = target.lstrip("/")
        return any(
            source == document.source_id and path.endswith(suffix) for source, path in acquired
        )
    parts: list[str] = []
    for part in PurePosixPath(document.path).parent.joinpath(target).parts:
        if part == "..":
            if parts:
                parts.pop()
        elif part != ".":
            parts.append(part)

    return (document.source_id, "/".join(parts)) in acquired


def _excerpts(document: AcquiredDocument, text: str) -> list[tuple[str | None, str]]:
    """Return the whole text, or each selected line range with its label."""
    if document.lines is None:
        return [(None, text)]
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if document.lines[-1][1] > len(lines):
        raise CurationValidationError(f"line range beyond {len(lines)} lines for {document.id}")

    return [
        (f"Lines {start}–{end}", "\n".join(lines[start - 1 : end]) + "\n")
        for start, end in document.lines
    ]


def _markdown(
    title: str, document: AcquiredDocument, excerpts: list[tuple[str | None, str]]
) -> str:
    """Wrap upstream text under a provenance header, fencing non-Markdown formats."""
    selection = ""
    if document.lines is not None:
        ranges = ", ".join(label for label, _ in excerpts if label)
        selection = f" Selected {ranges} of the file; the raw file is kept whole."
    header = (
        f"# {title}\n\n"
        f"> Source: <{document.url}> at revision `{document.revision}`. Owner: "
        f"{document.owner}. License: <{document.license_url}>. Verbatim upstream "
        f"text; not reviewed.{selection}\n\n"
    )
    suffixes = Path(document.path).suffixes
    language = next(
        (
            _FENCE_LANGUAGES[suffix.lower()]
            for suffix in reversed(suffixes)
            if suffix.lower() in _FENCE_LANGUAGES
        ),
        "text",
    )
    is_markdown = bool(suffixes) and suffixes[-1].lower() == ".md"
    blocks = []
    for label, text in excerpts:
        prefix = f"{label}:\n\n" if label else ""
        if is_markdown:
            blocks.append(prefix + text)
            continue
        longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
        fence = "`" * max(3, longest + 1)
        body = text.rstrip("\n")
        blocks.append(f"{prefix}{fence}{language}\n{body}\n{fence}\n")

    return header + "\n".join(blocks)


def _fetch(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    get: Callable[..., httpx.Response] = httpx.get,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 3,
) -> bytes:
    """Return the body of a successful GET, retrying transport and server errors."""
    for attempt in range(1, attempts + 1):
        try:
            response = get(url, timeout=60.0, headers=headers)
            response.raise_for_status()
            return response.content
        except httpx.HTTPStatusError as error:
            if error.response.status_code < 500 or attempt == attempts:
                raise CurationValidationError(f"failed to fetch {url}: {error}") from error
        except httpx.TransportError as error:
            if attempt == attempts:
                raise CurationValidationError(f"failed to fetch {url}: {error}") from error
        sleep(2.0**attempt)

    raise AssertionError("unreachable")


def _write_archive(output: Path, prefix: str, members: dict[str, Path | bytes]) -> Path:
    """Write a deterministic tarball and its SHA-256 checksum."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name, member in sorted(members.items()):
            data = member.read_bytes() if isinstance(member, Path) else member
            info = tarfile.TarInfo(f"{prefix}/{name}")
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))

    data = gzip.compress(buffer.getvalue(), mtime=0)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{prefix}.tar.gz"
    path.write_bytes(data)
    path.with_name(f"{path.name}.sha256").write_text(
        f"{_sha256(data)}  {path.name}\n", encoding="utf-8"
    )

    return path


def _sha256(data: bytes) -> str:
    """Return the hexadecimal SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()
