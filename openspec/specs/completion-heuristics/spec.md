# completion-heuristics Specification

## Purpose
Determines whether a recorded coding task completed its goal using strictly observable, deterministic automated signals (session health, verification command exit codes, git diffs/commits, and append-only post-session enrichments).

## Requirements

### Requirement: Deterministic Automated Task Verdict
The heuristic evaluator SHALL classify every `TaskRecord` (optionally paired with its latest `EnrichmentRecord`) into one of `completed`, `likely_completed`, `partial`, `failed`, or `no_op` alongside human-readable `reasons`, without requiring manual input or an LLM judge.

#### Scenario: Passing verification check after last edit
- **WHEN** a task finishes with `session_status: "idle"`, has code changes, and all latest post-edit checks exit with code `0`
- **THEN** the evaluator returns verdict `completed`

#### Scenario: Failing verification check or errored session
- **WHEN** a task ends with `session_status` other than `"idle"` OR any latest post-edit check exits with a non-zero code
- **THEN** the evaluator returns verdict `failed`

#### Scenario: Non-coding Q&A turn
- **WHEN** a task finishes cleanly with zero diff lines, zero modified files, and zero commits created
- **THEN** the evaluator returns verdict `no_op` so Q&A turns do not distort coding completion metrics

#### Scenario: Committed work without observed test command
- **WHEN** a task finishes cleanly with commits created and no failing post-edit checks, but no passing post-edit check or merge signal was observed
- **THEN** the evaluator returns verdict `likely_completed`

### Requirement: Append-Only Post-Session Git Enrichment
The enricher SHALL inspect local git repositories for recorded tasks and append new `EnrichmentRecord` entries to `enrichments.jsonl` capturing post-session commits and whether the branch was merged into the default branch, without mutating `tasks.jsonl`.

#### Scenario: Branch merged after session ends
- **WHEN** `bencher enrich` inspects a task whose feature branch was merged into `main` after the OpenCode session ended
- **THEN** an `EnrichmentRecord` with `branch_merged: true` is appended to `enrichments.jsonl` and re-evaluating the task promotes its verdict to `completed`
