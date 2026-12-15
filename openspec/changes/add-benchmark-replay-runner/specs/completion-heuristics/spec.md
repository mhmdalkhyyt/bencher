# Spec Delta

## ADDED Requirements

### Requirement: Replay Verification Counts as Post-Edit Checks
When a `benchmark_replay` `TaskRecord` is evaluated together with its linked `ReplayRunRecord`, the evaluator SHALL treat the runner's verification results as checks that ran after the last edit, in addition to the task's own checks.

#### Scenario: Model skipped tests but reference check passes
- **WHEN** a replay task finished idle with code changes and no checks of its own, and its linked `ReplayRunRecord` has all verification exit codes `0`
- **THEN** the evaluator returns verdict `completed`

#### Scenario: Reference check fails
- **WHEN** a replay task's own checks passed but a verification result in its linked `ReplayRunRecord` exited non-zero
- **THEN** the evaluator returns verdict `failed`

#### Scenario: Timed-out attempt
- **WHEN** a linked `ReplayRunRecord` has status `timeout`
- **THEN** the evaluator returns verdict `failed` with a reason naming the timeout
