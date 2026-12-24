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

### Requirement: Check Case Prerequisites
`bencher case check` SHALL report for each benchmark case whether it is `committed` (has an `accepted_commit`), `has_tests` (the accepted diff contains a file matching the test globs) and `pushed` (`accepted_commit` is on a remote-tracking branch), SHALL print a warning naming every missing prerequisite, and SHALL NOT modify any file or repository.

#### Scenario: Ready case
- **WHEN** a case has an accepted commit that adds `tests/test_export.py` and is contained in `origin/main`
- **THEN** the case is reported as `ready` with no warning

#### Scenario: Committed but not pushed and no tests
- **WHEN** a case's accepted commit exists only locally and changes no test file
- **THEN** the case is reported with `missing: has_tests, pushed`

#### Scenario: Uncommitted work
- **WHEN** a case has no `accepted_commit`
- **THEN** the case is reported with `missing: committed` and the other prerequisites are not evaluated

#### Scenario: Strict mode
- **WHEN** `bencher case check --strict` runs and at least one case is not ready
- **THEN** the command exits non-zero, and without `--strict` it exits `0`

#### Scenario: Mining warns first
- **WHEN** `bencher dataset mine-tests` skips a case that is not ready
- **THEN** it prints the same missing-prerequisite warning for that case
