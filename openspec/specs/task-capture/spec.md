# task-capture Specification

## Purpose
Captures real coding tasks executed through the OpenCode v2 CLI into immutable append-only JSONL records containing reproducible benchmark inputs (verbatim user prompt and exact base git commit), execution timing, code-change footprint, and automated verification signals.

## Requirements

### Requirement: Capture Reproducible Benchmark Input
The OpenCode v2 plugin SHALL capture the verbatim user prompt, its SHA-256 hash, repository metadata, and the exact git `base_commit` SHA and `base_dirty` flag when a coding task starts, and derive a deterministic `case_id` from repository identity, `base_commit`, and `prompt_sha256`.

#### Scenario: Clean git repository prompt start
- **WHEN** a user submits a prompt in an OpenCode v2 CLI session inside a clean git repository
- **THEN** the plugin records the verbatim `prompt`, `prompt_sha256`, exact `repo.base_commit` SHA, `repo.base_dirty: false`, and a deterministic `case_id` matching Python's `compute_case_id`

#### Scenario: Dirty git repository prompt start
- **WHEN** uncommitted changes already exist before a user submits a prompt
- **THEN** the plugin records `repo.base_commit` and sets `repo.base_dirty: true` so downstream dataset exports can exclude non-clean baselines by default

### Requirement: Capture Code Change Footprint and Execution Metrics
The plugin SHALL record wall-clock `duration_ms`, cumulative `tool_duration_ms`, `turns_count`, `tool_calls_total`, `tool_errors_count`, model identity (`provider_id`, `model_id`, `agent`), token throughput when reported, and git diff metrics (`diff_files_count`, `diff_insertions`, `diff_deletions`, `diff_total_lines`, `changed_files`, `commits_created`) when a task ends.

#### Scenario: Code edits and commits during a task
- **WHEN** an OpenCode session edits tracked or untracked files and finishes on `session.idle`
- **THEN** the emitted `TaskRecord` includes accurate `duration_ms`, `diff_files_count`, `diff_insertions`, `diff_deletions`, `diff_total_lines`, `changed_files`, and any `commits_created` since `base_commit`

### Requirement: Detect Automated Verification Checks
The plugin SHALL classify shell tool commands into `test`, `lint`, `typecheck`, or `build` checks, record their exit codes and timestamps, and mark whether each check ran after the last file edit (`after_last_edit`).

#### Scenario: Test suite run after final edit
- **WHEN** an edit tool succeeds and a subsequent shell tool runs a test command such as `pytest` or `npm test`
- **THEN** the recorded check has `kind: "test"`, captures the command's `exit_code`, and sets `after_last_edit: true`

### Requirement: Fail-Open Append-Only Persistence and CLI Exit Safety
The plugin SHALL append one UTF-8 JSON line per finalized task to `<dataDir>/tasks.jsonl` (defaulting to `~/.bencher/data` or `BENCHER_DATA_DIR`), flush in-flight tasks on `session.idle`, `session.error`, and process exit, and catch all internal I/O errors without crashing or blocking the OpenCode CLI session.

#### Scenario: Unwritable output path fails open
- **WHEN** the configured `dataDir` cannot be written to during task finalization
- **THEN** the plugin suppresses the exception so the OpenCode CLI session continues without crashing

#### Scenario: Cross-language schema parity
- **WHEN** the TypeScript plugin writes a `TaskRecord` to `tasks.jsonl`
- **THEN** the JSON line validates against `schema/task_record.schema.json` and Python's `TaskRecord` Pydantic model
