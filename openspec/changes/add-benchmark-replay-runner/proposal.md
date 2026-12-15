# Proposal

## Why

bencher's purpose is to let each user build their own benchmark dataset from their own OpenCode sessions on their own codebase, so they can answer "is this new LLM better than what I use now, on my work?" rather than relying on public benchmarks. bencher can already capture those tasks and export them as replayable cases (`bencher dataset export`), but nothing replays them. Comparing a new local LLM today means re-typing old prompts by hand against the right commit, which is slow, error-prone and never apples-to-apples. A replay runner closes the loop from "my captured dataset" to "ranked models on my codebase".

## What Changes

- New `bencher replay` command that reads `benchmark_cases.jsonl` and, for each (case, model, attempt), checks out the case's exact `base_commit` in a fresh, isolated git worktree, runs `opencode run --model <model>` with the verbatim prompt, and cleans the worktree up afterwards.
- An optional per-repository setup command (`--setup "<repo_name>=<command>"`, e.g. `npm ci` or `uv sync`) runs in each fresh worktree before OpenCode starts, so the user's own test suite can actually run there.
- To answer "better than what I use now", the user includes their current model as one of the `--model` values; it is replayed under the same conditions and acts as the baseline in the leaderboard.
- After OpenCode exits, the runner re-runs the case's `reference_checks` inside the same worktree so every model is judged by the same verification commands, not only the ones the model chose to run.
- The runner appends one immutable `ReplayRunRecord` per attempt to a new `replay_runs.jsonl` (status, timing, exit code, timeout, verification results, linked `task_id`). Existing files are never mutated.
- Runs are resumable: (case, model, attempt) triples that already have a finished `ReplayRunRecord` are skipped unless `--force` is given.
- The plugin tags replayed tasks with the runner's `replay_run_id` (read from the environment), so each `TaskRecord` can be joined to its `ReplayRunRecord`. This adds an optional `replay` object to the task record schema.
- Heuristics treat the runner's post-run verification as post-edit checks for linked replay tasks.
- `bencher best` / `bencher leaderboard` gain a `--run-kind` filter so replays can be ranked on their own.

## Capabilities

### New Capabilities
- `benchmark-replay`: replaying exported benchmark cases against one or more models in isolated worktrees, recording each attempt append-only, and verifying results with the case's reference checks.

### Modified Capabilities
- `task-capture`: the plugin records an optional replay linkage (`replay.run_id`, `replay.attempt`) when launched by the replay runner.
- `completion-heuristics`: replay tasks use the runner's post-run verification results as post-edit checks.
- `model-benchmarking`: ranking commands can be restricted to `live` or `benchmark_replay` runs.

## Non-goals

- Installing, serving or configuring local LLMs (Ollama, LM Studio, llama.cpp). Models must already be configured as OpenCode providers.
- Running attempts in parallel. v1 runs sequentially, since local models are usually GPU-bound.
- Containers or VM sandboxing. Isolation is git-worktree level only, not a security boundary.
- Detecting or inferring setup commands automatically. The user supplies them.
- Sharing or pooling datasets between users. Each user's dataset stays local to them.
- LLM-as-judge or manual scoring.
- HTML or notebook views of replay results.

## Impact

- New Python module and CLI subcommand in `src/bencher/` (runner, `ReplayRunRecord` model, storage helpers).
- New `schema/replay_run.schema.json`; optional `replay` object added to `schema/task_record.schema.json`, `plugin/src/types.ts`, `plugin/src/tracker.ts` and `src/bencher/models.py` together.
- `src/bencher/heuristics.py` and `src/bencher/ranking.py` gain replay-aware behavior.
- Runtime dependency on the `opencode` and `git` executables being on `PATH` (no new Python packages).
- New data file `<dataDir>/replay_runs.jsonl`; worktrees created under a configurable scratch directory.
