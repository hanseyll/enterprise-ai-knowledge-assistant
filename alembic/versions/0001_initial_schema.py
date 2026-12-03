"""Initial schema: documents, chunks (pgvector + full-text), query logs.

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.core.config import get_settings

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The vector dimension is part of the schema contract. Changing embedding models with a
# different dimension requires a new migration + re-embedding (docs/adr/0002).
DIMENSIONS = get_settings().embedding_dimensions


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "documents",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("visibility", sa.String(16), nullable=False),
        sa.Column("allowed_groups", pg.ARRAY(sa.String(128)), nullable=False, server_default="{}"),
        sa.Column("tags", pg.ARRAY(sa.String(64)), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text),
        sa.Column("chunk_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("page_count", sa.Integer),
        sa.Column("embedding_model", sa.String(128)),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("visibility IN ('private','tenant','restricted')", name="ck_documents_visibility"),
        sa.CheckConstraint("status IN ('pending','processing','ready','failed')", name="ck_documents_status"),
    )
    op.create_index("ix_documents_tenant_created", "documents", ["tenant_id", "created_at"])
    op.create_index("uq_documents_tenant_sha256", "documents", ["tenant_id", "sha256"], unique=True)
    op.create_index("ix_documents_tags", "documents", ["tags"], postgresql_using="gin")
    # Small partial index that makes job claiming cheap regardless of table size.
    op.create_index(
        "ix_documents_jobs",
        "documents",
        ["available_at"],
        postgresql_where=sa.text("status IN ('pending','processing')"),
    )

    op.create_table(
        "chunks",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", pg.UUID(as_uuid=True), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("token_count", sa.Integer, nullable=False),
        sa.Column("page_start", sa.Integer),
        sa.Column("page_end", sa.Integer),
        sa.Column("heading", sa.Text),
        sa.Column("metadata", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column(
            "content_tsv",
            pg.TSVECTOR,
            sa.Computed("to_tsvector('english', coalesce(heading, '') || ' ' || content)", persisted=True),
        ),
    )
    op.create_index("uq_chunks_document_index", "chunks", ["document_id", "chunk_index"], unique=True)
    op.create_index("ix_chunks_tenant", "chunks", ["tenant_id"])
    op.create_index("ix_chunks_tsv", "chunks", ["content_tsv"], postgresql_using="gin")
    # HNSW over cosine distance. m / ef_construction are pgvector defaults made explicit.
    op.execute(
        "CREATE INDEX ix_chunks_embedding_hnsw ON chunks "
        "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )

    op.create_table(
        "query_logs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("insufficient_evidence", sa.Boolean, nullable=False),
        sa.Column("prompt_tokens", sa.Integer, nullable=False),
        sa.Column("completion_tokens", sa.Integer, nullable=False),
        sa.Column("embedding_tokens", sa.Integer, nullable=False),
        sa.Column("cost_usd", sa.Float, nullable=False),
        sa.Column("latency_ms", sa.Float, nullable=False),
        sa.Column("chat_model", sa.String(128), nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(64)),
        sa.Column("retrieved_chunk_ids", pg.ARRAY(sa.String(36)), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_query_logs_tenant_created", "query_logs", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_table("query_logs")
    op.drop_table("chunks")
    op.drop_table("documents")
