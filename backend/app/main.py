from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import threading
import time
import uuid

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.auditor import generate_ai_summary
from app.analyzer.cloner import RepoValidationError, validate_github_url
from app.analyzer.pipeline import analyze_repository
from app.db.database import SessionLocal, get_db
from app.db.repository_store import (
    canonical_repo_url,
    create_or_reset_pending_repo,
    fetch_remote_head,
    get_repo_by_id,
    mark_repo_status,
    save_ai_summary,
    save_analysis_report,
    serialize_repo_detail,
    serialize_repo_graph,
    list_recent_repos,
)
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

DEFAULT_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
_env_origins = os.getenv("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in (_env_origins.split(",") if _env_origins.strip() else DEFAULT_ORIGINS)
    if origin.strip()
]

JOB_TTL_SECONDS = 3600
MAX_TRACKED_JOBS = 200
MAX_CONCURRENT_JOBS = 2
RATE_LIMIT_MAX_REQUESTS = 10
RATE_LIMIT_WINDOW_SECONDS = 60


@dataclass
class JobState:
    job_id: str
    repo_id: str
    events: list[dict] = field(default_factory=list)
    done: bool = False
    updated_at: float = field(default_factory=time.monotonic)


_jobs_lock = threading.Lock()
_jobs: dict[str, JobState] = {}
_active_job_by_repo: dict[str, str] = {}
_rate_limit_lock = threading.Lock()
_rate_limit_hits: dict[str, list[float]] = {}
_analysis_semaphore = threading.Semaphore(MAX_CONCURRENT_JOBS)


def _get_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _check_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    cutoff = now - RATE_LIMIT_WINDOW_SECONDS
    with _rate_limit_lock:
        timestamps = [t for t in _rate_limit_hits.get(client_ip, []) if t > cutoff]
        if len(timestamps) >= RATE_LIMIT_MAX_REQUESTS:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded. Please wait a minute before analyzing another repository.",
            )
        timestamps.append(now)
        _rate_limit_hits[client_ip] = timestamps


def _prune_old_jobs_locked() -> None:
    now = time.monotonic()
    expired = [
        jid
        for jid, state in _jobs.items()
        if state.done and (now - state.updated_at) > JOB_TTL_SECONDS
    ]
    for jid in expired:
        _jobs.pop(jid, None)

    if len(_jobs) > MAX_TRACKED_JOBS:
        done_jobs = sorted(
            ((state.updated_at, jid) for jid, state in _jobs.items() if state.done),
        )
        for _, jid in done_jobs[: len(_jobs) - MAX_TRACKED_JOBS]:
            _jobs.pop(jid, None)


def _record_job_event(
    job_id: str,
    stage: str,
    percent: int,
    message: str,
    repo_id: str | None = None,
    done: bool = False,
) -> None:
    with _jobs_lock:
        state = _jobs.get(job_id)
        if state is None:
            return
        if repo_id is not None:
            state.repo_id = repo_id
        state.events.append(
            {
                "stage": stage,
                "percent": percent,
                "message": message,
                "repo_id": state.repo_id,
            }
        )
        state.updated_at = time.monotonic()
        if done:
            state.done = True
            _active_job_by_repo.pop(state.repo_id, None)
            _prune_old_jobs_locked()

#new changes
def _run_analysis_job(job_id: str, repo_id: uuid.UUID, repo_url: str) -> None:
    repo_id_str = str(repo_id)

    def on_progress(stage: str, percent: int, message: str) -> None:
        # Hold the final 'ready' event until AI summary and Neon commit finish
        if stage == "ready":
            return
        _record_job_event(job_id, stage, percent, message)
        if stage in {"cloning", "parsing"}:
            db_status = "cloning" if stage == "cloning" else "analyzing"
            with SessionLocal() as status_db:
                mark_repo_status(status_db, repo_id, db_status)

    try:
        with _analysis_semaphore:
            report = analyze_repository(repo_url, progress_callback=on_progress)

            ai_summary = None
            try:
                _record_job_event(
                    job_id,
                    "summarizing",
                    92,
                    "Generating grounded AI architectural summary...",
                )
                ai_summary = generate_ai_summary(report)
            except Exception as ai_exc:
                print(
                    f"[RepoLens job {job_id} AI warning] {type(ai_exc).__name__}: {ai_exc}"
                )

            _record_job_event(job_id, "saving", 96, "Saving report to PostgreSQL...")
            with SessionLocal() as db:
                saved_repo_id = save_analysis_report(db, repo_id, report)
                if ai_summary is not None:
                    with SessionLocal() as db:
                        save_ai_summary(db, saved_repo_id, ai_summary)

            saved_id_str = str(saved_repo_id)
            if saved_id_str != repo_id_str:
                with _jobs_lock:
                    _active_job_by_repo.pop(repo_id_str, None)

            _record_job_event(
                job_id,
                "ready",
                100,
                "Analysis complete.",
                repo_id=saved_id_str,
                done=True,
            )
    except RepoValidationError as exc:
        with SessionLocal() as db:
            mark_repo_status(db, repo_id, "failed")
        _record_job_event(job_id, "failed", 100, str(exc), done=True)
    except Exception as exc:
        # Keep raw DB/internal details out of client SSE messages
        print(f"[RepoLens job {job_id} error] {type(exc).__name__}: {exc}")
        with SessionLocal() as db:
            mark_repo_status(db, repo_id, "failed")
        _record_job_event(
            job_id,
            "failed",
            100,
            "Analysis failed due to an internal server error.",
            done=True,
        )
#finish here
class AnalyzeRepoRequest(BaseModel):
    repo_url: str = Field(
        ...,
        min_length=15,
        max_length=300,
        examples=["https://github.com/pallets/markupsafe"],
    )


class AnalyzeRepoResponse(BaseModel):
    job_id: str | None
    repo_id: str
    cached: bool


app = FastAPI(
    title="RepoLens API",
    version="0.2.0",
    description="Static analysis, dependency graph, and readiness scorecard API for public GitHub repos.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/repos/analyze", response_model=AnalyzeRepoResponse)
def start_repo_analysis(
    payload: AnalyzeRepoRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AnalyzeRepoResponse:
    _check_rate_limit(_get_client_ip(request))
    try:
        owner, repo_name, clone_url = validate_github_url(payload.repo_url)
        commit_sha, default_branch = fetch_remote_head(clone_url)
    except RepoValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    repo_url = canonical_repo_url(owner, repo_name)
    repo, is_ready = create_or_reset_pending_repo(
        db=db,
        owner=owner,
        name=repo_name,
        repo_url=repo_url,
        commit_sha=commit_sha,
        default_branch=default_branch,
    )
    repo_id_str = str(repo.id)

    if is_ready:
        return AnalyzeRepoResponse(job_id=None, repo_id=repo_id_str, cached=True)

    with _jobs_lock:
        existing_job_id = _active_job_by_repo.get(repo_id_str)
        if existing_job_id and existing_job_id in _jobs and not _jobs[existing_job_id].done:
            return AnalyzeRepoResponse(
                job_id=existing_job_id,
                repo_id=repo_id_str,
                cached=False,
            )

        job_id = uuid.uuid4().hex
        _jobs[job_id] = JobState(
            job_id=job_id,
            repo_id=repo_id_str,
            events=[
                {
                    "stage": "queued",
                    "percent": 5,
                    "message": "Queued for static analysis...",
                    "repo_id": repo_id_str,
                }
            ],
        )
        _active_job_by_repo[repo_id_str] = job_id

    worker = threading.Thread(
        target=_run_analysis_job,
        args=(job_id, repo.id, repo_url),
        daemon=True,
    )
    worker.start()

    return AnalyzeRepoResponse(job_id=job_id, repo_id=repo_id_str, cached=False)


@app.get("/api/jobs/{job_id}/stream")
async def stream_job_progress(job_id: str, request: Request) -> StreamingResponse:
    with _jobs_lock:
        if job_id not in _jobs:
            raise HTTPException(status_code=404, detail="Job not found or expired.")

    async def event_generator():
        sent_count = 0
        last_sent_at = time.monotonic()

        while True:
            if await request.is_disconnected():
                break

            with _jobs_lock:
                state = _jobs.get(job_id)
                if state is None:
                    break
                new_events = list(state.events[sent_count:])
                is_done = state.done

            if new_events:
                for event in new_events:
                    yield f"event: progress\ndata: {json.dumps(event)}\n\n"
                sent_count += len(new_events)
                last_sent_at = time.monotonic()
            elif not is_done and (time.monotonic() - last_sent_at) >= 15.0:
                yield ": keepalive\n\n"
                last_sent_at = time.monotonic()

            if is_done and sent_count >= len(new_events):
                # Double-check nothing else was appended before closing
                with _jobs_lock:
                    state = _jobs.get(job_id)
                    if state is None or sent_count >= len(state.events):
                        break

            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@app.get("/api/repos")
def list_repositories(
    limit: int = Query(default=12, ge=1, le=50),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_recent_repos(db, limit=limit)

@app.get("/api/repos/{repo_id}")
def get_repository_report(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict:
    repo = get_repo_by_id(db, repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found.")
    return serialize_repo_detail(db, repo)


@app.get("/api/repos/{repo_id}/graph")
def get_repository_graph(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict:
    repo = get_repo_by_id(db, repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found.")
    if repo.status != "ready":
        raise HTTPException(
            status_code=409,
            detail=f"Repository graph is not ready yet (status: {repo.status}).",
        )
    return serialize_repo_graph(db, repo)