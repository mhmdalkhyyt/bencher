import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import type { TaskRecord } from "./types.ts";

export function resolveDataDir(explicitDir?: string): string {
  const chosen = explicitDir || process.env.BENCHER_DATA_DIR;
  if (chosen && chosen.trim().length > 0) {
    if (chosen.startsWith("~/") || chosen.startsWith("~\\")) {
      return path.join(os.homedir(), chosen.slice(2));
    }
    return path.resolve(chosen);
  }
  return path.join(os.homedir(), ".bencher", "data");
}

export function appendTaskRecordSafe(
  record: TaskRecord,
  dataDir: string,
  debug = false,
): boolean {
  try {
    fs.mkdirSync(dataDir, { recursive: true });
    const filePath = path.join(dataDir, "tasks.jsonl");
    fs.appendFileSync(filePath, `${JSON.stringify(record)}\n`, { encoding: "utf8" });
    return true;
  } catch (err) {
    if (debug) {
      console.error("[bencher] failed to append task record:", err);
    }
    return false;
  }
}
