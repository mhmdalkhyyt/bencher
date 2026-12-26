# Tasks

- [x] 1.1 Port hooks to the OpenCode v2 server-plugin API; verify with plugin tests and a type check against `@opencode/plugin` 2.6.7.
- [x] 1.2 Run OpenCode 2.6.7 with a local mock model: confirm capture, `/b-rec` via `session.command`, `/b-rec <task>`, `/b-rec stop`, and plugin options from a directory `plugins` entry.
- [x] 2.1 Add `redact.ts` and redact prompt, commands and error message; verify with unit tests and a live run.
- [x] 2.2 Add `redactions`, `tokens.cost_usd` and `schema_version` 1.1 to the JSON Schema, TS types and Python models; verify with the parity test and a mixed-version load test.
- [x] 3.1 Document in README and AGENTS.md.
- [ ] 3.2 Run a real session on Windows with a real provider and check cost and redaction in the saved line.
