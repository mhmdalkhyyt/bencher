# Proposal

## Why

Recording is the part of bencher MK wants stable first (2026-12-24). The plugin was written against guessed hook names, so it was not proven to fire in real OpenCode. Recordings also could carry API keys that users paste into prompts or commands, and the record format had no plan for change.

## What Changes

- Port the plugin to the OpenCode v2 server-plugin API, checked against `@opencode/plugin` 2.6.7 types and run in OpenCode 2.6.7 against a local mock model.
- Treat `session.execution.succeeded` as the end of a task, because `opencode run` exits before `session.idle`.
- Remove secrets from the prompt, check commands and error message before a record is written, and list each removal in a new `redactions` field.
- Record provider cost per task in `tokens.cost_usd`.
- Bump task records to `schema_version` `1.1`. Readers accept `1.0` and `1.1`, and report newer versions with an upgrade hint instead of failing the file.

## Capabilities

### Modified Capabilities
- `task-capture`: OpenCode v2 hooks, secret redaction, cost, schema versioning.

## Non-goals

- Redacting file contents or diffs (records store only diff statistics and paths).
- Detecting every possible secret format. The patterns cover common providers and `KEY=value` assignments.
- Migrating old JSONL files in place (append-only invariant).

## Impact

- `plugin/src/{index,tracker,types,redact}.ts`, `plugin/package.json`, plugin tests.
- `schema/task_record.schema.json`, `src/bencher/models.py`, `src/bencher/storage.py`, Python tests.
- README and AGENTS.md.
