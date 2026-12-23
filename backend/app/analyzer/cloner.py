from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

# Matches strictly: https://github.com/<owner>/<repo> (optional .git or trailing /)
GITHUB_URL_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100})(?:\.git)?/?$"
)

MAX_REPO_BYTES = 50 * 1024 * 1024        # 50 MB (per SPEC.md)
MAX_SOURCE_FILES = 500                   # 500 files (per SPEC.md)
MAX_SINGLE_FILE_BYTES = 1 * 1024 * 1024  # Skip generated/minified files > 1 MB
CLONE_TIMEOUT_SECONDS = 60

IGNORED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".next",
    "out",
    "target",
    ".idea",
    ".vscode",
    "vendor",
    "coverage",
}

LANGUAGE_BY_EXT = {
    ".py": "python",
    ".java": "java",
    ".c": "cpp",
    ".h": "cpp",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
}

MANIFEST_FILES = {
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "cmakelists.txt",
    "cargo.toml",
    "go.mod",
}


class RepoValidationError(ValueError):
    """Raised when a repository URL or cloned repo violates safety rules."""


@dataclass
class SourceFileInfo:
    rel_path: str
    abs_path: Path
    language: str
    size_bytes: int


@dataclass
class RepoSnapshot:
    owner: str
    name: str
    url: str
    commit_sha: str
    root_dir: Path
    total_size_bytes: int
    source_files: list[SourceFileInfo] = field(default_factory=list)
    skipped_large_files: list[str] = field(default_factory=list)
    has_readme: bool = False
    has_gitignore: bool = False
    has_license: bool = False
    has_env_example: bool = False
    has_ci_workflow: bool = False
    manifests: list[str] = field(default_factory=list)


def validate_github_url(raw_url: str) -> tuple[str, str, str]:
    """Validate and normalize a public GitHub URL.

    Returns (owner, repo_name, normalized_clone_url).
    """
    cleaned = raw_url.strip()
    match = GITHUB_URL_RE.match(cleaned)
    if not match:
        raise RepoValidationError(
            "Only public GitHub URLs like https://github.com/owner/repo are allowed."
        )

    owner, repo = match.group(1), match.group(2)
    if repo.endswith(".git"):
        repo = repo[:-4]

    if not repo or repo in {".", ".."} or repo.startswith("-") or repo.endswith("."):
        raise RepoValidationError("Invalid GitHub repository name.")

    normalized_url = f"https://github.com/{owner}/{repo}.git"
    return owner, repo, normalized_url


def _force_remove_readonly(func, path: str, _exc: BaseException) -> None:
    """Clear read-only flag on Windows .git packfiles so rmtree can delete them."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _run_git(args: list[str], timeout: int = CLONE_TIMEOUT_SECONDS) -> str:
    """Run a git command safely without interactive credential prompts."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"

    try:
        result = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Git is not installed or not on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RepoValidationError(
            f"Cloning timed out after {timeout} seconds."
        ) from exc

    if result.returncode != 0:
        err = (result.stderr or result.stdout).strip().splitlines()
        summary = err[-1] if err else "Unknown git error."
        raise RepoValidationError(f"Git failed: {summary}")

    return result.stdout.strip()


def scan_repo_files(
    root_dir: Path,
    owner: str,
    name: str,
    url: str,
    commit_sha: str,
) -> RepoSnapshot:
    """Safely walk the cloned repository (excluding ignored dirs and symlinks)."""
    root_resolved = root_dir.resolve()
    total_size = 0
    source_files: list[SourceFileInfo] = []
    skipped_large: list[str] = []
    manifests: list[str] = []

    has_readme = False
    has_gitignore = False
    has_license = False
    has_env_example = False
    has_ci_workflow = False

    for current_dir, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        current_path = Path(current_dir)
        rel_dir = current_path.relative_to(root_resolved)

        # Detect GitHub Actions workflow files before pruning hidden dirs
        if rel_dir.as_posix().lower() == ".github/workflows":
            if any(f.lower().endswith((".yml", ".yaml")) for f in filenames):
                has_ci_workflow = True

        # Prune ignored directories in place so os.walk never enters them
        dirnames[:] = [
            d
            for d in dirnames
            if d not in IGNORED_DIRS and not (current_path / d).is_symlink()
        ]

        for filename in filenames:
            full_path = current_path / filename
            if full_path.is_symlink():
                continue

            resolved_file = full_path.resolve()
            if not resolved_file.is_relative_to(root_resolved):
                continue

            try:
                size = resolved_file.stat().st_size
            except OSError:
                continue

            total_size += size
            if total_size > MAX_REPO_BYTES:
                raise RepoValidationError(
                    f"Repository exceeds the {MAX_REPO_BYTES // (1024 * 1024)} MB limit."
                )

            rel_path = resolved_file.relative_to(root_resolved).as_posix()
            lower_name = filename.lower()

            if len(rel_dir.parts) == 0:
                if lower_name.startswith("readme"):
                    has_readme = True
                elif lower_name == ".gitignore":
                    has_gitignore = True
                elif lower_name.startswith("license"):
                    has_license = True
                elif lower_name == ".env.example":
                    has_env_example = True

            if lower_name in MANIFEST_FILES:
                manifests.append(rel_path)

            language = LANGUAGE_BY_EXT.get(resolved_file.suffix.lower())
            if language is None:
                continue

            if size > MAX_SINGLE_FILE_BYTES:
                skipped_large.append(rel_path)
                continue

            if len(source_files) >= MAX_SOURCE_FILES:
                raise RepoValidationError(
                    f"Repository exceeds the {MAX_SOURCE_FILES} source file limit."
                )

            source_files.append(
                SourceFileInfo(
                    rel_path=rel_path,
                    abs_path=resolved_file,
                    language=language,
                    size_bytes=size,
                )
            )

    source_files.sort(key=lambda item: item.rel_path)
    manifests.sort()

    return RepoSnapshot(
        owner=owner,
        name=name,
        url=url,
        commit_sha=commit_sha,
        root_dir=root_resolved,
        total_size_bytes=total_size,
        source_files=source_files,
        skipped_large_files=skipped_large,
        has_readme=has_readme,
        has_gitignore=has_gitignore,
        has_license=has_license,
        has_env_example=has_env_example,
        has_ci_workflow=has_ci_workflow,
        manifests=manifests,
    )


@contextmanager
def cloned_repo(raw_url: str) -> Iterator[RepoSnapshot]:
    """Shallow-clone a GitHub repo into a temp dir and delete it on exit."""
    owner, repo_name, normalized_url = validate_github_url(raw_url)
    temp_root = Path(tempfile.mkdtemp(prefix="repolens_"))
    repo_dir = temp_root / "repo"

    try:
        _run_git(
            [
                "-c", "core.symlinks=false",
                "-c", "core.hooksPath=/dev/null",
                "-c", "protocol.file.allow=never",
                "clone",
                "--depth", "1",
                "--single-branch",
                "--no-tags",
                "--",
                normalized_url,
                str(repo_dir),
            ]
        )
        commit_sha = _run_git(["-C", str(repo_dir), "rev-parse", "HEAD"], timeout=15)
        snapshot = scan_repo_files(
            root_dir=repo_dir,
            owner=owner,
            name=repo_name,
            url=f"https://github.com/{owner}/{repo_name}",
            commit_sha=commit_sha,
        )
        yield snapshot
    finally:
        shutil.rmtree(temp_root, onexc=_force_remove_readonly)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m app.analyzer.cloner <github-repo-url>")
        raise SystemExit(1)

    target_url = sys.argv[1]
    with cloned_repo(target_url) as snap:
        lang_counts: dict[str, int] = {}
        for f in snap.source_files:
            lang_counts[f.language] = lang_counts.get(f.language, 0) + 1

        print(f"Repo: {snap.owner}/{snap.name}")
        print(f"Commit SHA: {snap.commit_sha[:12]}")
        print(f"Scanned Size: {snap.total_size_bytes / 1024:.1f} KB")
        print(f"Source Files: {len(snap.source_files)} -> {lang_counts}")
        print(
            f"Flags: README={snap.has_readme}, .gitignore={snap.has_gitignore}, "
            f"LICENSE={snap.has_license}, CI={snap.has_ci_workflow}"
        )
        print(f"Manifests: {snap.manifests}")
        for f in snap.source_files[:10]:
            print(f"  - [{f.language}] {f.rel_path} ({f.size_bytes} B)")