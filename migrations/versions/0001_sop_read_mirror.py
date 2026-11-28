"""create the read-only S3-SOP mirror tables

These three tables mirror the SOP engine (order S3-SOP). This service only ever
selects from them; the columns match the platform convention (id, org_id,
site_id, created_at, created_by, updated_at, deleted_at) so the mirror stays a
straight copy of the upstream schema.

Revision ID: 0001_sop_read_mirror
Revises:
Create Date: 2026-11-20
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_sop_read_mirror"
down_revision = None
branch_labels = None
depends_on = None


def _platform_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False, index=True),
        sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "sop_template",
        *_platform_columns(),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index("ix_sop_template_code", "sop_template", ["code"])

    op.create_table(
        "sop_instance",
        *_platform_columns(),
        sa.Column("template_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("position_code", sa.String(64), nullable=False),
        sa.Column("position_name", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["template_id"], ["sop_template.id"]),
    )
    op.create_index("ix_sop_instance_template_id", "sop_instance", ["template_id"])
    op.create_index("ix_sop_instance_position_code", "sop_instance", ["position_code"])

    op.create_table(
        "sop_todo",
        *_platform_columns(),
        sa.Column("instance_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("step_code", sa.String(64), nullable=False),
        sa.Column("step_name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("work_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["instance_id"], ["sop_instance.id"]),
    )
    op.create_index("ix_sop_todo_instance_id", "sop_todo", ["instance_id"])
    op.create_index("ix_sop_todo_status", "sop_todo", ["status"])
    op.create_index("ix_sop_todo_due_at", "sop_todo", ["due_at"])
    # the panel always filters on (org, site, due window)
    op.create_index("ix_sop_todo_scope_due", "sop_todo", ["org_id", "site_id", "due_at"])


def downgrade() -> None:
    op.drop_table("sop_todo")
    op.drop_table("sop_instance")
    op.drop_table("sop_template")
