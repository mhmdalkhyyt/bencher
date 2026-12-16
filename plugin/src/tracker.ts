import crypto from "node:crypto";
import { defaultGitProbe, type GitProbe } from "./git_probe.ts";
import { computeInitialVerdict } from "./heuristics.ts";
import { appendTaskRecordSafe, resolveDataDir } from "./jsonl_writer.ts";
import { classifyCommand, extractShellCommand, isEditTool, isShellTool } from "./test_detector.ts";
import type {
  BencherPluginOptions,
  CheckKind,
  CheckRecord,
  ModelInfo,
  OpenCodeEvent,
  RepoContext,
  RunKind,
  SessionStatus,
  TaskRecord,
  TokenUsage,
  ToolAfterInput,
  ToolAfterOutput,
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

function pickString(obj: Record<string, unknown> | null, ...keys: string[]): string | null {
  if (!obj) return null;
  for (const key of keys) {
    const val = obj[key];
    if (typeof val === "string" && val.length > 0) return val;
  }
  return null;
}

function pickNumber(obj: Record<string, unknown> | null, ...keys: string[]): number | null {
  if (!obj) return null;
  for (const key of keys) {
    const val = obj[key];
    if (typeof val === "number" && Number.isFinite(val)) return val;
  }
  return null;
}

function extractPromptText(payload: Record<string, unknown>): string | null {
  const direct = pickString(payload, "prompt", "text", "content");
  if (direct) return direct;

  const info = asRecord(payload.info);
  const infoText = pickString(info, "prompt", "text", "content");
  if (infoText) return infoText;

  const parts = Array.isArray(payload.parts)
    ? payload.parts
    : Array.isArray(info?.parts)
      ? info.parts
      : null;
  if (parts) {
    const texts: string[] = [];
    for (const part of parts) {
      const p = asRecord(part);
      if (!p) continue;
      if (p.type === "text" || p.type === undefined) {
        const t = pickString(p, "text", "content");
        if (t) texts.push(t);
      }
    }
    if (texts.length > 0) return texts.join("\n");
  }
  return null;
}

function extractExitCode(input: ToolAfterInput, output?: ToolAfterOutput): number | null {
  const meta = asRecord(output?.metadata);
  const explicit =
    pickNumber(meta, "exitCode", "exit_code", "code", "status") ??
    (typeof output?.exitCode === "number" ? output.exitCode : null) ??
    (typeof input.exitCode === "number" ? input.exitCode : null);
  if (explicit !== null) return Math.trunc(explicit);
  if (output?.error || input.error) return 1;
  return 0;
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
    });
  }

  handleChatMessage(input: Record<string, unknown>, output?: Record<string, unknown>): void {
    try {
      const sessionId = pickString(input, "sessionID", "sessionId") ?? "default";
      const message = asRecord(output?.message) ?? asRecord(input.message);
      const role = pickString(message, "role") ?? pickString(input, "role") ?? "user";
      if (role !== "user") return;

      const prompt =
        extractPromptText(output ?? {}) ??
        extractPromptText(input) ??
        extractPromptText(message ?? {});
      if (!prompt) return;

      const modelObj = asRecord(input.model) ?? asRecord(message?.model);
      this.startTask(sessionId, prompt, {
        messageId: pickString(message, "id") ?? pickString(input, "messageID", "messageId"),
        model: {
          provider_id: pickString(modelObj, "providerID", "provider_id"),
          model_id: pickString(modelObj, "modelID", "model_id", "id"),
          agent: pickString(input, "agent") ?? pickString(message, "agent", "mode"),
        },
      });
    } catch (err) {
      if (this.debug) console.error("[bencher] chat.message error:", err);
    }
  }

  handleEvent(event: OpenCodeEvent): void {
    try {
      const payload = asRecord(event.properties) ?? asRecord(event.payload) ?? {};
      const info = asRecord(payload.info);

      if (event.type === "message.updated" || event.type === "message.created") {
        const msg = info ?? asRecord(payload.message) ?? payload;
        const sessionId =
          pickString(msg, "sessionID", "sessionId") ??
          pickString(payload, "sessionID", "sessionId");
        if (!sessionId) return;

        const role = pickString(msg, "role");
        const messageId = pickString(msg, "id") ?? pickString(payload, "messageID", "messageId");

        if (role === "user") {
          const prompt = extractPromptText(payload) ?? extractPromptText(msg);
          if (prompt) {
            const modelObj = asRecord(msg.model);
            this.startTask(sessionId, prompt, {
              messageId,
              model: {
                provider_id: pickString(modelObj, "providerID", "provider_id"),
                model_id: pickString(modelObj, "modelID", "model_id", "id"),
                agent: pickString(msg, "agent", "mode"),
              },
            });
          }
          return;
        }

        if (role === "assistant") {
          const task = this.activeTasks.get(sessionId);
          if (!task) return;

          if (messageId) {
            task.assistantMessageIds.add(messageId);
          }

          const modelObj = asRecord(msg.model);
          const providerId =
            pickString(msg, "providerID", "provider_id") ??
            pickString(modelObj, "providerID", "provider_id");
          const modelId =
            pickString(msg, "modelID", "model_id") ??
            pickString(modelObj, "modelID", "model_id", "id");
          const agent = pickString(msg, "agent", "mode");

          if (providerId) task.model.provider_id = providerId;
          if (modelId) task.model.model_id = modelId;
          if (agent) task.model.agent = agent;

          const tokens = asRecord(msg.tokens);
          if (tokens) {
            const cache = asRecord(tokens.cache);
            const key = messageId ?? `turn-${task.assistantMessageIds.size}`;
            task.tokensByMessage.set(key, {
              input: pickNumber(tokens, "input", "inputTokens") ?? 0,
              output: pickNumber(tokens, "output", "outputTokens") ?? 0,
              reasoning: pickNumber(tokens, "reasoning", "reasoningTokens") ?? 0,
              cacheRead:
                pickNumber(cache, "read") ?? pickNumber(tokens, "cache_read", "cacheRead") ?? 0,
            });
          }
        }
        return;
      }

      if (event.type === "session.idle") {
        const sessionId = pickString(payload, "sessionID", "sessionId");
        if (sessionId) this.finalizeTask(sessionId, "idle", null);
        return;
      }

      if (event.type === "session.status") {
        const sessionId = pickString(payload, "sessionID", "sessionId");
        const statusObj = asRecord(payload.status);
        const statusType = pickString(statusObj, "type") ?? pickString(payload, "status");
        if (sessionId && statusType === "idle") {
          this.finalizeTask(sessionId, "idle", null);
        }
        return;
      }

      if (event.type === "session.error") {
        const sessionId = pickString(payload, "sessionID", "sessionId");
        const errorObj = asRecord(payload.error);
        const errorMessage =
          pickString(errorObj, "message", "name") ??
          pickString(payload, "error", "message") ??
          "session.error";
        if (sessionId) {
          this.finalizeTask(sessionId, "error", errorMessage);
        }
        return;
      }

      if (event.type === "session.aborted") {
        const sessionId = pickString(payload, "sessionID", "sessionId");
        if (sessionId) {
          this.finalizeTask(sessionId, "aborted", "session.aborted");
        }
      }
    } catch (err) {
      if (this.debug) console.error("[bencher] event error:", err);
    }
  }

  handleToolBefore(input: ToolBeforeInput): void {
    try {
      const sessionId = input.sessionID ?? input.sessionId;
      if (!sessionId) return;
      const task = this.activeTasks.get(sessionId);
      if (!task) return;

      const callId = input.callID ?? input.callId ?? `${input.tool}:${task.toolCallsTotal}`;
      const command = isShellTool(input.tool) ? extractShellCommand(input.args) : null;
      task.pendingTools.set(callId, {
        tool: input.tool,
        startedAtMs: this.now(),
        command,
      });
    } catch (err) {
      if (this.debug) console.error("[bencher] tool.before error:", err);
    }
  }

  handleToolAfter(input: ToolAfterInput, output?: ToolAfterOutput): void {
    try {
      const sessionId = input.sessionID ?? input.sessionId;
      if (!sessionId) return;
      const task = this.activeTasks.get(sessionId);
      if (!task) return;

      const finishedAtMs = this.now();
      const finishedAtIso = new Date(finishedAtMs).toISOString();
      const callId = input.callID ?? input.callId ?? `${input.tool}:${task.toolCallsTotal}`;
      const pending = task.pendingTools.get(callId);
      if (pending) {
        task.pendingTools.delete(callId);
      }

      const callDurationMs = pending ? Math.max(0, finishedAtMs - pending.startedAtMs) : 0;
      task.toolCallsTotal += 1;
      task.toolDurationMs += callDurationMs;

      const exitCode = isShellTool(input.tool) ? extractExitCode(input, output) : null;
      const hadError =
        Boolean(output?.error || input.error) || (exitCode !== null && exitCode !== 0);
      if (hadError) {
        task.toolErrorsCount += 1;
      }

      if (isEditTool(input.tool) && !hadError) {
        task.lastEditMs = finishedAtMs;
        task.lastEditIso = finishedAtIso;
      }

      if (isShellTool(input.tool)) {
        const command = pending?.command ?? extractShellCommand(input.args);
        if (command) {
          const kind = classifyCommand(command);
          if (kind) {
            task.checks.push({
              kind,
              command,
              exit_code: exitCode,
              duration_ms: pending ? callDurationMs : null,
              ran_at: finishedAtIso,
              ranAtMs: finishedAtMs,
            });
          }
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
    const checks: CheckRecord[] = task.checks.map((c) => ({
      kind: c.kind,
      command: c.command,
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
      };
    }

    const promptSha256 = computePromptSha256(task.prompt);
    const caseId = computeCaseId(
      task.repo.name,
      task.repo.remote_url,
      task.repo.base_commit,
      promptSha256,
    );

    const record: TaskRecord = {
      schema_version: "1.0",
      task_id: task.taskId,
      case_id: caseId,
      source: "opencode-v2",
      run_kind: this.runKind,
      session_id: task.sessionId,
      prompt: task.prompt,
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
      error_message: errorMessage,
      last_edit_at: task.lastEditIso,
      checks,
      initial_verdict: verdict,
      verdict_reasons: reasons,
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
