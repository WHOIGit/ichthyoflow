"""S3 key builders for every product in design/S3-STRUCTURE.md.

Keys are derived from identifiers and recipes only, so any reader can find a
product without listing. Builders take explicit ``site``/``ssid`` rather than
parsing them out of ids, because ``ssid`` grammar has several legacy forms.
"""

from __future__ import annotations

import re

from ichthyoflow.core.geometry import decode_roi_coords, encode_roi_coords
from ichthyoflow.core.rendering import RENDERER_VERSION
from ichthyoflow.schemas.catalogue import BoundingBox

_ROIID = re.compile(r"^(?P<ffid>.+)__roi(?P<n>\d{5})$")
_DRAFT = re.compile(r"^(?P<ffid>.+)__draft_(?P<coords>[0-9a-f]{16})$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def roi_number(roiid: str) -> int:
    """The ``n`` of ``{ffid}__roi{n:05}``."""
    m = _ROIID.match(roiid)
    if not m:
        raise ValueError(f"not an roiid: {roiid!r}")
    return int(m["n"])


def roi_ffid(roiid: str) -> str:
    """The ``ffid`` an ``roiid`` extends."""
    m = _ROIID.match(roiid)
    if not m:
        raise ValueError(f"not an roiid: {roiid!r}")
    return m["ffid"]


def draft_id(ffid: str, box: BoundingBox) -> str:
    """``{ffid}__draft_{roi_coords}``: an unvalidated ROI, which has no number yet."""
    return f"{ffid}__draft_{encode_roi_coords(box)}"


def draft_ffid(draft: str) -> str:
    m = _DRAFT.match(draft)
    if not m:
        raise ValueError(f"not a draft id: {draft!r}")
    return m["ffid"]


def draft_box(draft: str) -> BoundingBox:
    m = _DRAFT.match(draft)
    if not m:
        raise ValueError(f"not a draft id: {draft!r}")
    return decode_roi_coords(m["coords"])


# --- fullframe products: flat beneath {site}/ ---------------------------------


def fullframe_fullres(site: str, ffid: str) -> str:
    return f"fullframe_fullres/{site}/{ffid}.png"


def fullframe_heightmap(site: str, ffid: str) -> str:
    return f"fullframe_heightmaps/{site}/{ffid}.heightmap.npz"


def fullframe_labelstudio(site: str, ffid: str) -> str:
    return f"fullframe_labelstudio/{site}/{ffid}.labelstudio.webp"


def fullframe_annotated(site: str, ffid: str) -> str:
    return f"fullframe_annotated/{site}/{ffid}.annotated.jpg"


# --- canonical ROI products: flat beneath {site}/{ssid}/ ----------------------

# product -> (prefix, file suffix)
CANONICAL_PRODUCTS: dict[str, tuple[str, str]] = {
    "chip": ("roi_chips", "chip.png"),
    "mask": ("roi_masks", "mask.png"),
    "masked": ("roi_masked", "masked.png"),
    "heightmap_masked": ("roi_heightmap_masked", "heightmap_masked.csv"),
    "heightmap": ("roi_heightmap_arrays", "heightmap.csv"),
}


def canonical_roi_product(site: str, ssid: str, roiid: str, product: str) -> str:
    roi_number(roiid)  # drafts are never published
    if not roiid.startswith(f"{ssid}_"):
        raise ValueError(f"roiid {roiid!r} does not belong to ssid {ssid!r}")
    prefix, suffix = CANONICAL_PRODUCTS[product]
    return f"{prefix}/{site}/{ssid}/{roiid}.{suffix}"


# --- staged ROI products: the rebuildable cache -------------------------------

# product -> file name; mask-dependent products live beneath mask-{mask_hash}/,
# while unmasked chip.png and heightmap.npy live directly under {roi_coords}/.
_STAGED_FILES = {
    "chip": "chip.png",
    "heightmap": "heightmap.npy",
    "mask": "mask.png",
    "masked": "masked.png",
    "heightmap_masked": "heightmap_masked.npy",
}
_MASKED = {"mask", "masked", "heightmap_masked"}


def staging_crop_dir(site: str, roi: str, crop: BoundingBox, *, renderer_version: int = RENDERER_VERSION) -> str:
    """``roi_staging/v{r}/{site}/{ffid}/roi{n:05}/{roi_coords}/`` for an roiid,
    ``.../{ffid}/roiDRAFTS/{roi_coords}/`` for a draft id."""
    if renderer_version < 1:
        raise ValueError("renderer_version must be a positive integer")
    if _DRAFT.match(roi):
        ffid, segment = draft_ffid(roi), "roiDRAFTS"
    else:
        ffid, segment = roi_ffid(roi), f"roi{roi_number(roi):05d}"
    return f"roi_staging/v{renderer_version}/{site}/{ffid}/{segment}/{encode_roi_coords(crop)}/"


def staging_product(
    site: str,
    roi: str,
    crop: BoundingBox,
    product: str,
    *,
    mask_sha256: str | None = None,
    renderer_version: int = RENDERER_VERSION,
) -> str:
    """Key of one staged product. Mask products need the *full* ``mask_sha256``.

    Requiring the full digest (not the 8-hex ``mask_hash``) means callers
    always hold what they need for the collision check before reusing a key.
    """
    base = staging_crop_dir(site, roi, crop, renderer_version=renderer_version)
    name = _STAGED_FILES[product]
    if product not in _MASKED:
        if mask_sha256 is not None:
            raise ValueError(f"{product} does not take a mask")
        return base + name
    if mask_sha256 is None or not _SHA256.match(mask_sha256):
        raise ValueError(f"{product} requires a full 64-hex mask_sha256")
    return f"{base}mask-{mask_sha256[:8]}/{name}"
