from __future__ import annotations

from sqlalchemy import text

from app.db import models  # noqa: F401 - registers ORM tables on Base.metadata
from app.db.database import Base, engine


def init_db() -> None:
    """Ensure pgvector exists and create all RepoLens tables and indexes."""
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(bind=conn)

        tables = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' ORDER BY table_name"
            )
        ).scalars().all()

        indexes = conn.execute(
            text(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname = 'public' "
                "AND indexname = 'ix_code_chunks_embedding_hnsw'"
            )
        ).scalars().all()

    print("Connected to Neon successfully.")
    print(f"Tables ({len(tables)}): {tables}")
    print(f"HNSW vector index: {indexes}")


if __name__ == "__main__":
    init_db()