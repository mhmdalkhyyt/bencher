# AGENTS.md

Guidance for coding agents working in the `bencher` repository.

## Project Purpose

`bencher` is an automated data-gathering and benchmarking service that records real coding tasks from your `opencode` CLI sessions into a **reproducible benchmark dataset** so you can evaluate how new local LLMs adapt to your usage and identify the best-performing model (highest completion rate with minimal code changes and lowest execution time).

- **Primary focus**: reliable, low-friction capture of each task's **reproducible input** (full user prompt + repo + `base_commit` SHA + clean/dirty baseline) and **performance & outcome signals** (model/provider, wall-clock & tool execution time, token/throughput stats, git diff footprint, test/build checks, and post-session commits/PR merges).
- **Benchmarking & ranking**: export clean benchmark cases (`prompt` + `base_commit`) for replaying against new local LLMs, and rank/fetch the best model on finished features by completion rate, minimal code churn, and execution speed.
- **Secondary / later**: presentation layers (HTML table and Jupyter notebook analysis).
- **Primary target**: an **OpenCode v2 CLI** plugin (using OpenCode v2's core/server plugin API so it works across both interactive `opencode` CLI sessions and non-interactive `opencode run` invocations) paired with a **Python** schema, heuristic evaluator, model ranker, and analytics package.

## Planned Architecture

Because OpenCode v2 plugins run inside the local OpenCode CLI engine as TypeScript/JavaScript modules (`@opencode/plugin`) while data evaluation and downstream analysis use Python (`pandas` / Jupyter), the repository is organized into two coordinated layers sharing one schema contract:

```text
bencher/
├── AGENTS.md                   # This file
├── README.md                   # Project overview & setup
├── pyproject.toml              # Python package & CLI config (uv)
├── openspec/                   # OpenSpec spec-driven workflow (config, living specs, changes)
├── .agents/skills/             # Project-scoped OpenSpec workflow skills (OpenCode & Antigravity)
├── schema/                     # Shared JSON Schema contracts (source of truth)
├── plugin/                     # OpenCode v2 CLI plugin (TypeScript, @opencode/plugin)
├── src/bencher/                # Python package: models, JSONL I/O, heuristics, ranking, dataset, enricher, verification, CLI
├── tests/                      # Python + cross-language schema parity test suite (pytest)
└── data/                       # Local append-only .jsonl output (gitignored by default)
```

## OpenSpec Workflow (`openspec/`)

This repository uses **OpenSpec** (`@fission-ai/openspec`, schema: `spec-driven`) for spec-driven feature development:

- `openspec/specs/` holds the living source-of-truth requirements per capability (`task-capture`, `completion-heuristics`, `model-benchmarking`).
- `openspec/changes/<change-name>/` holds active proposals (`proposal.md`, delta `specs/`, `design.md`, `tasks.md`) before implementation.
- `openspec/config.yaml` stores lasting project constraints and artifact rules consumed by OpenSpec skills.
- Use OpenSpec's cycle for new features: `/openspec-explore` (optional) -> `/openspec-propose` -> review & refine specs -> `/openspec-apply-change` -> `/openspec-archive-change`.
- Validate specs with `npx @fission-ai/openspec validate --specs` (or `openspec validate --specs` if installed globally).

## Core Design Invariants

1. **Append-only JSONL storage**
   - Raw task records are written as one JSON object per line in `.jsonl` files under `data/` (or a user-configured path).
   - Never mutate raw JSONL records in place. Delayed signals (such as post-session commits, CI results, or PR merges) and re-scored verdicts must be written as separate append-only enrichment/evaluation records or materialized into derived views.
2. **Automated heuristics only**
   - Task completion verdicts are computed solely from observable, automated signals (session error/idle state, git diffs and commits, detected test/build command exit codes, and optional PR/CI status).
   - Always store the **raw observable signals** alongside any computed verdict so heuristic rules can be refined and re-run retroactively over historical records.
   - Every verdict carries an `evidence_grade` (`strong` hidden tests from the accepted commit, `medium` post-edit checks, `weak` git signals only, `none`). Never let a weaker signal override a stronger one.
   - Commands that need a checkout (hidden-test mining, replays) run in a temporary detached git worktree, never in the user's source repository.
3. **Reproducible benchmark inputs & efficiency metrics**
   - Always capture the verbatim user `prompt` (plus deterministic `case_id` / `prompt_sha256`), `repo_name`/`repo_remote_url`, and exact `base_commit` SHA (with `base_dirty` flag) at task start so tasks can be replayed later on new local LLMs.
   - Always record model identity (`model_id`, `provider_id`), execution timing (`duration_ms`, `tool_duration_ms`, token throughput when available), and code-change footprint (`diff_files_count`, `diff_insertions`, `diff_deletions`, `diff_total_lines`, `changed_files`) so models can be ranked by completion, minimal code changes, and speed.
4. **Fail-open plugin behavior**
   - The OpenCode v2 plugin must never crash, hang, or block an active OpenCode session. Catch and log internal collector errors quietly and avoid slow synchronous work on hot tool-execution hooks.
5. **Single schema contract**
   - Every record must carry a `schema_version` field. Format changes are additive and bump the version (task records are at `1.1`); readers must keep accepting every older version, and report a newer one instead of failing the whole file.
   - The plugin removes secrets from prompts, check commands and error messages before writing, and lists them in `redactions`; a non-empty list means the text is not verbatim.
   - Any change to record fields must update the JSON Schema in `schema/`, the TypeScript types in `plugin/`, and the Python models in `src/bencher/` together, verified by cross-language fixture tests.
6. **Keep local data out of git**
   - `data/` is gitignored by default. Never commit real session transcripts, local task logs, or secrets.

## OpenCode v2 CLI Plugin Guidelines (`plugin/`)

- Target **OpenCode v2** (`@opencode/plugin`, `Plugin.define(...)`) configured via `"plugins"` in `~/.config/opencode/opencode.json` (global CLI use across repos) or project `opencode.json` / `opencode.jsonc` — do not use legacy v1 `@opencode-ai/plugin` APIs.
- Support both interactive `opencode` CLI sessions (multi-turn `session.idle` boundaries) and single-shot `opencode run` commands (flush JSONL reliably before CLI exit).
- Support a configurable output path (plugin option `dataDir` or `BENCHER_DATA_DIR`, defaulting to a single central location such as `~/.bencher/data` for global CLI use rather than scattering `data/` directories into every target repo).
- Always verify hook and event payload shapes against the installed `@opencode/plugin` type definitions rather than guessing. The plugin is checked against `@opencode/plugin` 2.6.7: `setup(ctx)` returns a cleanup; prompts come from `ctx.session.hook("prompt")`, model/turns/tokens/cost from `session.step.*` events, task end from `session.execution.succeeded` / `session.idle`, tool calls from `ctx.tool.hook("execute.before"|"execute.after")` (the `shell` tool reports `output.exitCode`).
- OpenCode v2 skips `plugins` entries that point at a single file; configure the `plugin/` directory (its `package.json` points at `src/index.ts`).
- Keep the plugin self-contained for raw capture: append raw session/task records directly to JSONL from the plugin so data capture never depends on a Python subprocess being available at hook time.

## Python Guidelines (`src/bencher/`)

- Use `uv` for environment and dependency management once `pyproject.toml` is initialized.
- Keep dependencies minimal in v1 (prefer stdlib + Pydantic for validation; defer `pandas` / `jupyter` to an optional analysis extra).
- Write pure, deterministic functions for heuristic evaluation so every verdict can be unit-tested with synthetic records.

## Verification Expectations

- Run Python tests (`uv run pytest`) and linter (`uv run ruff check src tests`) when modifying `src/bencher/` or `schema/`.
- Run TypeScript plugin tests (`node --experimental-strip-types --test plugin/tests/tracker.test.ts` or `npm test` in `plugin/`) and typechecking (`tsc --noEmit` when TypeScript is installed) when modifying `plugin/` or `schema/`.
- Run `tests/test_schema_parity.py` to confirm TypeScript plugin JSONL output matches both `schema/task_record.schema.json` and Python's `TaskRecord` model.
- Update this `AGENTS.md` and `README.md` whenever directory structure, commands, or storage formats change.
