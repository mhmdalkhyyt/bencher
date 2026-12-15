"""Tests for best-model ranking (completion + minimal code changes + execution speed)."""

from __future__ import annotations

from datetime import UTC, datetime

from bencher.models import CheckRecord, GitEndSignals, ModelInfo
from bencher.ranking import fetch_best_model, rank_models
from tests.test_models import make_task


def _git_with_lines(lines: int, files: int = 1) -> GitEndSignals:
    return GitEndSignals(
        head_commit="b" * 40,
        commits_created=["b" * 40],
        working_tree_dirty=False,
        diff_files_count=files,
        diff_insertions=lines,
        diff_deletions=0,
        diff_total_lines=lines,
        changed_files=[f"f{i}.py" for i in range(files)],
    )


def test_best_model_prefers_minimal_diff_and_faster_execution_on_equal_completion() -> None:
    prompt = "Implement retry backoff in client.py"
    # Model A: finishes cleanly with 15 lines in 6s
    m_lean = make_task(
        task_id="t1",
        prompt=prompt,
        model=ModelInfo(provider_id="ollama", model_id="qwen2.5-coder:32b"),
        duration_ms=6_000,
        git_end=_git_with_lines(15, files=1),
    )
    # Model B: finishes cleanly with 90 lines in 24s (bloated + slower)
    m_bloated = make_task(
        task_id="t2",
        prompt=prompt,
        model=ModelInfo(provider_id="ollama", model_id="llama3.3:70b"),
        duration_ms=24_000,
        git_end=_git_with_lines(90, files=4),
    )

    ranked = rank_models([m_bloated, m_lean])
    assert [r.model for r in ranked] == [
        "ollama/qwen2.5-coder:32b",
        "ollama/llama3.3:70b",
    ]
    best = fetch_best_model([m_bloated, m_lean])
    assert best is not None
    assert best.model == "ollama/qwen2.5-coder:32b"
    assert best.code_minimality_score == 1.0
    assert best.speed_score == 1.0
    assert best.composite_score == 1.0


def test_failing_fast_model_cannot_beat_completing_model() -> None:
    fast_broken = make_task(
        task_id="t-fail",
        model=ModelInfo(provider_id="ollama", model_id="tiny-broken"),
        duration_ms=500,
        git_end=_git_with_lines(2),
        checks=[
            CheckRecord(
                kind="test",
                command="pytest",
                exit_code=1,
                duration_ms=100,
                ran_at=datetime(2026, 12, 15, 20, 0, 9, tzinfo=UTC),
                after_last_edit=True,
            )
        ],
    )
    steady_winner = make_task(
        task_id="t-win",
        model=ModelInfo(provider_id="ollama", model_id="deepseek-coder-v2"),
        duration_ms=12_000,
        git_end=_git_with_lines(30),
    )

    best = fetch_best_model([fast_broken, steady_winner])
    assert best is not None
    assert best.model == "ollama/deepseek-coder-v2"


def test_shared_cases_only_compares_models_on_overlapping_benchmarks() -> None:
    shared_prompt = "Fix bug #1"
    solo_prompt = "Unrelated solo task"

    tasks = [
        make_task(
            task_id="s1",
            prompt=shared_prompt,
            model=ModelInfo(provider_id="ollama", model_id="model-a"),
            duration_ms=5_000,
            git_end=_git_with_lines(10),
        ),
        make_task(
            task_id="s2",
            prompt=shared_prompt,
            model=ModelInfo(provider_id="ollama", model_id="model-b"),
            duration_ms=8_000,
            git_end=_git_with_lines(20),
        ),
        make_task(
            task_id="solo",
            prompt=solo_prompt,
            model=ModelInfo(provider_id="ollama", model_id="model-c"),
            duration_ms=1_000,
            git_end=_git_with_lines(1),
        ),
    ]

    ranked = rank_models(tasks, shared_cases_only=True)
    assert [r.model for r in ranked] == ["ollama/model-a", "ollama/model-b"]
