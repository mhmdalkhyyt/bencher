# bencher

An automated benchmarking dataset collector and model evaluator for **OpenCode v2 CLI**.

## Goal

Turn your real `opencode` CLI coding sessions into a **reproducible benchmark dataset** (capturing the verbatim **user prompt**, exact **`base_commit` SHA**, repo state, execution time, code-change footprint, token/tool metrics, and automated completion checks) so you can replay your own tasks against new local LLMs and fetch the **best model** (highest completion rate with minimal code changes and lowest execution time).

## Architecture

- **`openspec/`**: Living capability specs (`openspec/specs/`), active change proposals (`openspec/changes/`), and workflow rules (`openspec/config.yaml`) using [OpenSpec](https://github.com/Fission-AI/OpenSpec) (`@fission-ai/openspec`, configured for OpenCode & Antigravity).
- **`schema/`**: Canonical JSON Schema contracts (`task_record.schema.json`, `enrichment.schema.json`).
- **`plugin/`**: OpenCode v2 CLI plugin (TypeScript) that hooks `chat.message`, `message.updated`, `tool.execute.before/after`, `session.idle`, `session.error`, and CLI exit to fail-open append immutable records to `tasks.jsonl`.
- **`src/bencher/`**: Python package (`uv` + Pydantic) providing JSONL validation, deterministic automated completion heuristics, post-hoc git enrichment, benchmark dataset export, and model ranking (`bencher best` / `bencher leaderboard`).
- **Views (later)**: HTML table and Jupyter notebook analysis over the same `.jsonl` files.

## Connecting the OpenCode v2 CLI Plugin

Add the plugin **directory** to your global `~/.config/opencode/opencode.json` (or a project's `opencode.json`). OpenCode v2 skips a `plugins` entry that points at a single file, so point it at the `plugin` folder:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": [
    {
      "package": "h:/Projects/bencher/plugin",
      "options": {
        "dataDir": "~/.bencher/data"
      }
    }
  ]
}
```

Checked with OpenCode 2.6.7: the plugin loads from that folder, its `options` reach the plugin, and prompts, model, tokens, tool calls and test commands are recorded.

You can also set `BENCHER_DATA_DIR` (defaults to `~/.bencher/data`) and `BENCHER_RUN_KIND=benchmark_replay` when replaying exported benchmark cases with `opencode run`.

### What a recording holds

Each finished task becomes one line in `tasks.jsonl`. It holds the prompt, the repo, the starting commit, and the model and agent. It also holds the timing, the token counts and cost, the number of turns and tool calls, the code changes (files and lines), any commits, and every test, lint, typecheck or build command with its exit code. `bencher enrich` later adds whether you kept the change: lines that survive on the default branch, and reverts.

**Secrets are removed before anything is written.** This covers API keys (OpenAI, Anthropic, GitHub, AWS, Google, Slack, Stripe), private keys, bearer tokens and JWTs, passwords in URLs, and `KEY=value` style secrets. Each one is replaced with `[REDACTED:<kind>]`, and the record lists what was removed in `redactions`. A record with a non-empty `redactions` list doesn't hold your prompt verbatim, so a replay of it isn't byte-identical. Set the plugin option `"redact": false` to turn this off.

**Records are versioned.** Every line carries `schema_version`, which is currently `1.1` (`1.1` added `tokens.cost_usd` and `redactions`). The Python tools read every older version. A line from a newer bencher is reported by `bencher validate` with a hint to upgrade, and the rest of the file still loads.

### Start recording with `/b-rec`

Nothing is recorded until you ask for it. In an OpenCode session:

| Command | Effect |
|---|---|
| `/b-rec` | Record every following prompt in this session |
| `/b-rec <task>` | Start recording and send `<task>` as the first recorded prompt |
| `/b-rec stop` | Stop recording (a task in progress is still saved) |
| `/b-rec status` | Show whether this session is recording |

Replays (`BENCHER_RUN_KIND=benchmark_replay`) record automatically. To record everything without `/b-rec`, set the plugin option `"autoRecord": true` or `BENCHER_AUTO_RECORD=1`.

## Python CLI

```bash
uv sync --extra dev

# Validate append-only JSONL records
uv run bencher validate

# Show task & verdict summary
uv run bencher stats

# Fetch the single best model (completion + minimal code diff + fastest time)
uv run bencher best
uv run bencher leaderboard --shared-only

# Export clean, deduplicated (prompt + base_commit) benchmark cases for local LLM replay
uv run bencher dataset export --out data/benchmark_cases.jsonl

# Append post-session git enrichment (later commits, branch merges, and for live tasks
# at least 7 days old: how many committed lines survive on the default branch, and reverts)
uv run bencher enrich --survival-days 7

# Warn about cases that can't be strongly graded: not committed, no tests, or not pushed
uv run bencher case check --cases data/benchmark_cases.jsonl

# Mine hidden tests from each case's accepted commit: they must fail at base_commit and
# pass at the accepted commit on every run. Results go to hidden_tests.jsonl.
uv run bencher dataset mine-tests --cases data/benchmark_cases.jsonl \
  --test-cmd "myrepo=uv run pytest {files}" --setup "myrepo=uv sync" --runs 3
```

### Evidence grades

Every verdict comes with an `evidence_grade` (shown by `bencher stats`):

| Grade | Evidence |
|---|---|
| `strong` | Hidden tests from your accepted commit ran against the attempt (replays) |
| `medium` | Test/lint/build checks ran after the last edit |
| `weak` | Only git signals: commits, merges, PR state, survival, reverts |
| `none` | Nothing beyond session status and diff size |

`case check` and `mine-tests` only read your repository; tests run in a temporary git worktree that is removed afterwards.

## Spec-Driven Development with OpenSpec

This project is initialized with `@fission-ai/openspec` (`--tools opencode,antigravity --scope project`):

```bash
# Install OpenSpec CLI globally (optional, or invoke with npx @fission-ai/openspec)
npm install -g @fission-ai/openspec

# Validate living specs and active changes
openspec validate --specs
openspec list
```

Inside OpenCode or Antigravity, build new features using the OpenSpec loop:
1. `/openspec-explore` — think through trade-offs and inspect existing code (no edits).
2. `/openspec-propose "<feature idea>"` — generate `proposal.md`, delta `specs/`, `design.md`, and `tasks.md` under `openspec/changes/<name>/`.
3. Review and edit the spec/design until you agree on behavior *before* writing code.
4. `/openspec-apply-change` — implement `tasks.md` step-by-step against the agreed spec.
5. `/openspec-archive-change` — merge delta specs into `openspec/specs/` and archive the completed change.

## Testing

```bash
# Python + cross-language JSON Schema parity tests
uv run pytest -v
uv run ruff check src tests

# TypeScript OpenCode v2 plugin tests
node --experimental-strip-types --test plugin/tests/tracker.test.ts
```
