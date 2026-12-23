# RepoLens — Master Technical Specification (SPEC.md)

Single source of truth for RepoLens. Do not change folder names, API paths, JSON field names, or database columns without updating this file first.

## 1. Folder Structure
repolens/
├── README.md
├── SPEC.md
├── .gitignore
├── backend/                # Python FastAPI + static analysis (Gemini lane)
│   ├── app/
│   │   ├── main.py         # FastAPI entry point & CORS
│   │   ├── analyzer/       # Safe clone, tree-sitter, lizard, DFS cycles, scorer
│   │   ├── db/             # SQLAlchemy models & Neon pgvector queries
│   │   └── ai/             # google-genai structured audit & Viva grading
│   ├── requirements.txt
│   └── Dockerfile
└── frontend/               # Next.js 16 + TypeScript + Tailwind (Codex/GPT lane)

## 2. Pinned Tech Stack
- Local Runtime: Python 3.14.5 (via `py`), Node.js 26.15.1 LTS, Git 2.55.0
- Parsing & Metrics: `tree-sitter` 0.27.0 (+ grammar packages), `lizard` 1.26.2
- Backend API: `fastapi` 0.168.4, SSE progress streaming
- AI SDK: `google-genai` 3.12.0 (v1 API, `httpx2` client; never use deprecated `google-generativeai`)
- Frontend: `next` 16.5.3 (App Router, TypeScript, Tailwind CSS), `@xyflow/react` 13.1.0
- Database: Neon PostgreSQL with `pgvector` (768-dim cosine HNSW index)
- Hosting (Free Tier): Vercel (frontend), Render (FastAPI backend), Neon (database)

## 3. Database Schema (Keyed by Repo URL + Commit SHA)
- `repositories`: id, owner, name, url, default_branch, commit_sha (unique with url), primary_language, stars, overall_score, score_breakdown_json, ai_summary_json, status (`queued`|`cloning`|`analyzing`|`ready`|`failed`), analyzed_at
- `code_files`: id, repo_id, path, language, loc, avg_complexity, max_complexity, function_count, has_tests_flag
- `dependencies`: id, repo_id, source_file_id, target_path, import_type (`internal`|`external`), is_circular
- `code_chunks`: id, repo_id, file_id, symbol_name, start_line, end_line, complexity, content_snippet, embedding vector(768)
- `viva_sessions`: id, repo_id, target_role (`Backend`|`ML`|`Full-Stack`|`SDE`), questions_json, answers_json, rubric_score, created_at

## 4. API Endpoints
- `GET  /api/health` → `{ "status": "ok" }`
- `POST /api/repos/analyze` → body `{ "repo_url": "https://github.com/owner/repo" }` → `{ "job_id": "...", "repo_id": "...", "cached": false }`
- `GET  /api/jobs/{job_id}/stream` → Server-Sent Events (`stage`, `percent`, `message`, `repo_id`)
- `GET  /api/repos/{repo_id}` → repository metadata, overall_score, score_breakdown, top fixes, ai_summary
- `GET  /api/repos/{repo_id}/graph` → React Flow `{ "nodes": [...], "edges": [...], "cycles": [...] }`
- `POST /api/repos/{repo_id}/viva/start` → body `{ "target_role": "Backend" }` → session + grounded questions
- `POST /api/viva/{session_id}/answer` → body `{ "question_index": 0, "answer": "..." }` → rubric score + feedback

## 5. Deterministic Readiness Scorecard (100 Points, Computed Outside LLM)
- Complexity & Maintainability: 25 pts
- Architecture & Modularity: 25 pts
- Documentation & DX: 20 pts
- Testing & Code Hygiene: 20 pts
- Repository Signals: 10 pts

## 6. Security Rules (Non-Negotiable)
1. Zero code execution: never run, compile, or `import` code from analyzed repos.
2. Strict URL validation: allow only `https://github.com/<owner>/<repo>`.
3. Resource caps: `git clone --depth 1 --single-branch`, reject >50 MB or >500 source files, disable hooks/symlinks, clean up temp dir after parsing.
4. Prompt-injection defense: wrap untrusted README/code inside XML delimiters; LLM never overrides numeric scores.
5. Runtime cost protection: live website uses free/low-cost runtime API tiers, never coding-flagship models.

## 7. Team Lane Rules
- Tech Lead (User): secrets, design approval, local testing, Git commits/pushes.
- Gemini: `SPEC.md`, `backend/`, DB schema, security, code walkthroughs.
- ChatGPT dot: task tracking & reminders. Codex (GPT-6.3 Astra): `frontend/` matching this exact spec.