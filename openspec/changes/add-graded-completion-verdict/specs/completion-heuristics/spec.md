# Spec Delta

## ADDED Requirements

### Requirement: Evidence Grade on Every Verdict
The evaluator SHALL return an `evidence_grade` of `strong`, `medium`, `weak` or `none` with every verdict: `strong` when a valid hidden-test spec or an active acceptance command ran for the attempt, `medium` when no strong check ran but at least one post-edit or reference check ran with an exit code, `weak` when only git signals (commits, merges, PR state, survival) were available, and `none` otherwise.

#### Scenario: Hidden tests pass on a replay
- **WHEN** a replay attempt finished idle, its hidden tests exited `0`, and all reference checks exited `0`
- **THEN** the evaluator returns verdict `completed` with grade `strong`

#### Scenario: Hidden tests fail on a replay
- **WHEN** a replay attempt finished idle with code changes and its hidden tests exited non-zero
- **THEN** the evaluator returns verdict `failed` with grade `strong` and reason `hidden_tests_failed`

#### Scenario: Regression despite passing hidden tests
- **WHEN** a replay attempt's hidden tests exited `0` but a reference check exited non-zero
- **THEN** the evaluator returns verdict `failed` with grade `strong`

#### Scenario: Only reference checks available
- **WHEN** a replay attempt has no valid hidden-test spec and no acceptance command, and its reference checks all exited `0`
- **THEN** the evaluator returns verdict `completed` with grade `medium`

#### Scenario: Live task with commits only
- **WHEN** a live task finished idle with commits created and no checks
- **THEN** the evaluator returns verdict `likely_completed` with grade `weak`

#### Scenario: Q&A turn
- **WHEN** a task has no code changes
- **THEN** the evaluator returns verdict `no_op` with grade `none`

### Requirement: Survival Enrichment for Live Tasks
`bencher enrich` SHALL, for live tasks whose session ended at least `--survival-days` days ago (default 7), append an `EnrichmentRecord` with a `survival` object holding `lines_added`, `lines_surviving` on the default branch HEAD, and `reverted`. The evaluator SHALL return verdict `failed` with grade `weak` and reason `reverted` for a reverted live task that has no strong or medium evidence.

#### Scenario: Work reverted after the session
- **WHEN** a live task's commit was later reverted on the default branch and the task had no post-edit checks
- **THEN** its re-evaluated verdict is `failed` with grade `weak` and reason `reverted`

#### Scenario: Too recent
- **WHEN** a live task ended 2 days ago and `--survival-days` is 7
- **THEN** no `survival` object is recorded for it

### Requirement: Heuristic Version 2
Every `EvaluationResult` SHALL report `heuristic_version` `2.0`, and tasks without any of the new signals SHALL receive the same verdict as heuristic version `1.0`.

#### Scenario: Old data re-evaluated
- **WHEN** a v1 task record with a passing post-edit check and no replay linkage is evaluated
- **THEN** the verdict equals its v1 verdict and the grade is `medium`
