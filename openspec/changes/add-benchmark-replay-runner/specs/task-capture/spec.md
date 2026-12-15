# Spec Delta

## ADDED Requirements

### Requirement: Record Replay Linkage
When `BENCHER_REPLAY_RUN_ID` is set in the environment, the plugin SHALL include a `replay` object with `run_id` and integer `attempt` (from `BENCHER_REPLAY_ATTEMPT`, default 1) in every `TaskRecord` it writes, and SHALL omit the `replay` object otherwise.

#### Scenario: Task launched by the replay runner
- **WHEN** OpenCode runs with `BENCHER_REPLAY_RUN_ID=r-123` and `BENCHER_REPLAY_ATTEMPT=2`
- **THEN** the written `TaskRecord` has `run_kind: "benchmark_replay"` and `replay: {"run_id": "r-123", "attempt": 2}`

#### Scenario: Live task
- **WHEN** OpenCode runs without `BENCHER_REPLAY_RUN_ID`
- **THEN** the written `TaskRecord` has no `replay` field and still validates against the schema and Python model

#### Scenario: Malformed attempt value fails open
- **WHEN** `BENCHER_REPLAY_ATTEMPT` is not a positive integer
- **THEN** the plugin records `attempt: 1` and does not interrupt the session
