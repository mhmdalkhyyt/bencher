"""Tests for Pydantic models, deterministic IDs, and append-only JSONL storage."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from bencher.models import (
    CheckRecord,
    GitEndSignals,
    ModelInfo,
    RepoContext,
    TaskRecord,
    TokenUsage,
    compute_case_id,
    compute_prompt_sha256,
)
from bencher.storage import append_task, load_tasks


def make_task(**overrides: object) -> TaskRecord:
    prompt = str(overrides.pop("prompt", "Add unit tests for parser"))
    prompt_sha = compute_prompt_sha256(prompt)
    base_commit = overrides.pop("base_commit", "a" * 40)
    repo_name = str(overrides.pop("repo_name", "demo"))
    remote_url = overrides.pop("remote_url", "https://github.com/user/demo.git")

    repo = RepoContext(
        name=repo_name,
        root="/tmp/demo",
        remote_url=remote_url,  # type: ignore[arg-type]
        branch="feat/parser",
        base_commit=base_commit,  # type: ignore[arg-type]
        base_dirty=bool(overrides.pop("base_dirty", False)),
    )
    defaults: dict[str, object] = {
        "task_id": "task-1",
        "case_id": compute_case_id(repo.name, repo.remote_url, repo.base_commit, prompt_sha),
        "source": "opencode-v2",
        "run_kind": "live",
        "session_id": "sess-1",
        "prompt": prompt,
        "prompt_sha256": prompt_sha,
        "repo": repo,
        "model": ModelInfo(provider_id="ollama", model_id="qwen2.5-coder:32b", agent="build"),
        "started_at": datetime(2026, 12, 15, 20, 0, 0, tzinfo=UTC),
        "ended_at": datetime(2026, 12, 15, 20, 0, 10, tzinfo=UTC),
        "duration_ms": 10_000,
        "tool_duration_ms": 2_000,
        "tokens": TokenUsage(
            input=1000, output=250, reasoning=0, cache_read=0, tokens_per_sec=25.0
        ),
        "turns_count": 2,
        "tool_calls_total": 3,
        "tool_errors_count": 0,
        "git_end": GitEndSignals(
            head_commit="b" * 40,
            commits_created=["b" * 40],
            working_tree_dirty=False,
            diff_files_count=1,
            diff_insertions=20,
            diff_deletions=5,
            diff_total_lines=25,
            changed_files=["src/parser.py"],
        ),
        "session_status": "idle",
        "error_message": None,
        "last_edit_at": datetime(2026, 12, 15, 20, 0, 6, tzinfo=UTC),
        "checks": [
            CheckRecord(
                kind="test",
                command="uv run pytest",
                exit_code=0,
                duration_ms=1200,
                ran_at=datetime(2026, 12, 15, 20, 0, 8, tzinfo=UTC),
                after_last_edit=True,
            )
        ],
        "initial_verdict": "completed",
        "verdict_reasons": ["check_passed:test", "commits_created"],
    }
    defaults.update(overrides)
    return TaskRecord.model_validate(defaults)


def test_append_and_load_tasks_preserves_lines_and_reports_corrupt_lines(tmp_path: Path) -> None:
    t1 = make_task(task_id="t-1")
    t2 = make_task(task_id="t-2", duration_ms=4_500)

    path = append_task(t1, data_dir=tmp_path)
    append_task(t2, data_dir=tmp_path)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("{not valid json\n")

    loaded, errors = load_tasks(data_dir=tmp_path)
    assert [t.task_id for t in loaded] == ["t-1", "t-2"]
    assert len(errors) == 1
    assert errors[0].line_number == 3


def test_model_display_name_avoids_duplicate_provider_prefix() -> None:
    m1 = ModelInfo(provider_id="ollama", model_id="qwen2.5-coder:32b")
    m2 = ModelInfo(provider_id="ollama", model_id="ollama/qwen2.5-coder:32b")
    assert m1.display_name == "ollama/qwen2.5-coder:32b"
    assert m2.display_name == "ollama/qwen2.5-coder:32b"


def test_old_and_new_schema_versions_load_and_newer_versions_explain_themselves(
    tmp_path: Path,
) -> None:
    v10 = make_task(task_id="old").model_dump(mode="json", exclude={"redactions"})
    v10["schema_version"] = "1.0"
    v10["tokens"].pop("cost_usd")
    v11 = make_task(task_id="new").model_dump(mode="json")
    v11["redactions"] = [{"field": "prompt", "kind": "openai_key", "count": 1}]
    v11["tokens"]["cost_usd"] = 0.02
    future = dict(v11, task_id="future", schema_version="9.0")

    path = tmp_path / "tasks.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in (v10, v11, future)) + "\n", encoding="utf-8")
    tasks, errors = load_tasks(tmp_path)

    assert [t.task_id for t in tasks] == ["old", "new"]
    assert tasks[0].schema_version == "1.0" and tasks[0].is_verbatim
    assert tasks[1].schema_version == "1.1" and not tasks[1].is_verbatim
    assert tasks[1].tokens is not None and tasks[1].tokens.cost_usd == 0.02
    assert len(errors) == 1 and "newer than this bencher understands" in errors[0].message
