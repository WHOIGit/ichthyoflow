"""Operational SQL ledgers for ``ichthyoflow`` (SQLite in dev, PostgreSQL in prod).

Holds ONLY ``ichthyoflow``'s mutable operational state:
- ``operation``: one row per unit of cross-store work (ingest, review import, ...),
  created *before* S3/catalogue writes and marked complete only after them
  (spec: "Cross-store workflow writes are reconcilable").
- ``review_dispatch`` / ``review_import``: the Label Studio ledger. An export's
  checksum is unique, so re-importing the same export is detected.

Reference lineage (``site``, ``sample``, ``slide_section``, ``fullframe``,
``instrument``, ``imaging_configuration``, ``model``, ``object_link``) and
scientific state live exclusively in ``ichthyolith-db`` and are accessed via
``IchthyolithImprovClient``.
"""

from __future__ import annotations

import enum
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    event,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# --- operations (cross-store write reconciliation) ----------------------------


class OperationStatus(enum.StrEnum):
    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"


class Operation(Base):
    """A unit of cross-store work. ``op_id`` is durable: a retry reuses it."""

    __tablename__ = "operation"

    op_id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    target: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default=OperationStatus.PENDING)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    """What the operation will write (revision ids, keys): enough to reconcile it."""
    error: Mapped[str | None] = mapped_column(String)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


# --- Label Studio ledger ------------------------------------------------------


class ReviewDispatch(Base):
    __tablename__ = "review_dispatch"
    __table_args__ = (UniqueConstraint("ls_project_id", "ls_task_id"),)

    dispatch_id: Mapped[str] = mapped_column(String, primary_key=True)
    record_type: Mapped[str] = mapped_column(String, nullable=False)
    target_revision_id: Mapped[str] = mapped_column(String, nullable=False)
    entity_id: Mapped[str] = mapped_column(String, nullable=False)
    ls_project_id: Mapped[str] = mapped_column(String, nullable=False)
    ls_task_id: Mapped[str] = mapped_column(String, nullable=False)
    dispatched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class ReviewImport(Base):
    __tablename__ = "review_import"

    import_id: Mapped[str] = mapped_column(String, primary_key=True)
    export_sha256: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    export_key: Mapped[str] = mapped_column(String, nullable=False)
    ls_project_id: Mapped[str] = mapped_column(String, nullable=False)
    ls_task_id: Mapped[str | None] = mapped_column(String)
    op_id: Mapped[str] = mapped_column(ForeignKey("operation.op_id"), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


# --- errors -------------------------------------------------------------------


class OperationError(ValueError):
    """An operational ledger call contradicts an earlier operation record."""


class DuplicateExport(RuntimeError):
    """This Label Studio export (by checksum) was already imported."""

    def __init__(self, prior: ReviewImport) -> None:
        super().__init__(f"export {prior.export_sha256[:12]} already imported as {prior.import_id}")
        self.prior_import_id = prior.import_id
        self.prior_op_id = prior.op_id


# --- operational ledger -------------------------------------------------------


class OpsLedger:
    """Typed operations over ``ichthyoflow``'s operational SQL ledger."""

    def __init__(self, url: str) -> None:
        is_sqlite = url.startswith("sqlite")
        connect_args = {"timeout": 30} if is_sqlite else {}
        kwargs: dict[str, Any] = {"connect_args": connect_args}
        if not is_sqlite:
            kwargs["pool_pre_ping"] = True
        self.engine = create_engine(url, **kwargs)
        if is_sqlite:
            def _on_connect(conn: Any, _: Any) -> None:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA journal_mode=WAL")

            event.listen(self.engine, "connect", _on_connect)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @classmethod
    def sqlite(cls, path: str | Path) -> "OpsLedger":
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(f"sqlite:///{path}")

    def create_tables(self) -> None:
        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    # --- operations -----------------------------------------------------------

    def begin_operation(
        self,
        op_id: str,
        *,
        kind: str,
        target: str,
        detail: dict[str, Any] | None = None,
    ) -> Operation:
        """Create (or resume) an operation before writing S3/catalogue data.

        Resuming a pending or failed operation with the same ``op_id`` bumps
        ``attempts`` and returns it unchanged otherwise: its recorded ``detail``
        (revision ids, keys) is what the retry must reuse. A complete
        operation is returned as is; the caller should skip the work.
        """
        with self.session() as s:
            op = s.get(Operation, op_id)
            if op is None:
                op = Operation(op_id=op_id, kind=kind, target=target, detail=detail or {})
                s.add(op)
                return op
            if (op.kind, op.target) != (kind, target):
                raise OperationError(f"operation {op_id} exists for {op.kind}/{op.target}")
            if op.status != OperationStatus.COMPLETE:
                op.attempts += 1
                op.status = OperationStatus.PENDING
                op.error = None
                op.updated_at = _now()
            return op

    def get_operation(self, op_id: str) -> Operation | None:
        with self.session() as s:
            return s.get(Operation, op_id)

    def update_operation_detail(self, op_id: str, updates: dict[str, Any]) -> Operation:
        """Merge ``updates`` into an existing operation's JSON ``detail`` durably."""
        with self.session() as s:
            op = s.get(Operation, op_id)
            if op is None:
                raise KeyError(op_id)
            op.detail = {**(op.detail or {}), **updates}
            op.updated_at = _now()
            return op

    def complete_operation(self, op_id: str) -> None:
        self._set_status(op_id, OperationStatus.COMPLETE, None)

    def fail_operation(self, op_id: str, error: str) -> None:
        self._set_status(op_id, OperationStatus.FAILED, error)

    def incomplete_operations(self, kind: str | None = None) -> list[Operation]:
        """Pending or failed operations: the reconciliation worklist."""
        with self.session() as s:
            q = select(Operation).where(Operation.status != OperationStatus.COMPLETE)
            if kind:
                q = q.where(Operation.kind == kind)
            return list(s.scalars(q.order_by(Operation.created_at)))

    def _set_status(self, op_id: str, status: OperationStatus, error: str | None) -> None:
        with self.session() as s:
            op = s.get(Operation, op_id)
            if op is None:
                raise KeyError(op_id)
            op.status, op.error, op.updated_at = status, error, _now()

    # --- Label Studio ledger --------------------------------------------------

    def record_dispatch(
        self,
        *,
        dispatch_id: str,
        record_type: str,
        target_revision_id: str,
        entity_id: str,
        ls_project_id: str,
        ls_task_id: str,
    ) -> ReviewDispatch:
        with self.session() as s:
            existing = s.get(ReviewDispatch, dispatch_id)
            if existing is not None:
                return existing
            row = ReviewDispatch(
                dispatch_id=dispatch_id,
                record_type=record_type,
                target_revision_id=target_revision_id,
                entity_id=entity_id,
                ls_project_id=ls_project_id,
                ls_task_id=ls_task_id,
            )
            s.add(row)
        return row

    def record_import(
        self,
        *,
        import_id: str,
        export_sha256: str,
        export_key: str,
        ls_project_id: str,
        op_id: str,
        ls_task_id: str | None = None,
    ) -> ReviewImport:
        """Record an export import; raises :class:`DuplicateExport` if its checksum was imported before."""
        prior = self.import_by_checksum(export_sha256)
        if prior is not None:
            raise DuplicateExport(prior)
        try:
            with self.session() as s:
                row = ReviewImport(
                    import_id=import_id,
                    export_sha256=export_sha256,
                    export_key=export_key,
                    ls_project_id=ls_project_id,
                    ls_task_id=ls_task_id,
                    op_id=op_id,
                )
                s.add(row)
        except IntegrityError:
            prior = self.import_by_checksum(export_sha256)
            if prior is None:
                raise
            raise DuplicateExport(prior) from None
        return row

    def import_by_checksum(self, export_sha256: str) -> ReviewImport | None:
        with self.session() as s:
            return s.scalars(select(ReviewImport).where(ReviewImport.export_sha256 == export_sha256)).first()


# Backwards-compatible alias while callers migrate to OpsLedger
Registry = OpsLedger
RegistrationError = OperationError
