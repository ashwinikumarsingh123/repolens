# repolens
AI-powered GitHub architecture analyzer and mock technical viva app
## Build Progress

**Updated:** December 23, 2026

### Phase 1 — Static Analysis Engine (Complete)
- [x] `cloner.py` — strict GitHub URL validation, shallow `--depth 1` cloning, automatic temp cleanup
- [x] `parser.py` — tree-sitter import extraction + Lizard cyclomatic complexity metrics (tested on `pallets/markupsafe`)
- [x] `graph.py` — internal/external dependency resolution + Tarjan SCC circular dependency detection
- [x] `scorer.py` — deterministic 0–100 readiness scorecard outside the LLM
- [x] `pipeline.py` — unified JSON CLI with progress callback hook

### Phase 2 — Database, Backend API & AI Summaries (In Progress)
- [x] Neon PostgreSQL + `pgvector` (`0.8.7`) setup with untracked `.env` and `.env.example` template
- [x] SQLAlchemy schema (`repositories`, `code_files`, `dependencies`, `code_chunks`, `viva_sessions`) + HNSW cosine index (`ix_code_chunks_embedding_hnsw`)
- [x] FastAPI server (`repository_store.py`, `main.py`) with commit-SHA caching (`git ls-remote`), background jobs, SSE streaming, and React Flow graph endpoint
- [ ] Verify `google-genai` Interactions API summary (`auditor.py`) against cached `markupsafe` record in Neon
- [ ] Phase 3 — Next.js 16 + TypeScript + Tailwind + React Flow 13 dashboard