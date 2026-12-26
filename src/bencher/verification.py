"""Case verification: prerequisite checks and hidden-test mining from accepted solutions.

Everything here reads the user's source repository but never changes it. Work that needs a
checkout (running setup and tests) happens in a temporary, detached git worktree that is
always removed afterwards.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from bencher.dataset import BenchmarkCase
from bencher.models import HiddenTestFile, HiddenTestSpec

DEFAULT_TEST_GLOBS: tuple[str, ...] = (
    "tests/**",
    "test/**",
    "**/__tests__/**",
    "**/test_*.py",
    "**/*_test.py",
    "**/*_test.go",
    "**/*.test.{js,jsx,ts,tsx,mjs,cjs}",
    "**/*.spec.{js,jsx,ts,tsx,mjs,cjs}",
)

PREREQ_COMMITTED = "committed"
PREREQ_HAS_TESTS = "has_tests"
PREREQ_PUSHED = "pushed"


# --------------------------------------------------------------------------- git helpers


def run_git(repo_dir: Path, *args: str, timeout: float = 30) -> tuple[int, str]:
    """Run git and return (exit_code, stdout). Never raises for git or OS failures."""
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return completed.returncode, completed.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _git_bytes(repo_dir: Path, *args: str) -> bytes | None:
    try:
        completed = subprocess.run(
            ["git", *args], cwd=repo_dir, capture_output=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout if completed.returncode == 0 else None


def commit_exists(repo_dir: Path, sha: str) -> bool:
    code, _ = run_git(repo_dir, "cat-file", "-e", f"{sha}^{{commit}}")
    return code == 0


def is_ancestor(repo_dir: Path, ancestor: str, descendant: str) -> bool:
    code, _ = run_git(repo_dir, "merge-base", "--is-ancestor", ancestor, descendant)
    return code == 0


def is_pushed(repo_dir: Path, sha: str) -> bool:
    """True when sha is reachable from any remote-tracking branch (as of the last fetch)."""
    code, out = run_git(repo_dir, "branch", "-r", "--contains", sha)
    return code == 0 and bool(out.strip())


def changed_paths(repo_dir: Path, base: str, head: str) -> list[str]:
    """Paths added or modified between base and head (deleted files cannot be overlaid)."""
    code, out = run_git(
        repo_dir, "diff", "--name-only", "--no-renames", "--diff-filter=AM", base, head
    )
    if code != 0:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def blob_sha(repo_dir: Path, commit: str, path: str) -> str | None:
    code, out = run_git(repo_dir, "rev-parse", f"{commit}:{path}")
    return out if code == 0 and out else None


# --------------------------------------------------------------------------- test globs


def _expand_braces(pattern: str) -> list[str]:
    match = re.search(r"\{([^{}]*)\}", pattern)
    if not match:
        return [pattern]
    head, tail = pattern[: match.start()], pattern[match.end() :]
    expanded: list[str] = []
    for option in match.group(1).split(","):
        expanded.extend(_expand_braces(head + option + tail))
    return expanded


@lru_cache(maxsize=256)
def _glob_regex(pattern: str) -> re.Pattern[str]:
    """Translate a gitignore-style glob (`**`, `*`, `?`) into an anchored regex."""
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(f"^{out}$")


def matches_any_glob(path: str, globs: Sequence[str]) -> bool:
    normalized = path.replace("\\", "/")
    return any(
        _glob_regex(expanded).match(normalized)
        for pattern in globs
        for expanded in _expand_braces(pattern)
    )


def select_test_files(paths: Sequence[str], globs: Sequence[str] = DEFAULT_TEST_GLOBS) -> list[str]:
    return sorted(p for p in paths if matches_any_glob(p, globs))


# --------------------------------------------------------------------------- prerequisites


@dataclass(frozen=True)
class CasePrereqs:
    case_id: str
    repo_dir: Path | None
    accepted_commit: str | None
    test_files: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return not self.missing

    def describe(self) -> str:
        if self.ready:
            return "ready"
        return "missing: " + ", ".join(self.missing)


def resolve_repo_dir(case: BenchmarkCase, repo_overrides: dict[str, Path]) -> Path | None:
    """Pick the source repository for a case: a --repo override, else the recorded root."""
    candidate = repo_overrides.get(case.repo_name)
    if candidate is None and case.repo_root:
        candidate = Path(case.repo_root)
    if candidate is None or not candidate.exists():
        return None
    code, _ = run_git(candidate, "rev-parse", "--is-inside-work-tree")
    return candidate if code == 0 else None


def check_case_prereqs(
    case: BenchmarkCase,
    repo_dir: Path | None,
    test_globs: Sequence[str] = DEFAULT_TEST_GLOBS,
) -> CasePrereqs:
    """Report whether a case is committed, has tests and is pushed. Read-only."""
    if repo_dir is None:
        return CasePrereqs(
            case_id=case.case_id,
            repo_dir=None,
            accepted_commit=case.accepted_commit,
            missing=(PREREQ_COMMITTED,),
            notes=(f"repository '{case.repo_name}' not found; pass --repo name=path",),
        )

    accepted = case.accepted_commit
    if not accepted:
        return CasePrereqs(
            case_id=case.case_id,
            repo_dir=repo_dir,
            accepted_commit=None,
            missing=(PREREQ_COMMITTED,),
            notes=("no commit recorded for this task",),
        )
    if not commit_exists(repo_dir, accepted) or not commit_exists(repo_dir, case.base_commit):
        return CasePrereqs(
            case_id=case.case_id,
            repo_dir=repo_dir,
            accepted_commit=accepted,
            missing=(PREREQ_COMMITTED,),
            notes=("accepted or base commit is not in the local repository",),
        )
    if accepted == case.base_commit or not is_ancestor(repo_dir, case.base_commit, accepted):
        return CasePrereqs(
            case_id=case.case_id,
            repo_dir=repo_dir,
            accepted_commit=accepted,
            missing=(PREREQ_COMMITTED,),
            notes=("accepted commit does not descend from base_commit",),
        )

    missing: list[str] = []
    test_files = select_test_files(changed_paths(repo_dir, case.base_commit, accepted), test_globs)
    if not test_files:
        missing.append(PREREQ_HAS_TESTS)
    if not is_pushed(repo_dir, accepted):
        missing.append(PREREQ_PUSHED)
    return CasePrereqs(
        case_id=case.case_id,
        repo_dir=repo_dir,
        accepted_commit=accepted,
        test_files=tuple(test_files),
        missing=tuple(missing),
    )


# --------------------------------------------------------------------------- shell runner


@dataclass(frozen=True)
class ShellResult:
    exit_code: int | None
    duration_ms: int
    timed_out: bool = False


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        proc.kill()


def run_shell(command: str, cwd: Path, timeout: float) -> ShellResult:
    """Run a user-supplied shell command, killing the whole process tree on timeout."""
    kwargs: dict[str, object] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kwargs["start_new_session"] = True
    started = time.monotonic()
    try:
        # shell=True: commands are the user's own setup/test strings from their config.
        proc = subprocess.Popen(
            command,
            shell=True,
            cwd=cwd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            **kwargs,  # type: ignore[arg-type]
        )
    except OSError:
        return ShellResult(exit_code=None, duration_ms=0)
    try:
        code = proc.wait(timeout=timeout)
        return ShellResult(exit_code=code, duration_ms=int((time.monotonic() - started) * 1000))
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        proc.wait()
        return ShellResult(
            exit_code=None,
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=True,
        )


def quote_paths(paths: Sequence[str]) -> str:
    if sys.platform == "win32":
        return subprocess.list2cmdline(list(paths))
    return " ".join(shlex.quote(p) for p in paths)


def render_test_command(template: str, test_files: Sequence[str]) -> str:
    """Substitute {files} with the quoted hidden test paths, or append them if absent."""
    quoted = quote_paths(test_files)
    if "{files}" in template:
        return template.replace("{files}", quoted)
    return f"{template} {quoted}"


# --------------------------------------------------------------------------- worktrees


class Worktree:
    """A temporary detached worktree of repo_dir; removed on exit even after errors."""

    def __init__(self, repo_dir: Path, commit: str, root: Path | None = None) -> None:
        self.repo_dir = repo_dir
        self.commit = commit
        self.root = root
        self.path: Path | None = None
        self._parent: Path | None = None

    def __enter__(self) -> Path:
        if self.root is not None:
            self.root.mkdir(parents=True, exist_ok=True)
        self._parent = Path(tempfile.mkdtemp(prefix="bencher-", dir=self.root))
        self.path = self._parent / "wt"
        code, _ = run_git(
            self.repo_dir, "worktree", "add", "--detach", str(self.path), self.commit, timeout=300
        )
        if code != 0:
            shutil.rmtree(self._parent, ignore_errors=True)
            raise RuntimeError(f"git worktree add failed for {self.commit}")
        return self.path

    def checkout(self, commit: str) -> bool:
        assert self.path is not None
        code, _ = run_git(self.path, "checkout", "--force", "--detach", commit, timeout=300)
        if code != 0:
            return False
        # Drop untracked files (the overlaid tests) but keep ignored ones such as
        # node_modules or .venv created by the setup command.
        code, _ = run_git(self.path, "clean", "-fd", timeout=300)
        return code == 0

    def __exit__(self, *exc: object) -> None:
        if self.path is not None:
            run_git(self.repo_dir, "worktree", "remove", "--force", str(self.path), timeout=300)
        if self._parent is not None:
            shutil.rmtree(self._parent, ignore_errors=True)
        run_git(self.repo_dir, "worktree", "prune")


# --------------------------------------------------------------------------- mining


@dataclass
class MiningConfig:
    test_command: str
    setup_command: str | None = None
    runs: int = 3
    timeout_s: float = 600
    worktree_root: Path | None = None


def _overlay_files(repo_dir: Path, commit: str, files: Sequence[str], target: Path) -> bool:
    for rel in files:
        content = _git_bytes(repo_dir, "show", f"{commit}:{rel}")
        if content is None:
            return False
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    return True


def mine_hidden_tests(
    case: BenchmarkCase,
    prereqs: CasePrereqs,
    config: MiningConfig,
) -> HiddenTestSpec:
    """Validate a case's test files fail before the change and pass after it.

    Requires `prereqs` to have an accepted commit and test files. The source repository is
    only read; all commands run in a temporary worktree.
    """
    if prereqs.repo_dir is None or not prereqs.accepted_commit or not prereqs.test_files:
        raise ValueError("case is missing a repository, accepted commit or test files")
    repo_dir = prereqs.repo_dir
    accepted = prereqs.accepted_commit
    files = list(prereqs.test_files)

    blobs: list[HiddenTestFile] = []
    for rel in files:
        sha = blob_sha(repo_dir, accepted, rel)
        if sha is None:
            raise ValueError(f"cannot read {rel} at {accepted}")
        blobs.append(HiddenTestFile(path=rel, blob_sha=sha))

    command = render_test_command(config.test_command, files)
    pass_after: list[int | None] = []

    worktree = Worktree(repo_dir, case.base_commit, config.worktree_root)
    with worktree:
        fail_before, reason = _validate_in_worktree(
            worktree, accepted, files, command, config, pass_after
        )

    valid = reason is None
    return HiddenTestSpec(
        spec_id=str(uuid.uuid4()),
        case_id=case.case_id,
        repo_name=case.repo_name,
        base_commit=case.base_commit,
        accepted_commit=accepted,
        test_files=blobs,
        test_command=config.test_command,
        setup_command=config.setup_command,
        runs=config.runs,
        fail_before_exit_code=fail_before,
        pass_after_exit_codes=pass_after,
        valid=valid,
        invalid_reason=reason,  # type: ignore[arg-type]
        created_at=datetime.now(UTC),
    )


def _validate_in_worktree(
    worktree: Worktree,
    accepted: str,
    files: Sequence[str],
    command: str,
    config: MiningConfig,
    pass_after: list[int | None],
) -> tuple[int | None, str | None]:
    """Run fail-before then pass-after. Returns (fail_before_exit_code, invalid_reason)."""
    assert worktree.path is not None
    repo_dir, wt_path = worktree.repo_dir, worktree.path
    # Phase 1: base_commit + accepted test files must fail.
    if not _overlay_files(repo_dir, accepted, files, wt_path):
        return None, "missing_test_file"
    if config.setup_command:
        setup = run_shell(config.setup_command, wt_path, config.timeout_s)
        if setup.timed_out:
            return None, "timeout"
        if setup.exit_code != 0:
            return None, "setup_failed"
    before = run_shell(command, wt_path, config.timeout_s)
    if before.timed_out:
        return None, "timeout"
    if before.exit_code == 0:
        return 0, "passes_before_change"

    # Phase 2: accepted_commit must pass on every run.
    if not worktree.checkout(accepted):
        return before.exit_code, "missing_test_file"
    if config.setup_command:
        setup = run_shell(config.setup_command, wt_path, config.timeout_s)
        if setup.timed_out:
            return before.exit_code, "timeout"
        if setup.exit_code != 0:
            return before.exit_code, "setup_failed"
    for _ in range(config.runs):
        result = run_shell(command, wt_path, config.timeout_s)
        pass_after.append(result.exit_code)
        if result.timed_out:
            return before.exit_code, "timeout"
    passes = sum(1 for code in pass_after if code == 0)
    if passes == len(pass_after):
        return before.exit_code, None
    if passes == 0:
        return before.exit_code, "fails_after_change"
    return before.exit_code, "flaky"
