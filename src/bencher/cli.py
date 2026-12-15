"""Command-line interface for bencher."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from bencher.dataset import export_benchmark_dataset
from bencher.enricher import enrich_task_from_git
from bencher.heuristics import evaluate_task, latest_enrichment_by_task
from bencher.ranking import RankingWeights, fetch_best_model, rank_models
from bencher.storage import (
    append_enrichment,
    default_data_dir,
    load_enrichments,
    load_tasks,
)


def _cmd_validate(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, task_errors = load_tasks(data_dir)
    enrichments, enrich_errors = load_enrichments(data_dir)
    total_errors = len(task_errors) + len(enrich_errors)

    print(
        f"Validated {len(tasks)} task(s) and {len(enrichments)} enrichment(s) "
        f"in {data_dir} ({total_errors} error(s))."
    )
    for err in (*task_errors, *enrich_errors):
        print(f"ERROR {err.path}:{err.line_number}: {err.message}", file=sys.stderr)
    return 1 if total_errors else 0


def _cmd_stats(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    tasks, _ = load_tasks(data_dir)
    enrichments, _ = load_enrichments(data_dir)
    latest_enrich = latest_enrichment_by_task(enrichments)

    verdicts = Counter(
        evaluate_task(task, latest_enrich.get(task.task_id)).verdict for task in tasks
    )
    unique_cases = len({t.case_id for t in tasks})
    clean_cases = len({t.case_id for t in tasks if t.repo.base_commit and not t.repo.base_dirty})

    print(f"Data directory : {data_dir}")
    print(f"Total tasks    : {len(tasks)}")
    print(f"Unique cases   : {unique_cases} ({clean_cases} clean replayable)")
    for verdict in ("completed", "likely_completed", "partial", "failed", "no_op"):
        print(f"  {verdict:<18}: {verdicts.get(verdict, 0)}")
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
        enrichment = enrich_task_from_git(task)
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
    sub.add_parser("enrich", help="Inspect local git repos and append post-session enrichments.")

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

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
