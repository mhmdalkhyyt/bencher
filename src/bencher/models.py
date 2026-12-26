"""Pydantic v2 models matching schema/task_record.schema.json and schema/enrichment.schema.json."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SchemaVersion = Literal["1.0"]
# Task records: 1.0 original; 1.1 adds tokens.cost_usd and redactions. Old versions stay readable.
TaskSchemaVersion = Literal["1.0", "1.1"]
TASK_SCHEMA_VERSIONS: tuple[str, ...] = ("1.0", "1.1")
TaskSource = Literal["opencode-v2", "manual", "replay"]
RunKind = Literal["live", "benchmark_replay"]
SessionStatus = Literal["idle", "error", "aborted"]
CheckKind = Literal["test", "lint", "typecheck", "build", "other"]
Verdict = Literal["completed", "likely_completed", "partial", "failed", "no_op"]
PRState = Literal["open", "merged", "closed"]
CIConclusion = Literal["success", "failure", "pending", "unknown"]
EvidenceGrade = Literal["strong", "medium", "weak", "none"]
HiddenTestInvalidReason = Literal[
    "passes_before_change",
    "fails_after_change",
    "flaky",
    "setup_failed",
    "timeout",
    "missing_test_file",
]


def compute_prompt_sha256(prompt: str) -> str:
    """Return lowercase hex SHA-256 of the verbatim user prompt."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def compute_case_id(
    repo_name: str,
    remote_url: str | None,
    base_commit: str | None,
    prompt_sha256: str,
) -> str:
    """Compute a deterministic benchmark case ID matching the TypeScript plugin."""
    repo_key = (remote_url or repo_name or "").strip()
    commit_key = (base_commit or "").strip()
    payload = f"{repo_key}\n{commit_key}\n{prompt_sha256}".encode()
    return hashlib.sha256(payload).hexdigest()[:16]


class RepoContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    root: str | None = None
    remote_url: str | None = None
    branch: str | None = None
    base_commit: str | None = None
    base_dirty: bool = False


class ModelInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str | None = None
    model_id: str | None = None
    agent: str | None = None

    @property
    def display_name(self) -> str:
        if self.provider_id and self.model_id:
            if self.model_id.startswith(f"{self.provider_id}/"):
                return self.model_id
            return f"{self.provider_id}/{self.model_id}"
        return self.model_id or self.provider_id or "unknown"


class TokenUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: int | None = Field(default=None, ge=0)
    output: int | None = Field(default=None, ge=0)
    reasoning: int | None = Field(default=None, ge=0)
    cache_read: int | None = Field(default=None, ge=0)
    tokens_per_sec: float | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)


class GitEndSignals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    head_commit: str | None = None
    commits_created: list[str] = Field(default_factory=list)
    working_tree_dirty: bool = False
    diff_files_count: int = Field(default=0, ge=0)
    diff_insertions: int = Field(default=0, ge=0)
    diff_deletions: int = Field(default=0, ge=0)
    diff_total_lines: int = Field(default=0, ge=0)
    changed_files: list[str] = Field(default_factory=list)


class CheckRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: CheckKind
    command: str
    exit_code: int | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    ran_at: datetime
    after_last_edit: bool


class Redaction(BaseModel):
    """A secret removed from a text field before the record was written."""

    model_config = ConfigDict(extra="forbid")

    field: str
    kind: str
    count: int = Field(ge=1)


class TaskRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: TaskSchemaVersion = "1.1"
    task_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    source: TaskSource = "opencode-v2"
    run_kind: RunKind = "live"
    session_id: str = Field(min_length=1)
    prompt: str
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    repo: RepoContext
    model: ModelInfo
    started_at: datetime
    ended_at: datetime
    duration_ms: int = Field(ge=0)
    tool_duration_ms: int = Field(default=0, ge=0)
    tokens: TokenUsage | None = None
    turns_count: int = Field(default=0, ge=0)
    tool_calls_total: int = Field(default=0, ge=0)
    tool_errors_count: int = Field(default=0, ge=0)
    git_end: GitEndSignals
    session_status: SessionStatus
    error_message: str | None = None
    last_edit_at: datetime | None = None
    checks: list[CheckRecord] = Field(default_factory=list)
    initial_verdict: Verdict
    verdict_reasons: list[str] = Field(default_factory=list)
    redactions: list[Redaction] = Field(default_factory=list)

    @property
    def is_verbatim(self) -> bool:
        """False when secrets were removed, so the prompt or a command differs from the original."""
        return not self.redactions


class GitPostSessionSignals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commits_after_session: list[str] = Field(default_factory=list)
    branch_merged: bool = False
    default_branch: str | None = None


class PRSignals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1)
    state: PRState
    ci_conclusion: CIConclusion = "unknown"
    merged_at: datetime | None = None


class SurvivalSignals(BaseModel):
    """How much of a live task's committed work still exists on the default branch."""

    model_config = ConfigDict(extra="forbid")

    default_branch: str
    days_since_session: int = Field(ge=0)
    on_default_branch: bool
    lines_added: int = Field(ge=0)
    lines_surviving: int = Field(ge=0)
    reverted: bool = False


class EnrichmentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = "1.0"
    enrichment_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    checked_at: datetime
    git_post_session: GitPostSessionSignals
    pr: PRSignals | None = None
    survival: SurvivalSignals | None = None


class HiddenTestFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    blob_sha: str = Field(min_length=1)


class HiddenTestSpec(BaseModel):
    """Validated hidden tests mined from a case's accepted solution (append-only)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = "1.0"
    spec_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    repo_name: str
    base_commit: str = Field(min_length=1)
    accepted_commit: str = Field(min_length=1)
    test_files: list[HiddenTestFile] = Field(min_length=1)
    test_command: str = Field(min_length=1)
    setup_command: str | None = None
    runs: int = Field(ge=1)
    fail_before_exit_code: int | None = None
    pass_after_exit_codes: list[int | None] = Field(default_factory=list)
    valid: bool
    invalid_reason: HiddenTestInvalidReason | None = None
    created_at: datetime
