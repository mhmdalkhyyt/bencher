# Proposal

## Why

bencher's replay plan judges a model by re-running the test commands the user ran in the original session (`reference_checks`). Those tests existed at `base_commit`, before the feature was written, so they prove a model **did not break anything**, not that it **built what was asked**. A model that changes one comment passes them. Live runs have the opposite problem: commits and merges show the user kept the work, but say nothing about correctness, and replays have no human to commit or merge at all.

MK chose a layered approach (2026-12-15): use every automated signal bencher can get, and record **how strong the evidence behind each verdict is**, so the leaderboard headline only counts cases that were graded with strong evidence. This keeps the project rule of automated signals only: no LLM judge and no manual ratings.

## What Changes

- **Accepted solution.** For a live task that ended in kept work, bencher derives the `accepted_commit` (the last task commit on the branch, from the task record and its latest enrichment) and stores it on the exported `BenchmarkCase`.
- **Hidden tests (strong evidence).** New `bencher dataset mine-tests` splits the diff `base_commit..accepted_commit` into test and source files using configurable globs. It validates the test files in a scratch worktree: they must fail at `base_commit` with only the tests applied, and pass at `accepted_commit` on every one of N runs (default 3, to drop flaky tests). Valid results are appended to `hidden_tests.jsonl`.
- **Acceptance commands (strong evidence, opt-in).** New `bencher case add-check <case_id> "<command>"` appends an `AcceptanceCheckRecord` for cases that have no tests (UI tweaks, configs, scripts). The user writes the check once; grading stays automated.
- **Replay overlay.** After OpenCode exits, the replay runner copies the case's hidden test files (from `accepted_commit`) over the model's work, runs the hidden test command and any acceptance commands, and records the results in `ReplayRunRecord`. The model never sees the hidden tests.
- **Diff similarity (metric only).** Before cleanup, the runner records changed-file and changed-line overlap with the accepted solution. It is reported next to scores and never decides pass or fail.
- **Survival (weak evidence, live only).** `bencher enrich` records, once a task is at least N days old (default 7), how many lines the task added still exist on the default branch, and whether the work was reverted.
- **Evidence grade on every verdict.** The evaluator returns `evidence_grade` (`strong`, `medium`, `weak` or `none`) next to the existing verdict and reasons. `HEURISTIC_VERSION` becomes `2.0`.
- **Grade-aware ranking.** `bencher best` and `bencher leaderboard` gain `--min-grade` (default `strong`) and show per-model counts per grade. If no case reaches the requested grade, they fall back to the next grade down and say so.

## Capabilities

### New Capabilities
- `case-verification`: deriving the accepted solution, mining and validating hidden tests, and attaching opt-in acceptance commands to benchmark cases.

### Modified Capabilities
- `completion-heuristics`: evidence grades, hidden-test and acceptance results, and survival signals.
- `benchmark-replay`: hidden-test overlay, acceptance commands and diff similarity in each replay attempt (requires `add-benchmark-replay-runner`).
- `model-benchmarking`: grade-filtered ranking and the accepted commit on exported cases.

## Non-goals

- LLM-as-judge or manual scoring of results. Acceptance commands are written by the user once per case but are run and graded automatically.
- Per-test-ID granularity (fail-to-pass by individual test name, JUnit XML parsing). v1 works at test-file level; per-test is a later change.
- Automatically writing new tests for cases that have none.
- Detecting test frameworks or test commands. The user supplies the hidden test command per repository.
- Using diff similarity as a pass/fail signal.
- Survival tracking for replay runs (no human edits a replay).
- HTML or notebook views of grades.

## Dependencies

- Builds on `add-benchmark-replay-runner` (`ReplayRunRecord`, worktrees, `--setup`). Apply and archive that change first.

## Impact

- `src/bencher/`: new `verification.py` (accepted commit, test mining, validation), changes to `dataset.py`, `enricher.py`, `heuristics.py`, `ranking.py`, `replay.py`, `cli.py`, `storage.py`, `models.py`.
- `schema/`: new `hidden_test_spec.schema.json` and `acceptance_check.schema.json`; optional fields added to the benchmark case, enrichment and replay run schemas. `schema_version` stays `1.0` because every change is additive and optional.
- The plugin and `task_record.schema.json` are unchanged.
- New data files `<dataDir>/hidden_tests.jsonl` and `<dataDir>/acceptance_checks.jsonl`, append-only.
