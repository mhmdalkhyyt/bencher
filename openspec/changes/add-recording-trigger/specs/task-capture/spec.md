# Spec Delta

## ADDED Requirements

### Requirement: Opt-in Recording via /b-rec
In interactive sessions the plugin SHALL NOT record any task until the user runs `/b-rec` in that session. `/b-rec` SHALL turn recording on for the session, `/b-rec <task text>` SHALL turn it on and submit `<task text>` as a recorded prompt, `/b-rec stop` SHALL turn it off, and `/b-rec status` SHALL report the state. Each form SHALL confirm with a message that does not call the model.

#### Scenario: Prompt before /b-rec
- **WHEN** a user sends a prompt in a session where `/b-rec` has not been run, and the session goes idle
- **THEN** no `TaskRecord` is written

#### Scenario: Prompt after /b-rec
- **WHEN** a user runs `/b-rec` and then sends a prompt that finishes on `session.idle`
- **THEN** exactly one `TaskRecord` with that prompt is written, and the `/b-rec` text itself is never recorded as a prompt

#### Scenario: Recording is per session
- **WHEN** `/b-rec` was run in session A and a prompt is sent in session B
- **THEN** only prompts from session A are recorded

#### Scenario: Stop keeps the in-progress task
- **WHEN** a recorded task is in progress and the user runs `/b-rec stop`, then the session goes idle and another prompt is sent
- **THEN** the in-progress task is written and the later prompt is not

#### Scenario: Start with task text
- **WHEN** the user runs `/b-rec add a --json flag to stats`
- **THEN** recording turns on and `add a --json flag to stats` is submitted and recorded as the prompt

### Requirement: Automatic Recording for Replays
The plugin SHALL record every prompt without `/b-rec` when `BENCHER_RUN_KIND=benchmark_replay` is set, or when auto-recording is enabled by the `autoRecord` plugin option or `BENCHER_AUTO_RECORD=1`.

#### Scenario: Replay run
- **WHEN** `opencode run` is started with `BENCHER_RUN_KIND=benchmark_replay` and completes a prompt
- **THEN** a `TaskRecord` with `run_kind: "benchmark_replay"` is written without any `/b-rec`

#### Scenario: Explicit opt-out of auto-record
- **WHEN** the plugin option `autoRecord: false` is set in a replay run
- **THEN** prompts are recorded only after `/b-rec`
