import { REC_COMMAND, SessionTaskTracker } from "./tracker.ts";
import type {
  BencherPluginOptions,
  OpenCodeEventType,
  OpenCodePluginContext,
  Registration,
} from "./types.ts";

export {
  REC_COMMAND,
  SessionTaskTracker,
  computeCaseId,
  computePromptSha256,
  isRecCommandText,
  parseRecCommand,
} from "./tracker.ts";
export { computeInitialVerdict } from "./heuristics.ts";
export { defaultGitProbe, probeGitEnd, probeGitStart } from "./git_probe.ts";
export { appendTaskRecordSafe, resolveDataDir } from "./jsonl_writer.ts";
export { classifyCommand, extractShellCommand, isEditTool, isShellTool } from "./test_detector.ts";
export type * from "./types.ts";

/** Events bencher listens to. Everything else is filtered out by the host. */
export const SUBSCRIBED_EVENTS: OpenCodeEventType[] = [
  "session.step.started",
  "session.step.ended",
  "session.idle",
  "session.execution.succeeded",
  "session.execution.failed",
  "session.execution.interrupted",
];

export type Cleanup = () => Promise<void>;

export interface BencherPluginDefinition {
  readonly id: string;
  readonly setup: (ctx: OpenCodePluginContext) => Promise<Cleanup>;
}

/**
 * Wire the tracker into an OpenCode v2 plugin context. Every registration is optional and
 * guarded, so a host that lacks one domain still records what it can (fail-open).
 * Returns a cleanup that disposes registrations, stops the event loop and flushes tasks.
 */
export async function setupBencher(
  ctx: OpenCodePluginContext,
  options?: BencherPluginOptions,
): Promise<Cleanup> {
  const mergedOptions: BencherPluginOptions = { ...ctx.options, ...options };
  const debug = Boolean(mergedOptions.debug);
  const cwd = mergedOptions.workingDir || ctx.location?.directory || process.cwd();
  const tracker = new SessionTaskTracker({ cwd, options: mergedOptions });
  const registrations: Registration[] = [];
  const abort = new AbortController();

  const guard = async (label: string, register: () => Promise<Registration> | undefined) => {
    try {
      const registration = await register();
      if (registration) registrations.push(registration);
    } catch (err) {
      if (debug) console.error(`[bencher] ${label} registration failed:`, err);
    }
  };

  await guard("prompt hook", () =>
    ctx.session?.hook?.("prompt", (input) => tracker.handlePrompt(input)),
  );
  await guard("tool before hook", () =>
    ctx.tool?.hook?.("execute.before", (input) => tracker.handleToolBefore(input)),
  );
  await guard("tool after hook", () =>
    ctx.tool?.hook?.("execute.after", (input) => tracker.handleToolAfter(input)),
  );
  await guard("/b-rec command", () => registerRecCommand(ctx, tracker, debug));

  const subscribe = ctx.event?.subscribe;
  const eventLoop =
    typeof subscribe === "function"
      ? (async () => {
          try {
            for await (const event of subscribe.call(ctx.event, {
              types: SUBSCRIBED_EVENTS,
              signal: abort.signal,
            })) {
              tracker.handleEvent(event);
            }
          } catch (err) {
            if (debug && !abort.signal.aborted) console.error("[bencher] event loop error:", err);
          }
        })()
      : Promise.resolve();

  // `opencode run` can exit before the session reports idle: save what is in flight.
  const flushOnExit = () => {
    tracker.flushAll("aborted");
  };
  process.once("beforeExit", flushOnExit);

  return async () => {
    abort.abort();
    process.off("beforeExit", flushOnExit);
    await Promise.allSettled(registrations.map((r) => r.dispose()));
    await Promise.race([eventLoop, new Promise((resolve) => setTimeout(resolve, 1000))]);
    tracker.flushAll("aborted");
  };
}

/**
 * Register `/b-rec` with the command transform. Without `ctx.command.transform`, recording
 * can still be started by typing `/b-rec` as a message (the tracker's fallback detection).
 */
export function registerRecCommand(
  ctx: OpenCodePluginContext,
  tracker: SessionTaskTracker,
  debug = false,
): Promise<Registration> | undefined {
  const transform = ctx.command?.transform;
  if (typeof transform !== "function") return undefined;
  return transform.call(ctx.command, (editor) => {
    editor.add({
      name: REC_COMMAND,
      description: "bencher: record tasks in this session (/b-rec, /b-rec stop, /b-rec status)",
      execute: async ({ sessionID, prompt, delivery }) => {
        try {
          const result = tracker.handleRecCommand(sessionID, prompt?.text ?? "");
          let message = result.message;
          if (result.taskText) {
            if (typeof ctx.session?.prompt === "function") {
              await ctx.session.prompt({ ...prompt, sessionID, text: result.taskText, delivery });
            } else {
              message += " Send the task as a normal message to record it.";
            }
          }
          if (typeof ctx.session?.synthetic === "function") {
            // resume: false so the note never wakes the model.
            await ctx.session.synthetic({ sessionID, text: message, resume: false });
          }
        } catch (err) {
          if (debug) console.error("[bencher] /b-rec error:", err);
        }
      },
    });
  });
}

/**
 * OpenCode v2 server plugin (`Plugin.define({ id, setup })` shape from `@opencode/plugin`).
 * Works for interactive `opencode` sessions and one-shot `opencode run` commands.
 */
export const BencherPlugin: BencherPluginDefinition = {
  id: "bencher",
  setup: (ctx) => setupBencher(ctx),
};

export default BencherPlugin;
