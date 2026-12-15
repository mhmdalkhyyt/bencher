"""Pure deterministic automated heuristics for judging coding task completion."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from bencher.models import CheckRecord, EnrichmentRecord, EvidenceGrade, TaskRecord, Verdict

HEURISTIC_VERSION = "2.0"


@dataclass(frozen=True)
class HiddenTestOutcome:
    """Result of running a valid hidden-test spec against an attempt (from the replay runner)."""

    exit_code: int | None
    timed_out: bool = False

    @property
    def passed(self) -> bool:
        return not self.timed_out and self.exit_code == 0


@dataclass(frozen=True)
class EvaluationResult:
    task_id: str
    verdict: Verdict
    reasons: tuple[str, ...]
    evidence_grade: EvidenceGrade = "none"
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
    *,
    hidden_tests: HiddenTestOutcome | None = None,
) -> EvaluationResult:
    """Evaluate a task using only observable automated signals.

    Returns a verdict plus the strength of the evidence behind it:
    strong (hidden tests ran), medium (post-edit checks ran), weak (git signals only),
    none (nothing beyond session status and diff size).
    """
    reasons: list[str] = []

    def result(verdict: Verdict, grade: EvidenceGrade) -> EvaluationResult:
        return EvaluationResult(
            task_id=task.task_id,
            verdict=verdict,
            reasons=tuple(reasons),
            evidence_grade=grade,
        )

    if task.session_status != "idle":
        reasons.append(f"session_status:{task.session_status}")
        return result("failed", "none")

    if enrichment and enrichment.pr:
        if enrichment.pr.state == "closed":
            reasons.append("pr_closed_unmerged")
            return result("failed", "weak")
        if enrichment.pr.ci_conclusion == "failure":
            reasons.append("pr_ci_failed")
            return result("failed", "weak")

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
        return result("no_op", "none")

    if hidden_tests is not None and not hidden_tests.passed:
        reasons.append("hidden_tests_timeout" if hidden_tests.timed_out else "hidden_tests_failed")
        return result("failed", "strong")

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
    check_grade: EvidenceGrade = "strong" if hidden_tests is not None else "medium"

    if failing_checks:
        reasons.extend(f"check_failed:{kind}" for kind in failing_checks)
        return result("failed", check_grade)

    survival = enrichment.survival if enrichment else None
    reverted = bool(survival and survival.reverted)

    if hidden_tests is not None:
        reasons.append("hidden_tests_passed")
        reasons.extend(f"check_passed:{kind}" for kind in passing_checks)
        return result("completed", "strong")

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
        if reverted:
            reasons.append("reverted")
        return result("completed", "medium")

    if reverted:
        reasons.append("reverted")
        return result("failed", "weak")

    if pr_merged or branch_merged:
        if pr_merged:
            reasons.append("pr_merged")
        if branch_merged:
            reasons.append("branch_merged")
        return result("completed", "weak")

    if task.git_end.commits_created or post_session_commits > 0:
        reasons.append("commits_created_without_post_edit_check")
        return result("likely_completed", "weak")

    reasons.append("uncommitted_changes_without_passing_check")
    return result("partial", "none")
