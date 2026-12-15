import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import type { GitEndSignals, RepoContext } from "./types.ts";

export interface GitProbe {
  probeStart(cwd: string): RepoContext;
  probeEnd(cwd: string, baseCommit: string | null): GitEndSignals;
}

function runGit(cwd: string, args: string[]): string | null {
  try {
    const out = execFileSync("git", args, {
      cwd,
      encoding: "utf8",
      timeout: 5000,
      stdio: ["ignore", "pipe", "ignore"],
    });
    return out.trim();
  } catch {
    return null;
  }
}

function parseStatusFiles(statusOut: string): { dirty: boolean; untracked: string[] } {
  const lines = statusOut.split(/\r?\n/).filter((l) => l.length > 0);
  const untracked: string[] = [];
  for (const line of lines) {
    if (line.startsWith("?? ")) {
      untracked.push(line.slice(3).trim());
    }
  }
  return { dirty: lines.length > 0, untracked };
}

function countFileLines(filePath: string): number {
  try {
    const stat = fs.statSync(filePath);
    if (!stat.isFile() || stat.size === 0 || stat.size > 2_000_000) {
      return 0;
    }
    const content = fs.readFileSync(filePath, "utf8");
    const lines = content.split(/\r?\n/);
    return content.endsWith("\n") ? lines.length - 1 : lines.length;
  } catch {
    return 0;
  }
}

export function probeGitStart(cwd: string): RepoContext {
  const topLevel = runGit(cwd, ["rev-parse", "--show-toplevel"]);
  if (!topLevel) {
    return {
      name: path.basename(cwd) || "unknown",
      root: cwd,
      remote_url: null,
      branch: null,
      base_commit: null,
      base_dirty: false,
    };
  }

  const remoteUrl = runGit(topLevel, ["remote", "get-url", "origin"]);
  const branch = runGit(topLevel, ["rev-parse", "--abbrev-ref", "HEAD"]);
  const baseCommit = runGit(topLevel, ["rev-parse", "HEAD"]);
  const statusOut = runGit(topLevel, ["status", "--porcelain"]) ?? "";
  const { dirty } = parseStatusFiles(statusOut);

  return {
    name: path.basename(topLevel),
    root: topLevel,
    remote_url: remoteUrl || null,
    branch: branch || null,
    base_commit: baseCommit || null,
    base_dirty: dirty,
  };
}

export function probeGitEnd(cwd: string, baseCommit: string | null): GitEndSignals {
  const topLevel = runGit(cwd, ["rev-parse", "--show-toplevel"]);
  if (!topLevel) {
    return {
      head_commit: null,
      commits_created: [],
      working_tree_dirty: false,
      diff_files_count: 0,
      diff_insertions: 0,
      diff_deletions: 0,
      diff_total_lines: 0,
      changed_files: [],
    };
  }

  const headCommit = runGit(topLevel, ["rev-parse", "HEAD"]);
  let commitsCreated: string[] = [];
  if (baseCommit && headCommit && baseCommit !== headCommit) {
    const revOut = runGit(topLevel, ["rev-list", "--reverse", `${baseCommit}..HEAD`]);
    if (revOut) {
      commitsCreated = revOut
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean);
    }
  }

  const statusOut = runGit(topLevel, ["status", "--porcelain"]) ?? "";
  const { dirty, untracked } = parseStatusFiles(statusOut);

  const diffRef = baseCommit ?? headCommit;
  const numstatOut = diffRef ? runGit(topLevel, ["diff", "--numstat", diffRef]) : null;

  let insertions = 0;
  let deletions = 0;
  const changedFilesSet = new Set<string>();

  if (numstatOut) {
    for (const line of numstatOut.split(/\r?\n/)) {
      if (!line.trim()) continue;
      const parts = line.split("\t");
      if (parts.length < 3) continue;
      const add = parts[0] === "-" ? 0 : Number.parseInt(parts[0], 10) || 0;
      const del = parts[1] === "-" ? 0 : Number.parseInt(parts[1], 10) || 0;
      const filePath = parts.slice(2).join("\t").trim();
      insertions += add;
      deletions += del;
      if (filePath) changedFilesSet.add(filePath);
    }
  }

  for (const relPath of untracked) {
    changedFilesSet.add(relPath);
    insertions += countFileLines(path.join(topLevel, relPath));
  }

  const changedFiles = Array.from(changedFilesSet).sort();
  return {
    head_commit: headCommit || null,
    commits_created: commitsCreated,
    working_tree_dirty: dirty,
    diff_files_count: changedFiles.length,
    diff_insertions: insertions,
    diff_deletions: deletions,
    diff_total_lines: insertions + deletions,
    changed_files: changedFiles,
  };
}

export const defaultGitProbe: GitProbe = {
  probeStart: probeGitStart,
  probeEnd: probeGitEnd,
};
