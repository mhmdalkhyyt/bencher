"""Reproducible benchmark dataset export from captured OpenCode tasks."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from bencher.heuristics import evaluate_task, latest_enrichment_by_task
from bencher.models import EnrichmentRecord, TaskRecord


class BenchmarkCase(BaseModel):
    """A self-contained benchmark case (user prompt + exact base commit) ready for LLM replay."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    case_id: str
    repo_name: str
    repo_remote_url: str | None = None
    repo_root: str | None = None
    branch: str | None = None
    base_commit: str
    base_dirty: bool = False
    prompt: str
    prompt_sha256: str
    reference_checks: list[str] = Field(default_factory=list)
    observed_models: list[str] = Field(default_factory=list)
    source_task_id: str
    accepted_commit: str | None = None


def derive_accepted_commit(
    task: TaskRecord,
    enrichment: EnrichmentRecord | None = None,
) -> str | None:
    """Return the newest commit of the task's kept work, or None when nothing was committed.

    `commits_after_session` comes from `git rev-list` (newest first), and `commits_created`
    is recorded oldest first by the plugin. Ancestry against `base_commit` is verified later,
    with git, by `bencher case check` and `bencher dataset mine-tests`.
    """
    if enrichment and enrichment.git_post_session.commits_after_session:
        return enrichment.git_post_session.commits_after_session[0]
    if task.git_end.commits_created:
        return task.git_end.commits_created[-1]
    return None


def build_benchmark_cases(
    tasks: Sequence[TaskRecord],
    enrichments: Sequence[EnrichmentRecord] = (),
    *,
    clean_only: bool = True,
    coding_only: bool = True,
    completed_only: bool = False,
) -> list[BenchmarkCase]:
    """Extract deduplicated, replayable benchmark cases from recorded tasks."""
    latest_enrich = latest_enrichment_by_task(enrichments)
    cases_by_id: dict[str, BenchmarkCase] = {}

    for task in tasks:
        if not task.repo.base_commit or not task.prompt.strip():
            continue
        if clean_only and task.repo.base_dirty:
            continue

        result = evaluate_task(task, latest_enrich.get(task.task_id))
        if coding_only and result.verdict == "no_op":
            continue
        if completed_only and not result.is_finished:
            continue

        existing = cases_by_id.get(task.case_id)
        accepted = derive_accepted_commit(task, latest_enrich.get(task.task_id))
        check_commands = [c.command for c in task.checks if c.command]
        model_name = task.model.display_name

        if existing is None:
            cases_by_id[task.case_id] = BenchmarkCase(
                case_id=task.case_id,
                repo_name=task.repo.name,
                repo_remote_url=task.repo.remote_url,
                repo_root=task.repo.root,
                branch=task.repo.branch,
                base_commit=task.repo.base_commit,
                base_dirty=task.repo.base_dirty,
                prompt=task.prompt,
                prompt_sha256=task.prompt_sha256,
                reference_checks=sorted(set(check_commands)),
                observed_models=[model_name],
                source_task_id=task.task_id,
                accepted_commit=accepted,
            )
        else:
            merged_checks = sorted(set(existing.reference_checks) | set(check_commands))
            merged_models = sorted(set(existing.observed_models) | {model_name})
            update: dict[str, object] = {
                "reference_checks": merged_checks,
                "observed_models": merged_models,
            }
            if existing.accepted_commit is None and accepted is not None:
                update["accepted_commit"] = accepted
                update["source_task_id"] = task.task_id
            cases_by_id[task.case_id] = existing.model_copy(update=update)

    return list(cases_by_id.values())


def load_benchmark_cases(path: Path) -> list[BenchmarkCase]:
    """Load exported benchmark cases, raising on the first invalid line."""
    cases: list[BenchmarkCase] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            if raw_line.strip():
                cases.append(BenchmarkCase.model_validate_json(raw_line))
    return cases


def export_benchmark_dataset(
    out_path: Path,
    tasks: Sequence[TaskRecord],
    enrichments: Sequence[EnrichmentRecord] = (),
    *,
    clean_only: bool = True,
    coding_only: bool = True,
    completed_only: bool = False,
) -> list[BenchmarkCase]:
    """Write replayable benchmark cases as JSONL to out_path and return the exported cases."""
    cases = build_benchmark_cases(
        tasks,
        enrichments,
        clean_only=clean_only,
        coding_only=coding_only,
        completed_only=completed_only,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(case.model_dump_json() + "\n")
    return cases
