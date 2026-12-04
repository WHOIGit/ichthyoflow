"""Object identity resolution and canonical-ROI selection over ``ichthyolith-db``.

Implements ``define-pipeline-data-contracts`` task 1.4:
- An ROI's default ``objid`` is ``{ssid}__obj{n:05}`` from its ROI number (no record written).
- Exceptions (``reassigned``, ``additional_object``, ``canonical``) are read from
  ``ichthyolith-db``'s append-only SQL ``object_link`` table through ``IchthyolithImprovClient``.
- An object's canonical ROI is its current ``canonical`` link if one exists; otherwise
  its published ROI whose FFID was registered most recently.
"""

from __future__ import annotations

from ichthyolith_db.client import IchthyolithImprovClient

from ichthyoflow.core.ids import obj_id, parse_objid, parse_roiid, roi_number
from ichthyoflow.schemas.catalogue import ObjectLinkKind, RecordType


def default_objid(roiid: str) -> str:
    """Default physical object identifier ``{ssid}__obj{n:05}`` for ``roiid``."""
    parts = parse_roiid(roiid)
    return obj_id(parts.ssid, parts.roi_number)


def resolve_roi_objects(client: IchthyolithImprovClient, roiid: str) -> list[str]:
    """Return every ``objid`` depicted by ``roiid`` (primary first, then any additional objects).

    - No ``object_link`` -> ``[default_objid(roiid)]``.
    - Current ``reassigned`` link -> replaces the default primary ``objid``.
    - Current ``additional_object`` link(s) -> appended after the primary ``objid``.
    """
    parse_roiid(roiid)
    links = client.list_object_links(roiid=roiid, current_only=True)
    reassigned = [link.objid for link in links if link.kind is ObjectLinkKind.REASSIGNED]
    primary = reassigned[0] if reassigned else default_objid(roiid)

    objects = [primary]
    for link in links:
        if link.kind is ObjectLinkKind.ADDITIONAL_OBJECT and link.objid not in objects:
            objects.append(link.objid)
    return objects


def resolve_object_rois(client: IchthyolithImprovClient, objid: str) -> list[str]:
    """Return every numbered ``roiid`` in ``objid``'s slide section that depicts ``objid``."""
    parts = parse_objid(objid)
    ssid = parts.ssid
    target_num = parts.obj_number

    links_for_obj = client.list_object_links(objid=objid, current_only=True)
    reassigned_in_ssid = client.list_object_links(
        ssid=ssid, kind=ObjectLinkKind.REASSIGNED, current_only=True
    )
    reassigned_elsewhere = {
        link.roiid for link in reassigned_in_ssid if link.objid != objid
    }

    rois: set[str] = {
        link.roiid
        for link in links_for_obj
        if link.kind in (ObjectLinkKind.REASSIGNED, ObjectLinkKind.ADDITIONAL_OBJECT, ObjectLinkKind.CANONICAL)
    }
    for row in client.index_rows(RecordType.ROI_STATE, ssid=ssid):
        r_id = getattr(row, "roiid", None)
        if not r_id:
            continue
        if roi_number(r_id) == target_num and r_id not in reassigned_elsewhere:
            rois.add(r_id)

    return sorted(rois)


def resolve_canonical_roi(client: IchthyolithImprovClient, objid: str) -> str | None:
    """Resolve the canonical ``roiid`` for ``objid``.

    1. If a current ``canonical`` link exists for ``objid``, return its ``roiid``.
    2. Otherwise, pick the object's ROI that has at least one ``canonical_publication``
       whose FFID was registered most recently (``FullframeRecord.registered_at``).
    3. Return ``None`` if no ROI of ``objid`` has been published yet.
    """
    parse_objid(objid)
    canonical_links = client.list_object_links(
        objid=objid, kind=ObjectLinkKind.CANONICAL, current_only=True
    )
    if canonical_links:
        return canonical_links[0].roiid

    candidates: list[tuple[object, str, str]] = []
    ff_cache: dict[str, object] = {}
    for r_id in resolve_object_rois(client, objid):
        pubs = client.canonical_publications(r_id, current_only=True)
        if not pubs:
            continue
        ffid = parse_roiid(r_id).ffid
        if ffid not in ff_cache:
            ff = client.get_fullframe(ffid)
            if ff is None:
                continue
            ff_cache[ffid] = ff.registered_at
        candidates.append((ff_cache[ffid], ffid, r_id))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates[-1][2]
