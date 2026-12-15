"""Pure deterministic automated heuristics for judging coding task completion."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from bencher.models import CheckRecord, EnrichmentRecord, TaskRecord, Verdict

HEURISTIC_VERSION = "1.0"


@dataclass(frozen=True)
class EvaluationResult:
    task_id: str
    verdict: Verdict
    reasons: tuple[str, ...]
    heuristic_version: str = HEURISTIC_VERSION

    @property
    def is_finished(self) -> bool:
        return self.verdict in ("completed", "likely_completed")


def latest_enrichment_by_task(
    enrichments: Sequence[EnrichmentRecord],
) -> dict[str, EnrichmentRecord]:
    """Return the most recent enrichment record per task_id."""
    latest: dict[str, EnrichmentRecord] = {}
    for item in enrichments:
        prev = latest.get(item.task_id)
        if prev is None or item.checked_at >= prev.checked_at:
            latest[item.task_id] = item
    return latest


def _latest_post_edit_checks(checks: Sequence[CheckRecord]) -> dict[str, CheckRecord]:
    """Group checks run after the last edit by kind, keeping the latest per kind."""
    latest: dict[str, CheckRecord] = {}
    for check in checks:
        if not check.after_last_edit:
            continue
        prev = latest.get(check.kind)
        if prev is None or check.ran_at >= prev.ran_at:
            latest[check.kind] = check
    return latest


def evaluate_task(
    task: TaskRecord,
    enrichment: EnrichmentRecord | None = None,
) -> EvaluationResult:
    """Evaluate a task record using only observable automated signals."""
    reasons: list[str] = []

    if task.session_status != "idle":
        reasons.append(f"session_status:{task.session_status}")
        return EvaluationResult(task_id=task.task_id, verdict="failed", reasons=tuple(reasons))

    if enrichment and enrichment.pr:
        if enrichment.pr.state == "closed":
            reasons.append("pr_closed_unmerged")
            return EvaluationResult(task_id=task.task_id, verdict="failed", reasons=tuple(reasons))
        if enrichment.pr.ci_conclusion == "failure":
            reasons.append("pr_ci_failed")
            return EvaluationResult(task_id=task.task_id, verdict="failed", reasons=tuple(reasons))

    post_session_commits = (
        len(enrichment.git_post_session.commits_after_session) if enrichment else 0
    )
    has_code_changes = (
        task.git_end.diff_total_lines > 0
        or task.git_end.diff_files_count > 0
        or len(task.git_end.commits_created) > 0
        or post_session_commits > 0
    )
    if not has_code_changes:
        reasons.append("no_code_changes")
        return EvaluationResult(task_id=task.task_id, verdict="no_op", reasons=tuple(reasons))

    post_edit_checks = _latest_post_edit_checks(task.checks)
    failing_checks = [
        kind
        for kind, check in sorted(post_edit_checks.items())
        if check.exit_code is not None and check.exit_code != 0
    ]
    passing_checks = [
        kind
        for kind, check in sorted(post_edit_checks.items())
        if check.exit_code == 0
    ]

    if failing_checks:
        reasons.extend(f"check_failed:{kind}" for kind in failing_checks)
        return EvaluationResult(task_id=task.task_id, verdict="failed", reasons=tuple(reasons))

    pr_merged = bool(
        enrichment
        and enrichment.pr
        and enrichment.pr.state == "merged"
        and enrichment.pr.ci_conclusion != "failure"
    )
    branch_merged = bool(enrichment and enrichment.git_post_session.branch_merged)

    if passing_checks:
        reasons.extend(f"check_passed:{kind}" for kind in passing_checks)
        if task.git_end.commits_created:
            reasons.append("commits_created")
        if pr_merged:
            reasons.append("pr_merged")
        elif branch_merged:
            reasons.append("branch_merged")
        return EvaluationResult(task_id=task.task_id, verdict="completed", reasons=tuple(reasons))

    if pr_merged or branch_merged:
        if pr_merged:
            reasons.append("pr_merged")
        if branch_merged:
            reasons.append("branch_merged")
        return EvaluationResult(task_id=task.task_id, verdict="completed", reasons=tuple(reasons))

    if task.git_end.commits_created or post_session_commits > 0:
        reasons.append("commits_created_without_post_edit_check")
        return EvaluationResult(
            task_id=task.task_id,
            verdict="likely_completed",
            reasons=tuple(reasons),
        )

    reasons.append("uncommitted_changes_without_passing_check")
    return EvaluationResult(task_id=task.task_id, verdict="partial", reasons=tuple(reasons))
