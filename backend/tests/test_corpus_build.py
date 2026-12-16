"""Tests for reproducible corpus builds; downloads use an in-memory fetcher."""

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import httpx
import pytest

from e3sm_ai_platform.knowledge import corpus_build
from e3sm_ai_platform.knowledge.corpus import load_corpus
from e3sm_ai_platform.knowledge.corpus_build import (
    _fetch,
    approve,
    curate,
    export_runtime_corpus,
    package,
    verify_build,
    verify_release,
)
from e3sm_ai_platform.knowledge.curation import CurationValidationError, capture, validate_corpus

CORPUS_CLI = Path(__file__).resolve().parents[1] / "scripts" / "corpus.py"
REVISION = "0123456789abcdef0123456789abcdef01234567"
RAW = f"https://raw.githubusercontent.com/example/docs/{REVISION}"
FILES = {
    f"{RAW}/README.md": b"# Guide\n\nRun `./case.setup`.  \r\n",
    f"{RAW}/docs/run.rst": b"Run\n===\n\n.. code-block:: bash\n\n    ./case.submit\n\nUse ``````.\n",
    f"{RAW}/LICENSE": b"BSD-3-Clause\n",
}


@pytest.fixture(autouse=True)
def _stub_github_tree(monkeypatch):
    """Keep the default tree lookup offline for the example repository."""
    monkeypatch.setattr(corpus_build, "_list_github_files", lambda source: _blob_ids(FILES, RAW))


def _blob_ids(files, raw):
    """Construct a pinned tree listing from fixture bytes."""
    return {
        url.removeprefix(f"{raw}/"): hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
        for url, body in files.items()
    }


def _scope(tmp_path, *, repository="https://github.com/example/docs"):
    """Write a one-source scope selecting Markdown, RST, and a license companion."""
    scope = {
        "manifest_version": 3,
        "request_interval_seconds": 2,
        "sources": [
            {
                "id": "docs",
                "identity": "Example docs",
                "owner": "Example owner",
                "maintainer": "@reviewer",
                "repository_url": repository,
                "revision": REVISION,
                "release": "1.0",
                "redistribution": "BSD-3-Clause",
                "refresh": {"track": "release", "cadence": "quarterly"},
                "retention": {"policy": "replace"},
                "documents": [
                    {"id": "guide", "path": "README.md"},
                    {"id": "run", "path": "docs/run.rst", "notes": "Test caveat."},
                    {"id": "license", "path": "LICENSE", "role": "license"},
                ],
            }
        ],
    }
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(scope), encoding="utf-8")
    return path


def _approve(root):
    """Mark a build's hash-bound review as approved."""
    review_path = root / "captured" / "review.json"
    review = json.loads(review_path.read_text())
    review["approved"] = True
    review_path.write_text(json.dumps(review), encoding="utf-8")


def _validate_approved(root):
    """Run the documented approval check against a capture directory."""
    return subprocess.run(
        [sys.executable, str(CORPUS_CLI), "validate", str(root / "captured"), "--require-approved"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_curate_keeps_raw_bytes_and_captures_verbatim_text(tmp_path):
    """Curate retains raw files, fences non-Markdown text, and skips license capture."""
    pauses = []
    root = tmp_path / "build"
    snapshot = curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=pauses.append)

    assert [record.id for record in snapshot.records] == ["guide", "run"]
    assert pauses == [2, 2, 2]
    record = json.loads((root / "acquisition.json").read_text())
    by_id = {document["id"]: document for document in record["documents"]}
    assert by_id["license"]["captured"] is False
    assert by_id["run"]["notes"] == "Test caveat."
    assert by_id["run"]["url"] == f"https://github.com/example/docs/blob/{REVISION}/docs/run.rst"
    assert (
        by_id["guide"]["license_url"] == f"https://github.com/example/docs/blob/{REVISION}/LICENSE"
    )
    raw = (root / by_id["guide"]["raw_path"]).read_bytes()
    assert raw == FILES[f"{RAW}/README.md"]
    assert by_id["guide"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert by_id["guide"]["git_blob_sha1"] == _blob_ids(FILES, RAW)["README.md"]
    run = (root / "captured/content/run.md").read_text()
    assert "```````rst\nRun\n===\n\n.. code-block:: bash\n\n    ./case.submit\n" in run
    assert f"<https://github.com/example/docs/blob/{REVISION}/docs/run.rst>" in run
    assert (root / "captured/content/guide.md").read_text().endswith("Run `./case.setup`.\n")
    assert verify_build(root) == []
    assert validate_corpus(root / "captured", require_approved=True) == ["review is not approved"]


def test_curate_is_reproducible_and_atomic(tmp_path):
    """Rebuilds match; overwrite replaces builds safely; failures leave no output."""
    scope = _scope(tmp_path)
    first, second = tmp_path / "first", tmp_path / "second"
    curate(scope, first, fetch=FILES.__getitem__, sleep=lambda _: None)
    curate(scope, second, fetch=FILES.__getitem__, sleep=lambda _: None)
    assert (first / "captured/snapshot.json").read_bytes() == (
        second / "captured/snapshot.json"
    ).read_bytes()

    with pytest.raises(CurationValidationError, match="already exists"):
        curate(scope, first, fetch=FILES.__getitem__, sleep=lambda _: None)
    curate(scope, first, overwrite=True, fetch=FILES.__getitem__, sleep=lambda _: None)
    assert verify_build(first, scope) == []
    assert not (tmp_path / "first.previous").exists()

    def failing(url):
        raise CurationValidationError(f"failed to fetch {url}")

    with pytest.raises(CurationValidationError, match="failed to fetch"):
        curate(scope, tmp_path / "failed", fetch=failing, sleep=lambda _: None)
    assert not (tmp_path / "failed").exists()
    assert not (tmp_path / "failed.partial").exists()

    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    (unrelated / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(CurationValidationError, match="not a corpus build"):
        curate(scope, unrelated, overwrite=True, fetch=FILES.__getitem__, sleep=lambda _: None)
    assert (unrelated / "keep.txt").is_file()


@pytest.mark.parametrize("missing", [True, False])
def test_curate_rejects_downloads_that_do_not_match_pinned_tree(tmp_path, missing):
    """An absent file or changed download cannot replace a verified build."""
    scope = _scope(tmp_path)
    root = tmp_path / "build"
    curate(scope, root, fetch=FILES.__getitem__, sleep=lambda _: None)
    acquisition = (root / "acquisition.json").read_bytes()
    listing = _blob_ids(FILES, RAW)
    if missing:
        del listing["LICENSE"]
    files = {**FILES, f"{RAW}/LICENSE": b"different downloaded license"}
    message = "absent from pinned Git tree" if missing else "Git blob SHA-1 mismatch"

    with pytest.raises(CurationValidationError, match=f"{message}.*docs:LICENSE at {REVISION}"):
        curate(
            scope,
            root,
            overwrite=True,
            fetch=files.__getitem__,
            list_files=lambda source: listing,
            sleep=lambda _: None,
        )

    assert (root / "acquisition.json").read_bytes() == acquisition
    assert verify_build(root, scope) == []
    assert not root.with_suffix(".partial").exists()


def test_curate_rejects_invalid_or_unsupported_scopes(tmp_path):
    """Invalid scopes and non-GitHub repositories fail before any download."""
    with pytest.raises(CurationValidationError, match="unsupported repository URL"):
        curate(_scope(tmp_path, repository="https://gitlab.example/docs"), tmp_path / "out")
    scope_path = _scope(tmp_path)
    scope = json.loads(scope_path.read_text())
    scope["sources"][0]["revision"] = "main"
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    with pytest.raises(CurationValidationError, match="unpinned revision for docs"):
        curate(scope_path, tmp_path / "out")


def test_verify_build_detects_raw_and_captured_tampering(tmp_path):
    """Verification binds captured content to the raw bytes it came from."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    raw = root / "raw/docs" / REVISION / "docs/run.rst"
    raw.write_bytes(raw.read_bytes() + b"changed\n")
    assert verify_build(root) == ["raw hash mismatch for run"]


@pytest.mark.parametrize(
    ("field", "value"), [("release", "2.0"), ("notes", "Fully validated on all machines.")]
)
def test_approved_build_rejects_edited_acquisition_metadata(tmp_path, field, value):
    """Approval validation, export, and packaging reject the same edits."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    _approve(root)
    assert verify_build(root) == []
    assert _validate_approved(root).returncode == 0

    path = root / "acquisition.json"
    record = json.loads(path.read_text())
    record["documents"][0][field] = value
    path.write_text(json.dumps(record), encoding="utf-8")

    message = "acquisition record does not match its review"
    result = _validate_approved(root)
    assert result.returncode == 2
    assert message in result.stderr
    assert verify_build(root) == [message]
    with pytest.raises(CurationValidationError, match=message):
        export_runtime_corpus(root, tmp_path / "runtime.json")
    with pytest.raises(CurationValidationError, match=message):
        package(root, tmp_path / "release", "1.0.0")


@pytest.mark.parametrize(
    ("problem", "message"),
    [
        ("missing acquisition", "invalid acquisition record"),
        ("missing fingerprint", "rerun make corpus-curate and review again"),
        ("malformed review", "invalid review"),
    ],
)
def test_approval_reports_invalid_acquisition_binding(tmp_path, problem, message):
    """Incomplete or malformed builds fail with a validation error, not a traceback."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    _approve(root)
    review_path = root / "captured" / "review.json"
    if problem == "missing acquisition":
        (root / "acquisition.json").unlink()
    elif problem == "missing fingerprint":
        review = json.loads(review_path.read_text())
        del review["acquisition_sha256"]
        review_path.write_text(json.dumps(review), encoding="utf-8")
    elif problem == "malformed review":
        review_path.write_text("[]", encoding="utf-8")
        (root / "raw/docs" / REVISION / "docs/run.rst").write_bytes(b"changed")
        assert "raw hash mismatch for run" in verify_build(root)

    result = _validate_approved(root)
    assert result.returncode == 2
    assert message in result.stderr
    assert "Traceback" not in result.stderr
    assert any(message in failure for failure in verify_build(root))


def test_acquisition_binding_preserves_capture_hashes_and_ignores_download_time(tmp_path):
    """Acquisition binding leaves capture bytes and standalone approval unchanged."""
    root = tmp_path / "build"
    standalone = tmp_path / "standalone"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    # Match the standalone pilot layout: its acquisition record is under raw/.
    shutil.copytree(root / "prepared", standalone / "prepared")
    shutil.copyfile(root / "capture-manifest.json", standalone / "capture-manifest.json")
    (standalone / "raw").mkdir()
    shutil.copyfile(root / "acquisition.json", standalone / "raw" / "acquisition.json")
    capture(standalone / "capture-manifest.json", standalone / "captured")
    _approve(standalone)
    assert _validate_approved(standalone).returncode == 0

    captured = root / "captured"
    plain_capture = standalone / "captured"
    bound_review = json.loads((captured / "review.json").read_text())
    plain_review = json.loads((plain_capture / "review.json").read_text())
    for artifact in ("snapshot", "catalog"):
        assert (captured / f"{artifact}.json").read_bytes() == (
            plain_capture / f"{artifact}.json"
        ).read_bytes()
        assert bound_review[f"{artifact}_sha256"] == plain_review[f"{artifact}_sha256"]

    path = root / "acquisition.json"
    record = json.loads(path.read_text())
    record["documents"][0]["acquired_at"] = "2000-01-01T00:00:00+00:00"
    path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    _approve(root)
    assert verify_build(root) == []
    assert _validate_approved(root).returncode == 0


def test_approve_binds_to_reviewed_hashes_and_verified_builds(tmp_path):
    """Approval refuses other candidates and tampered builds, and is idempotent."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    review_path = root / "captured" / "review.json"
    reviewed = json.loads(review_path.read_text())

    with pytest.raises(CurationValidationError, match="snapshot_sha256 differ"):
        approve(root, snapshot_sha256="0" * 64)
    with pytest.raises(CurationValidationError, match="acquisition_sha256 differ"):
        approve(root, acquisition_sha256="0" * 64, snapshot_sha256=reviewed["snapshot_sha256"])
    assert json.loads(review_path.read_text())["approved"] is False
    assert validate_corpus(root / "captured", require_approved=True) == ["review is not approved"]

    review = approve(
        root,
        snapshot_sha256=reviewed["snapshot_sha256"],
        acquisition_sha256=reviewed["acquisition_sha256"],
    )
    assert review.approved is True
    assert review.snapshot_sha256 == reviewed["snapshot_sha256"]
    written = json.loads(review_path.read_text())
    assert written == {**reviewed, "approved": True}
    assert verify_build(root, require_approved=True) == []
    assert approve(root).approved is True
    assert json.loads(review_path.read_text()) == written

    result = subprocess.run(
        [sys.executable, str(CORPUS_CLI), "approve", str(root), "--snapshot-sha256", "0" * 64],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "does not match the reviewed candidate" in result.stderr
    assert "Traceback" not in result.stderr

    raw = root / "raw/docs" / REVISION / "docs/run.rst"
    raw.write_bytes(raw.read_bytes() + b"changed\n")
    with pytest.raises(CurationValidationError, match="raw hash mismatch for run"):
        approve(root)


def test_verify_build_reports_builds_from_another_scope(tmp_path):
    """A build is out of date once its scope file changes."""
    scope = _scope(tmp_path)
    root = tmp_path / "build"
    curate(scope, root, fetch=FILES.__getitem__, sleep=lambda _: None)
    assert verify_build(root, scope) == []

    scope.write_text(scope.read_text().replace("Test caveat.", "Changed caveat."), encoding="utf-8")
    assert verify_build(root, scope) == [f"build is out of date with {scope}; rerun curate"]


def test_package_requires_approval_and_is_deterministic(tmp_path):
    """Packaging refuses unapproved builds and archives a build that verifies unpacked."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    with pytest.raises(CurationValidationError, match="review is not approved"):
        package(root, tmp_path / "release", "1.0.0")
    for version in ("../1", "1.0-RUNTIME"):
        with pytest.raises(CurationValidationError, match="unsafe package version"):
            package(root, tmp_path / "release", version)

    _approve(root)
    archive = package(root, tmp_path / "release", "1.0.0")
    first = archive.read_bytes()
    assert package(root, tmp_path / "release", "1.0.0").read_bytes() == first
    checksum = archive.with_name("e3sm-docs-corpus-1.0.0.tar.gz.sha256").read_text()
    assert checksum == f"{hashlib.sha256(first).hexdigest()}  e3sm-docs-corpus-1.0.0.tar.gz\n"
    with tarfile.open(archive) as contents:
        names = contents.getnames()
    assert f"e3sm-docs-corpus-1.0.0/raw/docs/{REVISION}/LICENSE" in names
    assert "e3sm-docs-corpus-1.0.0/captured/content/run.md" in names
    assert "e3sm-docs-corpus-1.0.0/acquisition.json" in names
    assert f"e3sm-docs-corpus-1.0.0/raw/docs/{REVISION}/docs/run.rst" in names
    assert not any("/prepared/" in name for name in names)
    with tarfile.open(archive) as contents:
        contents.extractall(tmp_path / "unpacked", filter="data")
    assert verify_build(tmp_path / "unpacked" / "e3sm-docs-corpus-1.0.0") == []


def test_verify_release_describes_intact_archives_and_rejects_tampering(tmp_path):
    """Release verification matches what a consumer downloads to the approved build."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    _approve(root)
    release = tmp_path / "release"
    with pytest.raises(CurationValidationError, match="missing release file"):
        verify_release(release, "1.0.0")
    archive = package(root, release, "1.0.0")
    runtime = release / "e3sm-docs-corpus-1.0.0-runtime.tar.gz"
    review = json.loads((root / "captured" / "review.json").read_text())

    manifest = verify_release(release, "1.0.0")
    assert manifest.tag == "corpus-v1.0.0"
    assert manifest.full_archive.name == archive.name
    assert manifest.full_archive.sha256 == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert manifest.runtime_archive.name == runtime.name
    assert manifest.runtime_archive.byte_length == len(runtime.read_bytes())
    assert manifest.snapshot_sha256 == review["snapshot_sha256"]
    assert manifest.acquisition_sha256 == review["acquisition_sha256"]
    assert manifest.document_count == 2
    assert manifest.source_ids == ["docs"]
    assert manifest.runtime_snapshot_id.startswith("sha256:")

    result = subprocess.run(
        [
            sys.executable,
            str(CORPUS_CLI),
            "verify-release",
            str(release),
            "--version",
            "1.0.0",
            "--manifest",
            str(tmp_path / "out" / "manifest.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert f"{manifest.runtime_archive.sha256}  {runtime.name}" in result.stdout
    assert json.loads((tmp_path / "out" / "manifest.json").read_text()) == manifest.model_dump(
        mode="json"
    )

    original = runtime.read_bytes()
    runtime.write_bytes(original + b"\n")
    with pytest.raises(CurationValidationError, match=f"checksum mismatch for {runtime.name}"):
        verify_release(release, "1.0.0")
    runtime.write_bytes(original)

    _repack(runtime, "e3sm-docs-corpus-1.0.0-runtime/runtime-corpus.json", b"[]\n")
    with pytest.raises(CurationValidationError, match="does not match the full archive"):
        verify_release(release, "1.0.0")

    package(root, release, "1.0.0")
    _repack(runtime, "e3sm-docs-corpus-1.0.0-runtime/licenses/extra.txt", b"stray\n")
    with pytest.raises(CurationValidationError, match="unexpected \\['licenses/extra.txt'\\]"):
        verify_release(release, "1.0.0")


def _repack(path, member, data):
    """Rewrite one member of a release archive and refresh its checksum file."""
    members = {}
    with tarfile.open(path) as bundle:
        for info in bundle:
            handle = bundle.extractfile(info)
            if handle is not None:
                members[info.name] = handle.read()
    members[member] = data
    with tarfile.open(path, "w:gz") as bundle:
        for name, body in sorted(members.items()):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            bundle.addfile(info, io.BytesIO(body))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_name(f"{path.name}.sha256").write_text(f"{digest}  {path.name}\n", encoding="utf-8")


@pytest.mark.parametrize("approved_selection", [True, False])
def test_package_bundles_nco_permission_and_license(tmp_path, approved_selection):
    """Both release archives carry the notices only for the approved excerpts."""
    revision = "b0de4bb1a14d085bbba811a95435919501a974f2"
    scope_path = _scope(tmp_path)
    scope = json.loads(scope_path.read_text())
    source = scope["sources"][0]
    source.update(id="nco", repository_url="https://github.com/nco/nco", revision=revision)
    source["documents"] = [
        {"id": "nco-license", "path": "LICENSE", "role": "license"},
        {
            "id": "nco-manual",
            "path": "doc/nco.texi",
            "lines": [[14, 21], [19685, 21956], [26475, 30520]] if approved_selection else [[1, 2]],
        },
    ]
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    raw = f"https://raw.githubusercontent.com/nco/nco/{revision}"
    manual = b"raw-only preface\n" + b"manual line\n" * 30519
    files = {f"{raw}/LICENSE": b"software license\n", f"{raw}/doc/nco.texi": manual}
    root = tmp_path / "build"
    curate(
        scope_path,
        root,
        fetch=files.__getitem__,
        list_files=lambda source: _blob_ids(files, raw),
        sleep=lambda _: None,
    )
    _approve(root)
    release = tmp_path / "release"
    if not approved_selection:
        with pytest.raises(CurationValidationError, match="outside the approved release scope"):
            package(root, release, "1.0")
        assert not release.exists()
        return

    archive = package(root, release, "1.0")
    runtime = release / "e3sm-docs-corpus-1.0-runtime.tar.gz"
    unpacked = tmp_path / "unpacked"
    with tarfile.open(archive) as full:
        full.extractall(unpacked, filter="data")
    with tarfile.open(runtime) as bundle:
        bundle.extractall(unpacked, filter="data")
    full_root = unpacked / "e3sm-docs-corpus-1.0"
    runtime_root = unpacked / "e3sm-docs-corpus-1.0-runtime"
    assert (full_root / f"raw/nco/{revision}/doc/nco.texi").read_bytes() == manual
    license_text = (full_root / "licenses/nco/GFDL-1.3.txt").read_bytes()
    notice = (full_root / "licenses/nco/NOTICE.md").read_bytes()
    assert (runtime_root / "licenses/nco/GFDL-1.3.txt").read_bytes() == license_text
    assert (runtime_root / "licenses/nco/NOTICE.md").read_bytes() == notice
    assert (runtime_root / f"licenses/upstream/nco/{revision}/LICENSE").read_bytes() == (
        files[f"{raw}/LICENSE"]
    )
    entries = load_corpus(runtime_root / "runtime-corpus.json")
    assert entries[0].source_id == "nco-manual"
    assert "raw-only preface" not in entries[0].text
    assert not (runtime_root / "raw").exists()
    original = runtime.read_bytes()
    package(root, release, "1.0")
    assert runtime.read_bytes() == original
    assert runtime.with_suffix(".gz.sha256").read_text() == (
        f"{hashlib.sha256(original).hexdigest()}  {runtime.name}\n"
    )
    assert b"Version 1.3, 3 November 2008" in license_text
    assert b"granted permission to distribute" in notice
    assert b"quote them in public assistant answers" in notice


def test_fetch_retries_transient_failures_only():
    """Timeouts and server errors are retried; client errors fail immediately."""
    request = httpx.Request("GET", "https://example.test/file")
    calls, pauses = [], []

    def flaky(url, timeout, headers=None):
        calls.append(url)
        if len(calls) < 3:
            raise httpx.ConnectTimeout("timed out", request=request)
        return httpx.Response(200, content=b"ok", request=request)

    assert _fetch("https://example.test/file", get=flaky, sleep=pauses.append) == b"ok"
    assert pauses == [2.0, 4.0]

    def status(code):
        def get(url, timeout, headers=None):
            calls.append(url)
            return httpx.Response(code, request=request)

        return get

    calls.clear()
    with pytest.raises(CurationValidationError, match="404"):
        _fetch("https://example.test/file", get=status(404), sleep=pauses.append)
    assert len(calls) == 1
    calls.clear()
    with pytest.raises(CurationValidationError, match="503"):
        _fetch("https://example.test/file", get=status(503), sleep=lambda _: None)
    assert len(calls) == 3


def test_export_runtime_corpus_loads_with_review_state_in_provenance(tmp_path):
    """Exports use the runtime JSON-array format and record review approval."""
    root = tmp_path / "build"
    curate(_scope(tmp_path), root, fetch=FILES.__getitem__, sleep=lambda _: None)
    output = tmp_path / "runtime" / "corpus.json"

    assert export_runtime_corpus(root, output) == 2
    entries = load_corpus(output)
    assert [entry.source_id for entry in entries] == ["guide", "run"]
    assert entries[1].section == "docs/run.rst"
    assert entries[1].version == "1.0"
    assert entries[0].provenance.endswith("review not approved.")
    assert entries[1].provenance.endswith("review not approved. Curator note: Test caveat.")
    _approve(root)
    export_runtime_corpus(root, output)
    assert load_corpus(output)[0].provenance.endswith("review approved.")

    (root / "captured/content/run.md").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(CurationValidationError, match="content hash mismatch"):
        export_runtime_corpus(root, output)


def test_curate_captures_only_selected_line_ranges(tmp_path):
    """Line selections capture verbatim ranges, keep raw files whole, and are validated."""
    scope_path = _scope(tmp_path)
    scope = json.loads(scope_path.read_text())
    scope["sources"][0]["documents"][1]["lines"] = [[1, 2], [6, 6]]
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    root = tmp_path / "build"

    curate(scope_path, root, fetch=FILES.__getitem__, sleep=lambda _: None)

    run = (root / "captured/content/run.md").read_text()
    assert "Selected Lines 1–2, Lines 6–6 of the file" in run
    assert "Lines 1–2:\n\n```rst\nRun\n===\n```" in run
    assert "Lines 6–6:\n\n```rst\n    ./case.submit\n```" in run
    assert "code-block" not in run
    assert (root / "raw/docs" / REVISION / "docs/run.rst").read_bytes() == FILES[
        f"{RAW}/docs/run.rst"
    ]
    assert verify_build(root) == []

    for lines, message in (
        ([[1, 99]], "line range beyond 8 lines"),
        ([[3, 1]], "invalid line ranges"),
    ):
        scope["sources"][0]["documents"][1]["lines"] = lines
        scope_path.write_text(json.dumps(scope), encoding="utf-8")
        with pytest.raises(CurationValidationError, match=message):
            curate(scope_path, tmp_path / "bad", fetch=FILES.__getitem__, sleep=lambda _: None)


def test_curate_expands_include_patterns_with_explicit_precedence(tmp_path):
    """Patterns add files from the pinned listing; explicit entries keep their IDs."""
    files = {
        **FILES,
        f"{RAW}/docs/guide.md": b"# Guide\n\n.. include:: missing.rst\n.. include:: run.rst\n",
        f"{RAW}/docs/old/legacy.md": b"# Legacy\n",
    }
    listing = {**_blob_ids(files, RAW), "docs/a.png": "0" * 40}
    scope_path = _scope(tmp_path)
    scope = json.loads(scope_path.read_text())
    scope["sources"][0]["include"] = ["docs/**/*.md", "docs/**/*.rst"]
    scope["sources"][0]["exclude"] = ["docs/old/**"]
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    listed, pauses = [], []
    root = tmp_path / "build"

    def list_files(source):
        listed.append(source.id)
        return listing

    snapshot = curate(
        scope_path, root, fetch=files.__getitem__, list_files=list_files, sleep=pauses.append
    )

    assert listed == ["docs"]
    assert [record.id for record in snapshot.records] == ["docs.docs.guide.md", "guide", "run"]
    record = json.loads((root / "acquisition.json").read_text())
    by_id = {document["id"]: document for document in record["documents"]}
    assert by_id["docs.docs.guide.md"]["pattern"] == "docs/**/*.md"
    assert by_id["run"]["pattern"] is None
    assert by_id["run"]["notes"] == "Test caveat."
    assert record["unresolved_includes"] == ["docs.docs.guide.md: missing.rst"]
    assert len(pauses) == 4
    assert verify_build(root) == []


def test_scope_patterns_are_validated(tmp_path):
    """Unsafe patterns, orphan excludes, and pattern ID collisions are rejected."""
    scope_path = _scope(tmp_path)
    scope = json.loads(scope_path.read_text())
    scope["sources"][0]["include"] = ["../secrets/*"]
    scope["sources"][0]["exclude"] = ["docs/old/**"]
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    with pytest.raises(CurationValidationError, match="invalid path pattern"):
        curate(scope_path, tmp_path / "out", fetch=FILES.__getitem__, sleep=lambda _: None)

    scope["sources"][0]["include"] = []
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    with pytest.raises(CurationValidationError, match="exclude patterns without include"):
        curate(scope_path, tmp_path / "out", fetch=FILES.__getitem__, sleep=lambda _: None)

    scope["sources"][0]["include"] = ["docs/*.md"]
    scope["sources"][0]["exclude"] = []
    scope["sources"][0]["documents"].append({"id": "docs.docs.a.md", "path": "notes/a.md"})
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    with pytest.raises(CurationValidationError, match="duplicate document IDs"):
        curate(
            scope_path,
            tmp_path / "out",
            fetch=FILES.__getitem__,
            list_files=lambda source: {"docs/a.md": "0" * 40},
            sleep=lambda _: None,
        )
