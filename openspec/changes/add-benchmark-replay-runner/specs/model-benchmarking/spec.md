# Spec Delta

## ADDED Requirements

### Requirement: Filter Rankings by Run Kind
`bencher best` and `bencher leaderboard` SHALL accept `--run-kind live|benchmark_replay|all` (default `all`) and rank only tasks of the selected run kind; replay tasks SHALL be scored with their linked replay verification.

#### Scenario: Rank replays only
- **WHEN** `bencher leaderboard --run-kind benchmark_replay` runs over data containing live and replay tasks
- **THEN** only `benchmark_replay` tasks contribute to every model's scores

#### Scenario: Default unchanged
- **WHEN** `bencher best` runs without `--run-kind`
- **THEN** the result is the same as before this change for data that contains no replay tasks
