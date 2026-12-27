feat/phase4-public-deploy
# RepoLens

AI-powered GitHub architecture analyzer and readiness scorecard built for a **$0/month** stack.

**Live demo:** `LIVE_DEMO_URL_PLACEHOLDER`

> **Cold-start note:** The API runs on Render Free (spins down after 15 minutes of idle time). The first visit after sleep takes ~45–60 seconds while the server wakes up.

## Architecture

```text
Browser
  -> Vercel (Next.js 16 App Router + React Flow)
  -> Render Free (FastAPI + Docker + shallow git clone + tree-sitter + Lizard)
  -> Neon PostgreSQL + pgvector (cached reports & graph data)
  -> Gemini API (grounded architectural summaries)
```

## Local Setup

### Backend
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate  # or source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # set DATABASE_URL, GEMINI_API_KEY, ALLOWED_ORIGINS
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`. The Next.js API proxy (`/api/[...path]`) forwards requests to `http://127.0.0.1:8000` in local development and uses `REPOLENS_API_URL` in Vercel production.

## Environment Variables

- **Render (`repolens-api`)**: `DATABASE_URL`, `GEMINI_API_KEY`, `ALLOWED_ORIGINS`, `GEMINI_MODEL=gemini-3.5-flash-lite`
- **Vercel (`frontend`)**: `REPOLENS_API_URL` (your Render service URL, e.g. `https://repolens-api.onrender.com`)
