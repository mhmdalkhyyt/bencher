/** Task records written by this plugin. Readers accept every earlier version too. */
export type SchemaVersion = "1.0" | "1.1";
export const TASK_SCHEMA_VERSION = "1.1";
export type TaskSource = "opencode-v2" | "manual" | "replay";
export type RunKind = "live" | "benchmark_replay";
export type SessionStatus = "idle" | "error" | "aborted";
export type CheckKind = "test" | "lint" | "typecheck" | "build" | "other";
export type Verdict = "completed" | "likely_completed" | "partial" | "failed" | "no_op";

export interface RepoContext {
  name: string;
  root: string | null;
  remote_url: string | null;
  branch: string | null;
  base_commit: string | null;
  base_dirty: boolean;
}

export interface ModelInfo {
  provider_id: string | null;
  model_id: string | null;
  agent: string | null;
}

export interface TokenUsage {
  input: number | null;
  output: number | null;
  reasoning: number | null;
  cache_read: number | null;
  tokens_per_sec: number | null;
  /** Provider-reported cost in USD, summed over the task's steps (schema 1.1+). */
  cost_usd?: number | null;
}

/** A secret removed from a text field before the record was written (schema 1.1+). */
export interface Redaction {
  field: string;
  kind: string;
  count: number;
}

export interface GitEndSignals {
  head_commit: string | null;
  commits_created: string[];
  working_tree_dirty: boolean;
  diff_files_count: number;
  diff_insertions: number;
  diff_deletions: number;
  diff_total_lines: number;
  changed_files: string[];
}

export interface CheckRecord {
  kind: CheckKind;
  command: string;
  exit_code: number | null;
  duration_ms: number | null;
  ran_at: string;
  after_last_edit: boolean;
}

export interface TaskRecord {
  schema_version: SchemaVersion;
  task_id: string;
  case_id: string;
  source: TaskSource;
  run_kind: RunKind;
  session_id: string;
  prompt: string;
  prompt_sha256: string;
  repo: RepoContext;
  model: ModelInfo;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  tool_duration_ms: number;
  tokens: TokenUsage | null;
  turns_count: number;
  tool_calls_total: number;
  tool_errors_count: number;
  git_end: GitEndSignals;
  session_status: SessionStatus;
  error_message: string | null;
  last_edit_at: string | null;
  checks: CheckRecord[];
  initial_verdict: Verdict;
  verdict_reasons: string[];
  /** Empty when nothing was removed. Non-empty means the prompt or a command is not verbatim. */
  redactions?: Redaction[];
}

export interface BencherPluginOptions {
  dataDir?: string;
  runKind?: RunKind;
  workingDir?: string;
  debug?: boolean;
  /** Remove secrets from prompts, commands and errors before writing (default true). */
  redact?: boolean;
  /** Record every prompt without /b-rec. Defaults to true only for benchmark_replay runs. */
  autoRecord?: boolean;
}

// ---------------------------------------------------------------------------------------------
// Minimal structural mirrors of the OpenCode v2 server-plugin API (`@opencode/plugin` 2.6.x).
// Only the fields bencher reads are declared, so the plugin needs no runtime dependency on
// `@opencode/plugin` and keeps working if the host adds fields.
// ---------------------------------------------------------------------------------------------

export interface Registration {
  dispose: () => Promise<void>;
}

/** `ctx.session.hook("prompt", ...)` input (SessionPrompt). Runs once per admitted user prompt. */
export interface PromptHookInput {
  readonly sessionID: string;
  readonly messageID?: string;
  prompt: { text: string; [key: string]: unknown };
}

export interface ModelRef {
  readonly id?: string;
  readonly providerID?: string;
  readonly variant?: string;
}

/** Bus events from `ctx.event.subscribe(...)`. All carry their payload under `data`. */
export type OpenCodeEvent =
  | {
      type: "session.step.started";
      data: { sessionID: string; assistantMessageID?: string; agent?: string; model?: ModelRef };
    }
  | {
      type: "session.step.ended";
      data: {
        sessionID: string;
        assistantMessageID?: string;
        cost?: number;
        tokens?: {
          input?: number;
          output?: number;
          reasoning?: number;
          cache?: { read?: number; write?: number };
        };
      };
    }
  | { type: "session.idle"; data: { sessionID: string } }
  | { type: "session.execution.succeeded"; data: { sessionID: string } }
  | {
      type: "session.execution.failed";
      data: { sessionID: string; error?: { type?: string; message?: string } };
    }
  | { type: "session.execution.interrupted"; data: { sessionID: string; reason?: string } };

export type OpenCodeEventType = OpenCodeEvent["type"];

/** `ctx.tool.hook("execute.before", ...)` input. */
export interface ToolBeforeInput {
  readonly tool: string;
  readonly sessionID: string;
  readonly id: string;
  readonly messageID?: string;
  readonly agent?: string;
  readonly input: unknown;
}

/** Tool result. The `shell` tool reports `output.exitCode` (null while running or on a signal). */
export interface ToolResult {
  readonly output?: unknown;
  readonly content?: unknown;
  readonly metadata?: Record<string, unknown>;
}

/** `ctx.tool.hook("execute.after", ...)` input. */
export type ToolAfterInput = {
  readonly tool: string;
  readonly sessionID: string;
  readonly id: string;
  readonly messageID?: string;
  readonly agent?: string;
  readonly input: unknown;
} & (
  | { readonly status: "completed"; readonly result: ToolResult }
  | { readonly status: "error"; readonly error: { message?: string } }
);

export interface CommandPromptInput {
  text: string;
  [key: string]: unknown;
}

export interface CommandInvocation {
  readonly sessionID: string;
  readonly prompt: CommandPromptInput;
  readonly delivery: "steer" | "queue";
}

export interface CommandDefinition {
  readonly name: string;
  readonly description?: string;
  readonly execute: (input: CommandInvocation) => Promise<void>;
}

export interface CommandEditor {
  add(definition: CommandDefinition): void;
}

/** The subset of the OpenCode v2 plugin `Context` that bencher uses. */
export interface OpenCodePluginContext {
  readonly location?: { readonly directory?: string };
  readonly options?: BencherPluginOptions;
  readonly event?: {
    subscribe: (options?: {
      types?: OpenCodeEventType[];
      signal?: AbortSignal;
    }) => AsyncIterable<OpenCodeEvent>;
  };
  readonly session?: {
    hook?: (
      name: "prompt",
      callback: (input: PromptHookInput) => Promise<void> | void,
    ) => Promise<Registration>;
    synthetic?: (input: {
      sessionID: string;
      text: string;
      description?: string;
      resume?: boolean;
    }) => Promise<unknown>;
    prompt?: (input: {
      sessionID: string;
      text: string;
      delivery?: "steer" | "queue";
      [key: string]: unknown;
    }) => Promise<unknown>;
  };
  readonly tool?: {
    hook?: {
      (
        name: "execute.before",
        callback: (input: ToolBeforeInput) => Promise<void> | void,
      ): Promise<Registration>;
      (
        name: "execute.after",
        callback: (input: ToolAfterInput) => Promise<void> | void,
      ): Promise<Registration>;
    };
  };
  readonly command?: {
    transform?: (callback: (editor: CommandEditor) => void) => Promise<Registration>;
  };
}
