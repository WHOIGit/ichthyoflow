"""ModelRef, RFC 8785 inference_parameter_hash, and recipe_identity tests (tasks 4.5, 4.6)."""

import pytest

from ichthyoflow.core.recipes import (
    inference_parameter_hash,
    model_ref_from_path,
    recipe_identity,
    resolve_sam2plus_options,
    resolve_sati_options,
)
from ichthyoflow.schemas.catalogue import ModelRef


def test_model_ref_from_path_distinguishes_retrained_file_and_rejects_directory(tmp_path):
    weights = tmp_path / "yolo26s.pt"
    weights.write_bytes(b"weights-v1")
    ref1 = model_ref_from_path(weights)

    weights.write_bytes(b"weights-v2-retrained")
    ref2 = model_ref_from_path(weights)

    assert ref1.name == ref2.name == "yolo26s.pt"
    assert ref1.sha256 != ref2.sha256
    assert ref1 != ref2

    model_dir = tmp_path / "exported_dir"
    model_dir.mkdir()
    with pytest.raises(ValueError, match="directory"):
        model_ref_from_path(model_dir)


def test_inference_parameter_hash_key_order_defaults_and_number_spellings():
    # Key order does not matter
    h_a = inference_parameter_hash({"b": 2, "a": 1})
    h_b = inference_parameter_hash({"a": 1, "b": 2})
    assert h_a == h_b

    # Omitted vs explicit defaults for sam2plus
    omitted = resolve_sam2plus_options({})
    explicit = resolve_sam2plus_options(
        {
            "fullframe_resize": None,
            "multimask_output": False,
            "subpatching": {
                "patch_size": [1024, 1024],
                "mode": "default",
                "padding_fill": "black",
                "allow_oversize": True,
                "oversize_padding": 0.05,
            },
            "postprocess": {
                "mask_size_threshold": 1,
                "fill_holes": False,
                "margin": 0,
                "margin_mode": "pixels",
            },
        }
    )
    assert inference_parameter_hash(omitted) == inference_parameter_hash(explicit)

    # 5 vs 5.0 with margin_mode="pixels" give one hash
    int_opt = resolve_sam2plus_options({"margin": 5, "margin_mode": "pixels"})
    flt_opt = resolve_sam2plus_options({"margin": 5.0, "margin_mode": "pixels"})
    assert inference_parameter_hash(int_opt) == inference_parameter_hash(flt_opt)

    # Different patch sizes change parameter hash
    p1024 = resolve_sam2plus_options({"patch_size": 1024})
    p2048 = resolve_sam2plus_options({"patch_size": 2048})
    assert inference_parameter_hash(p1024) != inference_parameter_hash(p2048)

    # SATI defaults omitted vs explicit
    assert inference_parameter_hash(resolve_sati_options({})) == inference_parameter_hash(
        resolve_sati_options({"score_threshold": 0.25, "tile_size": 1024})
    )


def test_recipe_identity_changes_on_tool_upgrade_while_parameter_hash_stays_equal():
    ref = ModelRef(name="sam2.1_hiera_large.pt", sha256="a" * 64)
    param_hash = inference_parameter_hash(resolve_sam2plus_options({}))

    r1 = recipe_identity(ref, param_hash, {"sam2plus": "0.1.0", "sam2_commit": "aaa111"})
    r2 = recipe_identity(ref, param_hash, {"sam2plus": "0.1.0", "sam2_commit": "bbb222"})
    assert r1 != r2
    # Key order in tool_versions does not affect recipe identity
    r1_reordered = recipe_identity(ref, param_hash, {"sam2_commit": "aaa111", "sam2plus": "0.1.0"})
    assert r1 == r1_reordered
