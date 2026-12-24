# Tasks

## 1. Tracker gating

- [x] 1.1 Add `recordingSessions`, `autoRecord` (option, `BENCHER_AUTO_RECORD`, replay default), `startRecording` / `stopRecording` / `isRecording` and gate `startTask`; verify with `node --experimental-strip-types --test plugin/tests/tracker.test.ts`.
- [x] 1.2 Add `parseRecCommand`, `handleRecCommand` and fallback detection of `/b-rec` typed as a prompt (never recorded itself; `/b-rec <task>` records the task text); verify with tracker tests for per-session recording, stop-keeps-in-progress and parsing.

## 2. Command registration

- [x] 2.1 Register `/b-rec` via `ctx.command.transform` when available (fail-open), confirm with `ctx.session.synthetic`, and submit task text with `ctx.session.prompt`; verify with the `BencherPlugin.setup` test using a fake command editor.
- [ ] 2.2 Verify `ctx.command.transform`, `ctx.session.synthetic` and `ctx.session.prompt` shapes against the installed `@opencode/plugin` types and try `/b-rec` in a real OpenCode session on Windows.

## 3. Verification and docs

- [x] 3.1 Enable `autoRecord` in existing capture tests and the schema parity fixture; run `node --test`, `uv run pytest`, and `tsc --noEmit` (with `@types/node`); all pass.
- [x] 3.2 Document `/b-rec` and auto-record in README.md.
