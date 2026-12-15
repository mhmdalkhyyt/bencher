# Tasks

## 0. Precondition

- [ ] 0.1 Confirm `add-benchmark-replay-runner` is applied and archived (`ReplayRunRecord`, worktree helpers and `--setup` exist); verify with `openspec list` and `uv run pytest tests/test_replay.py`.

## 1. Schema contract

- [ ] 1.1 Add `schema/hidden_test_spec.schema.json` and `schema/acceptance_check.schema.json` with matching Pydantic models in `src/bencher/models.py`; verify with model tests in `tests/test_models.py`.
- [ ] 1.2 Add optional `accepted_commit` to `BenchmarkCase`, optional `survival` to `EnrichmentRecord`, and optional `hidden_tests`, `acceptance` and `similarity` to `ReplayRunRecord` across `schema/` and `src/bencher/models.py`; verify old fixtures still validate with `uv run pytest tests/test_models.py`.
- [ ] 1.3 Add append/load helpers for `hidden_tests.jsonl` and `acceptance_checks.jsonl` to `storage.py` and include them in `bencher validate`; verify with storage tests.

## 2. Case verification

- [ ] 2.1 Implement accepted-commit derivation in `src/bencher/verification.py` and use it in `dataset export`; verify with temp-repo tests for committed, uncommitted and merged tasks.
- [ ] 2.2 Implement test-file selection by globs with `--test-glob repo=glob` overrides; verify with unit tests over sample diffs (Python, JS/TS, Go layouts).
- [ ] 2.3 Implement fail-before / pass-after validation in a scratch worktree with `--test-cmd repo=cmd` (`{files}` substitution quoted per platform), `--runs`, `--setup`, resume and `--force`; verify with temp repos covering valid, `passes_before_change`, `flaky` and `no_hidden_tests`, and assert the source repo is untouched.
- [ ] 2.4 Add `bencher dataset mine-tests` and `bencher case add-check` / `remove-check` (with optional `--validate`); verify with CLI tests, including the unknown-case error.

## 3. Replay integration

- [ ] 3.1 Overlay hidden test files by blob SHA after OpenCode exits and run the hidden test command, recording `overwritten_model_edits`; verify with a fake `opencode` that does and does not edit the test path.
- [ ] 3.2 Run active acceptance commands after hidden tests; verify with passing and failing fake commands.
- [ ] 3.3 Compute `files_jaccard` / `lines_jaccard` before cleanup, excluding hidden test files; verify with unit tests on fixed diffs.

## 4. Survival enrichment

- [ ] 4.1 Implement blame-based `lines_surviving` and revert detection with `--survival-days`; verify with temp repos covering kept, partly rewritten and reverted work, and the too-recent case.

## 5. Heuristics and ranking

- [ ] 5.1 Add `evidence_grade` and the precedence rules to `heuristics.py`, bump `HEURISTIC_VERSION` to `2.0`; verify every spec scenario in `tests/test_heuristics.py` and that existing v1 tests keep their verdicts.
- [ ] 5.2 Add `--min-grade` with fallback notice, per-grade counts and median `lines_jaccard` to `ranking.py` and the CLI; verify with `tests/test_ranking.py` cases for headline, fallback and unchanged composite score.

## 6. Docs and verification

- [ ] 6.1 Document mining, acceptance commands, grades and the new data files in README.md and AGENTS.md (including the evidence-grade invariant).
- [ ] 6.2 Run `uv run pytest -v`, `uv run ruff check src tests`, `node --experimental-strip-types --test plugin/tests/tracker.test.ts` and `uv run pytest tests/test_schema_parity.py`; all pass.
- [ ] 6.3 End-to-end on Windows: mine hidden tests for one real case with a test in its accepted commit, replay it against the current model and one new model, and confirm a `strong` grade appears in `bencher leaderboard --run-kind benchmark_replay`.

## Workflow follow-up

- Archive with `/openspec-archive-change` after review, then run `openspec validate --specs`.
