"""Scheduled corpus refresh: find upstream updates, propose a scope, diff builds.

A refresh never publishes. :func:`check_updates` asks GitHub where each source's
:class:`~e3sm_ai_platform.knowledge.curation.RefreshPolicy` points now and
previews, from Git trees alone, which selected files would change.
:func:`propose_scope` rewrites only the ``revision`` and ``release`` of sources
that can move, keeping the hand-formatted scope otherwise intact.
:func:`diff_builds` compares two curate builds document by document so that
reviewers and downstream indexes see additions, removals, new source versions,
and metadata updates without fetching upstream content again.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from e3sm_ai_platform.knowledge.corpus_build import (
    AcquiredDocument,
    AcquisitionRecord,
    FileLister,
    _github_repository,
    _list_github_files,
    _load_scope,
    _matched_paths,
)
from e3sm_ai_platform.knowledge.curation import (
    SCHEMA_VERSION,
    AcquisitionSource,
    CurationValidationError,
    ReviewArtifact,
    SourceScope,
    validate_source_scope,
)

ApiClient = Callable[[str], Any]

_ACCESS_FIELDS = ("redistribution", "license_url", "captured")
_COMPARED_FIELDS = (
    "path",
    "owner",
    "release",
    "redistribution",
    "license_url",
    "lines",
    "notes",
    "pattern",
    "captured",
)
_VERSION_TOKEN = re.compile(r"v?\d+(?:\.\d+)+")


class SourceUpdate(BaseModel):
    """What a refresh check learned about one source."""

    model_config = ConfigDict(extra="forbid")

    id: str
    maintainer: str
    track: str
    cadence: str
    retention: str
    pinned_revision: str
    pinned_release: str
    target_revision: str | None = None
    target_label: str | None = None
    behind: bool = False
    held: str | None = None
    missing_paths: list[str] = Field(default_factory=list)
    changed_paths: list[str] = Field(default_factory=list)
    pattern_added: list[str] = Field(default_factory=list)
    pattern_removed: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)

    @property
    def proposed(self) -> bool:
        """Whether a proposal moves this source to its target revision."""
        return self.behind and self.held is None and self.target_revision is not None


class UpdateReport(BaseModel):
    """Refresh check results for a whole scope."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    checked_at: str
    scope_sha256: str
    sources: list[SourceUpdate]

    @property
    def proposed(self) -> list[SourceUpdate]:
        """Sources a proposal would move."""
        return [source for source in self.sources if source.proposed]


class DocumentChange(BaseModel):
    """One document that differs between a baseline build and a candidate build."""

    model_config = ConfigDict(extra="forbid")

    id: str
    source_id: str
    kind: Literal["added", "removed", "new_version", "updated"]
    path: str
    baseline_revision: str | None = None
    candidate_revision: str | None = None
    content_changed: bool = False
    changed_fields: list[str] = Field(default_factory=list)
    review: list[str] = Field(default_factory=list)


class SourceChange(BaseModel):
    """How one source's pin and document set moved between two builds."""

    model_config = ConfigDict(extra="forbid")

    id: str
    status: Literal["unchanged", "updated", "new_version", "added", "removed"]
    baseline_revision: str | None = None
    baseline_release: str | None = None
    candidate_revision: str | None = None
    candidate_release: str | None = None
    retention: str | None = None
    maintainer: str | None = None
    added: int = 0
    removed: int = 0
    new_version: int = 0
    updated: int = 0
    unchanged: int = 0


class ChangeReport(BaseModel):
    """Deterministic document-level difference between two curate builds.

    Downstream indexes apply it without fetching upstream content: ``removed``
    documents are deleted, ``added`` documents are indexed, and ``new_version``
    or ``updated`` documents are re-indexed when ``content_changed`` is true and
    otherwise have only their metadata refreshed.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    baseline_snapshot_sha256: str
    candidate_snapshot_sha256: str
    baseline_acquisition_sha256: str | None = None
    candidate_acquisition_sha256: str | None = None
    sources: list[SourceChange]
    changes: list[DocumentChange]
    unchanged: int
    review_required: list[str]


def check_updates(
    scope_path: Path | str,
    *,
    api: ApiClient | None = None,
    list_files: FileLister | None = None,
    sleep: Callable[[float], None] = time.sleep,
    today: datetime.date | None = None,
) -> UpdateReport:
    """Report where each source's refresh policy points and what would change.

    Parameters
    ----------
    scope_path : Path or str
        Acquisition scope JSON, such as ``corpus/sources.json``.
    api : callable, optional
        Function taking a GitHub REST path such as ``repos/o/r/releases/latest``
        and returning the decoded JSON, or ``None`` when the resource does not
        exist. Defaults to the public API, sending ``GITHUB_TOKEN`` when set.
    list_files : callable, optional
        Function returning the blob listing of a source at its revision.
    sleep : callable, optional
        Pause between requests, honoring the scope's request interval.
    today : date, optional
        Date used for retention ``review_by`` checks; defaults to today.

    Returns
    -------
    UpdateReport
        One entry per source, in scope order, with sources behind their target
        marked ``behind`` and held back when a selected file is missing there.

    Raises
    ------
    CurationValidationError
        If the scope is invalid or a GitHub request fails.
    """
    scope_file = Path(scope_path)
    scope = _load_scope(scope_file)
    client = api or _github_api
    list_blobs = list_files or _list_github_files
    today = today or datetime.date.today()
    interval = scope.request_interval_seconds
    sources = {source.id: source for source in scope.sources}
    results: dict[str, SourceUpdate] = {}

    ordered = [s for s in scope.sources if s.refresh.track != "submodule"] + [
        s for s in scope.sources if s.refresh.track == "submodule"
    ]
    for source in ordered:
        update = SourceUpdate(
            id=source.id,
            maintainer=source.maintainer,
            track=source.refresh.track,
            cadence=source.refresh.cadence,
            retention=source.retention.policy,
            pinned_revision=source.revision,
            pinned_release=source.release,
        )
        review_by = source.retention.review_by
        if review_by is not None and review_by <= today:
            update.flags.append(f"retention review due since {review_by.isoformat()}")
        if source.refresh.track != "pinned":
            sleep(interval)
            _resolve_target(source, sources, results, client, update)
        if update.target_revision is not None and update.target_revision != source.revision:
            update.behind = True
            sleep(interval)
            _preview_changes(source, update, list_blobs, sleep, interval)
            update.flags.extend(_label_flags(source))
        results[source.id] = update

    return UpdateReport(
        checked_at=datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        scope_sha256=hashlib.sha256(scope_file.read_bytes()).hexdigest(),
        sources=[results[source.id] for source in scope.sources],
    )


def propose_scope(scope_path: Path | str, report: UpdateReport) -> str:
    """Return scope JSON text moving every proposable source to its target.

    Only ``revision`` and ``release`` lines change. The original formatting is
    kept when the edited text parses to exactly the intended scope; otherwise
    the scope is re-serialized with two-space indentation.

    Parameters
    ----------
    scope_path : Path or str
        Scope the report was produced from.
    report : UpdateReport
        Result of :func:`check_updates` on that scope.

    Returns
    -------
    str
        The candidate scope as JSON text ending in a newline.

    Raises
    ------
    CurationValidationError
        If the report was produced from a different scope file or the
        resulting scope fails validation.
    """
    scope_file = Path(scope_path)
    text = scope_file.read_text(encoding="utf-8")
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != report.scope_sha256:
        raise CurationValidationError("update report was produced from a different scope")
    moves = {
        source.id: (source.target_revision or "", source.target_label or "", source.track)
        for source in report.proposed
    }
    data = json.loads(text)
    expected = json.loads(text)
    for entry in expected["sources"]:
        if entry["id"] in moves:
            revision, label, track = moves[entry["id"]]
            entry["revision"] = revision
            entry["release"] = _proposed_release(entry["release"], label, track)
    if expected == data:
        return text

    edited = _edit_pins(text, expected)
    if json.loads(edited) != expected:
        edited = json.dumps(expected, indent=2, ensure_ascii=False) + "\n"
    failures = validate_source_scope(SourceScope.model_validate_json(edited))
    if failures:
        raise CurationValidationError("; ".join(failures))

    return edited


def diff_builds(
    baseline_root: Path | str,
    candidate_root: Path | str,
    scope_path: Path | str | None = None,
) -> ChangeReport:
    """Compare two curate builds document by document.

    Parameters
    ----------
    baseline_root : Path or str
        Earlier build, typically the unpacked full archive of the last release.
    candidate_root : Path or str
        Newer build to describe relative to the baseline.
    scope_path : Path or str, optional
        Scope the candidate was built from; adds each source's retention policy
        and maintainer to the report and flags removals from retained sources.

    Returns
    -------
    ChangeReport
        Sources and documents in deterministic ID order.

    Raises
    ------
    CurationValidationError
        If either build lacks its artifacts or the scope does not match the
        candidate build.
    """
    baseline = _BuildIndex.load(Path(baseline_root))
    candidate = _BuildIndex.load(Path(candidate_root))
    policies: dict[str, AcquisitionSource] = {}
    if scope_path is not None:
        scope_file = Path(scope_path)
        if hashlib.sha256(scope_file.read_bytes()).hexdigest() != candidate.record.scope_sha256:
            raise CurationValidationError("scope does not match the candidate build")
        policies = {source.id: source for source in _load_scope(scope_file).sources}

    changes: list[DocumentChange] = []
    unchanged = 0
    for doc_id in sorted(baseline.documents.keys() | candidate.documents.keys()):
        before = baseline.documents.get(doc_id)
        after = candidate.documents.get(doc_id)
        change = _document_change(doc_id, before, after, baseline, candidate, policies)
        if change is None:
            unchanged += 1
        else:
            changes.append(change)

    return ChangeReport(
        baseline_snapshot_sha256=baseline.review.snapshot_sha256,
        candidate_snapshot_sha256=candidate.review.snapshot_sha256,
        baseline_acquisition_sha256=baseline.review.acquisition_sha256,
        candidate_acquisition_sha256=candidate.review.acquisition_sha256,
        sources=_source_changes(baseline, candidate, changes, policies),
        changes=changes,
        unchanged=unchanged,
        review_required=[change.id for change in changes if change.review],
    )


def render_updates(report: UpdateReport) -> str:
    """Return a Markdown summary of an update report."""
    lines = [
        "| Source | Track | Pinned | Target | Status | Notes |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for source in report.sources:
        if source.track == "pinned":
            status = "pinned"
        elif source.held is not None:
            status = "held"
        elif source.behind:
            status = "proposed"
        else:
            status = "current"
        notes = list(source.flags)
        if source.held is not None:
            notes.insert(0, source.held)
        if source.behind:
            counts = []
            if source.changed_paths:
                counts.append(f"{len(source.changed_paths)} selected files changed")
            if source.pattern_added:
                counts.append(f"{len(source.pattern_added)} pattern files added")
            if source.pattern_removed:
                counts.append(f"{len(source.pattern_removed)} pattern files removed")
            notes.extend(counts)
        target = source.target_label or ""
        if source.target_revision is not None and source.behind:
            target = f"{target} (`{source.target_revision[:7]}`)".strip()
        lines.append(
            f"| {source.id} | {source.track} | {_cell(source.pinned_release)} "
            f"(`{source.pinned_revision[:7]}`) | {_cell(target)} | {status} | "
            f"{_cell('; '.join(notes))} |"
        )
    proposed = report.proposed
    lines.append("")
    lines.append(
        f"{len(proposed)} of {len(report.sources)} sources proposed for update"
        if proposed
        else "No sources are behind their refresh targets."
    )

    return "\n".join(lines) + "\n"


def render_changes(report: ChangeReport) -> str:
    """Return a Markdown summary of a change report."""
    counts = {kind: 0 for kind in ("added", "removed", "new_version", "updated")}
    for change in report.changes:
        counts[change.kind] += 1
    lines = [
        f"{counts['added']} added, {counts['removed']} removed, "
        f"{counts['new_version']} at a new source version, {counts['updated']} updated, "
        f"{report.unchanged} unchanged documents; {len(report.review_required)} need review.",
        "",
        "| Source | Status | Baseline | Candidate | Retention | Added | Removed | New version | Updated |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for source in report.sources:
        if source.status == "unchanged":
            continue
        lines.append(
            f"| {source.id} | {source.status} | {_pin(source.baseline_release, source.baseline_revision)} "
            f"| {_pin(source.candidate_release, source.candidate_revision)} | {_cell(source.retention)} "
            f"| {source.added} | {source.removed} | {source.new_version} | {source.updated} |"
        )
    if report.review_required:
        lines.append("")
        lines.append("Documents needing review:")
        for change in report.changes:
            if change.review:
                lines.append(f"- `{change.id}`: {'; '.join(change.review)}")

    return "\n".join(lines) + "\n"


def _resolve_target(
    source: AcquisitionSource,
    sources: dict[str, AcquisitionSource],
    results: dict[str, SourceUpdate],
    client: ApiClient,
    update: SourceUpdate,
) -> None:
    """Fill the target revision and label for a tracked source, or hold it."""
    owner, repo = _github_repository(source)
    policy = source.refresh
    if policy.track == "release":
        release = client(f"repos/{owner}/{repo}/releases/latest")
        if release is None:
            update.held = "no GitHub releases; track a branch instead"
            return
        tag = release["tag_name"]
        commit = client(f"repos/{owner}/{repo}/commits/{tag}")
        if commit is None:
            update.held = f"release tag {tag} has no commit"
            return
        update.target_revision = commit["sha"]
        update.target_label = tag
    elif policy.track == "branch":
        commit = client(f"repos/{owner}/{repo}/commits/{policy.branch}")
        if commit is None:
            update.held = f"branch {policy.branch} not found"
            return
        update.target_revision = commit["sha"]
        update.target_label = f"{policy.branch} head"
    elif policy.track == "submodule":
        parent = sources[policy.parent or ""]
        parent_update = results[parent.id]
        parent_revision = parent_update.target_revision or parent.revision
        parent_label = parent_update.target_label or parent.release
        parent_owner, parent_repo = _github_repository(parent)
        tree = client(f"repos/{parent_owner}/{parent_repo}/git/trees/{parent_revision}?recursive=1")
        if tree is not None and tree.get("truncated"):
            update.held = f"truncated file listing for {parent.id} at {parent_revision[:7]}"
            return
        gitlink = next(
            (
                item["sha"]
                for item in (tree or {}).get("tree", [])
                if item["type"] == "commit" and item["path"] == policy.path
            ),
            None,
        )
        if gitlink is None:
            update.held = f"no submodule at {policy.path} in {parent.id} {parent_revision[:7]}"
            return
        update.target_revision = gitlink
        update.target_label = f"gitlink in {parent.id} {parent_label}"


def _label_flags(source: AcquisitionSource) -> list[str]:
    """Flag release labels a proposal cannot rewrite reliably on its own."""
    flags = []
    if source.refresh.track != "release" and _VERSION_TOKEN.search(source.release):
        flags.append("release label needs a manual update")
    if "cohort" in source.release.lower():
        flags.append("cohort label needs confirmation against the e3sm-unified recipe")

    return flags


def _preview_changes(
    source: AcquisitionSource,
    update: SourceUpdate,
    list_blobs: FileLister,
    sleep: Callable[[float], None],
    interval: float,
) -> None:
    """Compare the pinned and target Git trees for the source's selections."""
    target = source.model_copy(update={"revision": update.target_revision})
    pinned_tree = list_blobs(source)
    sleep(interval)
    target_tree = list_blobs(target)
    for document in source.documents:
        if document.path not in target_tree:
            update.missing_paths.append(document.path)
        elif target_tree[document.path] != pinned_tree.get(document.path):
            update.changed_paths.append(document.path)
            if document.role == "license":
                update.flags.append(f"license file changed: {document.path}")
    if update.missing_paths:
        update.held = f"missing at target: {', '.join(update.missing_paths)}"
    if any(document.lines for document in source.documents):
        update.flags.append("line ranges need re-review")
    before = set(_matched_paths(source, pinned_tree))
    after = set(_matched_paths(source, target_tree))
    explicit = {document.path for document in source.documents}
    update.pattern_added = sorted(after - before - explicit)
    update.pattern_removed = sorted(before - after - explicit)
    if (
        source.refresh.track == "branch"
        and update.held is None
        and not (update.changed_paths or update.pattern_added or update.pattern_removed)
    ):
        update.held = f"no selected files changed at {update.target_label}"


def _proposed_release(label: str, target_label: str, track: str) -> str:
    """Return the release label to propose for a moved source.

    For release tracking the first version number before any comma is replaced
    by the new tag, so ``v3.2.0, Unified 1.13.0 cohort`` becomes
    ``v3.3.0, Unified 1.13.0 cohort``; other labels are kept for a reviewer.
    """
    if track != "release":
        return label
    head, sep, tail = label.partition(",")
    if _VERSION_TOKEN.search(head):
        return f"{_VERSION_TOKEN.sub(target_label, head, count=1)}{sep}{tail}"

    return f"{target_label}, {label}"


def _edit_pins(text: str, expected: dict[str, Any]) -> str:
    """Rewrite revision and release lines per source, keeping the rest verbatim."""
    wanted = {entry["id"]: entry for entry in expected["sources"]}
    lines = text.split("\n")
    current: str | None = None
    for index, line in enumerate(lines):
        if match := re.fullmatch(r'(\s*)"id": "([^"]*)",?', line):
            current = match.group(2) if match.group(2) in wanted else None
            continue
        if current is None:
            continue
        for field in ("revision", "release"):
            if match := re.fullmatch(rf'(\s*)"{field}": "((?:[^"\\]|\\.)*)"(,?)', line):
                value = json.dumps(wanted[current][field], ensure_ascii=False)
                lines[index] = f'{match.group(1)}"{field}": {value}{match.group(3)}'

    return "\n".join(lines)


class _BuildIndex:
    """Documents, review, and captured content of one build."""

    def __init__(self, root: Path, record: AcquisitionRecord, review: ReviewArtifact) -> None:
        self.root = root
        self.record = record
        self.review = review
        self.documents = {document.id: document for document in record.documents}

    @classmethod
    def load(cls, root: Path) -> _BuildIndex:
        try:
            record = AcquisitionRecord.model_validate_json((root / "acquisition.json").read_bytes())
            review = ReviewArtifact.model_validate_json(
                (root / "captured" / "review.json").read_bytes()
            )
        except (OSError, ValueError) as error:
            raise CurationValidationError(f"not a corpus build: {root}: {error}") from error

        return cls(root, record, review)

    def content_hash(self, document: AcquiredDocument) -> str:
        """Hash captured text with its pinned revision masked, or raw bytes for license files.

        The capture header cites the document at its revision, so an unchanged
        file captured at a new revision must still hash the same.
        """
        if not document.captured:
            return document.sha256
        path = self.root / "captured" / "content" / f"{document.id}.md"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise CurationValidationError(f"missing captured content: {path}") from error

        return hashlib.sha256(
            text.replace(document.revision, "<revision>").encode("utf-8")
        ).hexdigest()


def _document_change(
    doc_id: str,
    before: AcquiredDocument | None,
    after: AcquiredDocument | None,
    baseline: _BuildIndex,
    candidate: _BuildIndex,
    policies: dict[str, AcquisitionSource],
) -> DocumentChange | None:
    """Classify one document, returning ``None`` when it is unchanged."""
    if before is None and after is not None:
        return DocumentChange(
            id=doc_id,
            source_id=after.source_id,
            kind="added",
            path=after.path,
            candidate_revision=after.revision,
            content_changed=True,
        )
    if after is None and before is not None:
        review = []
        policy = policies.get(before.source_id)
        if policy is not None and policy.retention.policy == "retain":
            review.append("removed from a retained source")
        return DocumentChange(
            id=doc_id,
            source_id=before.source_id,
            kind="removed",
            path=before.path,
            baseline_revision=before.revision,
            content_changed=True,
            review=review,
        )
    assert before is not None and after is not None
    previous, current = _compared_fields(before), _compared_fields(after)
    changed_fields = [field for field in _COMPARED_FIELDS if previous[field] != current[field]]
    content_changed = baseline.content_hash(before) != candidate.content_hash(after)
    if before.revision == after.revision and not changed_fields and not content_changed:
        return None
    review = []
    if any(field in changed_fields for field in _ACCESS_FIELDS):
        review.append("access terms changed")
    if not after.captured and content_changed:
        review.append("license text changed")
    if (before.lines or after.lines) and (
        before.sha256 != after.sha256 or "lines" in changed_fields
    ):
        review.append("line selection needs re-review")
    if "notes" in changed_fields:
        review.append("notes changed")

    return DocumentChange(
        id=doc_id,
        source_id=after.source_id,
        kind="new_version" if before.revision != after.revision else "updated",
        path=after.path,
        baseline_revision=before.revision,
        candidate_revision=after.revision,
        content_changed=content_changed,
        changed_fields=changed_fields,
        review=review,
    )


def _compared_fields(document: AcquiredDocument) -> dict[str, Any]:
    """Return the metadata compared between builds.

    A license URL derived from a license file names the pinned revision, so the
    revision is masked; the license text itself is compared as a document.
    """
    values = {field: getattr(document, field) for field in _COMPARED_FIELDS}
    values["license_url"] = values["license_url"].replace(f"/{document.revision}/", "/<revision>/")

    return values


def _source_changes(
    baseline: _BuildIndex,
    candidate: _BuildIndex,
    changes: list[DocumentChange],
    policies: dict[str, AcquisitionSource],
) -> list[SourceChange]:
    """Summarize document changes per source in ID order."""
    pins: dict[str, dict[str, tuple[str, str]]] = {"baseline": {}, "candidate": {}}
    for label, index in (("baseline", baseline), ("candidate", candidate)):
        for document in index.record.documents:
            pins[label].setdefault(document.source_id, (document.revision, document.release))
    by_source: dict[str, list[DocumentChange]] = {}
    changed_ids = {change.id for change in changes}
    for change in changes:
        by_source.setdefault(change.source_id, []).append(change)
    unchanged_counts: dict[str, int] = {}
    for document in candidate.record.documents:
        if document.id not in changed_ids:
            unchanged_counts[document.source_id] = unchanged_counts.get(document.source_id, 0) + 1

    sources = []
    for source_id in sorted(pins["baseline"].keys() | pins["candidate"].keys()):
        before = pins["baseline"].get(source_id)
        after = pins["candidate"].get(source_id)
        counts = {kind: 0 for kind in ("added", "removed", "new_version", "updated")}
        for change in by_source.get(source_id, []):
            counts[change.kind] += 1
        if before is None:
            status: Literal["unchanged", "updated", "new_version", "added", "removed"] = "added"
        elif after is None:
            status = "removed"
        elif before[0] != after[0]:
            status = "new_version"
        elif any(counts.values()):
            status = "updated"
        else:
            status = "unchanged"
        policy = policies.get(source_id)
        sources.append(
            SourceChange(
                id=source_id,
                status=status,
                baseline_revision=before[0] if before else None,
                baseline_release=before[1] if before else None,
                candidate_revision=after[0] if after else None,
                candidate_release=after[1] if after else None,
                retention=policy.retention.policy if policy else None,
                maintainer=policy.maintainer if policy else None,
                unchanged=unchanged_counts.get(source_id, 0),
                **counts,
            )
        )

    return sources


def _github_api(path: str) -> Any:
    """Return decoded JSON from the GitHub REST API, or ``None`` for a 404."""
    url = f"https://api.github.com/{path}"
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(1, 4):
        try:
            response = httpx.get(url, timeout=60.0, headers=headers)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            if error.response.status_code < 500 or attempt == 3:
                raise CurationValidationError(f"failed to fetch {url}: {error}") from error
        except httpx.TransportError as error:
            if attempt == 3:
                raise CurationValidationError(f"failed to fetch {url}: {error}") from error
        time.sleep(2.0**attempt)

    raise AssertionError("unreachable")


def _cell(value: str | None) -> str:
    """Escape a value for a Markdown table cell."""
    return (value or "").replace("|", "\\|").replace("\n", " ")


def _pin(release: str | None, revision: str | None) -> str:
    """Format a release label and short revision for a table cell."""
    if revision is None:
        return ""

    return f"{_cell(release)} (`{revision[:7]}`)"
