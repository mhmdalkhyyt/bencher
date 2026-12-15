# Proposal

## Why

bencher's replay plan judges a model by re-running the test commands the user ran in the original session (`reference_checks`). Those tests existed at `base_commit`, before the feature was written, so they prove a model **did not break anything**, not that it **built what was asked**. A model that changes one comment passes them. Live runs have the opposite problem: commits and merges show the user kept the work, but say nothing about correctness, and replays have no human to commit or merge at all.

MK chose a layered approach (2026-12-15): use every automated signal bencher can get, and record **how strong the evidence behind each verdict is** with every verdict. MK's finished features always include tests, so the tests in the accepted commit are the main strong signal. The focus is collecting graded data; how it is ranked or presented comes later. This keeps the project rule of automated signals only: no LLM judge and no manual ratings.

## What Changes

- **Accepted solution.** For a live task that ended in kept work, bencher derives the `accepted_commit` (the last task commit on the branch, from the task record and its latest enrichment) and stores it on the exported `BenchmarkCase`.
- **Hidden tests (strong evidence).** New `bencher dataset mine-tests` splits the diff `base_commit..accepted_commit` into test and source files using configurable globs. It validates the test files in a scratch worktree: they must fail at `base_commit` with only the tests applied, and pass at `accepted_commit` on every one of N runs (default 3, to drop flaky tests). Valid results are appended to `hidden_tests.jsonl`.
- **Prerequisite check.** New `bencher case check` reports, per case, whether it is ready for strong grading: the work is committed, the accepted commit contains test files, and the accepted commit is pushed to a remote. It warns with the missing prerequisites and changes nothing. `dataset mine-tests` prints the same warnings.
- **Replay overlay.** After OpenCode exits, the replay runner copies the case's hidden test files (from `accepted_commit`) over the model's work, runs the hidden test command, and records the results in `ReplayRunRecord`. The model never sees the hidden tests.
- **Diff similarity (metric only).** Before cleanup, the runner records changed-file and changed-line overlap with the accepted solution. It is stored as data and never decides pass or fail.
- **Survival (weak evidence, live only).** `bencher enrich` records, once a task is at least N days old (default 7), how many lines the task added still exist on the default branch, and whether the work was reverted.
- **Evidence grade on every verdict.** The evaluator returns `evidence_grade` (`strong`, `medium`, `weak` or `none`) next to the existing verdict and reasons. `HEURISTIC_VERSION` becomes `2.0`.

## Capabilities

### New Capabilities
- `case-verification`: deriving the accepted solution, checking a case's prerequisites (committed, tested, pushed), and mining and validating hidden tests.

### Modified Capabilities
- `completion-heuristics`: evidence grades, hidden-test results, and survival signals.
- `benchmark-replay`: hidden-test overlay and diff similarity in each replay attempt (requires `add-benchmark-replay-runner`).

## Non-goals

- LLM-as-judge or manual scoring of results.
- Changes to ranking, `bencher best`, `bencher leaderboard` or any presentation of grades. Grades are collected now; how they are used for ranking is a later change.
- User-written acceptance commands per case. MK's features carry tests, so the prerequisite check replaces them for now.
- Per-test-ID granularity (fail-to-pass by individual test name, JUnit XML parsing). v1 works at test-file level; per-test is a later change.
- Automatically writing new tests for cases that have none.
- Detecting test frameworks or test commands. The user supplies the hidden test command per repository.
- Using diff similarity as a pass/fail signal.
- Fixing missing prerequisites automatically (committing or pushing for the user).
- Survival tracking for replay runs (no human edits a replay).

## Dependencies

- Builds on `add-benchmark-replay-runner` (`ReplayRunRecord`, worktrees, `--setup`). Apply and archive that change first.

## Impact

- `src/bencher/`: new `verification.py` (accepted commit, test mining, validation), changes to `dataset.py`, `enricher.py`, `heuristics.py`, `replay.py`, `cli.py`, `storage.py`, `models.py`.
- `schema/`: new `hidden_test_spec.schema.json`; optional fields added to the benchmark case, enrichment and replay run schemas. `schema_version` stays `1.0` because every change is additive and optional.
- The plugin and `task_record.schema.json` are unchanged.
- New data file `<dataDir>/hidden_tests.jsonl`, append-only. Ranking code is unchanged.
