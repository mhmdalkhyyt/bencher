# Design

## Context

- The tracker (`plugin/src/tracker.ts`) starts a task on every user prompt it sees (from `chat.message` or `message.updated`).
- OpenCode v2's documented server-plugin API registers commands with `ctx.command.transform(editor => editor.add({ name, description, execute }))`. `execute` receives `{ sessionID, prompt, delivery }`. `ctx.session.synthetic({ sessionID, text })` adds a message to the session without calling the model, and `ctx.session.prompt(...)` submits a prompt.

## Decisions

1. **Gate in the tracker, not in the hooks.** `SessionTaskTracker` keeps a `recordingSessions` set. `startTask` returns early unless the tracker is in auto-record mode or the session is in the set. All capture paths go through `startTask`, so one check covers them, and it is unit-testable without OpenCode.
2. **Auto-record for replays.** `autoRecord` resolves from the plugin option, then `BENCHER_AUTO_RECORD=1`, then defaults to `true` when the run kind is `benchmark_replay` and `false` otherwise. The replay runner already sets `BENCHER_RUN_KIND`, so it needs no change.
3. **One parser for both paths.** `parseRecCommand(text)` returns `start` (with optional task text), `stop` or `status`. It accepts both the raw argument string (`"stop"`) and the full text (`"/b-rec stop"`). The registered command and the fallback text detection both call `tracker.handleRecCommand(sessionID, text)`, which returns the confirmation text and any task text to submit.
4. **Registration is guarded.** `createBencherHooks` calls `ctx.command.transform` only when it exists, inside `try/catch`, so older or different hosts keep working (fail-open). Confirmation uses `ctx.session.synthetic` when available, and is otherwise skipped silently.
5. **`/b-rec <task text>` submits through `ctx.session.prompt`.** Recording is switched on first, so the prompt that follows is captured like any other. If `ctx.session.prompt` is missing, the confirmation tells the user to send the task as a normal message.
6. **Stop does not cut a task.** `/b-rec stop` only removes the session from the set. An in-progress task still finalizes on idle, error or exit, so no half record is lost.

## Risks / Trade-offs

- [The plugin's existing hooks (`chat.message`, the `event` hook, `tool.execute.*`) don't match the documented v2 server-plugin API, which uses `ctx.session.hook("prompt")`, `ctx.event.subscribe({ types })` as an async iterable, and `ctx.tool.hook("execute.before"/"execute.after")`] → This change only adds the command. Porting the hooks is a separate change, and it must be checked against the installed `@opencode/plugin` types (AGENTS.md already requires that).
- [The exact `ctx.session.prompt` input shape is not fully documented] → Isolated in one call inside `try/catch`. Verify against installed types before release.
- [User forgets `/b-rec` and loses a task] → `/b-rec status` exists, and the start confirmation names the session.
