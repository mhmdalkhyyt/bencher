export type SchemaVersion = "1.0";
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
}

export interface BencherPluginOptions {
  dataDir?: string;
  runKind?: RunKind;
  workingDir?: string;
  debug?: boolean;
  /** Record every prompt without /b-rec. Defaults to true only for benchmark_replay runs. */
  autoRecord?: boolean;
}

export interface OpenCodeEvent {
  type: string;
  properties?: Record<string, unknown>;
  payload?: Record<string, unknown>;
}

export interface ToolBeforeInput {
  tool: string;
  sessionID?: string;
  sessionId?: string;
  callID?: string;
  callId?: string;
  args?: Record<string, unknown>;
}

export interface ToolAfterInput {
  tool: string;
  sessionID?: string;
  sessionId?: string;
  callID?: string;
  callId?: string;
  args?: Record<string, unknown>;
  exitCode?: number;
  error?: unknown;
}

export interface ToolAfterOutput {
  title?: string;
  output?: string;
  metadata?: Record<string, unknown>;
  exitCode?: number;
  error?: unknown;
}

export interface OpenCodePluginContext {
  directory?: string;
  worktree?: string;
  options?: BencherPluginOptions;
  event?: {
    subscribe?: (handler: (args: { event: OpenCodeEvent }) => Promise<void> | void) => void;
  };
  command?: {
    transform?: (fn: (editor: CommandEditor) => void) => Promise<void> | void;
  };
  session?: {
    synthetic?: (input: { sessionID: string; text: string }) => Promise<unknown> | unknown;
    prompt?: (input: {
      sessionID: string;
      prompt: CommandPromptInput;
      delivery?: "steer" | "queue";
    }) => Promise<unknown> | unknown;
  };
}

export interface CommandPromptInput {
  text?: string;
  [key: string]: unknown;
}

export interface CommandInvocation {
  sessionID: string;
  prompt?: CommandPromptInput;
  delivery?: "steer" | "queue";
}

export interface CommandDefinition {
  name: string;
  description?: string;
  execute: (input: CommandInvocation) => Promise<void>;
}

export interface CommandEditor {
  add: (definition: CommandDefinition) => void;
}
