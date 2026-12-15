# Design

## Context

- `bencher dataset export` already writes `BenchmarkCase` lines (`case_id`, `repo_name`, `repo_remote_url`, `repo_root`, `base_commit`, `prompt`, `reference_checks`, ...).
- The plugin already honours `BENCHER_RUN_KIND=benchmark_replay`, so a task captured during `opencode run` is tagged as a replay. Nothing yet joins that task to the attempt that produced it.
- The plugin derives `repo.name` from the basename of `git rev-parse --show-toplevel`, and `case_id` from `remote_url || repo_name`, `base_commit` and `prompt_sha256`. A replay therefore reproduces the original `case_id` only if the worktree has the same remote, the same basename and the prompt is passed byte-for-byte.
- Constraints from the project config apply: append-only JSONL, automated heuristics only, single schema contract, Windows/macOS/Linux.

## Goals / Non-Goals

**Goals:**
- A sequential, resumable runner with stdlib-only dependencies (plus existing Pydantic).
- Identical inputs per model: same commit, same prompt bytes, same verification commands.
- Every attempt leaves exactly one record, including failures.

**Non-Goals:**
- Parallel attempts, sandboxing beyond git worktrees, dependency installation (see proposal Non-goals).

## Decisions

1. **Git worktrees over fresh clones.** `git worktree add --detach <dir> <base_commit>` from the source repo is fast, works offline and shares the object store. Alternative: `git clone --local` per attempt, which is slower and duplicates disk. Worktrees share `.git/config`, so `origin` (and therefore `case_id`) matches. Cleanup uses `git worktree remove --force` followed by `git worktree prune`, in a `finally` block.

2. **Worktree path `<worktree_root>/<replay_run_id>/<repo_name>`.** Keeps the basename equal to `repo_name` so repos without a remote still reproduce `case_id`. `worktree_root` defaults to `<dataDir>/../worktrees` (overridable by `--worktree-dir`) and is kept short to avoid Windows `MAX_PATH` problems.

3. **Prompt passed via a file, not argv.** Multi-line prompts and quoting differ between `cmd.exe`, PowerShell and POSIX shells. The runner writes the prompt to a UTF-8 temp file and passes it through stdin to `opencode run` (falling back to a single argv element via `subprocess` list form, never `shell=True`). The exact flag set (`--model`, stdin handling, any `--file` option) MUST be confirmed against `opencode run --help` of the installed version before implementation, since the v2 CLI surface is unverified.

4. **Linkage via environment, not output parsing.** The runner sets `BENCHER_RUN_KIND`, `BENCHER_REPLAY_RUN_ID` (a UUID) and `BENCHER_REPLAY_ATTEMPT`, and the plugin copies them into an optional `replay` object. Alternative considered: matching on `case_id` + model + time window, which is ambiguous with repeats. The optional field keeps old records valid; `schema_version` stays `1.0` because the change is additive.

5. **Runner owns verification.** The model may skip or fake its tests, so after OpenCode exits the runner runs `reference_checks` itself (each with `--check-timeout`, default 600 s) and stores results in `ReplayRunRecord.verification`. Commands come from the user's own captured sessions and run in a scratch worktree; the runner prints them in `--dry-run` so the user can see what will execute. Commands run through the platform shell because they were captured as shell strings.

6. **User-supplied setup, model-agnostic baseline.** A fresh worktree lacks `node_modules`, virtualenvs and build output, so the user's own reference checks would fail for every model. The runner takes an explicit `--setup repo=command` and runs it before OpenCode; auto-detecting package managers was rejected as guesswork that varies per codebase. The user's current model is not special-cased: they pass it as another `--model`, so it is measured under identical conditions instead of being compared against live runs that had a different, possibly dirty, environment.

7. **Separate `replay_runs.jsonl`.** Runner-level facts (timeouts, setup failures, capture missing) cannot live in `tasks.jsonl` because no task may exist. Heuristics and ranking join the two files on `replay.run_id`. This keeps `tasks.jsonl` plugin-written only.

8. **Process-tree termination.** On Windows, start OpenCode with `CREATE_NEW_PROCESS_GROUP` and kill the tree with `taskkill /T /F /PID`; on POSIX, start a new session (`start_new_session=True`) and `os.killpg`. Avoids adding `psutil`.

9. **Plugin flush.** The plugin already flushes on process exit for `opencode run`. The runner waits briefly (up to 5 s, polling) for the linked record to appear before declaring `capture_missing`.

## Risks / Trade-offs

- [OpenCode v2 `run` flags or stdin behaviour differ from assumptions] → Task 1.1 verifies against the installed CLI first; the invocation is isolated in one function.
- [User forgets `--setup` and reference checks fail on missing dependencies] → `--dry-run` warns when a case has reference checks but its repo has no setup command; failures penalise every model equally.
- [Local model runs are slow, so a full matrix can take hours] → Resumability, `--case-id` filters and `--dry-run` to preview the count.
- [Worktree left behind after a hard crash] → `git worktree prune` at runner start and a `bencher replay --cleanup` helper.
- [Reference checks execute arbitrary captured commands] → Only commands from the user's own captured data; shown in dry run; never run in the source repo.

## Migration Plan

Additive only. Existing `tasks.jsonl` records stay valid (no `replay` field). Rollback is removing the command; `replay_runs.jsonl` is ignored by older versions.

## Open Questions

- Default `--timeout` (1800 s) may need tuning once real local-model timings exist; it is a CLI flag, so this does not affect specs.
