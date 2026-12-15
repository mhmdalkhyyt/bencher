# Spec Delta

## Purpose

Replays exported benchmark cases (verbatim prompt plus exact base commit) against one or more OpenCode models in isolated git worktrees, and records every attempt and its verification results append-only so models can be compared on identical inputs.

## ADDED Requirements

### Requirement: Replay Cases Against Selected Models
`bencher replay` SHALL read benchmark cases from a JSONL file and run every selected case against every model given with `--model` (repeatable), `--repeats` times each (default 1), invoking `opencode run` non-interactively with the case's verbatim prompt and the selected model.

#### Scenario: Two cases against two models
- **WHEN** `bencher replay --cases cases.jsonl --model ollama/a --model ollama/b` runs on a file with two cases
- **THEN** four attempts are executed, one for each (case, model) pair, and four `ReplayRunRecord` lines are appended

#### Scenario: Case filter
- **WHEN** `--case-id <id>` is given one or more times
- **THEN** only cases whose `case_id` matches are replayed

### Requirement: Isolated Worktree at Exact Base Commit
Each attempt SHALL run in a newly created, detached git worktree checked out at the case's `base_commit`, whose directory basename equals the case's `repo_name`, and SHALL never modify the source repository's working tree, index or branches.

#### Scenario: Source repository untouched
- **WHEN** an attempt finishes, whether it succeeds, fails or times out
- **THEN** the source repository's `HEAD`, branches and working tree status are identical to before the attempt

#### Scenario: Worktree removed after attempt
- **WHEN** an attempt finishes and `--keep-worktrees` was not given
- **THEN** its worktree directory is removed and is no longer listed by `git worktree list`

#### Scenario: Missing base commit
- **WHEN** the case's `base_commit` does not exist in the local repository
- **THEN** the attempt is recorded with status `setup_failed` and a reason, and the runner continues with the next attempt

### Requirement: Resolve the Source Repository
The runner SHALL locate the source repository from the case's `repo_root` when it exists and is a git repository whose `origin` matches `repo_remote_url` (when set), otherwise from a `--repo <name>=<path>` mapping, and SHALL record `setup_failed` when neither resolves.

#### Scenario: Repository moved on disk
- **WHEN** a case's `repo_root` no longer exists and `--repo myapp=D:\code\myapp` is given
- **THEN** the runner uses `D:\code\myapp` as the source repository for cases with `repo_name` `myapp`

### Requirement: Per-Repository Worktree Setup
When `--setup <repo_name>=<command>` is given, the runner SHALL run that command in each new worktree of that repository before invoking OpenCode, record its exit code and duration in the `ReplayRunRecord`, and record status `setup_failed` without invoking OpenCode if it exits non-zero or exceeds `--check-timeout`.

#### Scenario: Dependencies installed before replay
- **WHEN** `bencher replay --setup "myapp=npm ci"` replays a `myapp` case
- **THEN** `npm ci` completes in the worktree before `opencode run` starts, and the record lists the setup command with its exit code

#### Scenario: Setup fails
- **WHEN** the setup command exits non-zero
- **THEN** OpenCode is not invoked, the attempt is recorded with status `setup_failed`, and the runner continues with the next attempt

### Requirement: Bounded Execution Time
Each attempt SHALL be limited by `--timeout` seconds (default 1800); on expiry the runner SHALL terminate the OpenCode process and all its child processes and record status `timeout`.

#### Scenario: Model hangs
- **WHEN** `opencode run` has not exited after the timeout
- **THEN** its process tree is terminated, the attempt is recorded with status `timeout`, and the runner proceeds to the next attempt

### Requirement: Post-Run Reference Verification
After OpenCode exits without timing out, the runner SHALL run each of the case's `reference_checks` in the attempt's worktree with a per-check timeout and record each command, its check kind, exit code and duration in the attempt's `ReplayRunRecord`.

#### Scenario: Reference test passes
- **WHEN** a case has reference check `uv run pytest` and it exits 0 in the worktree after the model's edits
- **THEN** the `ReplayRunRecord` lists that check with `exit_code: 0`

#### Scenario: Case without reference checks
- **WHEN** a case has an empty `reference_checks` list
- **THEN** the attempt's verification list is empty and the attempt is still recorded

### Requirement: Append-Only Replay Run Records
The runner SHALL append exactly one `ReplayRunRecord` per attempt to `<dataDir>/replay_runs.jsonl`, carrying `schema_version`, a unique `replay_run_id`, `case_id`, `model`, `attempt`, `status` (`finished`, `timeout`, `opencode_error`, `setup_failed`, `capture_missing`), timestamps, `duration_ms`, OpenCode exit code, verification results and the linked `task_id` when found; it MUST NOT modify existing lines in any JSONL file.

#### Scenario: Record validates against schema
- **WHEN** a `ReplayRunRecord` is written
- **THEN** it validates against `schema/replay_run.schema.json` and is accepted by `bencher validate`

### Requirement: Link Replay Attempts to Captured Tasks
The runner SHALL launch OpenCode with `BENCHER_RUN_KIND=benchmark_replay`, `BENCHER_REPLAY_RUN_ID` and `BENCHER_REPLAY_ATTEMPT` set, and after the attempt SHALL look up the `TaskRecord` carrying that `replay.run_id`; if none is found, the attempt status SHALL be `capture_missing`.

#### Scenario: Plugin not enabled
- **WHEN** OpenCode exits normally but no `TaskRecord` with the attempt's `replay_run_id` appears in `tasks.jsonl`
- **THEN** the attempt is recorded with status `capture_missing` and the run summary warns that the bencher plugin may not be loaded

#### Scenario: Case identity preserved
- **WHEN** a linked `TaskRecord` is found
- **THEN** its `case_id` equals the replayed case's `case_id`, and a mismatch is reported as a warning in the run summary

### Requirement: Resumable Runs
The runner SHALL skip any (case_id, model, attempt) triple that already has a `ReplayRunRecord` with status `finished` or `timeout`, unless `--force` is given.

#### Scenario: Interrupted run resumed
- **WHEN** a run is interrupted after three of six attempts and the same command is run again
- **THEN** only the three remaining attempts are executed

### Requirement: Dry Run Planning
`bencher replay --dry-run` SHALL print the planned attempts and the resolved source repository for each case without creating worktrees, invoking OpenCode or writing records.

#### Scenario: Dry run writes nothing
- **WHEN** `bencher replay --dry-run` is executed
- **THEN** no files under the data directory or worktree directory are created or changed
