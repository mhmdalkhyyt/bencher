"""Model leaderboard and best-model selector for local LLM benchmarking."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from statistics import mean, median

from bencher.heuristics import evaluate_task, latest_enrichment_by_task
from bencher.models import EnrichmentRecord, TaskRecord


@dataclass(frozen=True)
class RankingWeights:
    """Weights for composite ranking (completion + minimal code changes + execution speed)."""

    completion: float = 0.50
    code_minimality: float = 0.25
    execution_speed: float = 0.25

    def normalized(self) -> RankingWeights:
        total = self.completion + self.code_minimality + self.execution_speed
        if total <= 0:
            raise ValueError("RankingWeights sum must be positive")
        return RankingWeights(
            completion=self.completion / total,
            code_minimality=self.code_minimality / total,
            execution_speed=self.execution_speed / total,
        )


@dataclass(frozen=True)
class ModelScore:
    model: str
    coding_tasks: int
    completed_count: int
    likely_completed_count: int
    partial_count: int
    failed_count: int
    no_op_count: int
    completion_rate: float
    strict_completion_rate: float
    median_diff_lines: float | None
    median_diff_files: float | None
    median_duration_ms: float | None
    mean_tool_errors: float
    mean_turns: float
    median_tokens_per_sec: float | None
    code_minimality_score: float
    speed_score: float
    composite_score: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _filter_shared_cases(tasks: Sequence[TaskRecord]) -> list[TaskRecord]:
    """Keep only benchmark cases attempted by at least two distinct models."""
    models_per_case: dict[str, set[str]] = defaultdict(set)
    for task in tasks:
        models_per_case[task.case_id].add(task.model.display_name)
    shared_ids = {case_id for case_id, models in models_per_case.items() if len(models) >= 2}
    return [task for task in tasks if task.case_id in shared_ids]


def rank_models(
    tasks: Sequence[TaskRecord],
    enrichments: Sequence[EnrichmentRecord] = (),
    *,
    min_tasks: int = 1,
    shared_cases_only: bool = False,
    weights: RankingWeights | None = None,
) -> list[ModelScore]:
    """Rank models by completion rate, minimal code changes, and fastest execution time."""
    effective_weights = (weights or RankingWeights()).normalized()
    latest_enrich = latest_enrichment_by_task(enrichments)

    candidate_tasks = _filter_shared_cases(tasks) if shared_cases_only else list(tasks)

    by_model: dict[str, list[tuple[TaskRecord, str]]] = defaultdict(list)
    for task in candidate_tasks:
        result = evaluate_task(task, latest_enrich.get(task.task_id))
        by_model[task.model.display_name].append((task, result.verdict))

    raw_stats: list[dict[str, object]] = []
    for model_name, entries in by_model.items():
        no_op_count = sum(1 for _, v in entries if v == "no_op")
        coding_entries = [(t, v) for t, v in entries if v != "no_op"]
        coding_tasks = len(coding_entries)
        if coding_tasks < min_tasks:
            continue

        completed_count = sum(1 for _, v in coding_entries if v == "completed")
        likely_completed_count = sum(1 for _, v in coding_entries if v == "likely_completed")
        partial_count = sum(1 for _, v in coding_entries if v == "partial")
        failed_count = sum(1 for _, v in coding_entries if v == "failed")
        finished_tasks = [t for t, v in coding_entries if v in ("completed", "likely_completed")]

        completion_rate = (completed_count + likely_completed_count) / coding_tasks
        strict_completion_rate = completed_count / coding_tasks

        median_diff_lines = (
            float(median(t.git_end.diff_total_lines for t in finished_tasks))
            if finished_tasks
            else None
        )
        median_diff_files = (
            float(median(t.git_end.diff_files_count for t in finished_tasks))
            if finished_tasks
            else None
        )
        median_duration_ms = (
            float(median(t.duration_ms for t in finished_tasks))
            if finished_tasks
            else None
        )
        tps_values = [
            t.tokens.tokens_per_sec
            for t in finished_tasks
            if t.tokens is not None and t.tokens.tokens_per_sec is not None
        ]
        median_tps = float(median(tps_values)) if tps_values else None

        raw_stats.append(
            {
                "model": model_name,
                "coding_tasks": coding_tasks,
                "completed_count": completed_count,
                "likely_completed_count": likely_completed_count,
                "partial_count": partial_count,
                "failed_count": failed_count,
                "no_op_count": no_op_count,
                "completion_rate": completion_rate,
                "strict_completion_rate": strict_completion_rate,
                "median_diff_lines": median_diff_lines,
                "median_diff_files": median_diff_files,
                "median_duration_ms": median_duration_ms,
                "mean_tool_errors": float(mean(t.tool_errors_count for t, _ in coding_entries)),
                "mean_turns": float(mean(t.turns_count for t, _ in coding_entries)),
                "median_tokens_per_sec": median_tps,
            }
        )

    if not raw_stats:
        return []

    diff_baselines = [
        max(float(s["median_diff_lines"]), 1.0)
        for s in raw_stats
        if s["median_diff_lines"] is not None
    ]
    dur_baselines = [
        max(float(s["median_duration_ms"]), 1.0)
        for s in raw_stats
        if s["median_duration_ms"] is not None
    ]
    best_diff = min(diff_baselines) if diff_baselines else None
    best_dur = min(dur_baselines) if dur_baselines else None

    scores: list[ModelScore] = []
    for stat in raw_stats:
        med_diff = stat["median_diff_lines"]
        med_dur = stat["median_duration_ms"]
        comp_rate = float(stat["completion_rate"])

        if med_diff is not None and best_diff is not None:
            minimality_score = best_diff / max(float(med_diff), 1.0)
        else:
            minimality_score = 0.0

        if med_dur is not None and best_dur is not None:
            speed_score = best_dur / max(float(med_dur), 1.0)
        else:
            speed_score = 0.0

        # Scale efficiency contributions by completion_rate so a model with 0% completion
        # cannot outscore one that actually finishes features.
        composite = (
            effective_weights.completion * comp_rate
            + effective_weights.code_minimality * minimality_score * comp_rate
            + effective_weights.execution_speed * speed_score * comp_rate
        )

        scores.append(
            ModelScore(
                model=str(stat["model"]),
                coding_tasks=int(stat["coding_tasks"]),
                completed_count=int(stat["completed_count"]),
                likely_completed_count=int(stat["likely_completed_count"]),
                partial_count=int(stat["partial_count"]),
                failed_count=int(stat["failed_count"]),
                no_op_count=int(stat["no_op_count"]),
                completion_rate=round(comp_rate, 4),
                strict_completion_rate=round(float(stat["strict_completion_rate"]), 4),
                median_diff_lines=float(med_diff) if med_diff is not None else None,
                median_diff_files=(
                    float(stat["median_diff_files"])
                    if stat["median_diff_files"] is not None
                    else None
                ),
                median_duration_ms=float(med_dur) if med_dur is not None else None,
                mean_tool_errors=round(float(stat["mean_tool_errors"]), 3),
                mean_turns=round(float(stat["mean_turns"]), 3),
                median_tokens_per_sec=(
                    round(float(stat["median_tokens_per_sec"]), 2)
                    if stat["median_tokens_per_sec"] is not None
                    else None
                ),
                code_minimality_score=round(minimality_score, 4),
                speed_score=round(speed_score, 4),
                composite_score=round(composite, 4),
            )
        )

    scores.sort(
        key=lambda s: (
            -s.composite_score,
            -s.completion_rate,
            s.median_diff_lines if s.median_diff_lines is not None else float("inf"),
            s.median_duration_ms if s.median_duration_ms is not None else float("inf"),
            s.mean_tool_errors,
            s.model,
        )
    )
    return scores


def fetch_best_model(
    tasks: Sequence[TaskRecord],
    enrichments: Sequence[EnrichmentRecord] = (),
    *,
    min_tasks: int = 1,
    shared_cases_only: bool = False,
    weights: RankingWeights | None = None,
) -> ModelScore | None:
    """Return the single best-performing model according to completion, minimal diff, and speed."""
    ranked = rank_models(
        tasks,
        enrichments,
        min_tasks=min_tasks,
        shared_cases_only=shared_cases_only,
        weights=weights,
    )
    return ranked[0] if ranked else None
