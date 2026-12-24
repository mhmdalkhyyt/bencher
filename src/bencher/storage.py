"""Append-only JSONL storage helpers for tasks and enrichments."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from bencher.models import EnrichmentRecord, HiddenTestSpec, TaskRecord

T = TypeVar("T", bound=BaseModel)

TASKS_FILENAME = "tasks.jsonl"
ENRICHMENTS_FILENAME = "enrichments.jsonl"
HIDDEN_TESTS_FILENAME = "hidden_tests.jsonl"


@dataclass(frozen=True)
class ParseError:
    path: Path
    line_number: int
    message: str


def default_data_dir() -> Path:
    """Resolve the central bencher data directory."""
    env_dir = os.environ.get("BENCHER_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".bencher" / "data"


def tasks_path(data_dir: Path | None = None) -> Path:
    return (data_dir or default_data_dir()) / TASKS_FILENAME


def enrichments_path(data_dir: Path | None = None) -> Path:
    return (data_dir or default_data_dir()) / ENRICHMENTS_FILENAME


def hidden_tests_path(data_dir: Path | None = None) -> Path:
    return (data_dir or default_data_dir()) / HIDDEN_TESTS_FILENAME


def append_record(path: Path, record: BaseModel) -> None:
    """Append a single validated record as one UTF-8 JSON line without mutating prior lines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = record.model_dump_json() + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()


def append_task(record: TaskRecord, data_dir: Path | None = None) -> Path:
    target = tasks_path(data_dir)
    append_record(target, record)
    return target


def append_enrichment(record: EnrichmentRecord, data_dir: Path | None = None) -> Path:
    target = enrichments_path(data_dir)
    append_record(target, record)
    return target


KNOWN_SCHEMA_VERSIONS = ("1.0", "1.1")


def _version_hint(raw_line: str) -> str | None:
    """Explain a failure caused by a record from a newer bencher instead of a raw error."""
    try:
        version = json.loads(raw_line).get("schema_version")
    except (ValueError, AttributeError):
        return None
    if isinstance(version, str) and version not in KNOWN_SCHEMA_VERSIONS:
        return (
            f"schema_version {version} is newer than this bencher understands "
            f"({', '.join(KNOWN_SCHEMA_VERSIONS)}); upgrade bencher to read it"
        )
    return None


def load_jsonl(path: Path, model_cls: type[T]) -> tuple[list[T], list[ParseError]]:
    """Stream a JSONL file into validated models, collecting line-level errors without aborting."""
    if not path.exists():
        return [], []

    records: list[T] = []
    errors: list[ParseError] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                records.append(model_cls.model_validate_json(stripped))
            except ValidationError as exc:
                errors.append(
                    ParseError(
                        path=path,
                        line_number=line_number,
                        message=_version_hint(stripped) or str(exc),
                    )
                )
    return records, errors


def load_tasks(data_dir: Path | None = None) -> tuple[list[TaskRecord], list[ParseError]]:
    return load_jsonl(tasks_path(data_dir), TaskRecord)


def load_enrichments(
    data_dir: Path | None = None,
) -> tuple[list[EnrichmentRecord], list[ParseError]]:
    return load_jsonl(enrichments_path(data_dir), EnrichmentRecord)


def append_hidden_test_spec(record: HiddenTestSpec, data_dir: Path | None = None) -> Path:
    target = hidden_tests_path(data_dir)
    append_record(target, record)
    return target


def load_hidden_test_specs(
    data_dir: Path | None = None,
) -> tuple[list[HiddenTestSpec], list[ParseError]]:
    return load_jsonl(hidden_tests_path(data_dir), HiddenTestSpec)
