"""Tests for accepted commits, prerequisite checks, hidden-test mining and survival."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jsonschema

from bencher.cli import main as cli_main
from bencher.dataset import BenchmarkCase, build_benchmark_cases, derive_accepted_commit
from bencher.enricher import compute_survival, enrich_task_from_git
from bencher.heuristics import HiddenTestOutcome, evaluate_task
from bencher.models import (
    CheckRecord,
    EnrichmentRecord,
    GitEndSignals,
    GitPostSessionSignals,
    SurvivalSignals,
)
from bencher.storage import load_hidden_test_specs
from bencher.verification import (
    MiningConfig,
    check_case_prereqs,
    mine_hidden_tests,
    render_test_command,
    select_test_files,
)
from tests.test_models import make_task

ROOT = Path(__file__).resolve().parent.parent
PY = f'"{sys.executable}"'
TEST_BODY = "import sys\nsys.path.insert(0, '.')\nfrom feature import x\nassert x == 2\n"


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.path, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, files: dict[str, str], message: str) -> str:
        for rel, content in files.items():
            target = self.path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-m", message)
        return self.git("rev-parse", "HEAD")

    def snapshot(self) -> tuple[str, str, str, str]:
        return (
            self.git("rev-parse", "HEAD"),
            self.git("branch", "--list"),
            self.git("status", "--porcelain"),
            self.git("worktree", "list"),
        )


def make_case(repo: Repo, base: str, accepted: str | None) -> BenchmarkCase:
    return BenchmarkCase(
        case_id="case-1",
        repo_name="demo",
        repo_root=str(repo.path),
        base_commit=base,
        prompt="Make x equal 2",
        prompt_sha256="0" * 64,
        source_task_id="task-1",
        accepted_commit=accepted,
    )


def feature_repo(tmp_path: Path, *, with_test: bool = True, push: bool = True):
    repo = Repo(tmp_path / "demo")
    base = repo.commit({"feature.py": "x = 1\n"}, "base")
    files = {"feature.py": "x = 2\n"}
    if with_test:
        files["tests/test_feature.py"] = TEST_BODY
    accepted = repo.commit(files, "feature")
    if push:
        remote = tmp_path / "remote.git"
        subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
        repo.git("remote", "add", "origin", str(remote))
        repo.git("push", "-q", "origin", "main")
    return repo, base, accepted


# --------------------------------------------------------------------------- accepted commit


def test_derive_accepted_commit_prefers_newest_post_session_commit() -> None:
    task = make_task(git_end=GitEndSignals(commits_created=["c1", "c2"], diff_total_lines=1))
    assert derive_accepted_commit(task) == "c2"
    enrichment = EnrichmentRecord(
        enrichment_id="e",
        task_id=task.task_id,
        checked_at=datetime(2026, 12, 15, tzinfo=UTC),
        git_post_session=GitPostSessionSignals(commits_after_session=["c4", "c3"]),
    )
    assert derive_accepted_commit(task, enrichment) == "c4"
    uncommitted = make_task(git_end=GitEndSignals(diff_total_lines=3, diff_files_count=1))
    assert derive_accepted_commit(uncommitted) is None
    cases = build_benchmark_cases([task])
    assert cases[0].accepted_commit == "c2"


# --------------------------------------------------------------------------- test globs


def test_select_test_files_across_layouts() -> None:
    paths = [
        "src/app.py",
        "tests/test_app.py",
        "pkg/util_test.py",
        "cmd/main_test.go",
        "web/src/button.test.tsx",
        "web/src/__tests__/form.ts",
        "web/src/form.spec.js",
        "docs/testing.md",
    ]
    assert select_test_files(paths) == [
        "cmd/main_test.go",
        "pkg/util_test.py",
        "tests/test_app.py",
        "web/src/__tests__/form.ts",
        "web/src/button.test.tsx",
        "web/src/form.spec.js",
    ]
    assert select_test_files(paths, ["docs/**"]) == ["docs/testing.md"]


def test_render_test_command_substitutes_or_appends() -> None:
    assert render_test_command("pytest {files} -q", ["tests/a.py"]) == "pytest tests/a.py -q"
    assert render_test_command("pytest", ["tests/a.py"]) == "pytest tests/a.py"


# --------------------------------------------------------------------------- prerequisites


def test_prereqs_ready_when_committed_tested_and_pushed(tmp_path: Path) -> None:
    repo, base, accepted = feature_repo(tmp_path)
    before = repo.snapshot()
    prereqs = check_case_prereqs(make_case(repo, base, accepted), repo.path)
    assert prereqs.ready
    assert prereqs.test_files == ("tests/test_feature.py",)
    assert repo.snapshot() == before


def test_prereqs_report_missing_tests_and_push(tmp_path: Path) -> None:
    repo, base, accepted = feature_repo(tmp_path, with_test=False, push=False)
    prereqs = check_case_prereqs(make_case(repo, base, accepted), repo.path)
    assert prereqs.describe() == "missing: has_tests, pushed"


def test_prereqs_uncommitted_and_missing_repo(tmp_path: Path) -> None:
    repo, base, _ = feature_repo(tmp_path)
    assert check_case_prereqs(make_case(repo, base, None), repo.path).missing == ("committed",)
    assert check_case_prereqs(make_case(repo, base, base), None).missing == ("committed",)


def test_cli_case_check_strict_exit_codes(tmp_path: Path, capsys: object) -> None:
    repo, base, accepted = feature_repo(tmp_path, push=False)
    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_text(make_case(repo, base, accepted).model_dump_json() + "\n")
    args = ["--data-dir", str(tmp_path / "data"), "case", "check", "--cases", str(cases_path)]
    assert cli_main(args) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "WARNING" in out and "missing: pushed" in out
    assert cli_main([*args, "--strict"]) == 1


# --------------------------------------------------------------------------- mining


def test_mine_valid_hidden_tests_leaves_source_repo_untouched(tmp_path: Path) -> None:
    repo, base, accepted = feature_repo(tmp_path)
    case = make_case(repo, base, accepted)
    before = repo.snapshot()
    spec = mine_hidden_tests(
        case,
        check_case_prereqs(case, repo.path),
        MiningConfig(test_command=f"{PY} {{files}}", runs=2, timeout_s=60),
    )
    assert spec.valid, spec.invalid_reason
    assert spec.fail_before_exit_code not in (None, 0)
    assert spec.pass_after_exit_codes == [0, 0]
    assert spec.test_files[0].path == "tests/test_feature.py"
    assert repo.snapshot() == before

    schema = json.loads((ROOT / "schema" / "hidden_test_spec.schema.json").read_text())
    jsonschema.validate(json.loads(spec.model_dump_json()), schema)


def test_mine_rejects_tests_that_pass_before_change(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "demo")
    base = repo.commit({"feature.py": "x = 1\n"}, "base")
    accepted = repo.commit({"feature.py": "x = 2\n", "tests/test_ok.py": "assert True\n"}, "f")
    case = make_case(repo, base, accepted)
    spec = mine_hidden_tests(
        case,
        check_case_prereqs(case, repo.path),
        MiningConfig(test_command=f"{PY} {{files}}", runs=1, timeout_s=60),
    )
    assert not spec.valid
    assert spec.invalid_reason == "passes_before_change"


def test_mine_rejects_flaky_tests(tmp_path: Path) -> None:
    repo, base, accepted = feature_repo(tmp_path)
    counter = tmp_path / "count.txt"
    runner = tmp_path / "flaky.py"
    # Invocation 1 (before change) fails; after the change runs alternate pass, fail, pass.
    runner.write_text(
        "import pathlib, sys\n"
        f"p = pathlib.Path({str(counter)!r})\n"
        "n = int(p.read_text()) + 1 if p.exists() else 1\n"
        "p.write_text(str(n))\n"
        "sys.exit(0 if n in (2, 4) else 1)\n"
    )
    case = make_case(repo, base, accepted)
    spec = mine_hidden_tests(
        case,
        check_case_prereqs(case, repo.path),
        MiningConfig(test_command=f'{PY} "{runner}" {{files}}', runs=3, timeout_s=60),
    )
    assert spec.pass_after_exit_codes == [0, 1, 0]
    assert spec.invalid_reason == "flaky"


def test_cli_mine_tests_appends_once_and_skips_untested_cases(
    tmp_path: Path, capsys: object
) -> None:
    repo, base, accepted = feature_repo(tmp_path)
    untested_repo = Repo(tmp_path / "other")
    u_base = untested_repo.commit({"a.py": "a = 1\n"}, "base")
    u_acc = untested_repo.commit({"a.py": "a = 2\n"}, "change")
    untested = make_case(untested_repo, u_base, u_acc).model_copy(
        update={"case_id": "case-2", "repo_name": "other"}
    )
    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_text(
        make_case(repo, base, accepted).model_dump_json() + "\n" + untested.model_dump_json() + "\n"
    )
    data_dir = tmp_path / "data"
    args = [
        "--data-dir",
        str(data_dir),
        "dataset",
        "mine-tests",
        "--cases",
        str(cases_path),
        "--test-cmd",
        f"demo={PY} {{files}}",
        "--runs",
        "1",
    ]
    assert cli_main(args) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "WARNING skip case-2: missing: has_tests" in out
    assert cli_main(args) == 0
    assert "already_mined=1" in capsys.readouterr().out  # type: ignore[attr-defined]
    specs, errors = load_hidden_test_specs(data_dir)
    assert len(specs) == 1 and specs[0].valid and not errors


# --------------------------------------------------------------------------- survival


def test_survival_counts_surviving_lines_and_reverts(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "demo")
    base = repo.commit({"a.py": "one\n"}, "base")
    task_commit = repo.commit({"a.py": "one\ntwo\nthree\nfour\n"}, "task work")
    repo.commit({"a.py": "one\ntwo\nTHREE\nfour\n"}, "human rewrite")

    ended = datetime(2026, 12, 1, tzinfo=UTC)
    task = make_task(
        base_commit=base,
        git_end=GitEndSignals(commits_created=[task_commit], diff_total_lines=3),
        ended_at=ended,
    )
    now = ended + timedelta(days=10)

    survival = compute_survival(task, repo.path, "main", now=now, min_days=7)
    assert survival == SurvivalSignals(
        default_branch="main",
        days_since_session=10,
        on_default_branch=True,
        lines_added=3,
        lines_surviving=2,
        reverted=False,
    )
    assert compute_survival(task, repo.path, "main", now=ended + timedelta(days=2), min_days=7) is None

    repo.git("revert", "--no-edit", "HEAD")
    repo.git("revert", "--no-edit", task_commit)
    survival = compute_survival(task, repo.path, "main", now=now, min_days=7)
    assert survival is not None and survival.reverted and survival.lines_surviving == 0

    task = task.model_copy(
        update={"repo": task.repo.model_copy(update={"root": str(repo.path), "branch": "main"})}
    )
    enrichment = enrich_task_from_git(task, now=now)
    assert enrichment is not None and enrichment.survival is not None
    schema = json.loads((ROOT / "schema" / "enrichment.schema.json").read_text())
    jsonschema.validate(json.loads(enrichment.model_dump_json()), schema)

    # Reverted live work with no checks fails on weak evidence.
    result = evaluate_task(task.model_copy(update={"checks": []}), enrichment)
    assert (result.verdict, result.evidence_grade) == ("failed", "weak")
    assert "reverted" in result.reasons


# --------------------------------------------------------------------------- evidence grades


def _passing_check(exit_code: int = 0) -> CheckRecord:
    return CheckRecord(
        kind="test",
        command="uv run pytest",
        exit_code=exit_code,
        ran_at=datetime(2026, 12, 15, 20, 0, 9, tzinfo=UTC),
        after_last_edit=True,
    )


def test_evidence_grades() -> None:
    passed = HiddenTestOutcome(exit_code=0)
    failed = HiddenTestOutcome(exit_code=1)

    def grade(task, **kw):  # type: ignore[no-untyped-def]
        r = evaluate_task(task, **kw)
        return r.verdict, r.evidence_grade

    assert grade(make_task(checks=[_passing_check()]), hidden_tests=passed) == (
        "completed",
        "strong",
    )
    assert grade(make_task(checks=[]), hidden_tests=failed) == ("failed", "strong")
    assert grade(make_task(checks=[_passing_check(1)]), hidden_tests=passed) == (
        "failed",
        "strong",
    )
    assert grade(make_task(checks=[_passing_check()])) == ("completed", "medium")
    assert grade(make_task(checks=[])) == ("likely_completed", "weak")
    assert grade(make_task(git_end=GitEndSignals(), checks=[])) == ("no_op", "none")
    assert evaluate_task(make_task()).heuristic_version == "2.0"
