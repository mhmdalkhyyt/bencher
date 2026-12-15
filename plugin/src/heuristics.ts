import type { CheckRecord, GitEndSignals, SessionStatus, Verdict } from "./types.ts";

export interface InitialVerdictResult {
  verdict: Verdict;
  reasons: string[];
}

export function computeInitialVerdict(
  sessionStatus: SessionStatus,
  gitEnd: GitEndSignals,
  checks: CheckRecord[],
): InitialVerdictResult {
  if (sessionStatus !== "idle") {
    return {
      verdict: "failed",
      reasons: [`session_status:${sessionStatus}`],
    };
  }

  const hasCodeChanges =
    gitEnd.diff_total_lines > 0 ||
    gitEnd.diff_files_count > 0 ||
    gitEnd.commits_created.length > 0;

  if (!hasCodeChanges) {
    return {
      verdict: "no_op",
      reasons: ["no_code_changes"],
    };
  }

  const latestPostEditByKind = new Map<string, CheckRecord>();
  for (const check of checks) {
    if (!check.after_last_edit) continue;
    const prev = latestPostEditByKind.get(check.kind);
    if (!prev || check.ran_at >= prev.ran_at) {
      latestPostEditByKind.set(check.kind, check);
    }
  }

  const sortedKinds = Array.from(latestPostEditByKind.keys()).sort();
  const failing: string[] = [];
  const passing: string[] = [];
  for (const kind of sortedKinds) {
    const check = latestPostEditByKind.get(kind)!;
    if (check.exit_code !== null && check.exit_code !== 0) {
      failing.push(kind);
    } else if (check.exit_code === 0) {
      passing.push(kind);
    }
  }

  if (failing.length > 0) {
    return {
      verdict: "failed",
      reasons: failing.map((kind) => `check_failed:${kind}`),
    };
  }

  if (passing.length > 0) {
    const reasons = passing.map((kind) => `check_passed:${kind}`);
    if (gitEnd.commits_created.length > 0) {
      reasons.push("commits_created");
    }
    return { verdict: "completed", reasons };
  }

  if (gitEnd.commits_created.length > 0) {
    return {
      verdict: "likely_completed",
      reasons: ["commits_created_without_post_edit_check"],
    };
  }

  return {
    verdict: "partial",
    reasons: ["uncommitted_changes_without_passing_check"],
  };
}
