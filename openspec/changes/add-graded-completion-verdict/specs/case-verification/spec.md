# Spec Delta

## ADDED Requirements

### Requirement: Derive the Accepted Solution
The dataset exporter SHALL set `accepted_commit` on a `BenchmarkCase` to the last commit from the task's `commits_created` and its latest enrichment's `commits_after_session` that descends from `base_commit`, and SHALL leave it null when no such commit exists.

#### Scenario: Committed live task
- **WHEN** a live task with `base_commit` B created commits C1 then C2, and C2 descends from B
- **THEN** the exported case has `accepted_commit` C2

#### Scenario: Uncommitted live task
- **WHEN** a live task ended with uncommitted changes and no commits in the task or its enrichments
- **THEN** the exported case has `accepted_commit` null

### Requirement: Mine and Validate Hidden Tests
`bencher dataset mine-tests` SHALL select test files changed in `base_commit..accepted_commit` by the configured test globs, validate them in a scratch worktree, and append one `HiddenTestSpec` per `(case_id, accepted_commit)` to `hidden_tests.jsonl`. A spec SHALL be `valid: true` only if the hidden test command fails at `base_commit` with the tests applied and passes on every configured run at `accepted_commit`.

#### Scenario: Feature with a new test file
- **WHEN** the accepted diff adds `tests/test_export.py`, the hidden test command fails at `base_commit` with that file applied, and passes 3 of 3 runs at `accepted_commit`
- **THEN** a `HiddenTestSpec` with `valid: true` and `test_files` containing `tests/test_export.py` and its blob SHA is appended

#### Scenario: Test already passes before the change
- **WHEN** the selected test files pass at `base_commit` with the test files applied
- **THEN** the spec is appended with `valid: false` and reason `passes_before_change`

#### Scenario: Flaky test
- **WHEN** the hidden test command passes 2 of 3 runs at `accepted_commit`
- **THEN** the spec is appended with `valid: false` and reason `flaky`

#### Scenario: No test files changed
- **WHEN** no file in the accepted diff matches the test globs
- **THEN** no spec is appended and the case is reported as `no_hidden_tests`

#### Scenario: Already mined
- **WHEN** `hidden_tests.jsonl` already holds a spec for the same `(case_id, accepted_commit)`
- **THEN** the case is skipped unless `--force` is given

#### Scenario: Source repository untouched
- **WHEN** mining finishes or fails for any case
- **THEN** the source repository's HEAD, branches and working tree status are unchanged and its scratch worktree is removed

### Requirement: Opt-in Acceptance Commands
`bencher case add-check <case_id> "<command>"` SHALL append an `AcceptanceCheckRecord` to `acceptance_checks.jsonl`, and `bencher case remove-check` SHALL append a record with `retired: true`. The active acceptance commands for a case SHALL be those whose latest record is not retired.

#### Scenario: Add and retire a check
- **WHEN** the user adds command X to a case and later removes it
- **THEN** both records exist in `acceptance_checks.jsonl` and the case has no active acceptance commands

#### Scenario: Unknown case
- **WHEN** `add-check` names a `case_id` that is not in the benchmark cases file
- **THEN** the command exits non-zero and appends nothing
