from __future__ import annotations

from datetime import datetime
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("url", "commit_sha", name="uq_repositories_url_commit_sha"),
        CheckConstraint(
            "status IN ('queued', 'cloning', 'analyzing', 'ready', 'failed')",
            name="ck_repositories_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    default_branch: Mapped[str | None] = mapped_column(String(100), nullable=True)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    primary_language: Mapped[str] = mapped_column(
        String(50), nullable=False, default="unknown"
    )
    stars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_breakdown_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ai_summary_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    analyzed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    files: Mapped[list[CodeFile]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    dependencies: Mapped[list[Dependency]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    chunks: Mapped[list[CodeChunk]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    viva_sessions: Mapped[list[VivaSession]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CodeFile(Base):
    __tablename__ = "code_files"
    __table_args__ = (
        UniqueConstraint("repo_id", "path", name="uq_code_files_repo_path"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    language: Mapped[str] = mapped_column(String(40), nullable=False)
    loc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_complexity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_complexity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    function_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    has_tests_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    repository: Mapped[Repository] = relationship(back_populates="files")
    outgoing_dependencies: Mapped[list[Dependency]] = relationship(
        back_populates="source_file",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    chunks: Mapped[list[CodeChunk]] = relationship(
        back_populates="code_file",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Dependency(Base):
    __tablename__ = "dependencies"
    __table_args__ = (
        CheckConstraint(
            "import_type IN ('internal', 'external')",
            name="ck_dependencies_import_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_file_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("code_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_path: Mapped[str] = mapped_column(String(500), nullable=False)
    import_type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_circular: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    repository: Mapped[Repository] = relationship(back_populates="dependencies")
    source_file: Mapped[CodeFile] = relationship(back_populates="outgoing_dependencies")


class CodeChunk(Base):
    __tablename__ = "code_chunks"
    __table_args__ = (
        Index(
            "ix_code_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("code_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    symbol_name: Mapped[str] = mapped_column(String(200), nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    complexity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content_snippet: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(768), nullable=True)

    repository: Mapped[Repository] = relationship(back_populates="chunks")
    code_file: Mapped[CodeFile] = relationship(back_populates="chunks")


class VivaSession(Base):
    __tablename__ = "viva_sessions"
    __table_args__ = (
        CheckConstraint(
            "target_role IN ('Backend', 'ML', 'Full-Stack', 'SDE')",
            name="ck_viva_sessions_target_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_role: Mapped[str] = mapped_column(String(30), nullable=False)
    questions_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    answers_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    rubric_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    repository: Mapped[Repository] = relationship(back_populates="viva_sessions")