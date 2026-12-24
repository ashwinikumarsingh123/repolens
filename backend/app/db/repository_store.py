from __future__ import annotations

from datetime import datetime, timezone
import math
import posixpath
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.analyzer.cloner import RepoValidationError, _run_git
from app.db.models import CodeFile, Dependency, Repository


def canonical_repo_url(owner: str, repo_name: str) -> str:
    return f"https://github.com/{owner}/{repo_name}"


def fetch_remote_head(clone_url: str) -> tuple[str, str | None]:
    """Read (commit_sha, default_branch) via git ls-remote without cloning files."""
    output = _run_git(
        [
            "-c", "protocol.file.allow=never",
            "ls-remote",
            "--symref",
            "--",
            clone_url,
            "HEAD",
        ],
        timeout=15,
    )

    commit_sha: str | None = None
    default_branch: str | None = None
    for line in output.splitlines():
        parts = line.strip().split()
        if len(parts) >= 3 and parts[0] == "ref:" and parts[2] == "HEAD":
            ref_name = parts[1]
            if ref_name.startswith("refs/heads/"):
                default_branch = ref_name[len("refs/heads/"):]
        elif len(parts) == 2 and parts[1] == "HEAD":
            commit_sha = parts[0]

    if not commit_sha:
        raise RepoValidationError(
            "Repository appears to be empty or has no readable HEAD commit."
        )
    return commit_sha, default_branch


def find_repo_by_url_and_sha(
    db: Session,
    repo_url: str,
    commit_sha: str,
) -> Repository | None:
    stmt = select(Repository).where(
        Repository.url == repo_url,
        Repository.commit_sha == commit_sha,
    )
    return db.scalar(stmt)


def get_repo_by_id(db: Session, repo_id: uuid.UUID) -> Repository | None:
    return db.get(Repository, repo_id)

def list_recent_repos(db: Session, limit: int = 12) -> list[dict]:
    """Return recently analyzed ready repos without heavy per-file payloads."""
    stmt = (
        select(Repository)
        .where(Repository.status == "ready")
        .order_by(Repository.analyzed_at.desc().nullslast())
        .limit(limit)
    )
    repos = db.scalars(stmt).all()
    return [
        {
            "id": str(r.id),
            "owner": r.owner,
            "name": r.name,
            "url": r.url,
            "commit_sha": r.commit_sha,
            "primary_language": r.primary_language,
            "overall_score": r.overall_score,
            "has_ai_summary": r.ai_summary_json is not None,
            "analyzed_at": r.analyzed_at.isoformat() if r.analyzed_at else None,
        }
        for r in repos
    ]

def create_or_reset_pending_repo(
    db: Session,
    owner: str,
    name: str,
    repo_url: str,
    commit_sha: str,
    default_branch: str | None,
) -> tuple[Repository, bool]:
    """Return (repo, is_already_ready) for a given (url, commit_sha)."""
    existing = find_repo_by_url_and_sha(db, repo_url, commit_sha)
    if existing is not None:
        if existing.status == "ready":
            return existing, True
        if existing.status in {"queued", "cloning", "analyzing"}:
            return existing, False

        existing.status = "queued"
        existing.default_branch = default_branch or existing.default_branch
        existing.overall_score = None
        existing.score_breakdown_json = None
        existing.analyzed_at = None
        db.commit()
        db.refresh(existing)
        return existing, False

    repo = Repository(
        owner=owner[:100],
        name=name[:150],
        url=repo_url[:500],
        default_branch=default_branch[:100] if default_branch else None,
        commit_sha=commit_sha[:64],
        primary_language="unknown",
        stars=0,
        status="queued",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo, False


def mark_repo_status(db: Session, repo_id: uuid.UUID, status: str) -> None:
    repo = db.get(Repository, repo_id)
    if repo is None:
        return
    repo.status = status
    db.commit()
    
#new edit
def save_ai_summary(
    db: Session,
    repo_id: uuid.UUID,
    ai_summary: dict,
) -> None:
    repo = db.get(Repository, repo_id)
    if repo is None:
        return
    repo.ai_summary_json = ai_summary
    db.commit()
#finish here
   
def save_analysis_report(
    db: Session,
    repo_id: uuid.UUID,
    report: dict,
) -> uuid.UUID:
    """Persist a completed analyze_repository() report into Neon and return the saved repo ID."""
    repo_meta = report["repository"]
    scorecard = report["scorecard"]
    graph_data = report["graph"]
    files_payload = report["files"]
    internal_edges = report["dependencies"]

    target_repo = db.get(Repository, repo_id)
    if target_repo is None:
        raise RuntimeError(f"Repository row {repo_id} not found while saving report.")

    actual_url = repo_meta["url"][:500]
    actual_sha = repo_meta["commit_sha"][:64]

    # If the remote branch moved forward between ls-remote and clone, avoid violating (url, commit_sha)
    if target_repo.commit_sha != actual_sha or target_repo.url != actual_url:
        collision = find_repo_by_url_and_sha(db, actual_url, actual_sha)
        if collision is not None and collision.id != target_repo.id:
            if collision.status == "ready":
                db.delete(target_repo)
                db.commit()
                return collision.id
            db.delete(target_repo)
            db.flush()
            target_repo = collision

    target_repo.owner = repo_meta["owner"][:100]
    target_repo.name = repo_meta["name"][:150]
    target_repo.url = actual_url
    target_repo.commit_sha = actual_sha
    target_repo.primary_language = repo_meta["primary_language"][:50]
    target_repo.overall_score = int(scorecard["overall_score"])
    target_repo.score_breakdown_json = {
        "categories": scorecard["categories"],
        "top_fixes": scorecard["top_fixes"],
        "all_findings": scorecard["all_findings"],
        "hotspots": report["hotspots"],
        "languages": repo_meta["languages"],
        "flags": repo_meta["flags"],
        "cycles": graph_data["cycles"],
        "total_nloc": repo_meta["total_nloc"],
        "total_functions": repo_meta["total_functions"],
        "source_file_count": repo_meta["source_file_count"],
        "test_file_count": repo_meta["test_file_count"],
        "total_size_bytes": repo_meta["total_size_bytes"],
        "skipped_large_files": repo_meta["skipped_large_files"],
        "duration_ms": repo_meta["duration_ms"],
    }
    target_repo.status = "ready"
    target_repo.analyzed_at = datetime.now(timezone.utc)

    # Clear prior files (cascades dependencies and code_chunks) before writing the fresh snapshot
    db.execute(delete(CodeFile).where(CodeFile.repo_id == target_repo.id))
    db.flush()

    file_id_by_path: dict[str, uuid.UUID] = {}
    code_file_rows: list[CodeFile] = []
    for item in files_payload:
        path = item["path"][:500]
        row = CodeFile(
            id=uuid.uuid4(),
            repo_id=target_repo.id,
            path=path,
            language=item["language"][:40],
            loc=int(item["loc"]),
            avg_complexity=float(item["avg_complexity"]),
            max_complexity=int(item["max_complexity"]),
            function_count=int(item["function_count"]),
            has_tests_flag=bool(item["has_tests_flag"]),
        )
        code_file_rows.append(row)
        file_id_by_path[path] = row.id

    db.add_all(code_file_rows)
    db.flush()

    dep_rows: list[Dependency] = []
    for edge in internal_edges:
        src_id = file_id_by_path.get(edge["source"][:500])
        if src_id is None:
            continue
        dep_rows.append(
            Dependency(
                repo_id=target_repo.id,
                source_file_id=src_id,
                target_path=edge["target"][:500],
                import_type="internal",
                is_circular=bool(edge["is_circular"]),
            )
        )

    for item in files_payload:
        src_id = file_id_by_path.get(item["path"][:500])
        if src_id is None:
            continue
        for ext_imp in item.get("external_imports", []):
            dep_rows.append(
                Dependency(
                    repo_id=target_repo.id,
                    source_file_id=src_id,
                    target_path=str(ext_imp)[:500],
                    import_type="external",
                    is_circular=False,
                )
            )

    if dep_rows:
        db.add_all(dep_rows)

    db.commit()
    return target_repo.id


def serialize_repo_detail(db: Session, repo: Repository) -> dict:
    """Build the exact JSON payload for GET /api/repos/{repo_id}."""
    files = db.scalars(
        select(CodeFile)
        .where(CodeFile.repo_id == repo.id)
        .order_by(CodeFile.path)
    ).all()

    breakdown = repo.score_breakdown_json or {}
    return {
        "id": str(repo.id),
        "owner": repo.owner,
        "name": repo.name,
        "url": repo.url,
        "default_branch": repo.default_branch,
        "commit_sha": repo.commit_sha,
        "primary_language": repo.primary_language,
        "stars": repo.stars,
        "status": repo.status,
        "overall_score": repo.overall_score,
        "score_breakdown": breakdown.get("categories", {}),
        "top_fixes": breakdown.get("top_fixes", []),
        "all_findings": breakdown.get("all_findings", []),
        "hotspots": breakdown.get("hotspots", []),
        "languages": breakdown.get("languages", {}),
        "flags": breakdown.get("flags", {}),
        "metrics": {
            "total_nloc": breakdown.get("total_nloc", sum(f.loc for f in files)),
            "total_functions": breakdown.get(
                "total_functions", sum(f.function_count for f in files)
            ),
            "source_file_count": breakdown.get("source_file_count", len(files)),
            "test_file_count": breakdown.get(
                "test_file_count", sum(1 for f in files if f.has_tests_flag)
            ),
            "total_size_bytes": breakdown.get("total_size_bytes", 0),
            "skipped_large_files": breakdown.get("skipped_large_files", []),
            "duration_ms": breakdown.get("duration_ms", 0),
        },
        "ai_summary": repo.ai_summary_json,
        "analyzed_at": repo.analyzed_at.isoformat() if repo.analyzed_at else None,
        "files": [
            {
                "id": str(f.id),
                "path": f.path,
                "language": f.language,
                "loc": f.loc,
                "function_count": f.function_count,
                "avg_complexity": f.avg_complexity,
                "max_complexity": f.max_complexity,
                "has_tests_flag": f.has_tests_flag,
            }
            for f in files
        ],
    }


def serialize_repo_graph(db: Session, repo: Repository) -> dict:
    """Build the React Flow {nodes, edges, cycles} payload for GET /api/repos/{repo_id}/graph."""
    files = db.scalars(
        select(CodeFile)
        .where(CodeFile.repo_id == repo.id)
        .order_by(CodeFile.path)
    ).all()
    path_by_id = {f.id: f.path for f in files}

    deps = db.scalars(
        select(Dependency)
        .where(
            Dependency.repo_id == repo.id,
            Dependency.import_type == "internal",
        )
    ).all()

    fan_in: dict[str, int] = {f.path: 0 for f in files}
    fan_out: dict[str, int] = {f.path: 0 for f in files}
    rf_edges: list[dict] = []

    for dep in deps:
        src_path = path_by_id.get(dep.source_file_id)
        if src_path is None:
            continue
        tgt_path = dep.target_path
        fan_out[src_path] = fan_out.get(src_path, 0) + 1
        fan_in[tgt_path] = fan_in.get(tgt_path, 0) + 1
        rf_edges.append(
            {
                "id": f"{src_path}->{tgt_path}",
                "source": src_path,
                "target": tgt_path,
                "animated": dep.is_circular,
                "data": {
                    "isCircular": dep.is_circular,
                },
            }
        )

    rf_edges.sort(key=lambda edge: (edge["source"], edge["target"]))

    breakdown = repo.score_breakdown_json or {}
    cycles = breakdown.get("cycles", [])
    cycle_nodes = {path for group in cycles for path in group}
    cols = max(1, math.ceil(math.sqrt(max(1, len(files)))))

    nodes = [
        {
            "id": f.path,
            "type": "fileNode",
            "position": {
                "x": (idx % cols) * 280,
                "y": (idx // cols) * 140,
            },
            "data": {
                "label": posixpath.basename(f.path),
                "path": f.path,
                "language": f.language,
                "loc": f.loc,
                "functionCount": f.function_count,
                "avgComplexity": f.avg_complexity,
                "maxComplexity": f.max_complexity,
                "fanIn": fan_in.get(f.path, 0),
                "fanOut": fan_out.get(f.path, 0),
                "isTest": f.has_tests_flag,
                "inCycle": f.path in cycle_nodes,
            },
        }
        for idx, f in enumerate(files)
    ]

    return {
        "nodes": nodes,
        "edges": rf_edges,
        "cycles": cycles,
    }