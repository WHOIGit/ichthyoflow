"""Split a modern `ffid` into the registration facts it encodes.

Grammar (design/S3-STRUCTURE.md, spec "Slide-section identifiers follow a fixed grammar"):

    ffid   = {ssid}[_fa{n}]_{zoom}                    zoom = Z### or legacy X{n}
    ssid   = {internal_id}__{site}__{sample}__{Nof}   drilling-program sites
           | {site}__{sample}__{Nof}                  non-drilling sites (no internal_id)
    sample = [{core_hole}_]{core_type}_{core_section_half}_{core_topbottom_depth}  (drilling)
    site   = {site_type}-{site_number}                IODP/ODP/DSDP; else a registered name

This parses ids that already follow the grammar; it does not normalize legacy
names (that is the migration catalogue's job).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FFID = re.compile(r"^(?P<ssid>.+?__N\d+of\d+)(?:_fa(?P<fa>\d+))?_(?P<zoom>Z\d+|X\d+)$")
_PROGRAM_SITE = re.compile(r"^(?P<type>IODP|ODP|DSDP)-(?P<number>.+)$")
_NOF = re.compile(r"^N\d+of\d+$")


@dataclass(frozen=True)
class FfidParts:
    ffid: str
    ssid: str
    internal_id: str | None
    site: str
    sample: str
    nof: str
    focus_area: int | None
    zoom: str
    site_type: str | None
    site_number: str | None
    core_hole: str | None
    core_type: str | None
    core_section_half: str | None
    core_topbottom_depth: str | None

    @property
    def site_parts(self) -> dict[str, str | None]:
        return {"site_type": self.site_type, "site_number": self.site_number}

    @property
    def sample_parts(self) -> dict[str, str | None]:
        return {"core_hole": self.core_hole, "core_type": self.core_type,
                "core_section_half": self.core_section_half, "core_topbottom_depth": self.core_topbottom_depth}


def parse_ffid(ffid: str) -> FfidParts:
    m = _FFID.match(ffid)
    if not m:
        raise ValueError(f"not an ffid ({{ssid}}[_fa{{n}}]_{{zoom}}): {ffid!r}")
    ssid = m["ssid"]
    parts = ssid.split("__")
    if len(parts) == 4:
        internal_id, site, sample, nof = parts
    elif len(parts) == 3:
        internal_id, (site, sample, nof) = None, parts
    else:
        raise ValueError(f"ssid {ssid!r} has {len(parts)} '__' segments; expected 3 or 4")
    if not _NOF.match(nof):
        raise ValueError(f"ssid {ssid!r}: {nof!r} is not N{{k}}of{{n}}")

    site_m = _PROGRAM_SITE.match(site)
    hole = ctype = section = depth = None
    if site_m:
        tokens = sample.split("_")
        if len(tokens) == 4:
            hole, ctype, section, depth = tokens
        elif len(tokens) == 3:
            ctype, section, depth = tokens
        else:
            raise ValueError(f"drilling sample {sample!r} is not [hole_]core_section_depth")
    return FfidParts(
        ffid=ffid, ssid=ssid, internal_id=internal_id, site=site, sample=sample, nof=nof,
        focus_area=int(m["fa"]) if m["fa"] else None, zoom=m["zoom"],
        site_type=site_m["type"] if site_m else None, site_number=site_m["number"] if site_m else None,
        core_hole=hole, core_type=ctype, core_section_half=section, core_topbottom_depth=depth,
    )
