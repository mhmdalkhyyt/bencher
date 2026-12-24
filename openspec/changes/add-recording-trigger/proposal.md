# Proposal

## Why

The plugin records every prompt from the moment OpenCode starts. MK wants capture to be opt-in: nothing is recorded until they run `/b-rec` in the OpenCode session. That keeps quick questions, experiments and private work out of the dataset, so it only holds the tasks MK chose to benchmark.

## What Changes

- **Recording is off by default** in interactive sessions. The tracker ignores prompts in a session until recording is turned on for it.
- **New `/b-rec` slash command**, registered by the plugin:
  - `/b-rec` turns recording on for the current session. Every later prompt in that session becomes a task.
  - `/b-rec <task text>` turns recording on and submits `<task text>` as the first recorded prompt.
  - `/b-rec stop` turns recording off for the session. A task already in progress still finishes and is written.
  - `/b-rec status` reports whether the session is recording.
  Each form confirms with a short message in the session that does not call the model.
- **Replays still record automatically.** When `BENCHER_RUN_KIND=benchmark_replay` is set, or the plugin option `autoRecord: true` (or `BENCHER_AUTO_RECORD=1`) is given, every prompt is recorded without `/b-rec`, so `opencode run` replays need no extra step.
- **Fallback detection.** If a user prompt's text starts with `/b-rec` (for example, an OpenCode build that passes the command text through instead of running the registered command), the tracker handles it as the command and does not record that prompt.

## Capabilities

### Modified Capabilities
- `task-capture`: capture starts only after `/b-rec` in interactive sessions; replays and `autoRecord` keep recording automatically.

## Non-goals

- Remembering the recording state across OpenCode restarts. Recording is per session and in memory.
- A global on/off switch for all sessions at once.
- Retroactively recording prompts sent before `/b-rec`.
- Porting the rest of the plugin's hooks to the documented OpenCode v2 server-plugin API. That is a separate change (see design, Risks).

## Impact

- `plugin/src/tracker.ts`, `plugin/src/index.ts`, `plugin/src/types.ts`; plugin tests.
- `tests/test_schema_parity.py` enables `autoRecord` for its fixture session.
- No change to the `TaskRecord` schema or Python models.
- README: how to start recording.
