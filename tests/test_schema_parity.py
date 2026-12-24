"""Cross-language parity test: validates TypeScript plugin output against JSON Schema & Pydantic."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import jsonschema
import pytest

from bencher.models import TaskRecord, compute_case_id, compute_prompt_sha256

ROOT = Path(__file__).resolve().parent.parent
TASK_SCHEMA_PATH = ROOT / "schema" / "task_record.schema.json"
PLUGIN_DIR = ROOT / "plugin"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for TS parity test")
def test_typescript_plugin_record_matches_json_schema_and_python_model(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True
    )
    (repo / "main.py").write_text("print('hi')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    data_dir = tmp_path / "data"
    script = f"""
import {{ SessionTaskTracker }} from {(PLUGIN_DIR / "src" / "index.ts").as_uri()!r};
import fs from "node:fs";
import path from "node:path";

const repoDir = {str(repo)!r};
const dataDir = {str(data_dir)!r};
const tracker = new SessionTaskTracker({{ cwd: repoDir, options: {{ dataDir, autoRecord: true }} }});
tracker.handlePrompt({{ sessionID: "parity-1", messageID: "u1", prompt: {{ text: "Add greeting helper" }} }});
tracker.handleEvent({{ type: "session.step.started", data: {{ sessionID: "parity-1", assistantMessageID: "a1", agent: "build", model: {{ providerID: "ollama", id: "qwen2.5-coder:32b" }} }} }});
tracker.handleToolBefore({{ sessionID: "parity-1", id: "e1", tool: "edit", input: {{}} }});
fs.appendFileSync(path.join(repoDir, "main.py"), "def greet(): return 'hello'\\n", "utf8");
tracker.handleToolAfter({{ sessionID: "parity-1", id: "e1", tool: "edit", input: {{}}, status: "completed", result: {{}} }});
tracker.handleToolBefore({{ sessionID: "parity-1", id: "t1", tool: "shell", input: {{ command: "pytest" }} }});
tracker.handleToolAfter({{ sessionID: "parity-1", id: "t1", tool: "shell", input: {{ command: "pytest" }}, status: "completed", result: {{ output: {{ exitCode: 0 }} }} }});
tracker.handleEvent({{ type: "session.idle", data: {{ sessionID: "parity-1" }} }});
"""
    subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )

    jsonl_path = data_dir / "tasks.jsonl"
    assert jsonl_path.exists()
    raw = json.loads(jsonl_path.read_text(encoding="utf-8").strip())

    # 1. Validate against canonical JSON Schema
    schema = json.loads(TASK_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(instance=raw, schema=schema)

    # 2. Validate against Python Pydantic model
    record = TaskRecord.model_validate(raw)
    assert record.prompt == "Add greeting helper"
    assert record.prompt_sha256 == compute_prompt_sha256(record.prompt)
    assert record.case_id == compute_case_id(
        record.repo.name,
        record.repo.remote_url,
        record.repo.base_commit,
        record.prompt_sha256,
    )
    assert record.initial_verdict == "completed"
    assert record.git_end.diff_files_count == 1
    assert record.git_end.diff_insertions == 1
