"""Post-hoc git enrichment for detecting post-session commits and branch merges."""

from __future__ import annotations

import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

from bencher.models import EnrichmentRecord, GitPostSessionSignals, SurvivalSignals, TaskRecord


def _run_git(repo_dir: Path, *args: str, timeout: float = 10) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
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


def _lines_added(repo_dir: Path, commits: list[str]) -> tuple[int, set[str]]:
    """Sum lines added by the given commits and collect the files they touched."""
    total = 0
    files: set[str] = set()
    for sha in commits:
        code, out = _run_git(repo_dir, "show", "--numstat", "--no-renames", "--format=", sha)
        if code != 0:
            continue
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            added, _deleted, path = parts
            if added.isdigit():  # "-" for binary files
                total += int(added)
                files.add(path)
    return total, files


def _lines_surviving(
    repo_dir: Path, ref: str, files: set[str], commits: set[str]
) -> int:
    """Count lines on ref that git blame still attributes to the given commits."""
    surviving = 0
    for path in sorted(files):
        code, out = _run_git(repo_dir, "blame", "--porcelain", ref, "--", path, timeout=60)
        if code != 0:
            continue  # file deleted on ref, or binary
        for line in out.splitlines():
            # Porcelain header lines: "<40-hex sha> <orig line> <final line> [<group size>]"
            head = line.split(" ", 1)[0]
            if len(head) == 40 and head in commits and not line.startswith("\t"):
                surviving += 1
    return surviving


def _is_reverted(repo_dir: Path, ref: str, commits: list[str]) -> bool:
    for sha in commits:
        code, out = _run_git(
            repo_dir, "log", ref, "--format=%H", "-F", f"--grep=This reverts commit {sha}"
        )
        if code == 0 and out.strip():
            return True
    return False


def compute_survival(
    task: TaskRecord,
    repo_dir: Path,
    default_branch: str | None,
    *,
    now: datetime,
    min_days: int,
) -> SurvivalSignals | None:
    """Measure how much of a live task's committed work survives on the default branch.

    Returns None for replays, tasks younger than min_days, tasks without commits, or when
    the default branch is unknown. Squash-merged work shows as not on the default branch,
    because blame attributes it to the squash commit.
    """
    if task.run_kind != "live" or not default_branch or not task.git_end.commits_created:
        return None
    days = (now - task.ended_at).days
    if days < min_days:
        return None

    commits = [
        sha for sha in task.git_end.commits_created if _run_git(repo_dir, "cat-file", "-e", sha)[0] == 0
    ]
    if not commits:
        return None
    added, files = _lines_added(repo_dir, commits)
    on_default = any(
        _run_git(repo_dir, "merge-base", "--is-ancestor", sha, default_branch)[0] == 0
        for sha in commits
    )
    surviving = (
        _lines_surviving(repo_dir, default_branch, files, set(commits)) if on_default else 0
    )
    return SurvivalSignals(
        default_branch=default_branch,
        days_since_session=days,
        on_default_branch=on_default,
        lines_added=added,
        lines_surviving=min(surviving, added),
        reverted=_is_reverted(repo_dir, default_branch, commits),
    )


def enrich_task_from_git(
    task: TaskRecord,
    repo_dir: Path | None = None,
    *,
    survival_days: int | None = 7,
    now: datetime | None = None,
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

    checked_at = now or datetime.now(UTC)
    survival = (
        compute_survival(
            task, target_dir, default_branch, now=checked_at, min_days=survival_days
        )
        if survival_days is not None
        else None
    )

    return EnrichmentRecord(
        enrichment_id=str(uuid.uuid4()),
        task_id=task.task_id,
        checked_at=checked_at,
        git_post_session=GitPostSessionSignals(
            commits_after_session=commits_after,
            branch_merged=branch_merged,
            default_branch=default_branch,
        ),
        pr=None,
        survival=survival,
    )
