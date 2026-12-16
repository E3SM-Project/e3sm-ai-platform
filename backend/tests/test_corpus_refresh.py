"""Tests for scheduled refreshes: cached rebuilds, update checks, and build diffs."""

import datetime
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from e3sm_ai_platform.knowledge import corpus_build
from e3sm_ai_platform.knowledge.corpus_build import curate, verify_build
from e3sm_ai_platform.knowledge.corpus_refresh import (
    check_updates,
    diff_builds,
    propose_scope,
    render_changes,
    render_updates,
)
from e3sm_ai_platform.knowledge.curation import CurationValidationError, validate_source_scope

CORPUS_CLI = Path(__file__).resolve().parents[1] / "scripts" / "corpus.py"
OLD = "0123456789abcdef0123456789abcdef01234567"
NEW = "89abcdef0123456789abcdef0123456789abcdef"
RETAINED = "fedcba9876543210fedcba9876543210fedcba98"
TODAY = datetime.date(2026, 12, 16)
OLD_FILES = {
    "README.md": b"# Guide\n\nRun `./case.setup`.\n",
    "docs/run.rst": b"Run\n===\n\n.. code-block:: bash\n\n    ./case.submit\n",
    "docs/excerpt.rst": b"Excerpt\n=======\n\nFirst edition.\n",
    "docs/legacy.md": b"# Legacy\n",
    "LICENSE": b"BSD-3-Clause\n",
}
NEW_FILES = {
    "README.md": OLD_FILES["README.md"],
    "docs/run.rst": b"Run\n===\n\n.. code-block:: bash\n\n    ./case.submit --resubmit\n",
    "docs/excerpt.rst": b"Excerpt\n=======\n\nSecond edition.\n",
    "docs/new.md": b"# New\n",
    "LICENSE": b"BSD-3-Clause\n\nCopyright updated.\n",
}
TREES = {OLD: OLD_FILES, NEW: NEW_FILES, RETAINED: OLD_FILES}


@pytest.fixture(autouse=True)
def _stub_github_tree(monkeypatch):
    """Resolve every example repository's listing from the fixture trees offline."""
    monkeypatch.setattr(corpus_build, "_list_github_files", _list_files)


def _list_files(source):
    """Return the blob listing of the fixture tree at the source's revision."""
    return _blob_ids(TREES[source.revision])


def _blob_ids(files):
    return {
        path: hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
        for path, body in files.items()
    }


def _fetch(url):
    """Serve raw fixture bytes for either revision of any example repository."""
    _, _, remainder = url.partition("https://raw.githubusercontent.com/example/")
    _, revision, path = remainder.split("/", 2)
    return TREES[revision][path]


def _source(**overrides):
    """Return one release-tracked source selecting explicit files and a pattern."""
    source = {
        "id": "docs",
        "identity": "Example docs",
        "owner": "Example owner",
        "maintainer": "@reviewer",
        "repository_url": "https://github.com/example/docs",
        "revision": OLD,
        "release": "v1.0.0, Unified 1.13.0 cohort",
        "redistribution": "BSD-3-Clause",
        "refresh": {"track": "release", "cadence": "quarterly"},
        "retention": {"policy": "replace"},
        "include": ["docs/**/*.md"],
        "documents": [
            {"id": "guide", "path": "README.md"},
            {"id": "run", "path": "docs/run.rst"},
            {"id": "excerpt", "path": "docs/excerpt.rst", "lines": [[1, 2]]},
            {"id": "license", "path": "LICENSE", "role": "license"},
        ],
    }
    source.update(overrides)
    return source


def _retained(**overrides):
    """Return a pinned, retained older version of the example repository."""
    retained = {
        "id": "old",
        "revision": RETAINED,
        "release": "v0.9.0, migration comparison only",
        "refresh": {"track": "pinned", "cadence": "manual"},
        "retention": {"policy": "retain", "reason": "Compared against during migration."},
        "include": [],
        "documents": [
            {"id": "old-guide", "path": "README.md"},
            {"id": "old-legacy", "path": "docs/legacy.md"},
            {"id": "old-license", "path": "LICENSE", "role": "license"},
        ],
    }
    return _source(**{**retained, **overrides})


def _write_scope(path, sources, **kwargs):
    scope = {"manifest_version": 3, "request_interval_seconds": 1, "sources": sources}
    path.write_text(json.dumps(scope, indent=2, **kwargs) + "\n", encoding="utf-8")
    return path


def _build(tmp_path, name, sources, **kwargs):
    """Curate the given sources into ``tmp_path / name`` with the fixture fetcher."""
    scope = _write_scope(tmp_path / f"{name}-sources.json", sources)
    root = tmp_path / name
    curate(scope, root, fetch=kwargs.pop("fetch", _fetch), sleep=lambda _: None, **kwargs)
    return scope, root


def test_curate_reuses_unchanged_blobs_from_an_earlier_build(tmp_path):
    """A cached rebuild at a new revision downloads only blobs the pinned tree changed."""
    _, baseline = _build(tmp_path, "baseline", [_source()])
    fetched, pauses, logs = [], [], []

    def recording_fetch(url):
        fetched.append(url.rsplit(f"/{NEW}/", 1)[1])
        return _fetch(url)

    scope = _write_scope(tmp_path / "candidate-sources.json", [_source(revision=NEW)])
    candidate = tmp_path / "candidate"
    curate(
        scope,
        candidate,
        cache_from=baseline,
        fetch=recording_fetch,
        sleep=pauses.append,
        log=logs.append,
    )

    assert fetched == ["docs/run.rst", "docs/excerpt.rst", "LICENSE", "docs/new.md"]
    assert pauses == [1, 1, 1, 1]
    assert logs == [f"reused 1 of 5 raw files from {baseline}"]
    before = {
        d["id"]: d for d in json.loads((baseline / "acquisition.json").read_text())["documents"]
    }
    after = {
        d["id"]: d for d in json.loads((candidate / "acquisition.json").read_text())["documents"]
    }
    assert after["guide"]["acquired_at"] == before["guide"]["acquired_at"]
    assert after["guide"]["revision"] == NEW
    assert after["guide"]["raw_path"] == f"raw/docs/{NEW}/README.md"
    assert verify_build(candidate, scope) == []


def test_cached_rebuild_matches_a_fresh_build_and_ignores_bad_cache_entries(tmp_path):
    """Reuse never changes the result; tampered or missing cache files are re-fetched."""
    _, baseline = _build(tmp_path, "baseline", [_source()])
    _, fresh = _build(tmp_path, "fresh", [_source()])
    (baseline / f"raw/docs/{OLD}/README.md").write_bytes(b"tampered\n")
    (baseline / f"raw/docs/{OLD}/LICENSE").unlink()
    fetched = []

    def recording_fetch(url):
        fetched.append(url.rsplit(f"/{OLD}/", 1)[1])
        return _fetch(url)

    scope = _write_scope(tmp_path / "again-sources.json", [_source()])
    again = tmp_path / "again"
    curate(scope, again, cache_from=baseline, fetch=recording_fetch, sleep=lambda _: None)

    assert fetched == ["README.md", "LICENSE"]
    assert (again / "captured/snapshot.json").read_bytes() == (
        fresh / "captured/snapshot.json"
    ).read_bytes()
    fresh_review = json.loads((fresh / "captured/review.json").read_text())
    again_review = json.loads((again / "captured/review.json").read_text())
    assert again_review["acquisition_sha256"] == fresh_review["acquisition_sha256"]
    ids = [d["id"] for d in json.loads((again / "acquisition.json").read_text())["documents"]]
    assert len(ids) == len(set(ids))
    report = diff_builds(fresh, again)
    assert report.changes == [] and report.unchanged == len(ids)

    with pytest.raises(CurationValidationError, match="cache has no acquisition record"):
        curate(scope, tmp_path / "nocache", cache_from=tmp_path, fetch=_fetch, sleep=lambda _: None)


def test_diff_builds_classifies_documents_and_flags_review(tmp_path):
    """Diffs separate new source versions from updates and flag sensitive changes."""
    _, baseline = _build(tmp_path, "baseline", [_source(), _retained()])
    candidate_scope, candidate = _build(
        tmp_path,
        "candidate",
        [
            _source(revision=NEW, release="v2.0.0, Unified 1.13.0 cohort"),
            _retained(documents=_retained()["documents"][::2]),
        ],
    )

    report = diff_builds(baseline, candidate, candidate_scope)

    by_id = {change.id: change for change in report.changes}
    assert sorted(by_id) == [
        "docs.docs.legacy.md",
        "docs.docs.new.md",
        "excerpt",
        "guide",
        "license",
        "old-legacy",
        "run",
    ]
    assert report.unchanged == 2
    assert by_id["docs.docs.new.md"].kind == "added"
    assert by_id["docs.docs.legacy.md"].kind == "removed"
    assert by_id["docs.docs.legacy.md"].review == []
    assert by_id["old-legacy"].kind == "removed"
    assert by_id["old-legacy"].review == ["removed from a retained source"]
    guide = by_id["guide"]
    assert (guide.kind, guide.content_changed, guide.changed_fields) == (
        "new_version",
        False,
        ["release"],
    )
    assert guide.review == []
    assert by_id["run"].kind == "new_version" and by_id["run"].content_changed
    assert by_id["run"].review == []
    excerpt = by_id["excerpt"]
    assert excerpt.content_changed is False
    assert excerpt.review == ["line selection needs re-review"]
    assert by_id["license"].review == ["license text changed"]
    assert report.review_required == ["excerpt", "license", "old-legacy"]
    sources = {source.id: source for source in report.sources}
    assert sources["docs"].status == "new_version"
    assert (sources["docs"].baseline_release, sources["docs"].candidate_release) == (
        "v1.0.0, Unified 1.13.0 cohort",
        "v2.0.0, Unified 1.13.0 cohort",
    )
    assert (sources["docs"].added, sources["docs"].removed, sources["docs"].new_version) == (
        1,
        1,
        4,
    )
    assert sources["old"].status == "updated"
    assert (sources["old"].retention, sources["old"].removed, sources["old"].unchanged) == (
        "retain",
        1,
        2,
    )
    assert report.baseline_snapshot_sha256 != report.candidate_snapshot_sha256

    summary = render_changes(report)
    assert "1 added, 2 removed, 4 at a new source version, 0 updated, 2 unchanged" in summary
    assert "| docs | new_version |" in summary
    assert "- `license`: license text changed" in summary

    with pytest.raises(CurationValidationError, match="scope does not match"):
        diff_builds(baseline, candidate, tmp_path / "baseline-sources.json")
    with pytest.raises(CurationValidationError, match="not a corpus build"):
        diff_builds(baseline, tmp_path / "missing")


def test_diff_marks_metadata_only_edits_as_updates(tmp_path):
    """Edited notes or access terms at the same revision are updates needing review."""
    _, baseline = _build(tmp_path, "baseline", [_source()])
    documents = _source()["documents"]
    documents[0] = {**documents[0], "notes": "Now caveated."}
    _, candidate = _build(
        tmp_path,
        "candidate",
        [_source(documents=documents, redistribution="BSD-3-Clause; retain notices")],
    )

    report = diff_builds(baseline, candidate)

    kinds = {change.id: change.kind for change in report.changes}
    assert set(kinds.values()) == {"updated"}
    guide = next(change for change in report.changes if change.id == "guide")
    assert guide.changed_fields == ["redistribution", "notes"]
    assert guide.review == ["access terms changed", "notes changed"]
    assert all(not change.content_changed for change in report.changes)
    assert report.sources[0].status == "updated"


def _api(requests):
    """Return a fake GitHub API client answering from a path mapping."""

    def client(path):
        requests.append(path)
        return API.get(path)

    return client


API = {
    "repos/example/docs/releases/latest": {"tag_name": "v2.0.0"},
    "repos/example/docs/commits/v2.0.0": {"sha": NEW},
    f"repos/example/docs/git/trees/{NEW}?recursive=1": {
        "tree": [{"type": "commit", "path": "externals/sub", "sha": NEW}]
    },
    "repos/example/site/commits/main": {"sha": OLD},
    "repos/example/quiet/commits/main": {"sha": NEW},
    "repos/example/held/releases/latest": {"tag_name": "v2.0.0"},
    "repos/example/held/commits/v2.0.0": {"sha": NEW},
}


def _check_sources():
    """Return sources exercising every tracking mode and hold condition."""
    return [
        _source(),
        _source(
            id="site",
            repository_url="https://github.com/example/site",
            release="documentation site snapshot",
            refresh={"track": "branch", "cadence": "monthly", "branch": "main"},
            include=[],
            documents=[
                {"id": "site-guide", "path": "README.md"},
                {"id": "site-license", "path": "LICENSE", "role": "license"},
            ],
        ),
        _source(
            id="sub",
            repository_url="https://github.com/example/sub",
            release="sub 1.0.0, gitlink bundled with docs v1.0.0",
            refresh={
                "track": "submodule",
                "cadence": "quarterly",
                "parent": "docs",
                "path": "externals/sub",
            },
            include=[],
            documents=[
                {"id": "sub-guide", "path": "README.md"},
                {"id": "sub-license", "path": "LICENSE", "role": "license"},
            ],
        ),
        _retained(retention={"policy": "retain", "reason": "Compared.", "review_by": "2026-06-30"}),
        _source(
            id="held",
            repository_url="https://github.com/example/held",
            release="v1.0.0",
            include=[],
            documents=[
                {"id": "held-legacy", "path": "docs/legacy.md"},
                {"id": "held-license", "path": "LICENSE", "role": "license"},
            ],
        ),
        _source(
            id="norel",
            repository_url="https://github.com/example/norel",
            release="v1.0.0",
            include=[],
            documents=[{"id": "norel-license", "path": "LICENSE", "role": "license"}],
        ),
        _source(
            id="quiet",
            repository_url="https://github.com/example/quiet",
            release="documentation snapshot",
            license_url="https://example.test/license",
            refresh={"track": "branch", "cadence": "monthly", "branch": "main"},
            include=[],
            documents=[{"id": "quiet-guide", "path": "README.md"}],
        ),
    ]


def test_check_updates_resolves_each_tracking_mode_and_previews_changes(tmp_path):
    """Targets come from releases, branches, or parent gitlinks; holds explain themselves."""
    scope = _write_scope(tmp_path / "sources.json", _check_sources())
    requests, pauses = [], []

    report = check_updates(
        scope, api=_api(requests), list_files=_list_files, sleep=pauses.append, today=TODAY
    )

    by_id = {source.id: source for source in report.sources}
    assert [source.id for source in report.sources] == [
        "docs",
        "site",
        "sub",
        "old",
        "held",
        "norel",
        "quiet",
    ]
    docs = by_id["docs"]
    assert (docs.behind, docs.held, docs.target_revision, docs.target_label) == (
        True,
        None,
        NEW,
        "v2.0.0",
    )
    assert docs.changed_paths == ["docs/run.rst", "docs/excerpt.rst", "LICENSE"]
    assert docs.pattern_added == ["docs/new.md"]
    assert docs.pattern_removed == ["docs/legacy.md"]
    assert docs.flags == [
        "license file changed: LICENSE",
        "line ranges need re-review",
        "cohort label needs confirmation against the e3sm-unified recipe",
    ]
    assert docs.proposed
    site = by_id["site"]
    assert (site.behind, site.target_revision, site.target_label) == (False, OLD, "main head")
    sub = by_id["sub"]
    assert (sub.behind, sub.target_revision) == (True, NEW)
    assert sub.target_label == "gitlink in docs v2.0.0"
    assert sub.flags == ["license file changed: LICENSE", "release label needs a manual update"]
    old = by_id["old"]
    assert (old.track, old.behind, old.target_revision) == ("pinned", False, None)
    assert old.flags == ["retention review due since 2026-06-30"]
    held = by_id["held"]
    assert held.behind and held.held == "missing at target: docs/legacy.md"
    assert held.missing_paths == ["docs/legacy.md"] and not held.proposed
    norel = by_id["norel"]
    assert norel.held == "no GitHub releases; track a branch instead" and not norel.behind
    quiet = by_id["quiet"]
    assert quiet.behind and quiet.held == "no selected files changed at main head"
    assert not quiet.proposed
    assert [source.id for source in report.proposed] == ["docs", "sub"]
    assert requests == [
        "repos/example/docs/releases/latest",
        "repos/example/docs/commits/v2.0.0",
        "repos/example/site/commits/main",
        "repos/example/held/releases/latest",
        "repos/example/held/commits/v2.0.0",
        "repos/example/norel/releases/latest",
        "repos/example/quiet/commits/main",
        f"repos/example/docs/git/trees/{NEW}?recursive=1",
    ]
    assert pauses and set(pauses) == {1}
    assert report.scope_sha256 == hashlib.sha256(scope.read_bytes()).hexdigest()

    summary = render_updates(report)
    assert (
        "| docs | release | v1.0.0, Unified 1.13.0 cohort (`0123456`) | v2.0.0 (`89abcde`) | proposed |"
        in summary
    )
    assert "| site | branch |" in summary and "| current |" in summary
    assert "| held | release |" in summary and "| held | missing at target" in summary
    assert "| old | pinned |" in summary
    assert summary.rstrip().endswith("2 of 7 sources proposed for update")


def test_propose_scope_moves_only_proposable_pins_and_keeps_formatting(tmp_path):
    """Proposals rewrite revision and release lines in place and validate the result."""
    scope = _write_scope(tmp_path / "sources.json", _check_sources())
    report = check_updates(scope, api=_api([]), list_files=_list_files, sleep=lambda _: None)

    proposed = propose_scope(scope, report)

    original_lines = scope.read_text(encoding="utf-8").split("\n")
    proposed_lines = proposed.split("\n")
    assert len(original_lines) == len(proposed_lines)
    changed = [
        (before.strip(), after.strip())
        for before, after in zip(original_lines, proposed_lines, strict=True)
        if before != after
    ]
    assert changed == [
        (f'"revision": "{OLD}",', f'"revision": "{NEW}",'),
        (
            '"release": "v1.0.0, Unified 1.13.0 cohort",',
            '"release": "v2.0.0, Unified 1.13.0 cohort",',
        ),
        (f'"revision": "{OLD}",', f'"revision": "{NEW}",'),
    ]
    data = json.loads(proposed)
    by_id = {source["id"]: source for source in data["sources"]}
    assert by_id["sub"]["release"] == "sub 1.0.0, gitlink bundled with docs v1.0.0"
    assert {by_id[s]["revision"] for s in ("site", "held", "norel", "quiet")} == {OLD}
    assert by_id["old"]["revision"] == RETAINED
    candidate = tmp_path / "candidate.json"
    candidate.write_text(proposed, encoding="utf-8")
    assert validate_source_scope(candidate) == []

    compact = tmp_path / "compact.json"
    compact.write_text(json.dumps(json.loads(scope.read_text())), encoding="utf-8")
    compact_report = check_updates(
        compact, api=_api([]), list_files=_list_files, sleep=lambda _: None
    )
    assert json.loads(propose_scope(compact, compact_report)) == data

    current = _write_scope(tmp_path / "current.json", [_check_sources()[1]])
    current_report = check_updates(
        current, api=_api([]), list_files=_list_files, sleep=lambda _: None
    )
    assert propose_scope(current, current_report) == current.read_text(encoding="utf-8")

    scope.write_text(scope.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(CurationValidationError, match="different scope"):
        propose_scope(scope, report)


def test_check_updates_holds_truncated_parent_trees(tmp_path):
    """A truncated parent listing holds a submodule rather than guessing its gitlink."""
    scope = _write_scope(tmp_path / "sources.json", _check_sources()[:3])
    truncated = {**API, f"repos/example/docs/git/trees/{NEW}?recursive=1": {"truncated": True}}

    report = check_updates(
        scope, api=truncated.get, list_files=_list_files, sleep=lambda _: None, today=TODAY
    )

    sub = report.sources[2]
    assert sub.held == f"truncated file listing for docs at {NEW[:7]}"
    assert not sub.proposed


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"refresh": {"track": "pinned", "cadence": "monthly"}}, "cadence must be manual"),
        ({"refresh": {"track": "release", "cadence": "manual"}}, "cadence must be manual"),
        ({"refresh": {"track": "branch", "cadence": "monthly"}}, "branch is required"),
        (
            {"refresh": {"track": "release", "cadence": "quarterly", "branch": "main"}},
            "branch is required",
        ),
        (
            {"refresh": {"track": "branch", "cadence": "monthly", "branch": " "}},
            "blank refresh branch",
        ),
        (
            {"refresh": {"track": "submodule", "cadence": "monthly", "parent": "docs"}},
            "parent and path are required",
        ),
        (
            {
                "refresh": {
                    "track": "submodule",
                    "cadence": "monthly",
                    "parent": "docs",
                    "path": "../x",
                }
            },
            "invalid refresh path",
        ),
        (
            {
                "refresh": {
                    "track": "submodule",
                    "cadence": "monthly",
                    "parent": "missing",
                    "path": "ext",
                }
            },
            "parent must be another source",
        ),
        ({"retention": {"policy": "retain", "reason": "Kept."}}, "retained sources must be pinned"),
        (
            {
                "refresh": {"track": "pinned", "cadence": "manual"},
                "retention": {"policy": "retain"},
            },
            "need a retention reason",
        ),
        ({"retention": {"policy": "replace", "review_by": "2027-01-01"}}, "review_by applies only"),
        ({"maintainer": " "}, "missing maintainer"),
    ],
)
def test_scope_rejects_inconsistent_refresh_and_retention_policies(tmp_path, overrides, message):
    """Policy fields must agree with each other so refreshes can act on them."""
    scope = _write_scope(tmp_path / "sources.json", [_source(**overrides)])
    assert any(message in failure for failure in validate_source_scope(scope))


def test_scope_rejects_submodule_chains_and_old_manifest_versions(tmp_path):
    """Submodule parents must resolve directly; version 2 scopes are no longer accepted."""
    sources = _check_sources()[:3]
    sources[0]["refresh"] = {
        "track": "submodule",
        "cadence": "quarterly",
        "parent": "sub",
        "path": "ext",
    }
    scope = _write_scope(tmp_path / "sources.json", sources)
    failures = validate_source_scope(scope)
    assert any("not itself a submodule" in failure for failure in failures)

    data = json.loads(scope.read_text())
    data["manifest_version"] = 2
    scope.write_text(json.dumps(data), encoding="utf-8")
    assert "manifest_version must be 3" in "; ".join(validate_source_scope(scope))


def test_diff_cli_writes_changes_and_summary(tmp_path):
    """The diff command writes changes.json and a Markdown summary for reviewers."""
    _, baseline = _build(tmp_path, "baseline", [_source()])
    scope, candidate = _build(tmp_path, "candidate", [_source(revision=NEW)])
    output, markdown = tmp_path / "out" / "changes.json", tmp_path / "out" / "changes.md"

    result = subprocess.run(
        [
            sys.executable,
            str(CORPUS_CLI),
            "diff",
            str(baseline),
            str(candidate),
            "--scope",
            str(scope),
            "--output",
            str(output),
            "--markdown",
            str(markdown),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    changes = json.loads(output.read_text())
    assert (
        changes["candidate_snapshot_sha256"]
        == json.loads((candidate / "captured/review.json").read_text())["snapshot_sha256"]
    )
    assert [change["kind"] for change in changes["changes"]] == [
        "removed",
        "added",
        "new_version",
        "new_version",
        "new_version",
        "new_version",
    ]
    assert markdown.read_text() == result.stdout
    assert "need review" in result.stdout
