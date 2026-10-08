import pytest
from pydantic import ValidationError

from ichthyoflow.schemas.morphology.denticle_morphocodes import (
    DENTICLE_MORPHOCODES,
    DENTICLE_MORPHOLABELS,
    DENTICLE_MORPHOTYPES,
    DenticleMorphotypeIndex,
)
from ichthyoflow.schemas.morphology.denticle_types import DENTICLE_TYPE_VALUES
from ichthyoflow.schemas.morphology.tooth_morphocodes import (
    TOOTH_MORPHOCODES,
    TOOTH_MORPHOLABELS,
    TOOTH_MORPHOTYPES,
    ToothMorphotypeIndex,
)
from ichthyoflow.schemas.morphology.tooth_types import TOOTH_TYPE_VALUES


def tooth_index(**values: str) -> ToothMorphotypeIndex:
    return ToothMorphotypeIndex(
        roiid="whoi_sample_N1of2_Z200_v1_0042",
        objid="whoi_sample_N1of2_0042",
        morphotype_revision_id="tooth_inference_v1",
        taxonomy_version="tooth_v1",
        **values,
    )


def denticle_index(**values: str) -> DenticleMorphotypeIndex:
    return DenticleMorphotypeIndex(
        roiid="whoi_sample_N1of2_Z200_v1_0042",
        objid="whoi_sample_N1of2_0042",
        morphotype_revision_id="denticle_inference_v1",
        taxonomy_version="denticle_v1",
        **values,
    )


def test_all_tooth_morphocodes_validate_and_resolve_to_labels() -> None:
    for morphotype, morphocodes in TOOTH_MORPHOCODES.items():
        assert TOOTH_MORPHOTYPES[morphotype]
        for morphocode in morphocodes:
            index = tooth_index(**{f"tooth_{morphotype}": morphocode})
            assert getattr(index, f"tooth_{morphotype}") == morphocode
            assert TOOTH_MORPHOLABELS[morphocode]


def test_all_denticle_morphocodes_validate_and_resolve_to_labels() -> None:
    for morphotype, morphocodes in DENTICLE_MORPHOCODES.items():
        assert DENTICLE_MORPHOTYPES[morphotype]
        for morphocode in morphocodes:
            index = denticle_index(**{f"denticle_{morphotype}": morphocode})
            assert getattr(index, f"denticle_{morphotype}") == morphocode
            assert DENTICLE_MORPHOLABELS[morphocode]


def test_display_labels_are_not_accepted_as_morphocodes() -> None:
    with pytest.raises(ValidationError):
        tooth_index(tooth_Z1="Tooth")
    with pytest.raises(ValidationError):
        denticle_index(denticle_Z1=DENTICLE_MORPHOLABELS["Z1.1"])


def test_all_type_labels_validate() -> None:
    for label in TOOTH_TYPE_VALUES:
        assert tooth_index(tooth_Type=label).tooth_Type == label
    for label in DENTICLE_TYPE_VALUES:
        assert denticle_index(denticle_Type=label).denticle_Type == label


@pytest.mark.parametrize(
    ("factory", "field"),
    [
        (tooth_index, "tooth_Z1"),
        (denticle_index, "denticle_Z1"),
        (tooth_index, "tooth_Type"),
        (denticle_index, "denticle_Type"),
    ],
)
def test_invalid_taxonomy_label_is_rejected(factory, field: str) -> None:
    with pytest.raises(ValidationError):
        factory(**{field: "not-an-approved-code"})


def test_static_index_fields_include_winner_and_confidence_columns() -> None:
    assert "tooth_Z1" in ToothMorphotypeIndex.model_fields
    assert "tooth_Z1_conf" in ToothMorphotypeIndex.model_fields
    assert "denticle_Z1" in DenticleMorphotypeIndex.model_fields
    assert "denticle_Z1_conf" in DenticleMorphotypeIndex.model_fields
