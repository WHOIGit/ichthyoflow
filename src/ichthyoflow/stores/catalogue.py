"""Columnar scientific catalogue on improv (local DuckDB + Parquet).

Follows improv's batch-producer model (design.md, "Improv's provenance log is
authoritative; index tables serve queries"):

- `provenance` (improv): one append-only envelope per scientific record.
  kind = record type, image_id = roiid (or draft id), source = producer_id,
  timestamp = recorded_at, data = the full typed payload.
- one index table per kind (an improv ProvenancePlugin each): a deterministic
  projection of the envelope with the queryable columns, the common columns,
  and the envelope's `data_hash`.
- `images` (improv): fullframes, and each numbered ROI as a child image.
- `mask_geometry`: content-addressed, not a provenance kind.

Writes only append. Readers deduplicate (envelopes on improv's identity,
index rows on their full tuple), so a retry that resends an identical payload
collapses to one record. That is why every payload field, including
`revision_id`, `recorded_at` and the mark, is fixed by the caller *before*
the first write attempt.

Every write first checks the SQL registry: a record's `ffid` must be
registered (spec: "Fullframe registration precedes scientific products").
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar

from amplify_db_utils import DuckDBParquetConfig, DuckDBParquetStore
from improv.hashing import canonical_data_hash
from improv.models.image import ImageRecord
from improv.models.provenance import ProvenanceEnvelope
from improv.store.dedup import dedup_rows
from improv.store.images import get_image, write_images
from improv.store.provenance import get_provenance_by_kind, write_provenance
from improv.store.tables import create_service_tables, declare_service_tables, verify_service_tables
from pydantic import BaseModel

from ichthyoflow.core.keys import roi_number
from ichthyoflow.core.masks import ENCODING, MaskGeometry
from ichthyoflow.core.numbering import NumberingHistory
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueIdentity,
    DraftIdentity,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    entity_id,
)
from ichthyoflow.schemas.ingestion import RoiRevisionInput
from ichthyoflow.schemas.masks_features import MaskRevisionInput

from .registry import Registry

INDEX_PARTITION_BY = ["site"]


# --- index row schemas -------------------------------------------------------------

class IndexCommon(BaseModel):
    """Columns every index table carries (design/ROI-DB.md, "Common columns")."""

    site: str
    ssid: str
    ffid: str
    entity_id: str  # roiid, or {ffid}__draft_{roi_coords}; the envelope's image_id
    roiid: str | None = None
    objid: str | None = None
    revision_id: str
    parent_revision_id: str | None = None
    action: str | None = None
    producer_kind: str
    producer_id: str
    recorded_at: datetime
    model_id: str | None = None
    inference_parameter_hash: str | None = None
    prefect_flow_run_id: str | None = None
    prefect_task_run_id: str | None = None
    data_hash: str  # leads back to the provenance envelope


class RoiStateIndex(IndexCommon):
    roi_mark: int
    roi_class: str
    x1: int | None = None  # null when deleted
    y1: int | None = None
    x2: int | None = None
    y2: int | None = None
    confidence: float | None = None


class MaskStateIndex(IndexCommon):
    roi_mask_mark: int
    roi_revision_id: str
    roi_mark: int
    mask_sha256: str
    review_status: str  # inferred | verified


class MaskGeometryRow(BaseModel):
    mask_sha256: str
    mask_hash: str
    site: str
    ssid: str
    ffid: str
    x1: int
    y1: int
    x2: int
    y2: int
    area_px: int
    encoding: str
    rle: str


# --- plugins (improv ProvenancePlugin protocol) -------------------------------------------

def _common(identity: CatalogueIdentity | DraftIdentity, prov: ProcessingProvenance, data_hash: str,
            *, revision_id: str, action: str | None) -> dict[str, Any]:
    is_draft = isinstance(identity, DraftIdentity)
    return dict(
        site=identity.site, ssid=identity.ssid, ffid=identity.ffid, entity_id=entity_id(identity),
        roiid=None if is_draft else identity.roiid, objid=None if is_draft else identity.objid,
        revision_id=revision_id, parent_revision_id=prov.parent_revision_id, action=action,
        producer_kind=prov.producer_kind.value, producer_id=prov.producer_id, recorded_at=prov.recorded_at,
        model_id=prov.model_id, inference_parameter_hash=prov.inference_parameter_hash,
        prefect_flow_run_id=prov.prefect_flow_run_id, prefect_task_run_id=prov.prefect_task_run_id,
        data_hash=data_hash,
    )


class IchthyoflowPlugin:
    """Base for the per-kind plugins. Subclasses set the class attributes and `project`.

    improv's protocol yields one index row per envelope (`extract_index_record`);
    a mask_state envelope covers every object mask of one ROI state, so the
    plugins also offer `extract_index_records` (one row per object mask), which
    is what ichthyoflow's own dual-write uses.
    """

    kind: ClassVar[str]
    payload_model: ClassVar[type[BaseModel]]
    index_schema: ClassVar[type[BaseModel]]
    partition_by: ClassVar[list[str]] = INDEX_PARTITION_BY

    @property
    def index_table(self) -> str:
        return self.kind

    def create_index(self, store: Any) -> None:
        store.create_table(self.index_table, self.index_schema, partition_by=self.partition_by)

    def extract_index_records(self, envelope: ProvenanceEnvelope) -> list[dict]:
        payload = self.payload_model.model_validate(envelope.data)
        return [self.index_schema(**row).model_dump() for row in self.project(payload, envelope.data_hash)]

    def extract_index_record(self, envelope: ProvenanceEnvelope) -> dict | None:
        rows = self.extract_index_records(envelope)
        return rows[0] if rows else None

    def project(self, payload: Any, data_hash: str) -> list[dict]:
        raise NotImplementedError


class RoiStatePlugin(IchthyoflowPlugin):
    kind = RecordType.ROI_STATE.value
    payload_model = RoiRevisionInput
    index_schema = RoiStateIndex

    def project(self, p: RoiRevisionInput, data_hash: str) -> list[dict]:
        box = p.bbox
        return [dict(
            **_common(p.identity, p.provenance, data_hash, revision_id=p.roi_revision_id, action=p.action.value),
            roi_mark=p.roi_mark, roi_class=p.roi_class.value,
            x1=box.x1 if box else None, y1=box.y1 if box else None,
            x2=box.x2 if box else None, y2=box.y2 if box else None,
            confidence=p.confidence,
        )]


class MaskStatePlugin(IchthyoflowPlugin):
    kind = RecordType.MASK_STATE.value
    payload_model = MaskRevisionInput
    index_schema = MaskStateIndex

    def project(self, p: MaskRevisionInput, data_hash: str) -> list[dict]:
        roi = p.target.roi
        status = "verified" if p.provenance.producer_kind is ProducerKind.HUMAN else "inferred"
        rows = []
        for mask in p.masks:
            common = _common(roi.identity, p.provenance, data_hash, revision_id=p.mask_revision_id, action=None)
            common["objid"] = mask.objid
            if p.parent_mask_revision_id is not None:
                common["parent_revision_id"] = p.parent_mask_revision_id
            rows.append(dict(
                **common, roi_mask_mark=p.roi_mask_mark, roi_revision_id=roi.roi_revision_id,
                roi_mark=roi.roi_mark, mask_sha256=mask.mask_sha256, review_status=status,
            ))
        return rows


PLUGINS: dict[str, IchthyoflowPlugin] = {p.kind: p for p in (RoiStatePlugin(), MaskStatePlugin())}
"""Kinds implemented so far; mask_features, morphotype_* and canonical_publication join in their phases."""


class GeometryConflict(RuntimeError):
    """A stored geometry row disagrees with the geometry its mask_sha256 claims."""


# --- precedence ----------------------------------------------------------------------------

def current_of(rows: Sequence[dict], mark: str) -> dict | None:
    """The row that takes precedence: highest `mark` among human rows if any exist, else overall.

    Ties (which a correct writer never produces) break on recorded_at, then revision_id.
    """
    if not rows:
        return None
    human = [r for r in rows if r["producer_kind"] == ProducerKind.HUMAN.value]
    pool = human or list(rows)
    return max(pool, key=lambda r: (r[mark], _utc(r["recorded_at"]), r["revision_id"]))


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts


# --- the catalogue ---------------------------------------------------------------------------

class Catalogue:
    """Append-only scientific catalogue: improv columnar store + the SQL registry."""

    def __init__(self, store: DuckDBParquetStore, registry: Registry) -> None:
        self.store = store
        self.registry = registry

    # --- setup ------------------------------------------------------------------------

    @staticmethod
    def _store(root: str | Path) -> DuckDBParquetStore:
        Path(root).mkdir(parents=True, exist_ok=True)
        return DuckDBParquetStore(DuckDBParquetConfig(root=str(root)))

    @classmethod
    def provision(cls, root: str | Path, registry: Registry) -> "Catalogue":
        """Create every table (improv's, the index tables, mask_geometry). One process only."""
        store = cls._store(root)
        create_service_tables(store, list(PLUGINS.values()))
        store.create_table("mask_geometry", MaskGeometryRow, partition_by=INDEX_PARTITION_BY)
        registry.create_tables()
        return cls(store, registry)

    @classmethod
    def open(cls, root: str | Path, registry: Registry) -> "Catalogue":
        """Declare (not create) the tables and fail fast if any is missing."""
        store = cls._store(root)
        declare_service_tables(store, list(PLUGINS.values()))
        store.register_table("mask_geometry", MaskGeometryRow, partition_by=INDEX_PARTITION_BY)
        verify_service_tables(store, list(PLUGINS.values()))
        if "mask_geometry" not in store.list_tables():
            raise RuntimeError("mask_geometry table missing; run Catalogue.provision first")
        return cls(store, registry)

    # --- writes ---------------------------------------------------------------------------

    def append(self, kind: RecordType | str, payload: BaseModel) -> list[dict]:
        """Append one scientific record: its envelope, then its index row(s).

        Returns the index rows written. Re-appending an identical payload is
        harmless: both writes collapse on read.
        """
        return self.append_many(kind, [payload])

    def append_many(self, kind: RecordType | str, payloads: Sequence[BaseModel]) -> list[dict]:
        """Append records of one kind in a single write per table.

        Each write call adds one Parquet file per partition, so batching (e.g.
        all of an ffid's ROI states at once) keeps the file count down.
        """
        plugin = PLUGINS[RecordType(kind).value]
        if not payloads:
            return []
        instruments: dict[str, str] = {}
        envelopes, rows = [], []
        for payload in payloads:
            if not isinstance(payload, plugin.payload_model):
                raise TypeError(f"{plugin.kind} expects {plugin.payload_model.__name__}, got {type(payload).__name__}")
            identity, prov = self._identity_and_provenance(payload)
            if identity.ffid not in instruments:
                instruments[identity.ffid] = self.registry.require_fullframe(identity.ffid).instrument
            data = payload.model_dump(mode="json")
            envelope = ProvenanceEnvelope(
                image_id=entity_id(identity), kind=plugin.kind, source=prov.producer_id,
                timestamp=prov.recorded_at, data=data, instrument=instruments[identity.ffid],
                data_hash=canonical_data_hash(data),
            )
            envelopes.append(envelope)
            rows.extend(plugin.extract_index_records(envelope))
        write_provenance(self.store, envelopes, parsers=[])
        self.store.write(plugin.index_table, rows)
        return rows

    @staticmethod
    def _identity_and_provenance(payload: BaseModel) -> tuple[CatalogueIdentity | DraftIdentity, ProcessingProvenance]:
        if isinstance(payload, MaskRevisionInput):
            return payload.target.roi.identity, payload.provenance
        return payload.identity, payload.provenance  # type: ignore[attr-defined]

    def register_fullframe_image(self, ffid: str) -> None:
        """Improv image record for a registered fullframe (idempotent)."""
        ff = self.registry.require_fullframe(ffid)
        if get_image(self.store, ffid, parsers=[], instrument_hint=ff.instrument) is None:
            write_images(self.store, [ImageRecord(image_id=ffid, timestamp=_utc(ff.acquired_at),
                                                  instrument=ff.instrument)], parsers=[])

    def register_roi_image(self, roiid: str) -> None:
        """Improv child-image record for a numbered ROI (idempotent). Boxes live in roi_state."""
        self.register_roi_images([roiid])

    def register_roi_images(self, roiids: Iterable[str]) -> int:
        """Child-image records for numbered ROIs not yet registered, in one write; returns how many."""
        records = []
        for roiid in roiids:
            ffid = roiid.rsplit("__roi", 1)[0]
            ff = self.registry.require_fullframe(ffid)
            if get_image(self.store, roiid, parsers=[], instrument_hint=ff.instrument) is None:
                records.append(ImageRecord(
                    image_id=roiid, timestamp=_utc(ff.acquired_at), instrument=ff.instrument,
                    parent_image_id=ffid, roi_index=roi_number(roiid),
                ))
        if records:
            write_images(self.store, records, parsers=[])
        return len(records)

    def put_geometry(self, geometry: MaskGeometry, *, site: str, ssid: str) -> bool:
        """Append `geometry` unless its mask_sha256 is present; True if a row was written.

        An existing row must match the geometry exactly, else GeometryConflict.
        """
        existing = self.geometry_row(geometry.mask_sha256)
        if existing is not None:
            stored = (existing["ffid"], existing["x1"], existing["y1"], existing["x2"], existing["y2"], existing["rle"])
            m = geometry.mbox
            if stored != (geometry.ffid, m.x1, m.y1, m.x2, m.y2, geometry.rle):
                raise GeometryConflict(f"mask_sha256 {geometry.mask_sha256[:12]}: stored geometry differs")
            return False
        self.registry.require_fullframe(geometry.ffid)
        m = geometry.mbox
        self.store.write("mask_geometry", [MaskGeometryRow(
            mask_sha256=geometry.mask_sha256, mask_hash=geometry.mask_hash, site=site, ssid=ssid,
            ffid=geometry.ffid, x1=m.x1, y1=m.y1, x2=m.x2, y2=m.y2, area_px=geometry.area_px,
            encoding=ENCODING, rle=geometry.rle,
        ).model_dump()])
        return True

    # --- reads ------------------------------------------------------------------------------

    def index_rows(self, kind: RecordType | str, **filters: Any) -> list[dict]:
        """Deduplicated index rows of one kind, filtered by column equality (e.g. ffid=...)."""
        table = RecordType(kind).value
        return dedup_rows(self.store.read(table, filters=filters or None))

    def payload(self, kind: RecordType | str, row: dict) -> BaseModel:
        """The full typed payload behind an index row (from its provenance envelope)."""
        plugin = PLUGINS[RecordType(kind).value]
        ff = self.registry.require_fullframe(row["ffid"])
        for env in get_provenance_by_kind(self.store, row["entity_id"], plugin.kind, parsers=[],
                                          instrument_hint=ff.instrument):
            if env.data_hash == row["data_hash"]:
                return plugin.payload_model.model_validate(env.data)
        raise LookupError(f"no {plugin.kind} envelope for {row['entity_id']} with data_hash {row['data_hash'][:12]}")

    def roi_states(self, entity: str) -> list[dict]:
        return self.index_rows(RecordType.ROI_STATE, entity_id=entity)

    def current_roi_state(self, entity: str) -> dict | None:
        """Highest roi_mark among human states if any, else highest overall (spec)."""
        return current_of(self.roi_states(entity), "roi_mark")

    def current_roi_states(self, ffid: str) -> dict[str, dict]:
        """Current state of every ROI and draft on `ffid`, keyed by entity_id."""
        by_entity: dict[str, list[dict]] = defaultdict(list)
        for row in self.index_rows(RecordType.ROI_STATE, ffid=ffid):
            by_entity[row["entity_id"]].append(row)
        return {e: current_of(rows, "roi_mark") for e, rows in by_entity.items()}

    def numbering_history(self, ssid: str, *, automorph_series_lengths: Iterable[int] = ()) -> NumberingHistory:
        """Every ROI and object number the slide section has ever used, across all its FFIDs.

        Deleted and split ROIs still count: numbers are never reused. AutoMorph
        series lengths are not in the catalogue yet, so callers pass them.
        """
        rows = self.index_rows(RecordType.ROI_STATE, ssid=ssid)
        rois = {roi_number(r["roiid"]) for r in rows if r["roiid"]}
        objs = {int(r["objid"].rsplit("__obj", 1)[1]) for r in rows if r["objid"]}
        return NumberingHistory(roi_numbers=sorted(rois), obj_numbers=sorted(objs),
                                automorph_series_lengths=tuple(automorph_series_lengths))

    def next_roi_mark(self, entity: str) -> int:
        """The mark a new state of `entity` should carry: one past the highest existing (0 if none)."""
        return 1 + max((r["roi_mark"] for r in self.roi_states(entity)), default=-1)

    def mask_states(self, roiid: str) -> list[dict]:
        return self.index_rows(RecordType.MASK_STATE, entity_id=roiid)

    def current_mask_states(self, roiid: str) -> list[dict]:
        """Rows (one per object mask) of the precedence mask state of `roiid`."""
        rows = self.mask_states(roiid)
        winner = current_of(rows, "roi_mask_mark")
        return [] if winner is None else [r for r in rows if r["revision_id"] == winner["revision_id"]]

    def next_roi_mask_mark(self, roiid: str) -> int:
        return 1 + max((r["roi_mask_mark"] for r in self.mask_states(roiid)), default=-1)

    def has_human_state(self, ffid: str) -> bool:
        """Any human ROI or mask state on `ffid` (the optional inference skip flag, task 4.1b)."""
        return any(
            r["producer_kind"] == ProducerKind.HUMAN.value
            for kind in PLUGINS for r in self.index_rows(kind, ffid=ffid)
        )

    def geometry_row(self, mask_sha256: str) -> dict | None:
        rows = dedup_rows(self.store.read("mask_geometry", filters={"mask_sha256": mask_sha256}))
        return rows[0] if rows else None

    def geometry(self, mask_sha256: str) -> MaskGeometry | None:
        row = self.geometry_row(mask_sha256)
        if row is None:
            return None
        geometry = MaskGeometry(row["ffid"], BoundingBox(x1=row["x1"], y1=row["y1"], x2=row["x2"], y2=row["y2"]),
                                row["rle"])
        if geometry.mask_sha256 != mask_sha256:
            raise GeometryConflict(f"stored geometry hashes to {geometry.mask_sha256[:12]}, not {mask_sha256[:12]}")
        return geometry

    def images(self, ids: Iterable[str]) -> list[ImageRecord]:
        out = []
        for image_id in ids:
            ffid = image_id.rsplit("__roi", 1)[0]
            ff = self.registry.require_fullframe(ffid)
            rec = get_image(self.store, image_id, parsers=[], instrument_hint=ff.instrument)
            if rec is not None:
                out.append(rec)
        return out
