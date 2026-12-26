# Design

## Decisions

1. **Structural types, no runtime dependency.** `plugin/src/types.ts` mirrors only the `@opencode/plugin` fields bencher reads. A type check compiles `Plugin.define({ setup: ctx => setupBencher(ctx) })` against the real 2.6.7 package to prove the real `Context` fits.
2. **Hash the stored prompt.** `prompt_sha256` and `case_id` are computed from the redacted prompt, so they can always be recomputed from the record.
3. **Group-preserving replacement.** For `KEY=value`, bearer tokens and URL credentials, only the secret part is replaced, so the record still shows what kind of value was there.
4. **Version gate in the loader.** `load_jsonl` explains a record with an unknown `schema_version` and keeps loading the remaining lines.

## Risks / Trade-offs

- [False positives on long values named like `token_count=...`] → Only values of 8+ characters next to secret-like names are replaced, and the redaction is listed so it can be spotted.
- [Real model providers emit events differently from the mock] → Verified event names and shapes against the 2.6.7 schema package; the live run used OpenCode's own `openai-compatible` provider.
