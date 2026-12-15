# model-benchmarking Specification

## Purpose
Exports reproducible personal benchmark cases (`prompt` + `base_commit`) from live coding usage and ranks models to identify the best-performing LLM based on completion rate, minimal code changes, and lowest execution time.

## Requirements

### Requirement: Export Clean Reproducible Benchmark Cases
The dataset exporter SHALL extract deduplicated `BenchmarkCase` records containing `case_id`, `prompt`, `prompt_sha256`, `base_commit`, repository metadata, and observed reference check commands into JSONL for replaying against new local LLMs.

#### Scenario: Filter dirty baselines and non-coding tasks by default
- **WHEN** `bencher dataset export` runs with default flags over a mix of clean coding tasks, `base_dirty: true` tasks, duplicate `case_id` runs across two models, and `no_op` turns
- **THEN** the exported JSONL excludes dirty and `no_op` tasks and deduplicates shared `case_id` runs while listing all observed models

### Requirement: Rank Models and Fetch the Best Model
The ranking engine SHALL rank models on coding tasks (excluding `no_op`) using a transparent composite score combining completion rate, code minimality (`median_diff_lines` on finished tasks), and execution speed (`median_duration_ms` on finished tasks), and expose the top model via `bencher best` and `bencher leaderboard`.

#### Scenario: Prefer minimal code changes and faster execution on equal completion
- **WHEN** two models both achieve 100% completion on coding tasks, and Model A solves them with fewer median changed lines and lower median `duration_ms` than Model B
- **THEN** `bencher best` returns Model A ahead of Model B

#### Scenario: Failing fast model cannot outrank completing model
- **WHEN** a fast model touches very few lines but fails its tasks (`completion_rate == 0`) while another model completes tasks cleanly
- **THEN** the completing model always ranks higher than the failing model

#### Scenario: Apples-to-apples comparison on shared benchmark cases
- **WHEN** `bencher leaderboard --shared-only` or `bencher best --shared-only` is invoked
- **THEN** only `case_id`s attempted by at least two distinct models are included in the ranking
