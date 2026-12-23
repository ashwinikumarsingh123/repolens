from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

from app.analyzer.cloner import RepoValidationError, cloned_repo
from app.analyzer.graph import build_dependency_graph
from app.analyzer.parser import parse_snapshot
from app.analyzer.scorer import score_repository

ProgressCallback = Callable[[str, int, str], None]


def _emit(
    callback: ProgressCallback | None,
    stage: str,
    percent: int,
    message: str,
) -> None:
    if callback is not None:
        callback(stage, percent, message)


def analyze_repository(
    repo_url: str,
    progress_callback: ProgressCallback | None = None,
) -> dict:
    """Run the full Phase 1 static analysis pipeline and return a JSON-ready report.

    All repository files are read strictly as text inside a temporary directory
    that is deleted automatically when `cloned_repo()` exits.
    """
    started = time.perf_counter()

    _emit(progress_callback, "cloning", 15, "Validating URL and shallow-cloning repository...")
    with cloned_repo(repo_url) as snapshot:
        _emit(
            progress_callback,
            "parsing",
            45,
            f"Parsing {len(snapshot.source_files)} source file(s) with tree-sitter and lizard...",
        )
        parsed_files = parse_snapshot(snapshot)

        _emit(progress_callback, "graphing", 70, "Building import graph and detecting cycles...")
        dep_graph = build_dependency_graph(parsed_files)

        _emit(progress_callback, "scoring", 88, "Computing deterministic 100-point scorecard...")
        # Must run inside `with cloned_repo(...)` before temp directory cleanup
        scorecard = score_repository(snapshot, parsed_files, dep_graph)

        lang_counts = Counter(pf.language for pf in parsed_files)
        primary_language = lang_counts.most_common(1)[0][0] if lang_counts else "unknown"
        test_file_count = sum(1 for pf in parsed_files if pf.has_tests_flag)
        total_nloc = sum(pf.loc for pf in parsed_files)
        total_functions = sum(pf.function_count for pf in parsed_files)

        files_payload = [
            {
                "path": pf.rel_path,
                "language": pf.language,
                "loc": pf.loc,
                "total_lines": pf.total_lines,
                "function_count": pf.function_count,
                "avg_complexity": pf.avg_complexity,
                "max_complexity": pf.max_complexity,
                "has_tests_flag": pf.has_tests_flag,
                "fan_in": dep_graph.fan_in.get(pf.rel_path, 0),
                "fan_out": dep_graph.fan_out.get(pf.rel_path, 0),
                "external_imports": dep_graph.external_imports.get(pf.rel_path, []),
                "functions": [asdict(fn) for fn in pf.functions],
            }
            for pf in parsed_files
        ]

        hotspots = [
            {
                "path": pf.rel_path,
                "name": fn.name,
                "start_line": fn.start_line,
                "end_line": fn.end_line,
                "nloc": fn.nloc,
                "complexity": fn.complexity,
                "parameter_count": fn.parameter_count,
            }
            for pf in parsed_files
            for fn in pf.functions
        ]
        hotspots.sort(key=lambda item: (item["complexity"], item["nloc"]), reverse=True)

        duration_ms = int((time.perf_counter() - started) * 1000)

        report = {
            "repository": {
                "owner": snapshot.owner,
                "name": snapshot.name,
                "url": snapshot.url,
                "commit_sha": snapshot.commit_sha,
                "primary_language": primary_language,
                "languages": dict(sorted(lang_counts.items())),
                "total_size_bytes": snapshot.total_size_bytes,
                "source_file_count": len(parsed_files),
                "test_file_count": test_file_count,
                "total_nloc": total_nloc,
                "total_functions": total_functions,
                "skipped_large_files": snapshot.skipped_large_files,
                "flags": {
                    "has_readme": snapshot.has_readme,
                    "has_gitignore": snapshot.has_gitignore,
                    "has_license": snapshot.has_license,
                    "has_env_example": snapshot.has_env_example,
                    "has_ci_workflow": snapshot.has_ci_workflow,
                    "manifests": snapshot.manifests,
                },
                "analyzed_at": datetime.now(timezone.utc).isoformat(),
                "duration_ms": duration_ms,
            },
            "scorecard": scorecard.to_dict(),
            "files": files_payload,
            "dependencies": [asdict(edge) for edge in dep_graph.edges],
            "graph": dep_graph.to_react_flow(parsed_files),
            "hotspots": hotspots[:10],
        }

    _emit(progress_callback, "ready", 100, "Analysis complete.")
    return report


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run RepoLens static analysis on a public GitHub repository."
    )
    parser.add_argument("repo_url", help="Public GitHub URL (https://github.com/owner/repo)")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional path to save the full JSON report (e.g. tmp_repos/report.json).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print raw JSON to stdout instead of the human summary.",
    )
    return parser


def main() -> int:
    args = _build_arg_parser().parse_args()

    def cli_progress(stage: str, percent: int, message: str) -> None:
        if not args.json:
            print(f"[{percent:3d}%] ({stage}) {message}")

    try:
        report = analyze_repository(args.repo_url, progress_callback=cli_progress)
    except RepoValidationError as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return 1

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    repo = report["repository"]
    score = report["scorecard"]
    graph = report["graph"]

    print(f"\n=== RepoLens Report: {repo['owner']}/{repo['name']} ===")
    print(
        f"Commit: {repo['commit_sha'][:12]} | Primary: {repo['primary_language']} | "
        f"Time: {repo['duration_ms']} ms"
    )
    print(
        f"Files: {repo['source_file_count']} (tests: {repo['test_file_count']}) | "
        f"NLOC: {repo['total_nloc']} | Functions: {repo['total_functions']}"
    )
    print(
        f"Graph: {len(graph['nodes'])} nodes, {len(graph['edges'])} internal edges, "
        f"{len(graph['cycles'])} cycle group(s)"
    )
    print(f"Scorecard: {score['overall_score']}/100")

    if args.out is not None:
        print(f"Saved full JSON report to: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())