"""SQL/OLTP registry: reference lineage and operational ledgers (SQLite locally).

Holds only small, relational, mutable-by-status state:

- `site -> sample -> slide_section (ssid) -> fullframe (ffid)` registrations.
  A fullframe must be registered before any scientific product is written.
- `operation`: one row per unit of cross-store work (ingest, review import, ...),
  created *before* S3/columnar writes and marked complete only after them
  (spec: "Cross-store workflow writes are reconcilable").
- `review_dispatch` / `review_import`: the Label Studio ledger. An export's
  checksum is unique, so re-importing the same export is detected.

Scientific state (ROI, mask, morphotype history) never lives here; it is the
append-only columnar catalogue (`stores.catalogue`).

Tables are created with `metadata.create_all` for now; Alembic migrations come
once the schema settles.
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
    CheckConstraint,
    DateTime,
    Float,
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


# --- reference lineage --------------------------------------------------------

class Site(Base):
    __tablename__ = "site"

    site: Mapped[str] = mapped_column(String, primary_key=True)  # e.g. ODP-1260
    site_type: Mapped[str | None] = mapped_column(String)  # ODP, IODP, DSDP, ...
    site_number: Mapped[str | None] = mapped_column(String)  # 1260, U1553, ...


class Sample(Base):
    __tablename__ = "sample"
    __table_args__ = (UniqueConstraint("site", "sample"),)

    sample_id: Mapped[str] = mapped_column(String, primary_key=True)  # "{site}__{sample}"
    site: Mapped[str] = mapped_column(ForeignKey("site.site"), nullable=False)
    sample: Mapped[str] = mapped_column(String, nullable=False)  # B_17R_7W_131-132cm
    core_hole: Mapped[str | None] = mapped_column(String)
    core_type: Mapped[str | None] = mapped_column(String)
    core_section_half: Mapped[str | None] = mapped_column(String)
    core_topbottom_depth: Mapped[str | None] = mapped_column(String)


class SlideSection(Base):
    __tablename__ = "slide_section"

    ssid: Mapped[str] = mapped_column(String, primary_key=True)
    sample_id: Mapped[str] = mapped_column(ForeignKey("sample.sample_id"), nullable=False)
    internal_id: Mapped[str | None] = mapped_column(String)  # 137, L001, 016-2; None for non-drilling sites
    nof: Mapped[str] = mapped_column(String, nullable=False)  # N1of1


class Fullframe(Base):
    __tablename__ = "fullframe"
    __table_args__ = (CheckConstraint("width > 0 AND height > 0", name="positive_size"),)

    ffid: Mapped[str] = mapped_column(String, primary_key=True)  # PK: one ffid -> exactly one ssid
    ssid: Mapped[str] = mapped_column(ForeignKey("slide_section.ssid"), nullable=False)
    zoom: Mapped[str] = mapped_column(String, nullable=False)  # Z200, or legacy X5
    focus_area: Mapped[int | None] = mapped_column(Integer)  # n of a `_fa{n}` focus-area re-image
    instrument: Mapped[str] = mapped_column(String, nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pixel_size_um: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    slide_id: Mapped[str | None] = mapped_column(String)
    ff_original_file: Mapped[str | None] = mapped_column(String)
    ff_key: Mapped[str] = mapped_column(String, nullable=False)  # logical S3 key
    heightmap_key: Mapped[str | None] = mapped_column(String)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


# --- operations (cross-store write reconciliation) ------------------------------

class OperationStatus(enum.StrEnum):
    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"


class Operation(Base):
    """A unit of cross-store work. `op_id` is durable: a retry reuses it."""

    __tablename__ = "operation"

    op_id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)  # ingest_fullframe, import_roi_review, ...
    target: Mapped[str] = mapped_column(String, nullable=False)  # ffid, roiid, export key, ...
    status: Mapped[str] = mapped_column(String, nullable=False, default=OperationStatus.PENDING)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    """What the operation will write (revision ids, keys): enough to reconcile it."""
    error: Mapped[str | None] = mapped_column(String)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


# --- Label Studio ledger ---------------------------------------------------------

class ReviewDispatch(Base):
    __tablename__ = "review_dispatch"
    __table_args__ = (UniqueConstraint("ls_project_id", "ls_task_id"),)

    dispatch_id: Mapped[str] = mapped_column(String, primary_key=True)
    record_type: Mapped[str] = mapped_column(String, nullable=False)  # roi_state, mask_state, ...
    target_revision_id: Mapped[str] = mapped_column(String, nullable=False)
    entity_id: Mapped[str] = mapped_column(String, nullable=False)  # roiid or draft id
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


# --- errors ------------------------------------------------------------------------

class RegistrationError(ValueError):
    """A registration contradicts the lineage or an earlier registration."""


class DuplicateExport(RuntimeError):
    """This Label Studio export (by checksum) was already imported."""

    def __init__(self, prior: ReviewImport) -> None:
        super().__init__(f"export {prior.export_sha256[:12]} already imported as {prior.import_id}")
        self.prior_import_id = prior.import_id
        self.prior_op_id = prior.op_id


# --- registry ------------------------------------------------------------------------

def expected_ssid(site: str, sample: str, nof: str, internal_id: str | None) -> str:
    """`{internal_id}__{site}__{sample}__{Nof}`; without internal_id, `{site}__{sample}__{Nof}`."""
    parts = [site, sample, nof] if internal_id is None else [internal_id, site, sample, nof]
    return "__".join(parts)


class Registry:
    """Typed operations over the SQL registry. One instance per database."""

    def __init__(self, url: str) -> None:
        # concurrent flows write from several threads: wait for SQLite's lock rather than fail
        connect_args = {"timeout": 30} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect_args)
        if url.startswith("sqlite"):
            # SQLite ignores foreign keys unless asked, per connection
            event.listen(self.engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @classmethod
    def sqlite(cls, path: str | Path) -> "Registry":
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(f"sqlite:///{path}")

    def create_tables(self) -> None:
        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    # --- lineage ------------------------------------------------------------------

    def register_fullframe(
        self,
        *,
        site: str,
        sample: str,
        nof: str,
        internal_id: str | None,
        ffid: str,
        zoom: str,
        instrument: str,
        focus_area: int | None = None,
        acquired_at: datetime,
        width: int,
        height: int,
        ff_key: str,
        heightmap_key: str | None = None,
        pixel_size_um: float | None = None,
        slide_id: str | None = None,
        ff_original_file: str | None = None,
        site_parts: dict[str, str | None] | None = None,
        sample_parts: dict[str, str | None] | None = None,
    ) -> Fullframe:
        """Register `ffid` and any missing site/sample/slide-section rows above it.

        Idempotent: re-registering identical facts returns the existing row.
        A fact registered as missing (None, e.g. `heightmap_key` before the
        height export was available) may be filled in later; a fact once set
        may not change (another ssid, size, key, ...), which raises.
        """
        ssid = expected_ssid(site, sample, nof, internal_id)
        want_ffid = f"{ssid}{'' if focus_area is None else f'_fa{focus_area}'}_{zoom}"
        if ffid != want_ffid:
            raise RegistrationError(f"ffid {ffid!r} is not {{ssid}}[_fa{{n}}]_{{zoom}} = {want_ffid}")
        sample_id = f"{site}__{sample}"
        wanted = dict(
            ssid=ssid, zoom=zoom, focus_area=focus_area, instrument=instrument, acquired_at=acquired_at, width=width,
            height=height, ff_key=ff_key, heightmap_key=heightmap_key, pixel_size_um=pixel_size_um,
            slide_id=slide_id, ff_original_file=ff_original_file,
        )
        with self.session() as s:
            if s.get(Site, site) is None:
                s.add(Site(site=site, **(site_parts or {})))
            if s.get(Sample, sample_id) is None:
                s.add(Sample(sample_id=sample_id, site=site, sample=sample, **(sample_parts or {})))
            section = s.get(SlideSection, ssid)
            if section is None:
                s.add(SlideSection(ssid=ssid, sample_id=sample_id, internal_id=internal_id, nof=nof))
            existing = s.get(Fullframe, ffid)
            if existing is not None:
                diffs = {k: (getattr(existing, k), v) for k, v in wanted.items()
                         if v is not None and getattr(existing, k) is not None
                         and _norm(getattr(existing, k)) != _norm(v)}
                if diffs:
                    raise RegistrationError(f"{ffid} already registered with different facts: {diffs}")
                for k, v in wanted.items():
                    if v is not None and getattr(existing, k) is None:
                        setattr(existing, k, v)  # fill in a fact that was missing
                return existing
            row = Fullframe(ffid=ffid, **wanted)
            s.add(row)
        return row

    def fullframe(self, ffid: str) -> Fullframe | None:
        with self.session() as s:
            return s.get(Fullframe, ffid)

    def require_fullframe(self, ffid: str) -> Fullframe:
        """The registration every scientific write must find first."""
        row = self.fullframe(ffid)
        if row is None:
            raise RegistrationError(f"{ffid} is not registered; register it before writing products")
        return row

    def site_of(self, ssid: str) -> str:
        with self.session() as s:
            row = s.execute(
                select(Sample.site).join(SlideSection, SlideSection.sample_id == Sample.sample_id)
                .where(SlideSection.ssid == ssid)
            ).scalar_one_or_none()
        if row is None:
            raise RegistrationError(f"slide section {ssid} is not registered")
        return row

    def fullframes_of(self, ssid: str) -> list[Fullframe]:
        with self.session() as s:
            return list(s.scalars(select(Fullframe).where(Fullframe.ssid == ssid).order_by(Fullframe.registered_at)))

    # --- operations -----------------------------------------------------------------

    def begin_operation(self, op_id: str, *, kind: str, target: str, detail: dict[str, Any] | None = None) -> Operation:
        """Create (or resume) an operation before writing S3/columnar data.

        Resuming a pending or failed operation with the same `op_id` bumps
        `attempts` and returns it unchanged otherwise: its recorded `detail`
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
                raise RegistrationError(f"operation {op_id} exists for {op.kind}/{op.target}")
            if op.status != OperationStatus.COMPLETE:
                op.attempts += 1
                op.status = OperationStatus.PENDING
                op.error = None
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

    # --- Label Studio ledger --------------------------------------------------------------

    def record_dispatch(
        self, *, dispatch_id: str, record_type: str, target_revision_id: str, entity_id: str,
        ls_project_id: str, ls_task_id: str,
    ) -> ReviewDispatch:
        with self.session() as s:
            existing = s.get(ReviewDispatch, dispatch_id)
            if existing is not None:
                return existing
            row = ReviewDispatch(
                dispatch_id=dispatch_id, record_type=record_type, target_revision_id=target_revision_id,
                entity_id=entity_id, ls_project_id=ls_project_id, ls_task_id=ls_task_id,
            )
            s.add(row)
        return row

    def record_import(
        self, *, import_id: str, export_sha256: str, export_key: str, ls_project_id: str,
        op_id: str, ls_task_id: str | None = None,
    ) -> ReviewImport:
        """Record an export import; raises DuplicateExport if its checksum was imported before."""
        prior = self.import_by_checksum(export_sha256)
        if prior is not None:
            raise DuplicateExport(prior)
        try:
            with self.session() as s:
                row = ReviewImport(
                    import_id=import_id, export_sha256=export_sha256, export_key=export_key,
                    ls_project_id=ls_project_id, ls_task_id=ls_task_id, op_id=op_id,
                )
                s.add(row)
        except IntegrityError:
            # lost a race with a concurrent import of the same export
            prior = self.import_by_checksum(export_sha256)
            if prior is None:
                raise
            raise DuplicateExport(prior) from None
        return row

    def import_by_checksum(self, export_sha256: str) -> ReviewImport | None:
        with self.session() as s:
            return s.scalars(select(ReviewImport).where(ReviewImport.export_sha256 == export_sha256)).first()


def _norm(value: Any) -> Any:
    """Compare datetimes timezone-insensitively (SQLite drops tzinfo on read)."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return value
