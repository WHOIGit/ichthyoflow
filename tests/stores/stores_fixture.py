"""Shared ids for the store tests: fixture fullframe 137 ODP-1260."""

from datetime import datetime, timezone

from ichthyolith_db.client import IchthyolithImprovClient

from ichthyoflow.schemas.catalogue import FullframeRegistration

SITE = "ODP-1260"
SAMPLE = "B_17R_7W_131-132cm"
SSID = f"137__{SITE}__{SAMPLE}__N1of1"
FFID = f"{SSID}_Z200"
INSTRUMENT = "whoi_keyence"


def register_fixture_ffid(client: IchthyolithImprovClient, **overrides):
    kwargs = dict(
        site=SITE,
        sample=SAMPLE,
        nof="N1of1",
        internal_id="137",
        ffid=FFID,
        zoom="Z200",
        instrument_id=INSTRUMENT,
        acquired_at=datetime(2025, 6, 1, tzinfo=timezone.utc),
        width=4691,
        height=2936,
        ff_key=f"fullframe_fullres/{SITE}/{FFID}.png",
        site_parts={"site_type": "ODP", "site_number": "1260"},
        sample_parts={
            "core_hole": "B",
            "core_type": "17R",
            "core_section_half": "7W",
            "core_topbottom_depth": "131-132cm",
        },
    )
    kwargs.update(overrides)
    return client.register_fullframe(FullframeRegistration(**kwargs))
