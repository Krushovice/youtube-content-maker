"""Initial schema: pipeline_jobs and shorts tables

Revision ID: 0001
Revises:
Create Date: 2025-01-01 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_jobstatus = sa.Enum(
    "pending",
    "downloading",
    "transcribing",
    "analyzing",
    "generating",
    "voiceover",
    "rendering",
    "done",
    "failed",
    "cancelled",
    name="jobstatus",
)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "pipeline_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("status", _jobstatus, nullable=False, server_default="pending"),
        sa.Column("input_url", sa.Text(), nullable=True),
        sa.Column("input_file", sa.Text(), nullable=True),
        sa.Column("video_path", sa.Text(), nullable=True),
        sa.Column("transcript_path", sa.Text(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("shorts_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("celery_task_id", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_pipeline_jobs_status", "pipeline_jobs", ["status"])

    op.create_table(
        "shorts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("pipeline_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("hook_text", sa.Text(), nullable=False),
        sa.Column("hook_type", sa.String(50), nullable=False),
        sa.Column("virality_score", sa.Float(), nullable=False),
        sa.Column("source_start_ms", sa.Integer(), nullable=False),
        sa.Column("source_end_ms", sa.Integer(), nullable=False),
        sa.Column("scenario", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("output_path", sa.Text(), nullable=True),
        sa.Column("thumbnail_path", sa.Text(), nullable=True),
        sa.Column("duration_sec", sa.Float(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shorts_job_id", "shorts", ["job_id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_shorts_job_id", table_name="shorts")
    op.drop_table("shorts")
    op.drop_index("ix_pipeline_jobs_status", table_name="pipeline_jobs")
    op.drop_table("pipeline_jobs")
    _jobstatus.drop(op.get_bind(), checkfirst=True)
