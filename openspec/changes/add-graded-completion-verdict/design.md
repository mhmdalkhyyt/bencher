# Design

## Context

- Live tasks carry `base_commit`, `git_end.commits_created`, and enrichments with `commits_after_session` and `branch_merged`.
- `BenchmarkCase.reference_checks` are the commands the user ran in the original session. They run at replay time (from `add-benchmark-replay-runner`), but they predate the feature.
- Project rules: append-only JSONL, automated signals only, single schema contract, Windows/macOS/Linux.

## Goals / Non-Goals

**Goals:**
- A verdict that says not only *what* happened but *how sure* bencher is.
- A strong, automated signal that the requested behaviour exists (hidden tests), with a fallback for cases that have no tests (acceptance commands).
- Re-gradable history: every new signal is stored raw so verdicts can be recomputed when rules change.

**Non-Goals:** see proposal.

## Decisions

1. **Evidence grade is separate from the verdict.** The verdict enum (`completed`, `likely_completed`, `partial`, `failed`, `no_op`) stays, so existing reports keep working. `evidence_grade` is a new field on `EvaluationResult`:
   - `strong`: at least one valid hidden-test spec or acceptance check ran for this attempt.
   - `medium`: no strong check ran, but at least one post-edit check (the model's own or the runner's reference checks) ran with an exit code.
   - `weak`: only git signals (commits, merge, PR, survival).
   - `none`: nothing beyond session status and diff size (for example `no_op`, or `partial` with no checks).
   A grade describes evidence for a failure as much as for a success: a failing hidden test is a `strong` `failed`.

2. **Precedence, strongest first.** Session error or timeout gives `failed`. Then any failing strong check gives `failed`. Then any failing reference or post-edit check gives `failed` (a regression still fails a strongly passing attempt). Then all strong checks passing gives `completed` / `strong`. Lower tiers follow the v1 rules unchanged. Survival only changes a live verdict when the work was reverted (`failed`, `weak`).

3. **Accepted commit derivation.** `accepted_commit` is the last commit of `commits_created` plus `commits_after_session` from the latest enrichment, in topological order, provided it descends from `base_commit`. If the enrichment shows the branch merged, the branch tip at merge time is used. Tasks with no such commit have no accepted solution and can only reach `medium`. Alternative considered: asking the user to pick the commit. Rejected as manual, and unnecessary for the common case.

4. **Test files by glob, validated by execution.** Default test globs: `tests/**`, `test/**`, `**/__tests__/**`, `**/test_*.py`, `**/*_test.py`, `**/*_test.go`, `**/*.test.{js,jsx,ts,tsx}`, `**/*.spec.{js,jsx,ts,tsx}`, overridable per repo with `--test-glob repo=glob`. A glob match alone is not trusted. Validation in a scratch worktree:
   - **fail-before**: check out `base_commit`, write the test files at their `accepted_commit` content, run setup and the hidden test command: must exit non-zero.
   - **pass-after**: check out `accepted_commit`, run setup and the command N times (default 3): must exit zero every time.
   A spec that fails either rule is still appended, with `valid: false` and the reason, so it is visible and never graded.

5. **Hidden test command per repo, with a `{files}` placeholder.** The user supplies `--test-cmd repo="uv run pytest {files}"`. bencher substitutes the hidden test paths (quoted per platform) so only those files run. Framework detection was rejected as guesswork (same reasoning as `--setup` in the replay design).

6. **Overlay at replay time.** After OpenCode exits and before reference checks, the runner writes each hidden test file's content from `accepted_commit` (by blob SHA, via `git cat-file`) into the worktree, overwriting any model edits to those paths. This is recorded as `hidden_tests.overwritten_model_edits` so a model that rewrote the same test file is visible in the data. The test files are absent from `base_commit` or at their old version, so the model cannot see the new tests.

7. **Acceptance commands are records, not edits.** `bencher case add-check` appends an `AcceptanceCheckRecord` (`case_id`, `command`, `added_at`). The latest record set per case is used. Removing one appends a record with `retired: true`. Optional `--validate` runs fail-before / pass-after when the case has an accepted commit.

8. **Similarity is computed before cleanup.** The runner computes `git diff --numstat` and the changed line set of the model's work, compares them with `base_commit..accepted_commit`, and stores `files_jaccard` and `lines_jaccard` in `ReplayRunRecord.similarity`. Hidden test files are excluded from both sides.

9. **Survival via blame.** For live tasks at least `--survival-days` old, the enricher runs `git blame` on the default branch HEAD for files the task touched and counts lines still attributed to the task's commits, plus checks for `git revert` messages naming them. The result goes in a new optional `survival` object in a new `EnrichmentRecord`, append-only.

10. **Ranking fallback.** Grade filtering is applied per task attempt before scoring. When `--min-grade strong` leaves zero tasks, ranking uses `medium` and prints `No strongly graded cases yet; ranking on medium evidence.` so the user is never shown an empty table without a reason.

## Risks / Trade-offs

- [Hidden tests depend on names chosen in the original solution, so a correct alternative fails] → Reported per case; similarity and reference checks give context. Per-test granularity (later) narrows the damage.
- [Few accepted commits contain tests, so few strong cases] → Acceptance commands cover the gap; ranking falls back to medium with a notice.
- [Validation is slow (setup plus N+1 test runs per case)] → Mining is a separate, resumable command; results are cached in `hidden_tests.jsonl` by `(case_id, accepted_commit)`.
- [Accepted commit includes unrelated later work] → Only commits up to the next task on the same branch are considered; documented limitation.
- [`git blame` cost on large repos] → Only files the task touched, only once per task after the survival window.

## Migration Plan

Additive. Existing records stay valid. Re-running `bencher leaderboard` after upgrade recomputes verdicts with heuristic version `2.0`; v1 verdicts are never stored, so nothing needs migrating.

## Open Questions

- Default survival window (7 days) and flaky-run count (3) need tuning on real data; both are flags.
