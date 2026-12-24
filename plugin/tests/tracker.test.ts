import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";

import { redactText } from "../src/redact.ts";
import {
  BencherPlugin,
  SessionTaskTracker,
  parseRecCommand,
  classifyCommand,
  computeCaseId,
  computePromptSha256,
  probeGitEnd,
  probeGitStart,
} from "../src/index.ts";
import type {
  CommandDefinition,
  OpenCodeEvent,
  OpenCodePluginContext,
  PromptHookInput,
  Registration,
  TaskRecord,
  ToolAfterInput,
  ToolBeforeInput,
  ToolResult,
} from "../src/types.ts";

function toolCall(sessionID: string, id: string, tool: string, input: unknown): ToolBeforeInput {
  return { sessionID, id, tool, input, messageID: "msg-asst-1", agent: "build" };
}

function toolDone(
  sessionID: string,
  id: string,
  tool: string,
  input: unknown,
  result: ToolResult,
): ToolAfterInput {
  return { ...toolCall(sessionID, id, tool, input), status: "completed", result };
}

function fakeContext(directory: string, options: Record<string, unknown>) {
  const queue: OpenCodeEvent[] = [];
  let wake: (() => void) | null = null;
  const state = {
    commands: [] as CommandDefinition[],
    synthetic: [] as Array<{ text: string; resume?: boolean }>,
    prompts: [] as Array<Record<string, unknown>>,
    promptHook: null as ((input: PromptHookInput) => Promise<void> | void) | null,
    toolHooks: new Map<string, (input: never) => Promise<void> | void>(),
    subscribedTypes: [] as string[],
    disposed: 0,
  };
  const registration = (): Promise<Registration> =>
    Promise.resolve({ dispose: async () => void (state.disposed += 1) });
  let delivered = 0;
  let seen = 0;
  const ctx: OpenCodePluginContext = {
    location: { directory },
    options,
    session: {
      hook: (_name, cb) => {
        state.promptHook = cb;
        return registration();
      },
      synthetic: async (input) => {
        state.synthetic.push(input);
      },
      prompt: async (input) => {
        state.prompts.push(input);
      },
    },
    tool: {
      hook: ((name: string, cb: (input: never) => void) => {
        state.toolHooks.set(name, cb);
        return registration();
      }) as NonNullable<NonNullable<OpenCodePluginContext["tool"]>["hook"]>,
    },
    command: {
      transform: (cb) => {
        cb({ add: (def) => state.commands.push(def) });
        return registration();
      },
    },
    event: {
      subscribe: (opts) => {
        state.subscribedTypes = [...(opts?.types ?? [])];
        return {
          async *[Symbol.asyncIterator]() {
            while (!opts?.signal?.aborted) {
              if (queue.length === 0) {
                await new Promise<void>((resolve) => {
                  wake = resolve;
                  opts?.signal?.addEventListener("abort", () => resolve(), { once: true });
                });
                continue;
              }
              yield queue.shift()!;
              seen += 1;
            }
          },
        };
      },
    },
  };
  /** Push an event and wait until the plugin has consumed it. */
  const emit = async (event: OpenCodeEvent) => {
    queue.push(event);
    delivered += 1;
    wake?.();
    while (seen < delivered) await new Promise((resolve) => setImmediate(resolve));
  };
  return Object.assign(state, { ctx, emit });
}

function initTempGitRepo(): { repoDir: string; baseCommit: string } {
  const repoDir = fs.mkdtempSync(path.join(os.tmpdir(), "bencher-git-test-"));
  const git = (...args: string[]) =>
    execFileSync("git", args, { cwd: repoDir, encoding: "utf8" }).trim();

  git("init", "-b", "main");
  git("config", "user.email", "test@example.com");
  git("config", "user.name", "Test User");
  fs.writeFileSync(path.join(repoDir, "app.py"), "def add(a, b):\n    return a + b\n", "utf8");
  git("add", ".");
  git("commit", "-m", "initial commit");
  const baseCommit = git("rev-parse", "HEAD");
  return { repoDir, baseCommit };
}

describe("test_detector", () => {
  it("classifies test, lint, typecheck, and build commands", () => {
    assert.equal(classifyCommand("uv run pytest -q"), "test");
    assert.equal(classifyCommand("npm test"), "test");
    assert.equal(classifyCommand("tsc --noEmit"), "typecheck");
    assert.equal(classifyCommand("ruff check src/"), "lint");
    assert.equal(classifyCommand("cargo build --release"), "build");
    assert.equal(classifyCommand("git status"), null);
  });
});

describe("git_probe + SessionTaskTracker end-to-end", () => {
  it("captures verbatim user prompt, exact base_commit, diff stats, timing, and checks", () => {
    const { repoDir, baseCommit } = initTempGitRepo();
    const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "bencher-data-"));

    try {
      let clock = Date.parse("2026-12-15T20:00:00.000Z");
      const emitted: TaskRecord[] = [];
      const tracker = new SessionTaskTracker({
        cwd: repoDir,
        options: { dataDir, runKind: "live", autoRecord: true },
        now: () => clock,
        uuid: () => "11111111-1111-4111-8111-111111111111",
        onRecord: (rec) => {
          emitted.push(rec);
          fs.mkdirSync(dataDir, { recursive: true });
          fs.appendFileSync(path.join(dataDir, "tasks.jsonl"), `${JSON.stringify(rec)}\n`, "utf8");
        },
      });

      const prompt = "Add a subtract(a, b) helper to app.py and make sure pytest passes.";
      tracker.handlePrompt({ sessionID: "sess-1", messageID: "msg-user-1", prompt: { text: prompt } });
      tracker.handleEvent({
        type: "session.step.started",
        data: {
          sessionID: "sess-1",
          assistantMessageID: "msg-asst-1",
          agent: "build",
          model: { providerID: "ollama", id: "qwen2.5-coder:32b" },
        },
      });

      clock += 2_000;
      tracker.handleEvent({
        type: "session.step.ended",
        data: {
          sessionID: "sess-1",
          assistantMessageID: "msg-asst-1",
          cost: 0.0125,
          tokens: { input: 1200, output: 300, reasoning: 50, cache: { read: 200, write: 0 } },
        },
      });

      // Edit file
      tracker.handleToolBefore(toolCall("sess-1", "c1", "edit", { path: "app.py" }));
      fs.appendFileSync(
        path.join(repoDir, "app.py"),
        "\ndef subtract(a, b):\n    return a - b\n",
        "utf8",
      );
      clock += 500;
      tracker.handleToolAfter(toolDone("sess-1", "c1", "edit", { path: "app.py" }, {}));

      // Run pytest after edit (OpenCode v2's shell tool reports output.exitCode)
      tracker.handleToolBefore(toolCall("sess-1", "c2", "shell", { command: "uv run pytest" }));
      clock += 1_500;
      tracker.handleToolAfter(
        toolDone("sess-1", "c2", "shell", { command: "uv run pytest" }, { output: { exitCode: 0 } }),
      );

      // Commit the feature
      execFileSync("git", ["add", "app.py"], { cwd: repoDir });
      execFileSync("git", ["commit", "-m", "Add subtract helper"], { cwd: repoDir });

      clock += 1_000;
      tracker.handleEvent({ type: "session.idle", data: { sessionID: "sess-1" } });

      assert.equal(emitted.length, 1);
      const rec = emitted[0]!;
      assert.equal(rec.schema_version, "1.1");
      assert.deepEqual(rec.redactions, []);
      assert.equal(rec.prompt, prompt);
      assert.equal(rec.prompt_sha256, computePromptSha256(prompt));
      assert.equal(rec.repo.base_commit, baseCommit);
      assert.equal(rec.repo.base_dirty, false);
      assert.equal(rec.case_id, computeCaseId(rec.repo.name, rec.repo.remote_url, baseCommit, rec.prompt_sha256));
      assert.equal(rec.model.provider_id, "ollama");
      assert.equal(rec.model.model_id, "qwen2.5-coder:32b");
      assert.equal(rec.duration_ms, 5_000);
      assert.equal(rec.tool_duration_ms, 2_000);
      assert.equal(rec.turns_count, 1);
      assert.equal(rec.tool_calls_total, 2);
      assert.equal(rec.tool_errors_count, 0);
      assert.equal(rec.git_end.commits_created.length, 1);
      assert.equal(rec.git_end.diff_files_count, 1);
      assert.equal(rec.git_end.diff_insertions, 3);
      assert.equal(rec.git_end.diff_total_lines, 3);
      assert.deepEqual(rec.git_end.changed_files, ["app.py"]);
      assert.equal(rec.checks.length, 1);
      assert.equal(rec.checks[0]!.kind, "test");
      assert.equal(rec.checks[0]!.after_last_edit, true);
      assert.equal(rec.checks[0]!.exit_code, 0);
      assert.equal(rec.initial_verdict, "completed");
      assert.equal(rec.tokens?.output, 300);
      assert.equal(rec.tokens?.tokens_per_sec, 70);
      assert.equal(rec.tokens?.cost_usd, 0.0125);
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
      fs.rmSync(dataDir, { recursive: true, force: true });
    }
  });

  it("handles failing tests after edit as failed and Q&A with no edits as no_op", () => {
    const { repoDir } = initTempGitRepo();
    try {
      let clock = Date.parse("2026-12-15T21:00:00.000Z");
      const emitted: TaskRecord[] = [];
      const tracker = new SessionTaskTracker({
        cwd: repoDir,
        options: { autoRecord: true },
        now: () => clock,
        onRecord: (rec) => emitted.push(rec),
      });

      // Turn 1: Q&A (no code changes)
      tracker.startTask("sess-2", "Explain what app.py does.");
      clock += 800;
      tracker.handleEvent({ type: "session.idle", data: { sessionID: "sess-2" } });

      // Turn 2: Edit + failing test
      clock += 100;
      tracker.startTask("sess-2", "Fix edge case in add()");
      tracker.handleToolBefore(toolCall("sess-2", "e1", "edit", {}));
      fs.appendFileSync(path.join(repoDir, "app.py"), "# broken\n", "utf8");
      clock += 200;
      tracker.handleToolAfter(toolDone("sess-2", "e1", "edit", {}, {}));

      tracker.handleToolBefore(toolCall("sess-2", "t1", "shell", { command: "pytest" }));
      clock += 300;
      tracker.handleToolAfter(
        toolDone("sess-2", "t1", "shell", { command: "pytest" }, { output: { exitCode: 1 } }),
      );
      tracker.handleEvent({ type: "session.idle", data: { sessionID: "sess-2" } });

      assert.equal(emitted.length, 2);
      assert.equal(emitted[0]!.initial_verdict, "no_op");
      assert.equal(emitted[1]!.initial_verdict, "failed");
      assert.equal(emitted[1]!.tool_errors_count, 1);
      assert.ok(emitted[1]!.verdict_reasons.includes("check_failed:test"));
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
    }
  });

  it("integrates via BencherPlugin.setup(ctx) with the OpenCode v2 plugin context", async () => {
    const { repoDir } = initTempGitRepo();
    const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "bencher-plugin-"));
    try {
      const fake = fakeContext(repoDir, { dataDir });
      const cleanup = await BencherPlugin.setup(fake.ctx);

      assert.equal(BencherPlugin.id, "bencher");
      assert.deepEqual(fake.commands.map((c) => c.name), ["b-rec"]);
      assert.ok(fake.promptHook, "prompt hook registered");
      assert.ok(fake.toolHooks.has("execute.before") && fake.toolHooks.has("execute.after"));
      assert.deepEqual(fake.subscribedTypes, [
        "session.step.started",
        "session.step.ended",
        "session.idle",
        "session.execution.succeeded",
        "session.execution.failed",
        "session.execution.interrupted",
      ]);

      const sendPrompt = async (text: string) => {
        await fake.promptHook!({ sessionID: "cli-1", messageID: `m-${text}`, prompt: { text } });
        await fake.emit({
          type: "session.step.started",
          data: {
            sessionID: "cli-1",
            assistantMessageID: "a1",
            agent: "build",
            model: { providerID: "lmstudio", id: "deepseek-r1" },
          },
        });
        await fake.emit({ type: "session.idle", data: { sessionID: "cli-1" } });
      };

      // Not recording yet: nothing is written.
      await sendPrompt("Quick question, not a task");
      assert.equal(fs.existsSync(path.join(dataDir, "tasks.jsonl")), false);

      await fake.commands[0]!.execute({ sessionID: "cli-1", prompt: { text: "" }, delivery: "steer" });
      assert.match(fake.synthetic[0]!.text, /recording on/);
      assert.equal(fake.synthetic[0]!.resume, false);
      await sendPrompt("Add docstrings");

      // "/b-rec <task>" submits the task through ctx.session.prompt.
      await fake.commands[0]!.execute({
        sessionID: "cli-1",
        prompt: { text: "write a test" },
        delivery: "queue",
      });
      assert.deepEqual(fake.prompts, [{ sessionID: "cli-1", text: "write a test", delivery: "queue" }]);

      await cleanup();
      assert.equal(fake.disposed, 4);

      const jsonlPath = path.join(dataDir, "tasks.jsonl");
      assert.ok(fs.existsSync(jsonlPath));
      const lines = fs.readFileSync(jsonlPath, "utf8").trim().split("\n");
      assert.equal(lines.length, 1);
      const parsed = JSON.parse(lines[0]!) as TaskRecord;
      assert.equal(parsed.prompt, "Add docstrings");
      assert.equal(parsed.model.provider_id, "lmstudio");
      assert.equal(parsed.model.model_id, "deepseek-r1");
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
      fs.rmSync(dataDir, { recursive: true, force: true });
    }
  });

  it("records only after /b-rec, per session, and keeps the in-progress task on stop", () => {
    const { repoDir } = initTempGitRepo();
    try {
      const emitted: TaskRecord[] = [];
      const tracker = new SessionTaskTracker({
        cwd: repoDir,
        options: { runKind: "live" },
        onRecord: (rec) => emitted.push(rec),
      });
      const idle = (sessionID: string) =>
        tracker.handleEvent({ type: "session.idle", data: { sessionID } });
      const prompt = (sessionID: string, text: string, id?: string) =>
        tracker.handlePrompt({ sessionID, messageID: id, prompt: { text } });

      prompt("a", "before rec");
      idle("a");
      assert.equal(emitted.length, 0);
      assert.match(tracker.handleRecCommand("a", "status").message, /off/);

      // Typed as a plain message (fallback path): handled, never recorded itself.
      prompt("a", "/b-rec", "m1");
      prompt("a", "first task");
      prompt("b", "other session task");
      idle("a");
      idle("b");
      assert.deepEqual(
        emitted.map((r) => r.prompt),
        ["first task"],
      );

      prompt("a", "second task");
      assert.match(tracker.handleRecCommand("a", "stop").message, /still be saved/);
      idle("a");
      prompt("a", "after stop");
      idle("a");
      assert.deepEqual(
        emitted.map((r) => r.prompt),
        ["first task", "second task"],
      );

      // "/b-rec <task>" typed as text records the task text.
      prompt("c", "/b-rec add a --json flag", "m2");
      idle("c");
      assert.equal(emitted.at(-1)!.prompt, "add a --json flag");
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
    }
  });

  it("records automatically for benchmark replays", () => {
    const { repoDir } = initTempGitRepo();
    try {
      const emitted: TaskRecord[] = [];
      const make = (autoRecord?: boolean) =>
        new SessionTaskTracker({
          cwd: repoDir,
          options: { runKind: "benchmark_replay", autoRecord },
          onRecord: (rec) => emitted.push(rec),
        });
      for (const tracker of [make(), make(false)]) {
        tracker.handlePrompt({ sessionID: "r", prompt: { text: "replay" } });
        tracker.handleEvent({ type: "session.idle", data: { sessionID: "r" } });
      }
      assert.equal(emitted.length, 1);
      assert.equal(emitted[0]!.run_kind, "benchmark_replay");
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
    }
  });

  it("parses /b-rec arguments", () => {
    assert.deepEqual(parseRecCommand(""), { action: "start", taskText: null });
    assert.deepEqual(parseRecCommand("/b-rec"), { action: "start", taskText: null });
    assert.deepEqual(parseRecCommand("/b-rec stop"), { action: "stop" });
    assert.deepEqual(parseRecCommand("STATUS"), { action: "status" });
    assert.deepEqual(parseRecCommand("/b-rec fix the parser"), {
      action: "start",
      taskText: "fix the parser",
    });
  });

  it("probeGitStart and probeGitEnd detect untracked files and base_dirty", () => {
    const { repoDir, baseCommit } = initTempGitRepo();
    try {
      const start = probeGitStart(repoDir);
      assert.equal(start.base_commit, baseCommit);
      assert.equal(start.base_dirty, false);

      fs.writeFileSync(path.join(repoDir, "new_file.py"), "x = 1\ny = 2\n", "utf8");
      const end = probeGitEnd(repoDir, baseCommit);
      assert.equal(end.working_tree_dirty, true);
      assert.equal(end.diff_files_count, 1);
      assert.equal(end.diff_insertions, 2);
      assert.deepEqual(end.changed_files, ["new_file.py"]);
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
    }
  });
});

describe("redaction", () => {
  it("removes common secrets and reports what was removed", () => {
    const text = [
      "use key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123",
      "and OPENAI_API_KEY=sk-proj-ABCDEFGHIJKLMNOPQRSTUV123456",
      "token ghp_0123456789abcdefghijABCDEFGHIJ012345",
      "aws AKIAABCDEFGHIJKLMNOP",
      "curl -H 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345'",
      "db postgres://admin:hunter2secret@db.local/app",
      'config {"password": "correct-horse-battery"}',
    ].join("\n");
    const { text: out, redactions } = redactText(text, "prompt");
    for (const secret of [
      "sk-ant-api03",
      "sk-proj-ABCDEF",
      "ghp_0123",
      "AKIAABCDEFGHIJKLMNOP",
      "abcdefghijklmnopqrstuvwxyz012345",
      "hunter2secret",
      "correct-horse-battery",
    ]) {
      assert.ok(!out.includes(secret), `${secret} should be removed: ${out}`);
    }
    assert.match(out, /postgres:\/\/admin:\[REDACTED:url_credentials\]@db\.local/);
    assert.match(out, /Bearer \[REDACTED:bearer_token\]/);
    assert.ok(redactions.every((r) => r.field === "prompt" && r.count >= 1));
    assert.ok(redactions.length >= 6);
  });

  it("leaves ordinary text alone", () => {
    const text = "Add a --json flag to stats; token counting lives in tokens.py; run uv run pytest";
    assert.deepEqual(redactText(text, "prompt"), { text, redactions: [] });
  });

  it("redacts the stored prompt and commands and marks the record", () => {
    const { repoDir } = initTempGitRepo();
    try {
      const emitted: TaskRecord[] = [];
      const tracker = new SessionTaskTracker({
        cwd: repoDir,
        options: { autoRecord: true },
        onRecord: (rec) => emitted.push(rec),
      });
      tracker.handlePrompt({ sessionID: "s", prompt: { text: "deploy with API_KEY=abcd1234efgh5678" } });
      tracker.handleToolBefore(toolCall("s", "t", "shell", { command: "TOKEN=zzzzyyyyxxxx npm test" }));
      tracker.handleToolAfter(
        toolDone("s", "t", "shell", { command: "TOKEN=zzzzyyyyxxxx npm test" }, { output: { exitCode: 0 } }),
      );
      tracker.handleEvent({ type: "session.idle", data: { sessionID: "s" } });
      const rec = emitted[0]!;
      assert.equal(rec.prompt, "deploy with API_KEY=[REDACTED:secret_assignment]");
      assert.equal(rec.prompt_sha256, computePromptSha256(rec.prompt));
      assert.equal(rec.checks[0]!.command, "TOKEN=[REDACTED:secret_assignment] npm test");
      assert.deepEqual(
        rec.redactions?.map((r) => r.field),
        ["prompt", "checks[0].command"],
      );
    } finally {
      fs.rmSync(repoDir, { recursive: true, force: true });
    }
  });
});
