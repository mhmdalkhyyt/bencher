import crypto from "node:crypto";
import { defaultGitProbe, type GitProbe } from "./git_probe.ts";
import { computeInitialVerdict } from "./heuristics.ts";
import { appendTaskRecordSafe, resolveDataDir } from "./jsonl_writer.ts";
import { redactText } from "./redact.ts";
import { classifyCommand, extractShellCommand, isEditTool, isShellTool } from "./test_detector.ts";
import { TASK_SCHEMA_VERSION } from "./types.ts";
import type {
  BencherPluginOptions,
  CheckKind,
  CheckRecord,
  ModelInfo,
  OpenCodeEvent,
  Redaction,
  PromptHookInput,
  RepoContext,
  RunKind,
  SessionStatus,
  TaskRecord,
  TokenUsage,
  ToolAfterInput,
  ToolBeforeInput,
} from "./types.ts";

export function computePromptSha256(prompt: string): string {
  return crypto.createHash("sha256").update(prompt, "utf8").digest("hex");
}

export function computeCaseId(
  repoName: string,
  remoteUrl: string | null,
  baseCommit: string | null,
  promptSha256: string,
): string {
  const repoKey = (remoteUrl || repoName || "").trim();
  const commitKey = (baseCommit || "").trim();
  const payload = `${repoKey}\n${commitKey}\n${promptSha256}`;
  return crypto.createHash("sha256").update(payload, "utf8").digest("hex").slice(0, 16);
}

export const REC_COMMAND = "b-rec";

export type RecCommand =
  | { action: "start"; taskText: string | null }
  | { action: "stop" }
  | { action: "status" };

/**
 * Parse `/b-rec` arguments. Accepts the bare argument string ("stop") or the full text
 * ("/b-rec stop"). Anything that isn't stop/status/start is task text for a start.
 */
export function parseRecCommand(text: string): RecCommand {
  let rest = text.trim();
  const prefix = new RegExp(`^/?${REC_COMMAND}(?=\\s|$)`, "i");
  rest = rest.replace(prefix, "").trim();
  const word = rest.toLowerCase();
  if (word === "stop" || word === "off") return { action: "stop" };
  if (word === "status") return { action: "status" };
  if (word === "" || word === "start" || word === "on") return { action: "start", taskText: null };
  return { action: "start", taskText: rest };
}

/** True when a user prompt is the /b-rec command typed as plain text. */
export function isRecCommandText(text: string): boolean {
  return new RegExp(`^\\s*/${REC_COMMAND}(?=\\s|$)`, "i").test(text);
}

export interface RecCommandResult {
  recording: boolean;
  message: string;
  /** Task text to submit as a recorded prompt (for `/b-rec <task text>`). */
  taskText: string | null;
}

interface PendingToolCall {
  tool: string;
  startedAtMs: number;
  command: string | null;
}

interface InternalCheck {
  kind: CheckKind;
  command: string;
  exit_code: number | null;
  duration_ms: number | null;
  ran_at: string;
  ranAtMs: number;
}

interface ActiveTask {
  taskId: string;
  sessionId: string;
  cwd: string;
  prompt: string;
  promptMessageId: string | null;
  repo: RepoContext;
  model: ModelInfo;
  startedAtMs: number;
  startedAtIso: string;
  toolDurationMs: number;
  assistantMessageIds: Set<string>;
  tokensByMessage: Map<string, { input: number; output: number; reasoning: number; cacheRead: number }>;
  toolCallsTotal: number;
  toolErrorsCount: number;
  lastEditMs: number | null;
  lastEditIso: string | null;
  pendingTools: Map<string, PendingToolCall>;
  checks: InternalCheck[];
  stepCount: number;
  costUsd: number | null;
}

export interface TrackerDeps {
  cwd: string;
  options?: BencherPluginOptions;
  gitProbe?: GitProbe;
  now?: () => number;
  uuid?: () => string;
  onRecord?: (record: TaskRecord) => void;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** Exit code of a finished shell call, or null while it runs in the background or on a signal. */
function shellExitCode(input: ToolAfterInput): number | null {
  if (input.status !== "completed") return null;
  const output = asRecord(input.result.output);
  const metadata = asRecord(input.result.metadata);
  if (output && typeof output.shellID === "string") return null;
  if (metadata && (metadata.status === "running" || typeof metadata.shellID === "string")) {
    return null;
  }
  const code = output?.exitCode ?? metadata?.exitCode;
  return typeof code === "number" && Number.isFinite(code) ? Math.trunc(code) : null;
}

export class SessionTaskTracker {
  private readonly activeTasks = new Map<string, ActiveTask>();
  private readonly cwd: string;
  private readonly dataDir: string;
  private readonly runKind: RunKind;
  private readonly debug: boolean;
  private readonly gitProbe: GitProbe;
  private readonly now: () => number;
  private readonly uuid: () => string;
  private readonly onRecord: (record: TaskRecord) => void;
  private readonly autoRecord: boolean;
  private readonly redact: boolean;
  private readonly recordingSessions = new Set<string>();
  private readonly handledCommandMessages = new Set<string>();

  constructor(deps: TrackerDeps) {
    this.cwd = deps.options?.workingDir || deps.cwd || process.cwd();
    this.dataDir = resolveDataDir(deps.options?.dataDir);
    const envRunKind = process.env.BENCHER_RUN_KIND;
    this.runKind =
      deps.options?.runKind ??
      (envRunKind === "benchmark_replay" ? "benchmark_replay" : "live");
    this.debug = Boolean(deps.options?.debug || process.env.BENCHER_DEBUG === "1");
    this.redact = deps.options?.redact ?? true;
    const envAuto = process.env.BENCHER_AUTO_RECORD;
    this.autoRecord =
      deps.options?.autoRecord ??
      (envAuto === "1" || envAuto === "true" ? true : this.runKind === "benchmark_replay");
    this.gitProbe = deps.gitProbe ?? defaultGitProbe;
    this.now = deps.now ?? (() => Date.now());
    this.uuid = deps.uuid ?? (() => crypto.randomUUID());
    this.onRecord =
      deps.onRecord ?? ((record) => appendTaskRecordSafe(record, this.dataDir, this.debug));
  }

  getDataDir(): string {
    return this.dataDir;
  }

  isRecording(sessionId: string): boolean {
    return this.autoRecord || this.recordingSessions.has(sessionId);
  }

  startRecording(sessionId: string): void {
    this.recordingSessions.add(sessionId);
  }

  /** Stop recording new tasks. A task already in progress still finishes and is written. */
  stopRecording(sessionId: string): void {
    this.recordingSessions.delete(sessionId);
  }

  handleRecCommand(sessionId: string, text: string): RecCommandResult {
    const cmd = parseRecCommand(text);
    if (cmd.action === "start") {
      this.startRecording(sessionId);
      return {
        recording: true,
        taskText: cmd.taskText,
        message: cmd.taskText
          ? "bencher: recording on. Recording this task."
          : "bencher: recording on. Your next prompts in this session will be recorded. Use /b-rec stop to stop.",
      };
    }
    if (cmd.action === "stop") {
      const inProgress = this.activeTasks.has(sessionId);
      this.stopRecording(sessionId);
      return {
        recording: this.isRecording(sessionId),
        taskText: null,
        message: inProgress
          ? "bencher: recording off. The task in progress will still be saved."
          : "bencher: recording off.",
      };
    }
    const on = this.isRecording(sessionId);
    return {
      recording: on,
      taskText: null,
      message: on
        ? `bencher: recording is on${this.autoRecord ? " (automatic)" : ""}.`
        : "bencher: recording is off. Run /b-rec to start.",
    };
  }

  startTask(
    sessionId: string,
    prompt: string,
    opts?: { messageId?: string | null; model?: Partial<ModelInfo>; cwd?: string },
  ): void {
    if (isRecCommandText(prompt)) {
      // Fallback: the host passed "/b-rec ..." through as a prompt. Handle it, never record it.
      if (opts?.messageId && this.handledCommandMessages.has(opts.messageId)) return;
      if (opts?.messageId) this.handledCommandMessages.add(opts.messageId);
      const result = this.handleRecCommand(sessionId, prompt);
      if (!result.taskText) return;
      prompt = result.taskText;
    }
    const existing = this.activeTasks.get(sessionId);
    if (existing) {
      if (opts?.messageId && existing.promptMessageId === opts.messageId) {
        if (prompt.length > existing.prompt.length) {
          existing.prompt = prompt;
        }
        return;
      }
      // Previous turn did not emit an explicit idle before a new prompt arrived; finalize it cleanly.
      this.finalizeTask(sessionId, "idle", null);
    }

    if (!this.isRecording(sessionId)) return;

    const startedAtMs = this.now();
    const taskCwd = opts?.cwd || this.cwd;
    const repo = this.gitProbe.probeStart(taskCwd);

    this.activeTasks.set(sessionId, {
      taskId: this.uuid(),
      sessionId,
      cwd: taskCwd,
      prompt,
      promptMessageId: opts?.messageId ?? null,
      repo,
      model: {
        provider_id: opts?.model?.provider_id ?? null,
        model_id: opts?.model?.model_id ?? null,
        agent: opts?.model?.agent ?? null,
      },
      startedAtMs,
      startedAtIso: new Date(startedAtMs).toISOString(),
      toolDurationMs: 0,
      assistantMessageIds: new Set<string>(),
      tokensByMessage: new Map(),
      toolCallsTotal: 0,
      toolErrorsCount: 0,
      lastEditMs: null,
      lastEditIso: null,
      pendingTools: new Map(),
      checks: [],
      stepCount: 0,
      costUsd: null,
    });
  }

  /** `ctx.session.hook("prompt")`: a user prompt was admitted to the session. */
  handlePrompt(input: PromptHookInput): void {
    try {
      const text = input.prompt?.text;
      if (typeof text !== "string" || text.trim().length === 0) return;
      this.startTask(input.sessionID, text, { messageId: input.messageID ?? null });
    } catch (err) {
      if (this.debug) console.error("[bencher] prompt hook error:", err);
    }
  }

  /** Bus events from `ctx.event.subscribe`. */
  handleEvent(event: OpenCodeEvent): void {
    try {
      switch (event.type) {
        case "session.step.started": {
          const task = this.activeTasks.get(event.data.sessionID);
          if (!task) return;
          const { assistantMessageID, agent, model } = event.data;
          task.assistantMessageIds.add(assistantMessageID ?? `step-${task.assistantMessageIds.size}`);
          if (model?.providerID) task.model.provider_id = model.providerID;
          if (model?.id) task.model.model_id = model.id;
          if (agent) task.model.agent = agent;
          return;
        }
        case "session.step.ended": {
          const task = this.activeTasks.get(event.data.sessionID);
          const tokens = event.data.tokens;
          if (!task) return;
          const cost = event.data.cost;
          if (typeof cost === "number" && Number.isFinite(cost)) {
            task.costUsd = (task.costUsd ?? 0) + cost;
          }
          if (!tokens) return;
          // One assistant message can span several steps, so key by step, not by message.
          task.stepCount += 1;
          task.tokensByMessage.set(`step-${task.stepCount}`, {
            input: tokens.input ?? 0,
            output: tokens.output ?? 0,
            reasoning: tokens.reasoning ?? 0,
            cacheRead: tokens.cache?.read ?? 0,
          });
          return;
        }
        case "session.idle":
        // `opencode run` can exit right after execution succeeds, before session.idle arrives.
        case "session.execution.succeeded":
          this.finalizeTask(event.data.sessionID, "idle", null);
          return;
        case "session.execution.failed":
          this.finalizeTask(
            event.data.sessionID,
            "error",
            event.data.error?.message || event.data.error?.type || "session.execution.failed",
          );
          return;
        case "session.execution.interrupted":
          this.finalizeTask(
            event.data.sessionID,
            "aborted",
            `interrupted:${event.data.reason ?? "unknown"}`,
          );
          return;
      }
    } catch (err) {
      if (this.debug) console.error("[bencher] event error:", err);
    }
  }

  /** `ctx.tool.hook("execute.before")`. */
  handleToolBefore(input: ToolBeforeInput): void {
    try {
      const task = this.activeTasks.get(input.sessionID);
      if (!task) return;
      const command = isShellTool(input.tool) ? extractShellCommand(asRecord(input.input) ?? undefined) : null;
      task.pendingTools.set(input.id, {
        tool: input.tool,
        startedAtMs: this.now(),
        command,
      });
    } catch (err) {
      if (this.debug) console.error("[bencher] tool.before error:", err);
    }
  }

  /** `ctx.tool.hook("execute.after")`. */
  handleToolAfter(input: ToolAfterInput): void {
    try {
      const task = this.activeTasks.get(input.sessionID);
      if (!task) return;

      const finishedAtMs = this.now();
      const finishedAtIso = new Date(finishedAtMs).toISOString();
      const pending = task.pendingTools.get(input.id);
      if (pending) task.pendingTools.delete(input.id);

      const callDurationMs = pending ? Math.max(0, finishedAtMs - pending.startedAtMs) : 0;
      task.toolCallsTotal += 1;
      task.toolDurationMs += callDurationMs;

      const shell = isShellTool(input.tool);
      const exitCode = shell ? shellExitCode(input) : null;
      const hadError = input.status === "error" || (exitCode !== null && exitCode !== 0);
      if (hadError) task.toolErrorsCount += 1;

      if (isEditTool(input.tool) && !hadError) {
        task.lastEditMs = finishedAtMs;
        task.lastEditIso = finishedAtIso;
      }

      if (shell) {
        const command =
          pending?.command ?? extractShellCommand(asRecord(input.input) ?? undefined);
        const kind = command ? classifyCommand(command) : null;
        if (command && kind) {
          task.checks.push({
            kind,
            command,
            exit_code: input.status === "error" ? (exitCode ?? 1) : exitCode,
            duration_ms: pending ? callDurationMs : null,
            ran_at: finishedAtIso,
            ranAtMs: finishedAtMs,
          });
        }
      }
    } catch (err) {
      if (this.debug) console.error("[bencher] tool.after error:", err);
    }
  }

  finalizeTask(
    sessionId: string,
    sessionStatus: SessionStatus,
    errorMessage: string | null,
  ): TaskRecord | null {
    const task = this.activeTasks.get(sessionId);
    if (!task) return null;
    this.activeTasks.delete(sessionId);

    const endedAtMs = this.now();
    const endedAtIso = new Date(endedAtMs).toISOString();
    const durationMs = Math.max(0, endedAtMs - task.startedAtMs);

    const gitEnd = this.gitProbe.probeEnd(task.cwd, task.repo.base_commit);
    const redactions: Redaction[] = [];
    const clean = (text: string, field: string): string => {
      if (!this.redact) return text;
      const result = redactText(text, field);
      redactions.push(...result.redactions);
      return result.text;
    };
    const prompt = clean(task.prompt, "prompt");
    const cleanError = errorMessage === null ? null : clean(errorMessage, "error_message");

    const checks: CheckRecord[] = task.checks.map((c, i) => ({
      kind: c.kind,
      command: clean(c.command, `checks[${i}].command`),
      exit_code: c.exit_code,
      duration_ms: c.duration_ms,
      ran_at: c.ran_at,
      after_last_edit: task.lastEditMs === null ? true : c.ranAtMs >= task.lastEditMs,
    }));

    const { verdict, reasons } = computeInitialVerdict(sessionStatus, gitEnd, checks);

    let tokenUsage: TokenUsage | null = null;
    if (task.tokensByMessage.size > 0) {
      let input = 0;
      let output = 0;
      let reasoning = 0;
      let cacheRead = 0;
      for (const t of task.tokensByMessage.values()) {
        input += t.input;
        output += t.output;
        reasoning += t.reasoning;
        cacheRead += t.cacheRead;
      }
      const totalGen = output + reasoning;
      const tps = durationMs > 0 && totalGen > 0 ? Number(((totalGen * 1000) / durationMs).toFixed(2)) : null;
      tokenUsage = {
        input,
        output,
        reasoning,
        cache_read: cacheRead,
        tokens_per_sec: tps,
        cost_usd: task.costUsd,
      };
    } else if (task.costUsd !== null) {
      tokenUsage = {
        input: null,
        output: null,
        reasoning: null,
        cache_read: null,
        tokens_per_sec: null,
        cost_usd: task.costUsd,
      };
    }

    // Hash what is stored, so case_id stays reproducible from the record itself.
    const promptSha256 = computePromptSha256(prompt);
    const caseId = computeCaseId(
      task.repo.name,
      task.repo.remote_url,
      task.repo.base_commit,
      promptSha256,
    );

    const record: TaskRecord = {
      schema_version: TASK_SCHEMA_VERSION,
      task_id: task.taskId,
      case_id: caseId,
      source: "opencode-v2",
      run_kind: this.runKind,
      session_id: task.sessionId,
      prompt,
      prompt_sha256: promptSha256,
      repo: task.repo,
      model: task.model,
      started_at: task.startedAtIso,
      ended_at: endedAtIso,
      duration_ms: durationMs,
      tool_duration_ms: task.toolDurationMs,
      tokens: tokenUsage,
      turns_count: task.assistantMessageIds.size,
      tool_calls_total: task.toolCallsTotal,
      tool_errors_count: task.toolErrorsCount,
      git_end: gitEnd,
      session_status: sessionStatus,
      error_message: cleanError,
      last_edit_at: task.lastEditIso,
      checks,
      initial_verdict: verdict,
      verdict_reasons: reasons,
      redactions,
    };

    this.onRecord(record);
    return record;
  }

  flushAll(status: SessionStatus = "aborted"): TaskRecord[] {
    const flushed: TaskRecord[] = [];
    for (const sessionId of Array.from(this.activeTasks.keys())) {
      const record = this.finalizeTask(sessionId, status, status === "aborted" ? "cli_exit" : null);
      if (record) flushed.push(record);
    }
    return flushed;
  }
}
