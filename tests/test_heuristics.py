"""Tests for pure automated completion heuristics."""

from __future__ import annotations

from datetime import UTC, datetime

from bencher.heuristics import evaluate_task
from bencher.models import (
    CheckRecord,
    EnrichmentRecord,
    GitEndSignals,
    GitPostSessionSignals,
    PRSignals,
)
from tests.test_models import make_task


def test_completed_when_post_edit_check_passes() -> None:
    task = make_task()
    res = evaluate_task(task)
    assert res.verdict == "completed"
    assert res.is_finished
    assert "check_passed:test" in res.reasons


def test_failed_when_post_edit_check_fails() -> None:
    task = make_task(
        checks=[
            CheckRecord(
                kind="test",
                command="pytest",
                exit_code=1,
                duration_ms=500,
                ran_at=datetime(2026, 12, 15, 20, 0, 9, tzinfo=UTC),
                after_last_edit=True,
            )
        ]
    )
    res = evaluate_task(task)
    assert res.verdict == "failed"
    assert "check_failed:test" in res.reasons


def test_failed_when_session_errored() -> None:
    task = make_task(session_status="error", error_message="provider timeout")
    res = evaluate_task(task)
    assert res.verdict == "failed"
    assert res.reasons == ("session_status:error",)


def test_no_op_when_no_code_changes() -> None:
    task = make_task(
        git_end=GitEndSignals(),
        checks=[],
    )
    res = evaluate_task(task)
    assert res.verdict == "no_op"
    assert not res.is_finished


def test_likely_completed_when_committed_without_post_edit_check() -> None:
    task = make_task(checks=[])
    res = evaluate_task(task)
    assert res.verdict == "likely_completed"
    assert res.is_finished


def test_partial_when_uncommitted_diff_without_passing_check() -> None:
    task = make_task(
        git_end=GitEndSignals(
            head_commit="a" * 40,
            commits_created=[],
            working_tree_dirty=True,
            diff_files_count=1,
            diff_insertions=12,
            diff_deletions=2,
            diff_total_lines=14,
            changed_files=["src/parser.py"],
        ),
        checks=[],
    )
    res = evaluate_task(task)
    assert res.verdict == "partial"


def test_enrichment_promotes_merged_branch_to_completed_and_closed_pr_to_failed() -> None:
    task = make_task(checks=[])

    merged = EnrichmentRecord(
        enrichment_id="e-1",
        task_id=task.task_id,
        checked_at=datetime(2026, 12, 15, 22, 0, 0, tzinfo=UTC),
        git_post_session=GitPostSessionSignals(branch_merged=True, default_branch="main"),
        pr=PRSignals(number=42, state="merged", ci_conclusion="success"),
    )
    assert evaluate_task(task, merged).verdict == "completed"

    closed = EnrichmentRecord(
        enrichment_id="e-2",
        task_id=task.task_id,
        checked_at=datetime(2026, 12, 15, 22, 5, 0, tzinfo=UTC),
        git_post_session=GitPostSessionSignals(branch_merged=False, default_branch="main"),
        pr=PRSignals(number=42, state="closed", ci_conclusion="failure"),
    )
    assert evaluate_task(task, closed).verdict == "failed"
