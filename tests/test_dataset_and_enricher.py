"""Tests for benchmark dataset export, git enrichment, and CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from bencher.cli import main as cli_main
from bencher.dataset import export_benchmark_dataset
from bencher.enricher import enrich_task_from_git
from bencher.models import GitEndSignals, ModelInfo
from bencher.storage import append_task
from tests.test_models import make_task


def test_export_benchmark_dataset_deduplicates_cases_and_skips_dirty_and_noop(
    tmp_path: Path,
) -> None:
    t1 = make_task(
        task_id="t1",
        prompt="Add CLI stats command",
        model=ModelInfo(provider_id="ollama", model_id="model-a"),
    )
    t2 = make_task(
        task_id="t2",
        prompt="Add CLI stats command",
        model=ModelInfo(provider_id="ollama", model_id="model-b"),
    )
    dirty = make_task(task_id="t3", prompt="Dirty task", base_dirty=True)
    noop = make_task(task_id="t4", prompt="Just explain", git_end=GitEndSignals(), checks=[])

    out_path = tmp_path / "dataset.jsonl"
    cases = export_benchmark_dataset(out_path, [t1, t2, dirty, noop])
    assert len(cases) == 1
    assert cases[0].prompt == "Add CLI stats command"
    assert cases[0].base_commit == "a" * 40
    assert cases[0].observed_models == ["ollama/model-a", "ollama/model-b"]
    assert out_path.exists()


def test_enrich_task_from_git_detects_post_session_commit_and_merge(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "init")
    base_sha = git("rev-parse", "HEAD")

    git("checkout", "-b", "feat/x")
    (repo / "x.py").write_text("x = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "session commit")
    session_sha = git("rev-parse", "HEAD")

    # Post-session follow-up commit and merge into main
    (repo / "x.py").write_text("x = 2\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "follow-up commit")
    post_sha = git("rev-parse", "HEAD")

    git("checkout", "main")
    git("merge", "--no-ff", "feat/x", "-m", "merge feat/x")

    task = make_task(
        base_commit=base_sha,
        git_end=GitEndSignals(
            head_commit=session_sha,
            commits_created=[session_sha],
            diff_files_count=1,
            diff_insertions=1,
            diff_total_lines=1,
            changed_files=["x.py"],
        ),
    )
    task = task.model_copy(
        update={
            "repo": task.repo.model_copy(update={"root": str(repo), "branch": "feat/x"}),
        }
    )

    enrichment = enrich_task_from_git(task)
    assert enrichment is not None
    assert enrichment.git_post_session.default_branch == "main"
    assert enrichment.git_post_session.commits_after_session == [post_sha]
    assert enrichment.git_post_session.branch_merged is True


def test_cli_best_and_validate(tmp_path: Path, capsys: object) -> None:
    append_task(make_task(task_id="c1", duration_ms=5_000), data_dir=tmp_path)
    assert cli_main(["--data-dir", str(tmp_path), "validate"]) == 0
    capsys.readouterr()  # type: ignore[attr-defined]
    assert cli_main(["--data-dir", str(tmp_path), "best", "--json"]) == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    payload = json.loads(captured.out)
    assert payload["model"] == "ollama/qwen2.5-coder:32b"
