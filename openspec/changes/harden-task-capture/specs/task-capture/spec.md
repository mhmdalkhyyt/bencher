# Spec Delta

## ADDED Requirements

### Requirement: Redact Secrets Before Writing
The plugin SHALL replace secrets in the prompt, each check command and the error message with `[REDACTED:<kind>]` before writing a `TaskRecord`, SHALL list each replacement in `redactions` with its field, kind and count, and SHALL compute `prompt_sha256` and `case_id` from the stored text.

#### Scenario: API key in a prompt
- **WHEN** a recorded prompt contains `OPENAI_API_KEY=sk-proj-...`
- **THEN** the stored prompt shows `[REDACTED:...]` in place of the key and `redactions` has an entry with field `prompt`

#### Scenario: Ordinary prompt
- **WHEN** a prompt contains no secrets
- **THEN** the prompt is stored verbatim and `redactions` is empty

### Requirement: Versioned Task Records
Task records SHALL carry `schema_version` `1.1`. The Python loader SHALL accept versions `1.0` and `1.1`, and SHALL report a line with a newer version as an error that names the version and asks for an upgrade, while still loading the other lines.

#### Scenario: Mixed versions in one file
- **WHEN** `tasks.jsonl` holds a `1.0` record, a `1.1` record and a `9.0` record
- **THEN** the first two load and the third is reported with an upgrade hint

### Requirement: Task Cost
The plugin SHALL sum provider-reported step cost into `tokens.cost_usd` for each task.

#### Scenario: Two steps with cost
- **WHEN** a task's steps report costs 0.01 and 0.0025
- **THEN** the record's `tokens.cost_usd` is 0.0125

### Requirement: Task End in One-Shot Runs
The plugin SHALL finish a task as `idle` on `session.execution.succeeded` as well as on `session.idle`.

#### Scenario: opencode run exits right after success
- **WHEN** `opencode run` completes a recorded prompt and exits before `session.idle` is delivered
- **THEN** the record has `session_status` `idle`, not `aborted`
