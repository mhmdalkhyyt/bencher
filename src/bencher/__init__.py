"""bencher: Automated coding-task benchmark collector and model evaluator."""

from bencher.dataset import BenchmarkCase, export_benchmark_dataset
from bencher.heuristics import EvaluationResult, evaluate_task
from bencher.models import (
    CheckRecord,
    EnrichmentRecord,
    GitEndSignals,
    GitPostSessionSignals,
    ModelInfo,
    PRSignals,
    RepoContext,
    TaskRecord,
    TokenUsage,
    compute_case_id,
    compute_prompt_sha256,
)
from bencher.ranking import ModelScore, RankingWeights, fetch_best_model, rank_models

__all__ = [
    "BenchmarkCase",
    "CheckRecord",
    "EnrichmentRecord",
    "EvaluationResult",
    "GitEndSignals",
    "GitPostSessionSignals",
    "ModelInfo",
    "ModelScore",
    "PRSignals",
    "RankingWeights",
    "RepoContext",
    "TaskRecord",
    "TokenUsage",
    "compute_case_id",
    "compute_prompt_sha256",
    "evaluate_task",
    "export_benchmark_dataset",
    "fetch_best_model",
    "rank_models",
]
