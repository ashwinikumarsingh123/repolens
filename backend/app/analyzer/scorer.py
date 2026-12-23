from __future__ import annotations

from dataclasses import asdict, dataclass, field
import os
from pathlib import Path
import posixpath
import re
import subprocess

from app.analyzer.cloner import IGNORED_DIRS, RepoSnapshot
from app.analyzer.graph import DependencyGraph
from app.analyzer.parser import ParsedFile

SECRET_EXACT_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
}
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
BENIGN_PATH_HINTS = ("test", "tests", "example", "sample", "dummy", "mock", "fixture")

VAGUE_COMMITS = {
    "init",
    "initial commit",
    "update",
    "updated",
    "fix",
    "fixed",
    "commit",
    "first commit",
    "test",
    "wip",
    "upload",
    "changes",
    "minor changes",
    "misc",
}

RST_UNDERLINE_RE = re.compile(r"^[=\-~^]{3,}$")
SETUP_KEYWORDS = ("install", "setup", "getting started", "quickstart", "requirements", "build")
USAGE_KEYWORDS = ("usage", "example", "running", "api", "demo", "tutorial")
OVERVIEW_KEYWORDS = (
    "overview",
    "architecture",
    "design",
    "how it works",
    "features",
    "contributing",
    "documentation",
)

PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


@dataclass
class CategoryScore:
    name: str
    score: int
    max_score: int
    notes: list[str] = field(default_factory=list)


@dataclass
class FixRecommendation:
    priority: str  # "high" | "medium" | "low"
    category: str
    title: str
    detail: str
    target_path: str | None = None


@dataclass
class ScorecardResult:
    overall_score: int
    categories: dict[str, CategoryScore]
    top_fixes: list[FixRecommendation]
    all_findings: list[FixRecommendation]

    def to_dict(self) -> dict:
        return {
            "overall_score": self.overall_score,
            "categories": {key: asdict(cat) for key, cat in self.categories.items()},
            "top_fixes": [asdict(item) for item in self.top_fixes],
            "all_findings": [asdict(item) for item in self.all_findings],
        }


def _read_readme_sections(root_dir: Path) -> dict[str, bool]:
    """Check Markdown/RST README headings without executing anything."""
    sections = {"setup": False, "usage": False, "overview": False}
    if not root_dir.exists():
        return sections

    readme_path: Path | None = None
    for entry in root_dir.iterdir():
        if entry.is_file() and not entry.is_symlink() and entry.name.lower().startswith("readme"):
            readme_path = entry
            break

    if readme_path is None:
        return sections

    try:
        with readme_path.open("r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(100_000)
    except OSError:
        return sections

    lines = text.splitlines()
    headings: list[str] = []
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            headings.append(stripped.lstrip("#").strip().lower())
        elif idx + 1 < len(lines) and RST_UNDERLINE_RE.match(lines[idx + 1].strip()):
            headings.append(stripped.lower())

    combined = "\n".join(headings)
    sections["setup"] = any(kw in combined for kw in SETUP_KEYWORDS)
    sections["usage"] = any(kw in combined for kw in USAGE_KEYWORDS)
    sections["overview"] = any(kw in combined for kw in OVERVIEW_KEYWORDS)
    return sections


def _find_potential_secret_files(root_dir: Path) -> list[str]:
    """Flag suspicious filenames only — never reads secret file contents."""
    flagged: list[str] = []
    if not root_dir.exists():
        return flagged

    root_resolved = root_dir.resolve()
    for current_dir, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        current_path = Path(current_dir)
        dirnames[:] = [
            d
            for d in dirnames
            if d not in IGNORED_DIRS and not (current_path / d).is_symlink()
        ]

        for filename in filenames:
            full_path = current_path / filename
            if full_path.is_symlink():
                continue
            rel_path = full_path.relative_to(root_resolved).as_posix()
            lower_rel = rel_path.lower()
            lower_name = filename.lower()

            if lower_name == ".env.example":
                continue
            if any(hint in lower_rel for hint in BENIGN_PATH_HINTS):
                continue

            if lower_name in SECRET_EXACT_NAMES or lower_name.endswith(SECRET_SUFFIXES):
                flagged.append(rel_path)

    flagged.sort()
    return flagged


def _read_head_commit_message(root_dir: Path) -> str:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        result = subprocess.run(
            ["git", "-C", str(root_dir), "log", "-1", "--pretty=%s"],
            capture_output=True,
            text=True,
            timeout=5,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _score_complexity(
    parsed_files: list[ParsedFile],
    findings: list[FixRecommendation],
) -> CategoryScore:
    if not parsed_files:
        findings.append(
            FixRecommendation(
                priority="high",
                category="complexity",
                title="No supported source files detected",
                detail="RepoLens found no Python, Java, C/C++, JS, or TS files to score.",
            )
        )
        return CategoryScore("Complexity & Maintainability", 0, 25, ["No supported source files"])

    all_fns = [(pf.rel_path, fn) for pf in parsed_files for fn in pf.functions]
    if not all_fns:
        return CategoryScore(
            "Complexity & Maintainability",
            12,
            25,
            ["Source files exist, but no functions/methods were detected"],
        )

    total_fns = len(all_fns)
    avg_cc = sum(fn.complexity for _, fn in all_fns) / total_fns
    worst_path, worst_fn = max(all_fns, key=lambda item: item[1].complexity)
    long_fns = [(p, fn) for p, fn in all_fns if fn.nloc > 60]
    high_param_fns = [(p, fn) for p, fn in all_fns if fn.parameter_count > 5]

    notes: list[str] = []

    if avg_cc <= 3.0:
        avg_pts = 10
    elif avg_cc <= 5.0:
        avg_pts = 8
    elif avg_cc <= 8.0:
        avg_pts = 6
    elif avg_cc <= 12.0:
        avg_pts = 3
    else:
        avg_pts = 1
    notes.append(f"Average cyclomatic complexity: {avg_cc:.2f} ({avg_pts}/10)")

    max_cc = worst_fn.complexity
    if max_cc <= 10:
        max_pts = 7
    elif max_cc <= 15:
        max_pts = 5
    elif max_cc <= 20:
        max_pts = 3
    elif max_cc <= 30:
        max_pts = 1
    else:
        max_pts = 0
    notes.append(f"Worst function complexity: {max_cc} in {worst_fn.name}() ({max_pts}/7)")

    if max_cc > 10:
        findings.append(
            FixRecommendation(
                priority="high" if max_cc > 20 else "medium",
                category="complexity",
                title=f"Refactor complex function {worst_fn.name}() (CC={max_cc})",
                detail="Break branching logic into smaller helper functions with clear single responsibilities.",
                target_path=f"{worst_path}:{worst_fn.start_line}-{worst_fn.end_line}",
            )
        )

    long_ratio = len(long_fns) / total_fns
    if not long_fns:
        long_pts = 5
    elif long_ratio <= 0.05:
        long_pts = 4
    elif long_ratio <= 0.10:
        long_pts = 3
    elif long_ratio <= 0.20:
        long_pts = 1
    else:
        long_pts = 0
    notes.append(f"Functions over 60 NLOC: {len(long_fns)} ({long_pts}/5)")

    if long_fns:
        longest_path, longest_fn = max(long_fns, key=lambda item: item[1].nloc)
        findings.append(
            FixRecommendation(
                priority="medium",
                category="complexity",
                title=f"Split long function {longest_fn.name}() ({longest_fn.nloc} NLOC)",
                detail=f"{len(long_fns)} function(s) exceed 60 non-blank code lines.",
                target_path=f"{longest_path}:{longest_fn.start_line}-{longest_fn.end_line}",
            )
        )

    param_ratio = len(high_param_fns) / total_fns
    if not high_param_fns:
        param_pts = 3
    elif param_ratio <= 0.05:
        param_pts = 2
    elif param_ratio <= 0.15:
        param_pts = 1
    else:
        param_pts = 0
    notes.append(f"Functions with over 5 params: {len(high_param_fns)} ({param_pts}/3)")

    total = avg_pts + max_pts + long_pts + param_pts
    return CategoryScore("Complexity & Maintainability", total, 25, notes)


def _score_architecture(
    parsed_files: list[ParsedFile],
    graph: DependencyGraph,
    findings: list[FixRecommendation],
) -> CategoryScore:
    if not parsed_files:
        return CategoryScore("Architecture & Modularity", 0, 25, ["No supported source files"])

    notes: list[str] = []

    cycle_count = len(graph.cycles)
    if cycle_count == 0:
        cycle_pts = 10
    elif cycle_count == 1:
        cycle_pts = 5
    elif cycle_count == 2:
        cycle_pts = 2
    else:
        cycle_pts = 0
    notes.append(f"Circular dependency groups: {cycle_count} ({cycle_pts}/10)")

    if cycle_count > 0:
        first_cycle = " <-> ".join(graph.cycles[0][:4])
        findings.append(
            FixRecommendation(
                priority="high",
                category="architecture",
                title="Break circular import dependency",
                detail=f"Detected {cycle_count} cycle group(s), starting with: {first_cycle}.",
                target_path=graph.cycles[0][0],
            )
        )

    god_files = [pf for pf in parsed_files if pf.loc > 500]
    god_ratio = len(god_files) / len(parsed_files)
    if not god_files:
        god_pts = 7
    elif god_ratio <= 0.05:
        god_pts = 5
    elif god_ratio <= 0.15:
        god_pts = 3
    else:
        god_pts = 1
    notes.append(f"Large files over 500 NLOC: {len(god_files)} ({god_pts}/7)")

    if god_files:
        biggest = max(god_files, key=lambda pf: pf.loc)
        findings.append(
            FixRecommendation(
                priority="medium",
                category="architecture",
                title=f"Split large module ({biggest.loc} NLOC)",
                detail="Files over 500 code lines are harder to review, test, and reuse.",
                target_path=biggest.rel_path,
            )
        )

    non_test_paths = [pf.rel_path for pf in parsed_files if not pf.has_tests_flag]
    max_fan_out = max((graph.fan_out.get(p, 0) for p in non_test_paths), default=0)
    if max_fan_out <= 5:
        fan_pts = 4
    elif max_fan_out <= 10:
        fan_pts = 3
    elif max_fan_out <= 15:
        fan_pts = 2
    else:
        fan_pts = 0
    notes.append(f"Max internal fan-out (non-test): {max_fan_out} ({fan_pts}/4)")

    dirs = {posixpath.dirname(pf.rel_path) for pf in parsed_files}
    if len(parsed_files) <= 3:
        dir_pts = 3
    elif len(dirs) >= 2:
        dir_pts = 4
    else:
        dir_pts = 2
    notes.append(f"Distinct source folders: {len(dirs)} ({dir_pts}/4)")

    total = cycle_pts + god_pts + fan_pts + dir_pts
    return CategoryScore("Architecture & Modularity", total, 25, notes)


def _score_documentation(
    snapshot: RepoSnapshot,
    parsed_files: list[ParsedFile],
    findings: list[FixRecommendation],
) -> CategoryScore:
    notes: list[str] = []

    readme_pts = 6 if snapshot.has_readme else 0
    notes.append(f"README present: {snapshot.has_readme} ({readme_pts}/6)")
    if not snapshot.has_readme:
        findings.append(
            FixRecommendation(
                priority="high",
                category="documentation",
                title="Add a README.md",
                detail="Explain what the project solves, how to install it, and how to run it.",
            )
        )

    sections = _read_readme_sections(snapshot.root_dir) if snapshot.has_readme else {}
    section_pts = sum(2 for found in sections.values() if found)
    if snapshot.has_readme:
        found_list = [k for k, v in sections.items() if v]
        missing_list = [k for k, v in sections.items() if not v]
        notes.append(
            f"README sections found: {found_list or ['none']} ({section_pts}/6)"
        )
        if missing_list:
            findings.append(
                FixRecommendation(
                    priority="low",
                    category="documentation",
                    title="Expand README headings",
                    detail=f"Add clear section(s) for: {', '.join(missing_list)}.",
                    target_path="README.md",
                )
            )
    else:
        notes.append("README sections found: skipped (0/6)")

    manifest_pts = 4 if snapshot.manifests else 0
    notes.append(f"Dependency manifest(s): {snapshot.manifests or ['none']} ({manifest_pts}/4)")
    if not snapshot.manifests:
        findings.append(
            FixRecommendation(
                priority="medium",
                category="documentation",
                title="Add a dependency manifest",
                detail="Include requirements.txt, pyproject.toml, package.json, or pom.xml for reproducibility.",
            )
        )

    license_pts = 2 if snapshot.has_license else 0
    notes.append(f"LICENSE present: {snapshot.has_license} ({license_pts}/2)")

    has_docs_or_examples = snapshot.has_env_example or any(
        (snapshot.root_dir / folder).is_dir()
        for folder in ("docs", "doc", "examples")
    )
    if not has_docs_or_examples:
        has_docs_or_examples = any(
            pf.rel_path.lower().startswith(("docs/", "examples/"))
            for pf in parsed_files
        )
    dx_pts = 2 if has_docs_or_examples else 0
    notes.append(f"Docs/examples or .env.example: {has_docs_or_examples} ({dx_pts}/2)")

    total = readme_pts + section_pts + manifest_pts + license_pts + dx_pts
    return CategoryScore("Documentation & DX", total, 20, notes)


def _score_testing_and_hygiene(
    snapshot: RepoSnapshot,
    parsed_files: list[ParsedFile],
    findings: list[FixRecommendation],
) -> CategoryScore:
    notes: list[str] = []

    test_count = sum(1 for pf in parsed_files if pf.has_tests_flag)
    src_count = sum(1 for pf in parsed_files if not pf.has_tests_flag)
    ratio = test_count / max(1, src_count) if (test_count or src_count) else 0.0

    if test_count == 0:
        test_pts = 0
        findings.append(
            FixRecommendation(
                priority="high",
                category="testing",
                title="Add automated unit tests",
                detail="No test files were detected. Adding core unit tests boosts reliability and interview confidence.",
            )
        )
    elif ratio >= 0.4:
        test_pts = 10
    elif ratio >= 0.2:
        test_pts = 8
    elif ratio >= 0.1:
        test_pts = 5
    else:
        test_pts = 3
    notes.append(f"Test files: {test_count} vs {src_count} source ({test_pts}/10)")

    ci_pts = 4 if snapshot.has_ci_workflow else 0
    notes.append(f"CI workflow (.github/workflows): {snapshot.has_ci_workflow} ({ci_pts}/4)")
    if not snapshot.has_ci_workflow:
        findings.append(
            FixRecommendation(
                priority="low",
                category="testing",
                title="Add a GitHub Actions CI workflow",
                detail="Run linting or tests automatically on every push via .github/workflows/.",
            )
        )

    gitignore_pts = 3 if snapshot.has_gitignore else 0
    notes.append(f".gitignore present: {snapshot.has_gitignore} ({gitignore_pts}/3)")
    if not snapshot.has_gitignore:
        findings.append(
            FixRecommendation(
                priority="medium",
                category="testing",
                title="Add a .gitignore file",
                detail="Prevent committing virtual environments, node_modules, build artifacts, or .env secrets.",
            )
        )

    secret_files = _find_potential_secret_files(snapshot.root_dir)
    if secret_files:
        hygiene_pts = 0
        notes.append(f"Potential secret filenames: {len(secret_files)} (0/3)")
        findings.append(
            FixRecommendation(
                priority="high",
                category="testing",
                title="Remove committed secret/key file(s)",
                detail=f"Found suspicious file(s) matching secret patterns: {', '.join(secret_files[:3])}.",
                target_path=secret_files[0],
            )
        )
    elif snapshot.skipped_large_files:
        hygiene_pts = 1
        notes.append(
            f"Skipped oversized source files (>1 MB): {len(snapshot.skipped_large_files)} (1/3)"
        )
    else:
        hygiene_pts = 3
        notes.append("No suspicious secret files or >1 MB source blobs (3/3)")

    total = test_pts + ci_pts + gitignore_pts + hygiene_pts
    return CategoryScore("Testing & Code Hygiene", total, 20, notes)


def _score_repo_signals(
    snapshot: RepoSnapshot,
    parsed_files: list[ParsedFile],
) -> CategoryScore:
    notes: list[str] = []

    file_count = len(parsed_files)
    size_mb = snapshot.total_size_bytes / (1024 * 1024)
    if file_count == 0:
        footprint_pts = 0
    elif file_count >= 2 and size_mb <= 20:
        footprint_pts = 4
    else:
        footprint_pts = 2
    notes.append(f"Repo footprint: {file_count} files, {size_mb:.2f} MB ({footprint_pts}/4)")

    head_msg = _read_head_commit_message(snapshot.root_dir)
    normalized_msg = head_msg.lower().strip(" .!")
    if not head_msg:
        commit_pts = 0
        notes.append("HEAD commit message unavailable (0/3)")
    elif normalized_msg in VAGUE_COMMITS or len(head_msg) < 10:
        commit_pts = 1
        notes.append(f"HEAD commit message is short/vague (1/3): '{head_msg[:40]}'")
    else:
        commit_pts = 3
        notes.append(f"Descriptive HEAD commit message (3/3)")

    basics_present = sum(
        1 for flag in (snapshot.has_readme, snapshot.has_gitignore, bool(snapshot.manifests)) if flag
    )
    basics_pts = basics_present
    notes.append(f"Core repo essentials ({basics_present}/3): README, .gitignore, manifest")
    notes.append("Local shallow-clone mode (stars & full commit history added in Phase 2)")

    total = footprint_pts + commit_pts + basics_pts
    return CategoryScore("Repository Signals", total, 10, notes)


def score_repository(
    snapshot: RepoSnapshot,
    parsed_files: list[ParsedFile],
    graph: DependencyGraph,
) -> ScorecardResult:
    """Compute the deterministic 0-100 readiness scorecard outside the LLM."""
    findings: list[FixRecommendation] = []

    categories = {
        "complexity": _score_complexity(parsed_files, findings),
        "architecture": _score_architecture(parsed_files, graph, findings),
        "documentation": _score_documentation(snapshot, parsed_files, findings),
        "testing": _score_testing_and_hygiene(snapshot, parsed_files, findings),
        "repo_signals": _score_repo_signals(snapshot, parsed_files),
    }

    overall = sum(cat.score for cat in categories.values())
    findings.sort(key=lambda item: PRIORITY_RANK.get(item.priority, 3))

    return ScorecardResult(
        overall_score=overall,
        categories=categories,
        top_fixes=findings[:3],
        all_findings=findings,
    )


if __name__ == "__main__":
    import sys

    from app.analyzer.cloner import cloned_repo
    from app.analyzer.graph import build_dependency_graph
    from app.analyzer.parser import parse_snapshot

    if len(sys.argv) < 2:
        print("Usage: python -m app.analyzer.scorer <github-repo-url>")
        raise SystemExit(1)

    with cloned_repo(sys.argv[1]) as snap:
        parsed = parse_snapshot(snap)
        dep_graph = build_dependency_graph(parsed)
        # Must run INSIDE the `with` block before cloned_repo deletes temp files
        scorecard = score_repository(snap, parsed, dep_graph)

    print(f"Overall Readiness Score: {scorecard.overall_score}/100\n")
    for cat in scorecard.categories.values():
        print(f"[{cat.score:2d}/{cat.max_score:2d}] {cat.name}")
        for note in cat.notes:
            print(f"    - {note}")

    print("\nTop Fixes:")
    if not scorecard.top_fixes:
        print("  - None! Repository looks very clean.")
    for fix in scorecard.top_fixes:
        loc = f" ({fix.target_path})" if fix.target_path else ""
        print(f"  - [{fix.priority.upper()}] {fix.title}{loc}")