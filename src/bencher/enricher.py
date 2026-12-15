"""Post-hoc git enrichment for detecting post-session commits and branch merges."""

from __future__ import annotations

import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

from bencher.models import EnrichmentRecord, GitPostSessionSignals, TaskRecord


def _run_git(repo_dir: Path, *args: str) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return completed.returncode, completed.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _detect_default_branch(repo_dir: Path) -> str | None:
    code, ref = _run_git(repo_dir, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and ref:
        return ref.split("/", 1)[-1]
    for candidate in ("main", "master"):
        code, _ = _run_git(repo_dir, "rev-parse", "--verify", "--quiet", candidate)
        if code == 0:
            return candidate
    return None


def enrich_task_from_git(
    task: TaskRecord,
    repo_dir: Path | None = None,
) -> EnrichmentRecord | None:
    """Inspect local git history for commits added after the session or branch merges."""
    target_dir = repo_dir or (Path(task.repo.root) if task.repo.root else None)
    if target_dir is None or not target_dir.exists():
        return None

    code, _ = _run_git(target_dir, "rev-parse", "--is-inside-work-tree")
    if code != 0:
        return None

    anchor = task.git_end.head_commit or task.repo.base_commit
    branch = task.repo.branch
    default_branch = _detect_default_branch(target_dir)

    commits_after: list[str] = []
    if anchor and branch:
        code, output = _run_git(target_dir, "rev-list", f"{anchor}..{branch}")
        if code == 0 and output:
            commits_after = [line.strip() for line in output.splitlines() if line.strip()]

    branch_merged = False
    if default_branch and branch and branch != default_branch:
        tip = commits_after[0] if commits_after else (task.git_end.head_commit or "")
        if tip and tip != task.repo.base_commit:
            merge_code, _ = _run_git(
                target_dir,
                "merge-base",
                "--is-ancestor",
                tip,
                default_branch,
            )
            branch_merged = merge_code == 0

    return EnrichmentRecord(
        enrichment_id=str(uuid.uuid4()),
        task_id=task.task_id,
        checked_at=datetime.now(UTC),
        git_post_session=GitPostSessionSignals(
            commits_after_session=commits_after,
            branch_merged=branch_merged,
            default_branch=default_branch,
        ),
        pr=None,
    )
