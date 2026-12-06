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

    # SATI defaults omitted vs explicit (Ichthyolith Standard)
    sati_omitted = resolve_sati_options({})
    sati_explicit = resolve_sati_options(
        {
            "slicing": {
                "nominal_slice_size": 1024,
                "overlap_ratio": 0.10,
                "max_levels": None,
                "image_format": "png",
                "level_policy": {
                    "kind": "start_then_geometric",
                    "start_scale": 1.0 / 3.0,
                    "subsequent_downsample_factor": 3.0,
                    "stop_when_long_side_lte_nominal": True,
                },
            },
            "prediction": {
                "confidence_threshold": 0.05,
                "iou": 0.7,
                "agnostic_nms": False,
            },
            "recombination": {
                "intra_level": {
                    "enable_merge": True,
                    "class_agnostic": True,
                    "same_slice_iou_threshold": 0.60,
                    "covis_iou_threshold": 0.50,
                    "edge_fusion_mode": "weighted_mean",
                    "cut_only_perp_mode": "envelope",
                    "class_voting_mode": "whole_weighted",
                    "score_aggregation_mode": "max_whole_preferred",
                },
                "cross_level": {
                    "enable_merge": True,
                    "class_agnostic": True,
                    "iou_threshold": 0.45,
                    "covis_iou_threshold": 0.35,
                    "resolution_weight_power": 0.5,
                    "edge_fusion_mode": "weighted_mean",
                    "class_voting_mode": "whole_weighted",
                    "score_aggregation_mode": "max_whole_preferred",
                    "enable_unresolved_cut_removal": True,
                    "cut_tolerance_px": 2.5,
                },
            },
        }
    )
    assert inference_parameter_hash(sati_omitted) == inference_parameter_hash(sati_explicit)

    # Flat convenience overrides match nested form
    sati_flat = resolve_sati_options(
        {"confidence_threshold": 0.05, "nominal_slice_size": 1024, "overlap_ratio": 0.1}
    )
    assert inference_parameter_hash(sati_omitted) == inference_parameter_hash(sati_flat)

    # Integer vs float spelling (3 vs 3.0) produces identical hash
    sati_int_factor = resolve_sati_options(
        {"level_policy": {"kind": "start_then_geometric", "subsequent_downsample_factor": 3}}
    )
    assert inference_parameter_hash(sati_omitted) == inference_parameter_hash(sati_int_factor)

    # Inert recombination knobs do not change effective hash
    bypass_a = resolve_sati_options(
        {"recombination": {"intra_level": {"enable_merge": False, "covis_iou_threshold": 0.2}}}
    )
    bypass_b = resolve_sati_options(
        {"recombination": {"intra_level": {"enable_merge": False, "covis_iou_threshold": 0.9}}}
    )
    assert inference_parameter_hash(bypass_a) == inference_parameter_hash(bypass_b)

    no_cut_a = resolve_sati_options(
        {
            "recombination": {
                "cross_level": {"enable_unresolved_cut_removal": False, "cut_tolerance_px": 1.0}
            }
        }
    )
    no_cut_b = resolve_sati_options(
        {
            "recombination": {
                "cross_level": {"enable_unresolved_cut_removal": False, "cut_tolerance_px": 5.0}
            }
        }
    )
    assert inference_parameter_hash(no_cut_a) == inference_parameter_hash(no_cut_b)

    # Changing a real setting moves the parameter hash
    sati_conf25 = resolve_sati_options({"confidence_threshold": 0.25})
    assert inference_parameter_hash(sati_omitted) != inference_parameter_hash(sati_conf25)


def test_resolve_sati_options_rejects_unsupported_and_invalid_values():
    # Removed/unsupported keys (no SATI inference equivalent)
    for bad_key in ("max_det", "tile_size", "tile_overlap", "imgsz", "score_threshold", "iou_threshold"):
        with pytest.raises(ValueError, match="unknown sati options"):
            resolve_sati_options({bad_key: 1})

    # Rectangular nominal_slice_size is rejected (SATI requires square int)
    with pytest.raises(ValueError, match="nominal_slice_size"):
        resolve_sati_options({"nominal_slice_size": [1024, 512]})

    # Unbounded start_then_geometric without max_levels is rejected
    with pytest.raises(ValueError, match="max_levels"):
        resolve_sati_options(
            {"level_policy": {"kind": "start_then_geometric", "stop_when_long_side_lte_nominal": False}}
        )

    # cut_tolerance_px > 14.0 rejected
    with pytest.raises(ValueError, match="cut_tolerance_px"):
        resolve_sati_options({"recombination": {"cross_level": {"cut_tolerance_px": 20.0}}})

    # Conflicting flat and nested values rejected
    with pytest.raises(ValueError, match="conflicting"):
        resolve_sati_options({"confidence_threshold": 0.1, "prediction": {"confidence_threshold": 0.2}})


def test_recipe_identity_changes_on_tool_upgrade_while_parameter_hash_stays_equal():
    ref = ModelRef(name="sam2.1_hiera_large.pt", sha256="a" * 64)
    param_hash = inference_parameter_hash(resolve_sam2plus_options({}))

    r1 = recipe_identity(ref, param_hash, {"sam2plus": "0.1.0", "sam2_commit": "aaa111"})
    r2 = recipe_identity(ref, param_hash, {"sam2plus": "0.1.0", "sam2_commit": "bbb222"})
    assert r1 != r2
    # Key order in tool_versions does not affect recipe identity
    r1_reordered = recipe_identity(ref, param_hash, {"sam2_commit": "aaa111", "sam2plus": "0.1.0"})
    assert r1 == r1_reordered
