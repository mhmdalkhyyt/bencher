# Spec Delta

## ADDED Requirements

### Requirement: Hidden Test Overlay During Replay
When a case has a valid `HiddenTestSpec`, the replay runner SHALL, after OpenCode exits and before reference verification, write each hidden test file's content from `accepted_commit` into the worktree, run the hidden test command, and record its exit code, duration and `overwritten_model_edits` in `ReplayRunRecord.hidden_tests`.

#### Scenario: Model never sees hidden tests
- **WHEN** a replay attempt starts for a case whose hidden test file is new in `accepted_commit`
- **THEN** that file does not exist in the worktree until OpenCode has exited

#### Scenario: Model edited a hidden test path
- **WHEN** the model modified a file that is also a hidden test file
- **THEN** the file is overwritten with the accepted content and its path is listed in `overwritten_model_edits`

#### Scenario: No valid spec
- **WHEN** a case has no `HiddenTestSpec` or only invalid ones
- **THEN** `ReplayRunRecord.hidden_tests` is null and replay continues unchanged

### Requirement: Acceptance Commands During Replay
The replay runner SHALL run every active acceptance command of the case in the worktree after the hidden tests, each with `--check-timeout`, and record the results in `ReplayRunRecord.acceptance`.

#### Scenario: Acceptance command fails
- **WHEN** an active acceptance command exits non-zero
- **THEN** its result is recorded with that exit code and the attempt is evaluated as `failed` with grade `strong`

### Requirement: Diff Similarity Metric
Before removing the worktree, the replay runner SHALL record `files_jaccard` and `lines_jaccard` between the model's changes and `base_commit..accepted_commit`, excluding hidden test files, in `ReplayRunRecord.similarity`, and SHALL record null when the case has no `accepted_commit`.

#### Scenario: Same files, different lines
- **WHEN** the model changed exactly the files the accepted solution changed but different lines
- **THEN** `files_jaccard` is `1.0` and `lines_jaccard` is below `1.0`, and the verdict is unaffected
