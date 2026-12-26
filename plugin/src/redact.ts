import type { Redaction } from "./types.ts";

/**
 * Secret patterns removed before a record is written. Each match is replaced with
 * `[REDACTED:<kind>]` and counted, so a record says where text was removed (a redacted
 * prompt is no longer byte-identical to what the model saw).
 */
const PATTERNS: Array<{ kind: string; regex: RegExp; group?: number }> = [
  {
    kind: "private_key",
    regex: /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g,
  },
  { kind: "anthropic_key", regex: /\bsk-ant-[A-Za-z0-9_-]{20,}/g },
  { kind: "openai_key", regex: /\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}/g },
  { kind: "github_token", regex: /\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b/g },
  { kind: "aws_access_key", regex: /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/g },
  { kind: "google_api_key", regex: /\bAIza[0-9A-Za-z_-]{35}\b/g },
  { kind: "slack_token", regex: /\bxox[abposr]-[A-Za-z0-9-]{10,}/g },
  { kind: "stripe_key", regex: /\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}\b/g },
  { kind: "jwt", regex: /\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/g },
  { kind: "bearer_token", regex: /\b(Bearer\s+)([A-Za-z0-9._~+/=-]{20,})/gi, group: 2 },
  {
    kind: "url_credentials",
    regex: /\b([a-z][a-z0-9+.-]*:\/\/[^\s:/@]+:)([^\s@/]{3,})(@)/gi,
    group: 2,
  },
  {
    // KEY=value / "password": "value" style assignments of anything that looks secret.
    kind: "secret_assignment",
    regex:
      /\b([A-Za-z0-9_.-]*(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|access[_-]?key|auth)[A-Za-z0-9_.-]*["']?\s*[:=]\s*["']?)([^\s"',;]{8,})/gi,
    group: 2,
  },
];

export interface RedactResult {
  text: string;
  redactions: Redaction[];
}

/** Remove secrets from one text field, reporting what was removed under `field`. */
export function redactText(text: string, field: string): RedactResult {
  let out = text;
  const counts = new Map<string, number>();
  for (const { kind, regex, group } of PATTERNS) {
    out = out.replace(regex, (match: string, ...args: unknown[]) => {
      if (match.includes("[REDACTED:")) return match;
      counts.set(kind, (counts.get(kind) ?? 0) + 1);
      if (group === undefined) return `[REDACTED:${kind}]`;
      const groups = args.slice(0, -2) as Array<string | undefined>;
      return groups
        .map((g, i) => (i + 1 === group ? `[REDACTED:${kind}]` : (g ?? "")))
        .join("");
    });
  }
  const redactions = [...counts].map(([kind, count]) => ({ field, kind, count }));
  return { text: out, redactions };
}
