import type { CheckKind } from "./types.ts";

const EDIT_TOOL_NAMES = new Set([
  "edit",
  "write",
  "patch",
  "apply_patch",
  "multiedit",
  "multi_edit",
  "str_replace",
  "replace_file_content",
  "write_to_file",
  "notebookedit",
]);

const SHELL_TOOL_NAMES = new Set(["bash", "shell", "sh", "terminal", "exec", "run_command"]);

const TEST_PATTERNS: RegExp[] = [
  /\bpytest\b/i,
  /\bpython(?:\d+(?:\.\d+)?)?\s+-m\s+(?:pytest|unittest)\b/i,
  /\buv\s+run\s+(?:.*\s)?pytest\b/i,
  /\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test\b/i,
  /\b(?:vitest|jest|mocha|ava|tap)\b/i,
  /\bnode\b.*\s--test\b/i,
  /\bcargo\s+test\b/i,
  /\bgo\s+test\b/i,
  /\bdotnet\s+test\b/i,
  /\bmvn\s+test\b/i,
  /\bgradle\s+test\b/i,
];

const TYPECHECK_PATTERNS: RegExp[] = [
  /\btsc\b/i,
  /\bmypy\b/i,
  /\bpyright\b/i,
  /\bty\s+check\b/i,
  /\bcargo\s+check\b/i,
  /\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?typecheck\b/i,
];

const LINT_PATTERNS: RegExp[] = [
  /\bruff\s+check\b/i,
  /\beslint\b/i,
  /\bflake8\b/i,
  /\bpylint\b/i,
  /\bbiome\s+check\b/i,
  /\bcargo\s+clippy\b/i,
  /\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?lint\b/i,
];

const BUILD_PATTERNS: RegExp[] = [
  /\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?build\b/i,
  /\bcargo\s+build\b/i,
  /\bgo\s+build\b/i,
  /\bdotnet\s+build\b/i,
  /\bmake\s+build\b/i,
];

export function isEditTool(toolName: string): boolean {
  return EDIT_TOOL_NAMES.has(toolName.toLowerCase());
}

export function isShellTool(toolName: string): boolean {
  return SHELL_TOOL_NAMES.has(toolName.toLowerCase());
}

export function classifyCommand(command: string): CheckKind | null {
  const trimmed = command.trim();
  if (!trimmed) return null;
  if (TEST_PATTERNS.some((re) => re.test(trimmed))) return "test";
  if (TYPECHECK_PATTERNS.some((re) => re.test(trimmed))) return "typecheck";
  if (LINT_PATTERNS.some((re) => re.test(trimmed))) return "lint";
  if (BUILD_PATTERNS.some((re) => re.test(trimmed))) return "build";
  return null;
}

export function extractShellCommand(args: Record<string, unknown> | undefined): string | null {
  if (!args) return null;
  for (const key of ["command", "cmd", "script", "input"]) {
    const val = args[key];
    if (typeof val === "string" && val.trim().length > 0) {
      return val.trim();
    }
  }
  return null;
}
