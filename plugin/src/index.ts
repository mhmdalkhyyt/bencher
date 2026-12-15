import { SessionTaskTracker } from "./tracker.ts";
import type {
  BencherPluginOptions,
  OpenCodeEvent,
  OpenCodePluginContext,
  ToolAfterInput,
  ToolAfterOutput,
  ToolBeforeInput,
} from "./types.ts";

export { SessionTaskTracker, computeCaseId, computePromptSha256 } from "./tracker.ts";
export { computeInitialVerdict } from "./heuristics.ts";
export { defaultGitProbe, probeGitEnd, probeGitStart } from "./git_probe.ts";
export { appendTaskRecordSafe, resolveDataDir } from "./jsonl_writer.ts";
export { classifyCommand, extractShellCommand, isEditTool, isShellTool } from "./test_detector.ts";
export type * from "./types.ts";

export interface BencherPluginHooks {
  event: (args: { event: OpenCodeEvent }) => Promise<void>;
  "chat.message": (input: Record<string, unknown>, output?: Record<string, unknown>) => Promise<void>;
  "tool.execute.before": (input: ToolBeforeInput, output?: Record<string, unknown>) => Promise<void>;
  "tool.execute.after": (input: ToolAfterInput, output?: ToolAfterOutput) => Promise<void>;
  tool: {
    hooks: {
      "execute.before": (input: ToolBeforeInput, output?: Record<string, unknown>) => Promise<void>;
      "execute.after": (input: ToolAfterInput, output?: ToolAfterOutput) => Promise<void>;
    };
  };
}

export interface BencherPluginDefinition {
  id: string;
  setup: (ctx: OpenCodePluginContext) => Promise<BencherPluginHooks>;
}

export function createBencherHooks(
  ctx: OpenCodePluginContext,
  options?: BencherPluginOptions,
): BencherPluginHooks {
  const mergedOptions: BencherPluginOptions = {
    ...ctx.options,
    ...options,
  };
  const cwd = ctx.worktree || ctx.directory || mergedOptions.workingDir || process.cwd();
  const tracker = new SessionTaskTracker({ cwd, options: mergedOptions });

  // Flush any in-flight task cleanly if the OpenCode CLI exits before session.idle.
  const flushOnExit = () => {
    tracker.flushAll("aborted");
  };
  process.once("beforeExit", flushOnExit);
  process.once("SIGINT", flushOnExit);
  process.once("SIGTERM", flushOnExit);

  const onEvent = async ({ event }: { event: OpenCodeEvent }): Promise<void> => {
    tracker.handleEvent(event);
  };

  if (ctx.event?.subscribe) {
    ctx.event.subscribe(onEvent);
  }

  const beforeTool = async (input: ToolBeforeInput): Promise<void> => {
    tracker.handleToolBefore(input);
  };

  const afterTool = async (input: ToolAfterInput, output?: ToolAfterOutput): Promise<void> => {
    tracker.handleToolAfter(input, output);
  };

  return {
    event: onEvent,
    "chat.message": async (input, output) => {
      tracker.handleChatMessage(input, output);
    },
    "tool.execute.before": beforeTool,
    "tool.execute.after": afterTool,
    tool: {
      hooks: {
        "execute.before": beforeTool,
        "execute.after": afterTool,
      },
    },
  };
}

/**
 * OpenCode v2 plugin definition.
 * Compatible with OpenCode v2's `{ id, setup(ctx) }` plugin contract (`@opencode/plugin`)
 * for both interactive `opencode` CLI sessions and single-shot `opencode run` commands.
 */
export const BencherPlugin: BencherPluginDefinition = {
  id: "bencher",
  setup: async (ctx: OpenCodePluginContext): Promise<BencherPluginHooks> => {
    return createBencherHooks(ctx);
  },
};

export default BencherPlugin;
