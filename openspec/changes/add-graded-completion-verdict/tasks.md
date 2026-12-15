# Tasks

## 0. Precondition

- [ ] 0.1 Confirm `add-benchmark-replay-runner` is applied and archived (`ReplayRunRecord`, worktree helpers and `--setup` exist); verify with `openspec list` and `uv run pytest tests/test_replay.py`.

## 1. Schema contract

- [x] 1.1 Add `schema/hidden_test_spec.schema.json` with a matching Pydantic model in `src/bencher/models.py`; verify with model tests in `tests/test_models.py`.
- [ ] 1.2 (Partly done: `accepted_commit` and `survival` added; the `ReplayRunRecord` fields wait for the replay runner.) Add optional `accepted_commit` to `BenchmarkCase`, optional `survival` to `EnrichmentRecord`, and optional `hidden_tests` and `similarity` to `ReplayRunRecord` across `schema/` and `src/bencher/models.py`; verify old fixtures still validate with `uv run pytest tests/test_models.py`.
- [x] 1.3 Add append/load helpers for `hidden_tests.jsonl` to `storage.py` and include it in `bencher validate`; verify with storage tests.

## 2. Case verification

- [x] 2.1 Implement accepted-commit derivation in `src/bencher/verification.py` and use it in `dataset export`; verify with temp-repo tests for committed, uncommitted and merged tasks.
- [x] 2.2 Implement test-file selection by globs with `--test-glob repo=glob` overrides; verify with unit tests over sample diffs (Python, JS/TS, Go layouts).
- [x] 2.3 Implement the read-only prerequisite check (`committed`, `has_tests`, `pushed` via `git branch -r --contains`) and `bencher case check` with `--case-id`, `--repo` and `--strict`; verify with temp repos (one with a bare remote) covering ready, not pushed, no tests, uncommitted and strict exit codes, and assert no files change.
- [x] 2.4 Implement fail-before / pass-after validation in a scratch worktree with `--test-cmd repo=cmd` (`{files}` substitution quoted per platform), `--runs`, `--setup`, resume and `--force`; verify with temp repos covering valid, `passes_before_change`, `flaky` and `no_hidden_tests`, and assert the source repo is untouched.
- [x] 2.5 Add `bencher dataset mine-tests`, running the prerequisite check first and printing its warnings for skipped cases; verify with CLI tests.

## 3. Replay integration

- [ ] 3.1 Overlay hidden test files by blob SHA after OpenCode exits and run the hidden test command, recording `overwritten_model_edits`; verify with a fake `opencode` that does and does not edit the test path.
- [ ] 3.2 Compute `files_jaccard` / `lines_jaccard` before cleanup, excluding hidden test files; verify with unit tests on fixed diffs.

## 4. Survival enrichment

- [x] 4.1 Implement blame-based `lines_surviving` and revert detection with `--survival-days`; verify with temp repos covering kept, partly rewritten and reverted work, and the too-recent case.

## 5. Heuristics

- [x] 5.1 Add `evidence_grade` and the precedence rules to `heuristics.py`, bump `HEURISTIC_VERSION` to `2.0`; verify every spec scenario in `tests/test_heuristics.py` and that existing v1 tests keep their verdicts.
- [x] 5.2 Confirm ranking output is unchanged; verify existing `tests/test_ranking.py` passes without edits.

## 6. Docs and verification

- [x] 6.1 Document `case check`, mining, grades and the new data file in README.md and AGENTS.md (including the evidence-grade invariant).
- [x] 6.2 Run `uv run pytest -v`, `uv run ruff check src tests`, `node --experimental-strip-types --test plugin/tests/tracker.test.ts` and `uv run pytest tests/test_schema_parity.py`; all pass.
- [ ] 6.3 End-to-end on Windows: run `bencher case check` on real cases, mine hidden tests for one ready case, replay it against the current model and one new model, and confirm a `strong` `evidence_grade` on the evaluated replay tasks.

## Workflow follow-up

- Archive with `/openspec-archive-change` after review, then run `openspec validate --specs`.
