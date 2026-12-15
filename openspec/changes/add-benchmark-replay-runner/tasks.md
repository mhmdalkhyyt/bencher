# Tasks

## 1. Preconditions

- [ ] 1.1 Run `opencode run --help` on the installed OpenCode and record the model flag, stdin/prompt-file behaviour and exit codes in design.md; verify by running one trivial `opencode run` with an explicit model in a scratch repo.
- [ ] 1.2 Confirm the plugin flushes a `TaskRecord` on `opencode run` exit by running it with `BENCHER_RUN_KIND=benchmark_replay`; verify a `benchmark_replay` line appears in `tasks.jsonl`.

## 2. Schema contract for replay linkage and replay runs

- [ ] 2.1 Add optional `replay` object (`run_id` string, `attempt` integer >= 1) to `schema/task_record.schema.json`, `plugin/src/types.ts` and `TaskRecord` in `src/bencher/models.py`; verify with `uv run pytest tests/test_schema_parity.py`.
- [ ] 2.2 Add `schema/replay_run.schema.json` and a matching `ReplayRunRecord` Pydantic model (status enum, verification list, optional `task_id`); add model tests in `tests/test_models.py` and verify with `uv run pytest tests/test_models.py`.
- [ ] 2.3 Add `replay_runs.jsonl` path, append and load helpers to `src/bencher/storage.py`, and include the file in `bencher validate`; verify with a new storage test and `uv run bencher validate` on a fixture directory.

## 3. Plugin replay tagging

- [ ] 3.1 Read `BENCHER_REPLAY_RUN_ID` / `BENCHER_REPLAY_ATTEMPT` in `plugin/src/tracker.ts` and emit the `replay` object (attempt defaults to 1 on bad input, never throws); add cases to `plugin/tests/tracker.test.ts` and verify with `node --experimental-strip-types --test plugin/tests/tracker.test.ts`.
- [ ] 3.2 Add a replay-tagged fixture to the parity test and verify `uv run pytest tests/test_schema_parity.py` passes.

## 4. Replay runner core

- [ ] 4.1 Implement case loading, `--case-id` filtering, `--model`/`--repeats` expansion and resume-skip logic as pure functions in `src/bencher/replay.py`; verify with unit tests in `tests/test_replay.py`.
- [ ] 4.2 Implement source-repo resolution (`repo_root`, origin check, `--repo name=path`); verify with tests using temporary git repos, including the missing-repo `setup_failed` case.
- [ ] 4.3 Implement worktree create/remove at `<worktree_root>/<replay_run_id>/<repo_name>` with `finally` cleanup and startup prune; verify with a temp-repo test asserting the source repo's HEAD, branches and status are unchanged and `git worktree list` is clean afterwards.
- [ ] 4.4 Implement the OpenCode invocation (list-form subprocess, prompt via file/stdin, env vars, timeout with process-tree kill on Windows and POSIX); verify with tests that substitute a fake `opencode` script, including a hanging script that yields status `timeout`.
- [ ] 4.5 Implement `--setup repo=command` execution in the worktree before OpenCode, recorded in `ReplayRunRecord`, with `setup_failed` on non-zero exit or timeout; verify with tests using passing and failing fake setup commands and a `--dry-run` warning when checks exist without setup.
- [ ] 4.6 Implement post-run reference verification with per-check timeout and kind classification; verify with tests using passing, failing and empty `reference_checks`.
- [ ] 4.7 Implement linked-task lookup with short polling and `capture_missing` / `case_id` mismatch warnings, then append the `ReplayRunRecord`; verify with a test whose fake `opencode` writes a matching `TaskRecord`.

## 5. CLI

- [ ] 5.1 Add `bencher replay` (`--cases`, `--model`, `--repeats`, `--case-id`, `--repo`, `--setup`, `--timeout`, `--check-timeout`, `--worktree-dir`, `--keep-worktrees`, `--force`, `--dry-run`) and `--cleanup`; verify with CLI tests, including that `--dry-run` writes no files.
- [ ] 5.2 Document `bencher replay` in README.md and AGENTS.md (layout, data files, prerequisites) and verify the documented commands run as written against a fixture.

## 6. Heuristics and ranking

- [ ] 6.1 Extend `src/bencher/heuristics.py` to merge linked replay verification as post-edit checks and fail timed-out attempts; verify with new cases in `tests/test_heuristics.py` matching the spec scenarios.
- [ ] 6.2 Add `--run-kind` to `bencher best` / `leaderboard` and pass replay runs into ranking; verify with `tests/test_ranking.py` cases for replay-only and unchanged default.

## 7. Integration

- [ ] 7.1 Run `uv run pytest -v`, `uv run ruff check src tests` and `node --experimental-strip-types --test plugin/tests/tracker.test.ts`; all pass.
- [ ] 7.2 End-to-end on Windows: export one real case, replay it with `--setup` against your current model and one new local model, and confirm one `ReplayRunRecord` with a linked `task_id`, a clean `git worktree list`, and the model appearing in `bencher leaderboard --run-kind benchmark_replay`.

## Workflow follow-up

- Archive the change with `/openspec-archive-change` after review, then run `openspec validate --specs`.
