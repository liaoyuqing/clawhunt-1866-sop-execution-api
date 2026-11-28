"""Read-only mirror of the S3-SOP instance and to-do tables.

This service never writes to these tables: they are owned by the S3-SOP engine
and replicated into this schema so the dashboard can aggregate them. Every table
carries the platform audit columns (id / org_id / site_id / created_at /
created_by / updated_at / deleted_at) and soft deletes via ``deleted_at``.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, PlatformColumnsMixin


class TodoStatus:
    """Status vocabulary of a to-do, exactly as published by S3-SOP."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    NOT_APPLICABLE = "not_applicable"

    OPEN = (PENDING, IN_PROGRESS)
    CLOSED = (COMPLETED, SKIPPED)
    #: statuses that must never enter a denominator (AC2)
    EXCLUDED_FROM_DENOMINATOR = (CANCELLED, NOT_APPLICABLE)

    ALL = (PENDING, IN_PROGRESS, COMPLETED, SKIPPED, CANCELLED, NOT_APPLICABLE)


class SopTemplate(PlatformColumnsMixin, Base):
    __tablename__ = "sop_template"

    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    instances: Mapped[list["SopInstance"]] = relationship(back_populates="template")


class SopInstance(PlatformColumnsMixin, Base):
    __tablename__ = "sop_instance"

    template_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sop_template.id"), nullable=False, index=True
    )
    position_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    position_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)

    template: Mapped[SopTemplate] = relationship(back_populates="instances")
    todos: Mapped[list["SopTodo"]] = relationship(back_populates="instance")


class SopTodo(PlatformColumnsMixin, Base):
    __tablename__ = "sop_todo"

    instance_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sop_instance.id"), nullable=False, index=True
    )
    step_code: Mapped[str] = mapped_column(String(64), nullable=False)
    step_name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    #: measured working time of the step, in seconds (0 when never started)
    work_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    instance: Mapped[SopInstance] = relationship(back_populates="todos")
