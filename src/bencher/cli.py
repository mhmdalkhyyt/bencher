"""Command-line interface for bencher."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from bencher.dataset import BenchmarkCase, export_benchmark_dataset, load_benchmark_cases
from bencher.enricher import enrich_task_from_git
from bencher.heuristics import evaluate_task, latest_enrichment_by_task
from bencher.ranking import RankingWeights, fetch_best_model, rank_models
from bencher.storage import (
    append_enrichment,
    append_hidden_test_spec,
    default_data_dir,
    load_enrichments,
    load_hidden_test_specs,
    load_tasks,
)
from bencher.verification import (
    DEFAULT_TEST_GLOBS,
    PREREQ_COMMITTED,
    PREREQ_HAS_TESTS,
    CasePrereqs,
    MiningConfig,
    check_case_prereqs,
    mine_hidden_tests,
    resolve_repo_dir,
)


def _parse_pairs(values: list[str] | None, flag: str) -> dict[str, list[str]]:
    """Parse repeated `name=value` flags into {name: [values]}."""
    pairs: dict[str, list[str]] = {}
    for raw in values or []:
        name, sep, value = raw.partition("=")
        if not sep or not name.strip() or not value.strip():
            raise SystemExit(f"{flag} expects name=value, got {raw!r}")
        pairs.setdefault(name.strip(), []).append(value.strip())
    return pairs


def _single(pairs: dict[str, list[str]]) -> dict[str, str]:
    return {name: values[-1] for name, values in pairs.items()}


def _load_cases_arg(args: argparse.Namespace) -> list[BenchmarkCase] | None:
    path = Path(args.cases)
    if not path.exists():
        print(f"Cases file not found: {path}. Run `bencher dataset export` first.", file=sys.stderr)
        return None
    cases = load_benchmark_cases(path)
    if args.case_id:
        wanted = set(args.case_id)
        cases = [c for c in cases if c.case_id in wanted]
    return cases


def _prereqs_for(
    cases: list[BenchmarkCase], args: argparse.Namespace
) -> list[tuple[BenchmarkCase, CasePrereqs]]:
    repos = {name: Path(p) for name, p in _single(_parse_pairs(args.repo, "--repo")).items()}
    globs = _parse_pairs(args.test_glob, "--test-glob")
    results = []
    for case in cases:
        repo_dir = resolve_repo_dir(case, repos)
        case_globs = globs.get(case.repo_name, list(DEFAULT_TEST_GLOBS))
        results.append((case, check_case_prereqs(case, repo_dir, case_globs)))
    return results


def _cmd_case_check(args: argparse.Namespace) -> int:
    cases = _load_cases_arg(args)
    if cases is None:
        return 2
    results = _prereqs_for(cases, args)
    ready = 0
    for case, prereqs in results:
        line = f"{case.case_id}  {case.repo_name:<20} {prereqs.describe()}"
        if prereqs.notes:
            line += f"  ({'; '.join(prereqs.notes)})"
        if prereqs.ready:
            ready += 1
            print(line)
        else:
            print(f"WARNING {line}")
    print(f"{ready} of {len(results)} case(s) ready for hidden-test grading.")
    print("Note: 'pushed' reflects remote branches as of your last `git fetch`.")
    return 1 if args.strict and ready < len(results) else 0


def _cmd_dataset_mine_tests(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    cases = _load_cases_arg(args)
    if cases is None:
        return 2
    test_cmds = _single(_parse_pairs(args.test_cmd, "--test-cmd"))
    setups = _single(_parse_pairs(args.setup, "--setup"))
    existing, _ = load_hidden_test_specs(data_dir)
    done = {(spec.case_id, spec.accepted_commit) for spec in existing}

    counts: Counter[str] = Counter()
    for case, prereqs in _prereqs_for(cases, args):
        blocking = [m for m in prereqs.missing if m in (PREREQ_COMMITTED, PREREQ_HAS_TESTS)]
        if blocking:
            print(f"WARNING skip {case.case_id}: {prereqs.describe()}")
            counts["skipped"] += 1
            continue
        if prereqs.missing:
            print(f"WARNING {case.case_id}: {prereqs.describe()} (mining anyway)")
        if (case.case_id, prereqs.accepted_commit) in done and not args.force:
            counts["already_mined"] += 1
            continue
        test_cmd = test_cmds.get(case.repo_name)
        if not test_cmd:
            print(f"skip {case.case_id}: no --test-cmd for repo '{case.repo_name}'")
            counts["skipped"] += 1
            continue
        config = MiningConfig(
            test_command=test_cmd,
            setup_command=setups.get(case.repo_name),
            runs=args.runs,
            timeout_s=args.timeout,
            worktree_root=Path(args.worktree_dir) if args.worktree_dir else None,
        )
        try:
            spec = mine_hidden_tests(case, prereqs, config)
        except (RuntimeError, ValueError) as exc:
            print(f"ERROR {case.case_id}: {exc}", file=sys.stderr)
            counts["errors"] += 1
            continue
        append_hidden_test_spec(spec, data_dir=data_dir)
        status = "valid" if spec.valid else f"invalid ({spec.invalid_reason})"
        print(f"{case.case_id}: {len(spec.test_files)} test file(s), {status}")
        counts["valid" if spec.valid else "invalid"] += 1

    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "nothing to do"
    print(f"Mining finished: {summary}")
    return 1 if counts["errors"] else 0


def _cmd_validate(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, task_errors = load_tasks(data_dir)
    enrichments, enrich_errors = load_enrichments(data_dir)
    specs, spec_errors = load_hidden_test_specs(data_dir)
    total_errors = len(task_errors) + len(enrich_errors) + len(spec_errors)

    print(
        f"Validated {len(tasks)} task(s), {len(enrichments)} enrichment(s) and "
        f"{len(specs)} hidden-test spec(s) in {data_dir} ({total_errors} error(s))."
    )
    for err in (*task_errors, *enrich_errors, *spec_errors):
        print(f"ERROR {err.path}:{err.line_number}: {err.message}", file=sys.stderr)
    return 1 if total_errors else 0


def _cmd_stats(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, _ = load_tasks(data_dir)
    enrichments, _ = load_enrichments(data_dir)
    latest_enrich = latest_enrichment_by_task(enrichments)

    results = [evaluate_task(task, latest_enrich.get(task.task_id)) for task in tasks]
    verdicts = Counter(r.verdict for r in results)
    grades = Counter(r.evidence_grade for r in results)
    unique_cases = len({t.case_id for t in tasks})
    clean_cases = len({t.case_id for t in tasks if t.repo.base_commit and not t.repo.base_dirty})

    print(f"Data directory : {data_dir}")
    print(f"Total tasks    : {len(tasks)}")
    print(f"Unique cases   : {unique_cases} ({clean_cases} clean replayable)")
    for verdict in ("completed", "likely_completed", "partial", "failed", "no_op"):
        print(f"  {verdict:<18}: {verdicts.get(verdict, 0)}")
    print("Evidence grade :")
    for grade in ("strong", "medium", "weak", "none"):
        print(f"  {grade:<18}: {grades.get(grade, 0)}")
    return 0


def _cmd_rank(args: argparse.Namespace, *, best_only: bool) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, _ = load_tasks(data_dir)
    enrichments, _ = load_enrichments(data_dir)
    weights = RankingWeights(
        completion=args.w_completion,
        code_minimality=args.w_diff,
        execution_speed=args.w_speed,
    )

    if best_only:
        best = fetch_best_model(
            tasks,
            enrichments,
            min_tasks=args.min_tasks,
            shared_cases_only=args.shared_only,
            weights=weights,
        )
        if best is None:
            print("No eligible models found.", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(best.to_dict(), indent=2))
        else:
            print(f"Best model: {best.model}")
            print(
                f"  Score={best.composite_score:.3f} | "
                f"Completion={best.completion_rate * 100:.1f}% ({best.coding_tasks} coding tasks) | "
                f"Median diff={best.median_diff_lines} lines | "
                f"Median time={best.median_duration_ms} ms"
            )
        return 0

    ranked = rank_models(
        tasks,
        enrichments,
        min_tasks=args.min_tasks,
        shared_cases_only=args.shared_only,
        weights=weights,
    )
    if args.json:
        print(json.dumps([item.to_dict() for item in ranked], indent=2))
        return 0

    if not ranked:
        print("No eligible models found.")
        return 0

    header = (
        f"{'Rank':<5} {'Model':<36} {'Score':>6} {'Done%':>7} "
        f"{'Tasks':>5} {'MedDiff':>8} {'MedMs':>8} {'Errs':>6}"
    )
    print(header)
    print("-" * len(header))
    for idx, item in enumerate(ranked, start=1):
        med_diff = f"{item.median_diff_lines:.0f}" if item.median_diff_lines is not None else "-"
        med_ms = f"{item.median_duration_ms:.0f}" if item.median_duration_ms is not None else "-"
        print(
            f"{idx:<5} {item.model:<36} {item.composite_score:>6.3f} "
            f"{item.completion_rate * 100:>6.1f}% {item.coding_tasks:>5} "
            f"{med_diff:>8} {med_ms:>8} {item.mean_tool_errors:>6.2f}"
        )
    return 0


def _cmd_dataset_export(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, _ = load_tasks(data_dir)
    enrichments, _ = load_enrichments(data_dir)
    out_path = Path(args.out)

    cases = export_benchmark_dataset(
        out_path,
        tasks,
        enrichments,
        clean_only=not args.include_dirty,
        coding_only=not args.include_noop,
        completed_only=args.completed_only,
    )
    print(f"Exported {len(cases)} benchmark case(s) to {out_path}")
    return 0


def _cmd_enrich(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, _ = load_tasks(data_dir)
    written = 0
    for task in tasks:
        enrichment = enrich_task_from_git(
            task, survival_days=None if args.no_survival else args.survival_days
        )
        if enrichment is not None:
            append_enrichment(enrichment, data_dir=data_dir)
            written += 1
    print(f"Appended {written} git enrichment record(s) in {data_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bencher",
        description="Automated coding-task benchmark collector and local LLM evaluator.",
    )
    parser.add_argument(
        "--data-dir",
        help="Path to bencher JSONL directory (defaults to BENCHER_DATA_DIR or ~/.bencher/data).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate", help="Validate tasks.jsonl and enrichments.jsonl against schemas.")
    sub.add_parser("stats", help="Show summary counts of recorded tasks and verdicts.")
    enrich = sub.add_parser(
        "enrich", help="Inspect local git repos and append post-session enrichments."
    )
    enrich.add_argument(
        "--survival-days",
        type=int,
        default=7,
        help="Record survival of committed work for live tasks at least this old (default 7).",
    )
    enrich.add_argument("--no-survival", action="store_true", help="Skip survival signals.")

    for cmd_name, help_text in (
        ("best", "Fetch the single best-performing model."),
        ("leaderboard", "Rank all observed models by completion, minimal code changes, and speed."),
    ):
        p = sub.add_parser(cmd_name, help=help_text)
        p.add_argument("--min-tasks", type=int, default=1, help="Minimum coding tasks per model.")
        p.add_argument(
            "--shared-only",
            action="store_true",
            help="Only compare models on benchmark cases attempted by 2+ models.",
        )
        p.add_argument("--w-completion", type=float, default=0.50)
        p.add_argument("--w-diff", type=float, default=0.25)
        p.add_argument("--w-speed", type=float, default=0.25)
        p.add_argument("--json", action="store_true", help="Emit JSON output.")

    ds = sub.add_parser("dataset", help="Manage reproducible benchmark datasets.")
    ds_sub = ds.add_subparsers(dest="dataset_command", required=True)
    ds_exp = ds_sub.add_parser("export", help="Export prompt + base_commit cases to JSONL.")
    ds_exp.add_argument("--out", required=True, help="Output .jsonl file path.")
    ds_exp.add_argument("--include-dirty", action="store_true")
    ds_exp.add_argument("--include-noop", action="store_true")
    ds_exp.add_argument("--completed-only", action="store_true")

    def add_case_selection(p: argparse.ArgumentParser) -> None:
        p.add_argument("--cases", required=True, help="Benchmark cases .jsonl from dataset export.")
        p.add_argument("--case-id", action="append", help="Only this case (repeatable).")
        p.add_argument(
            "--repo", action="append", help="name=path of a source repo (repeatable)."
        )
        p.add_argument(
            "--test-glob",
            action="append",
            help="name=glob marking test files for a repo (repeatable; replaces defaults).",
        )

    ds_mine = ds_sub.add_parser(
        "mine-tests",
        help="Validate test files from accepted commits as hidden tests (fail before, pass after).",
    )
    add_case_selection(ds_mine)
    ds_mine.add_argument(
        "--test-cmd",
        action="append",
        help='name=command per repo; {files} is replaced by the test paths, e.g. '
        '"demo=uv run pytest {files}".',
    )
    ds_mine.add_argument("--setup", action="append", help="name=command run before tests.")
    ds_mine.add_argument("--runs", type=int, default=3, help="Passing runs required (default 3).")
    ds_mine.add_argument(
        "--timeout", type=float, default=600, help="Seconds per command (default 600)."
    )
    ds_mine.add_argument("--worktree-dir", help="Where temporary worktrees are created.")
    ds_mine.add_argument("--force", action="store_true", help="Re-mine already mined cases.")

    case = sub.add_parser("case", help="Inspect benchmark cases.")
    case_sub = case.add_subparsers(dest="case_command", required=True)
    case_check = case_sub.add_parser(
        "check",
        help="Warn when a case is not committed, has no tests, or is not pushed (read-only).",
    )
    add_case_selection(case_check)
    case_check.add_argument(
        "--strict", action="store_true", help="Exit non-zero when any case is not ready."
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "validate":
        return _cmd_validate(args)
    if args.command == "stats":
        return _cmd_stats(args)
    if args.command == "best":
        return _cmd_rank(args, best_only=True)
    if args.command == "leaderboard":
        return _cmd_rank(args, best_only=False)
    if args.command == "enrich":
        return _cmd_enrich(args)
    if args.command == "dataset" and args.dataset_command == "export":
        return _cmd_dataset_export(args)
    if args.command == "dataset" and args.dataset_command == "mine-tests":
        return _cmd_dataset_mine_tests(args)
    if args.command == "case" and args.case_command == "check":
        return _cmd_case_check(args)

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
