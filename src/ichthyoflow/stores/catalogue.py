"""Thin helpers over :class:`ichthyolith_db.client.IchthyolithImprovClient`.

``ichthyoflow`` never opens Improv's stores or ``ichthyolith-db``'s SQL database
directly; all catalogue reads and writes go through the ``ichthyolith-db`` HTTP
service via :class:`IchthyolithImprovClient`.
"""

from __future__ import annotations

from ichthyolith_db.client import CatalogueClientError, IchthyolithImprovClient

from ichthyoflow.core.masks import ENCODING, MaskGeometry
from ichthyoflow.schemas.catalogue import BoundingBox, FullframeRecord, MaskGeometryRow

__all__ = [
    "CatalogueClientError",
    "GeometryConflict",
    "IchthyolithImprovClient",
    "geometry_from_row",
    "geometry_to_row",
    "get_geometry",
    "put_geometry",
    "require_fullframe",
]


class GeometryConflict(RuntimeError):
    """A stored geometry row disagrees with the geometry its ``mask_sha256`` claims."""


def require_fullframe(client: IchthyolithImprovClient, ffid: str) -> FullframeRecord:
    """Fetch ``ffid`` from the catalogue service, raising ``LookupError`` if unregistered."""
    ff = client.get_fullframe(ffid)
    if ff is None:
        raise LookupError(f"{ffid!r} is not registered in ichthyolith-db; register it first")
    return ff


def geometry_to_row(geometry: MaskGeometry, *, site: str, ssid: str) -> MaskGeometryRow:
    """Convert an in-memory :class:`MaskGeometry` to the service's :class:`MaskGeometryRow`."""
    m = geometry.mbox
    return MaskGeometryRow(
        mask_sha256=geometry.mask_sha256,
        mask_hash=geometry.mask_hash,
        site=site,
        ssid=ssid,
        ffid=geometry.ffid,
        x1=m.x1,
        y1=m.y1,
        x2=m.x2,
        y2=m.y2,
        area_px=geometry.area_px,
        encoding=ENCODING,
        rle=geometry.rle,
    )


def geometry_from_row(row: MaskGeometryRow) -> MaskGeometry:
    """Validate and decode a service :class:`MaskGeometryRow` into a :class:`MaskGeometry`."""
    geom = MaskGeometry(
        ffid=row.ffid,
        mbox=BoundingBox(x1=row.x1, y1=row.y1, x2=row.x2, y2=row.y2),
        rle=row.rle,
    )
    if geom.mask_sha256 != row.mask_sha256:
        raise GeometryConflict(
            f"stored geometry hashes to {geom.mask_sha256[:12]}, not {row.mask_sha256[:12]}"
        )
    return geom


def put_geometry(
    client: IchthyolithImprovClient,
    geometry: MaskGeometry,
    *,
    site: str,
    ssid: str,
) -> bool:
    """Write ``geometry`` to ``ichthyolith-db`` (insert-if-absent); True if newly written."""
    return client.put_geometry(geometry_to_row(geometry, site=site, ssid=ssid))


def get_geometry(client: IchthyolithImprovClient, mask_sha256: str) -> MaskGeometry | None:
    """Fetch and verify a mask geometry from ``ichthyolith-db``, or None if absent."""
    row = client.get_geometry(mask_sha256)
    return None if row is None else geometry_from_row(row)
