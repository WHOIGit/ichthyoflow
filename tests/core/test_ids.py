"""ffid grammar parsing (spec: slide-section identifiers, focus areas, legacy X zoom)."""

import pytest

from ichthyoflow.core.ids import parse_ffid


def test_drilling_program_ffid():
    p = parse_ffid("105__ODP-886__C_7H_5W_65-68cm__N2of3_Z200")
    assert (p.internal_id, p.site, p.sample, p.nof, p.zoom, p.focus_area) == (
        "105", "ODP-886", "C_7H_5W_65-68cm", "N2of3", "Z200", None)
    assert p.ssid == "105__ODP-886__C_7H_5W_65-68cm__N2of3"
    assert p.site_parts == {"site_type": "ODP", "site_number": "886"}
    assert p.sample_parts == {"core_hole": "C", "core_type": "7H", "core_section_half": "5W",
                              "core_topbottom_depth": "65-68cm"}


def test_sample_without_core_hole():
    p = parse_ffid("090__DSDP-596__3H_4W_45-48cm__N1of1_Z200")
    assert (p.core_hole, p.core_type, p.core_section_half) == (None, "3H", "4W")


def test_non_drilling_site_has_no_internal_id_or_sample_parts():
    p = parse_ffid("TN449-3GC__104-106cm__N1of1_Z200")
    assert (p.internal_id, p.site, p.sample, p.ssid) == (None, "TN449-3GC", "104-106cm", "TN449-3GC__104-106cm__N1of1")
    assert p.site_type is None and p.core_type is None


def test_focus_area_and_legacy_zoom():
    p = parse_ffid("069__DSDP-596__3H_3W_80-83cm__N1of2_fa1_X5")
    assert (p.ssid, p.focus_area, p.zoom) == ("069__DSDP-596__3H_3W_80-83cm__N1of2", 1, "X5")


def test_iodp_site_number_keeps_u_prefix():
    assert parse_ffid("033__IODP-U1553__B_3H_2W_97-101cm__N1of1_Z200").site_number == "U1553"


@pytest.mark.parametrize("bad", ["no-zoom__N1of1", "a__b__N1of1_Q200", "x__y__z__w__N1of1_Z200"])
def test_malformed_ffids_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_ffid(bad)
