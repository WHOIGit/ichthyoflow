"""Model references, RFC 8785 inference parameter hashing, and recipe identities.

Implements ``define-pipeline-data-contracts`` tasks 4.5 and 4.6:
- ``model_ref_from_path``: content-identified single-file ``ModelRef`` (rejects directories).
- ``inference_parameter_hash``: SHA-256 of RFC 8785 canonical JSON of
  ``{"format_version": 1, "options": <resolved options>}`` (excludes tool versions,
  model refs, and input images; key order, omitted-vs-explicit defaults, and
  ``5`` vs ``5.0`` produce identical hashes).
- ``recipe_identity``: SHA-256 of RFC 8785 canonical JSON of model refs,
  ``inference_parameter_hash``, and ``tool_versions``.
"""

from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Any

import rfc8785
from PIL import ImageColor

from ichthyoflow.schemas.catalogue import MarginMode, ModelRef

HASH_FORMAT_VERSION = 1
_CHUNK = 8 * 1024 * 1024


def model_ref_from_path(path: str | os.PathLike[str]) -> ModelRef:
    """Build a :class:`ModelRef` from a single local model file.

    Directory exports are rejected per contract.
    """
    p = Path(path)
    if p.is_dir():
        raise ValueError(f"model path {str(p)!r} is a directory; directory model exports are not supported")
    if not p.is_file():
        raise FileNotFoundError(f"model file does not exist: {str(p)!r}")
    digest = hashlib.sha256()
    with p.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return ModelRef(name=p.name, sha256=digest.hexdigest())


def _canonicalize_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, Enum):
        return _canonicalize_value(value.value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"non-finite float is not allowed in canonical JSON: {value!r}")
        if value == 0.0:
            return 0
        return int(value) if value.is_integer() else value
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return {str(k): _canonicalize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonicalize_value(v) for v in value]
    raise TypeError(f"unsupported value type for canonical JSON: {type(value).__name__}")


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize *payload* to RFC 8785 canonical JSON bytes."""
    return rfc8785.dumps(_canonicalize_value(payload))


def inference_parameter_hash(
    resolved_options: Mapping[str, Any],
    *,
    format_version: int = HASH_FORMAT_VERSION,
) -> str:
    """Compute the SHA-256 hex digest of the RFC 8785 canonical JSON of *resolved_options*.

    Callers should pass fully resolved options (with defaults filled in and explicit
    modes), excluding tool versions, model references, and input images.
    """
    if format_version < 1:
        raise ValueError(f"format_version must be >= 1, got {format_version}")
    document = {
        "format_version": format_version,
        "options": _canonicalize_value(dict(resolved_options)),
    }
    return hashlib.sha256(rfc8785.dumps(document)).hexdigest()


def recipe_identity(
    model_refs: ModelRef | Sequence[ModelRef] | Mapping[str, ModelRef],
    parameter_hash: str,
    tool_versions: Mapping[str, str],
    *,
    format_version: int = HASH_FORMAT_VERSION,
) -> str:
    """Compute a recipe identity from model references, parameter hash, and tool versions."""
    if isinstance(model_refs, ModelRef):
        models_payload: Any = [model_refs.model_dump(mode="json")]
    elif isinstance(model_refs, Mapping):
        models_payload = {
            str(role): ref.model_dump(mode="json") for role, ref in model_refs.items()
        }
    else:
        models_payload = [ref.model_dump(mode="json") for ref in model_refs]

    document = {
        "format_version": format_version,
        "model_refs": models_payload,
        "inference_parameter_hash": parameter_hash,
        "tool_versions": {str(k): str(v) for k, v in tool_versions.items()},
    }
    return hashlib.sha256(rfc8785.dumps(document)).hexdigest()


# --- producer option resolvers (pure Python; no torch / sati / sam2plus import) ---


def _norm_pair(value: Any, name: str) -> list[int]:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a positive int or [w, h]")
    if isinstance(value, int) and value > 0:
        return [value, value]
    if isinstance(value, (list, tuple)) and len(value) == 2:
        w, h = value
        if (
            not isinstance(w, bool)
            and not isinstance(h, bool)
            and isinstance(w, int)
            and isinstance(h, int)
            and w > 0
            and h > 0
        ):
            return [w, h]
    raise ValueError(f"{name} must be a positive int or [w, h], got {value!r}")


def _norm_rgb(value: Any) -> list[int]:
    if isinstance(value, str):
        r, g, b = ImageColor.getrgb(value)[:3]
        return [int(r), int(g), int(b)]
    if isinstance(value, (list, tuple)) and len(value) == 3:
        out = [int(c) for c in value]
        if all(0 <= c <= 255 for c in out):
            return out
    raise ValueError(f"padding_fill must be a color string or RGB triple, got {value!r}")


def resolve_sam2plus_options(
    options: Mapping[str, Any] | None = None,
    *,
    sam2_config: str | None = None,
) -> dict[str, Any]:
    """Resolve segmentation options to canonical form with explicit pipeline defaults.

    Pipeline defaults (spec): ``patch_size=[1024, 1024]``, ``mask_size_threshold=1``,
    ``fill_holes=False``, ``margin=0``, ``margin_mode="pixels"``, ``multimask_output=False``,
    ``fullframe_resize=None``.
    """
    raw = dict(options or {})
    allowed_top = {
        "fullframe_resize",
        "subpatching",
        "postprocess",
        "multimask_output",
        "patch_size",
        "mask_size_threshold",
        "fill_holes",
        "margin",
        "margin_mode",
        "sam2_config",
    }
    unknown = set(raw) - allowed_top
    if unknown:
        raise ValueError(f"unknown sam2plus options: {sorted(unknown)}")

    cfg_raw = sam2_config if sam2_config is not None else raw.get("sam2_config")
    resolved_sam2_config: str | None = None
    if cfg_raw is not None:
        if not isinstance(cfg_raw, str) or not cfg_raw.strip():
            raise ValueError(f"sam2_config must be a non-empty string, got {cfg_raw!r}")
        resolved_sam2_config = cfg_raw.strip()

    # Support either nested sam2plus shape or flat convenience overrides.
    sub_in = raw.get("subpatching", {})
    if sub_in is None:
        sub_resolved: dict[str, Any] | None = None
    else:
        sub_dict = dict(sub_in)
        if "patch_size" in raw and "patch_size" not in sub_dict:
            sub_dict["patch_size"] = raw["patch_size"]
        sub_resolved = {
            "patch_size": _norm_pair(sub_dict.get("patch_size", 1024), "patch_size"),
            "mode": str(sub_dict.get("mode", "default")),
            "padding_fill": _norm_rgb(sub_dict.get("padding_fill", (0, 0, 0))),
            "allow_oversize": bool(sub_dict.get("allow_oversize", True)),
            "oversize_padding": _canonicalize_value(float(sub_dict.get("oversize_padding", 0.05))),
        }

    post_in = dict(raw.get("postprocess", {}) or {})
    for key in ("mask_size_threshold", "fill_holes", "margin", "margin_mode"):
        if key in raw and key not in post_in:
            post_in[key] = raw[key]

    margin_mode = MarginMode(post_in.get("margin_mode", MarginMode.PIXELS))
    margin_raw = post_in.get("margin", 0)
    if isinstance(margin_raw, bool) or not isinstance(margin_raw, (int, float)) or margin_raw < 0:
        raise ValueError(f"margin must be a non-negative number, got {margin_raw!r}")
    if margin_mode is MarginMode.PIXELS:
        if float(margin_raw) != int(margin_raw):
            raise ValueError(f"pixels margin_mode requires an integer margin, got {margin_raw!r}")
        margin_val: int | float = int(margin_raw)
    else:
        margin_val = _canonicalize_value(float(margin_raw))

    post_resolved = {
        "mask_size_threshold": _canonicalize_value(float(post_in.get("mask_size_threshold", 1))),
        "fill_holes": bool(post_in.get("fill_holes", False)),
        "margin": margin_val,
        "margin_mode": margin_mode.value,
    }

    resize = raw.get("fullframe_resize", None)
    if resize is not None:
        if isinstance(resize, int) and not isinstance(resize, bool):
            resize = _norm_pair(resize, "fullframe_resize")
        elif isinstance(resize, (list, tuple)) and len(resize) == 2:
            resize = _norm_pair(resize, "fullframe_resize")
        elif isinstance(resize, float):
            if not math.isfinite(resize) or resize <= 0.0 or resize > 1.0:
                raise ValueError("fullframe_resize float scale must be in (0, 1]")
            # Keep scale as float (never canonicalize 1.0 -> int 1, which sam2plus
            # would interpret as a 1x1 pixel target size).
            resize = float(resize)
        else:
            raise ValueError(f"invalid fullframe_resize: {resize!r}")

    out: dict[str, Any] = {
        "fullframe_resize": resize,
        "multimask_output": bool(raw.get("multimask_output", False)),
        "subpatching": sub_resolved,
        "postprocess": post_resolved,
    }
    if resolved_sam2_config is not None:
        out["sam2_config"] = resolved_sam2_config
    return out


_SATI_EDGE_FUSION_MODES = frozenset({"weighted_mean", "weighted_median", "best_single"})
_SATI_CLASS_VOTING_MODES = frozenset({"whole_weighted", "all_weighted", "max_score"})
_SATI_SCORE_AGG_MODES = frozenset({"max_whole_preferred", "max"})
_SATI_CUT_PERP_MODES = frozenset({"envelope", "fuse_uncut"})
_SATI_IMAGE_FORMATS = frozenset({"png", "jpeg"})
_SATI_INTERNAL_SEAM_MIN_PX = 14.0
_SATI_DEFAULT_START_SCALE = 1.0 / 3.0


def _norm_pos_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


def _norm_finite_float(
    value: Any,
    name: str,
    *,
    ge: float | None = None,
    gt: float | None = None,
    le: float | None = None,
    lt: float | None = None,
) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}")
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if ge is not None and fval < ge:
        raise ValueError(f"{name} must be >= {ge}, got {value!r}")
    if gt is not None and fval <= gt:
        raise ValueError(f"{name} must be > {gt}, got {value!r}")
    if le is not None and fval > le:
        raise ValueError(f"{name} must be <= {le}, got {value!r}")
    if lt is not None and fval >= lt:
        raise ValueError(f"{name} must be < {lt}, got {value!r}")
    return _canonicalize_value(fval)


def _norm_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool, got {value!r}")
    return value


def _norm_choice(value: Any, allowed: frozenset[str], name: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{name} must be one of {sorted(allowed)}, got {value!r}")
    return value


def _resolve_sati_level_policy(raw_policy: Any, *, max_levels: int | None) -> dict[str, Any]:
    if not isinstance(raw_policy, Mapping):
        raise ValueError(f"slicing.level_policy must be a mapping, got {raw_policy!r}")
    policy = dict(raw_policy)
    kind = policy.get("kind", "start_then_geometric")
    if kind == "auto":
        unknown = set(policy) - {"kind", "downsample_factor"}
        if unknown:
            raise ValueError(f"unknown slicing.level_policy (auto) options: {sorted(unknown)}")
        return {
            "kind": "auto",
            "downsample_factor": _norm_finite_float(
                policy.get("downsample_factor", 2.0),
                "slicing.level_policy.downsample_factor",
                gt=1.0,
            ),
        }
    if kind == "start_then_geometric":
        unknown = set(policy) - {
            "kind",
            "start_scale",
            "subsequent_downsample_factor",
            "stop_when_long_side_lte_nominal",
        }
        if unknown:
            raise ValueError(
                f"unknown slicing.level_policy (start_then_geometric) options: {sorted(unknown)}"
            )
        stop = _norm_bool(
            policy.get("stop_when_long_side_lte_nominal", True),
            "slicing.level_policy.stop_when_long_side_lte_nominal",
        )
        if not stop and max_levels is None:
            raise ValueError(
                "slicing.max_levels is required when slicing.level_policy.stop_when_long_side_lte_nominal is False"
            )
        return {
            "kind": "start_then_geometric",
            "start_scale": _norm_finite_float(
                policy.get("start_scale", _SATI_DEFAULT_START_SCALE),
                "slicing.level_policy.start_scale",
                gt=0.0,
                le=1.0,
            ),
            "subsequent_downsample_factor": _norm_finite_float(
                policy.get("subsequent_downsample_factor", 3.0),
                "slicing.level_policy.subsequent_downsample_factor",
                gt=1.0,
            ),
            "stop_when_long_side_lte_nominal": stop,
        }
    raise ValueError(
        f"slicing.level_policy.kind must be 'auto' or 'start_then_geometric', got {kind!r}"
    )


def _resolve_sati_intra_level(raw_stage: Any) -> dict[str, Any]:
    if not isinstance(raw_stage, Mapping):
        raise ValueError(f"recombination.intra_level must be a mapping, got {raw_stage!r}")
    stage = dict(raw_stage)
    allowed = {
        "enable_merge",
        "class_agnostic",
        "same_slice_iou_threshold",
        "covis_iou_threshold",
        "edge_fusion_mode",
        "cut_only_perp_mode",
        "class_voting_mode",
        "score_aggregation_mode",
    }
    unknown = set(stage) - allowed
    if unknown:
        raise ValueError(f"unknown recombination.intra_level options: {sorted(unknown)}")

    enable_merge = _norm_bool(stage.get("enable_merge", True), "recombination.intra_level.enable_merge")
    class_agnostic = _norm_bool(
        stage.get("class_agnostic", True), "recombination.intra_level.class_agnostic"
    )
    same_slice_iou = _norm_finite_float(
        stage.get("same_slice_iou_threshold", 0.60),
        "recombination.intra_level.same_slice_iou_threshold",
        ge=0.0,
        le=1.0,
    )
    covis_iou = _norm_finite_float(
        stage.get("covis_iou_threshold", 0.50),
        "recombination.intra_level.covis_iou_threshold",
        ge=0.0,
        le=1.0,
    )
    edge_mode = _norm_choice(
        stage.get("edge_fusion_mode", "weighted_mean"),
        _SATI_EDGE_FUSION_MODES,
        "recombination.intra_level.edge_fusion_mode",
    )
    cut_perp_mode = _norm_choice(
        stage.get("cut_only_perp_mode", "envelope"),
        _SATI_CUT_PERP_MODES,
        "recombination.intra_level.cut_only_perp_mode",
    )
    voting_mode = _norm_choice(
        stage.get("class_voting_mode", "whole_weighted"),
        _SATI_CLASS_VOTING_MODES,
        "recombination.intra_level.class_voting_mode",
    )
    score_mode = _norm_choice(
        stage.get("score_aggregation_mode", "max_whole_preferred"),
        _SATI_SCORE_AGG_MODES,
        "recombination.intra_level.score_aggregation_mode",
    )

    if not enable_merge:
        return {"enable_merge": False}
    out: dict[str, Any] = {
        "enable_merge": True,
        "class_agnostic": class_agnostic,
        "same_slice_iou_threshold": same_slice_iou,
        "covis_iou_threshold": covis_iou,
        "edge_fusion_mode": edge_mode,
        "cut_only_perp_mode": cut_perp_mode,
        "score_aggregation_mode": score_mode,
    }
    if class_agnostic:
        out["class_voting_mode"] = voting_mode
    return out


def _resolve_sati_cross_level(raw_stage: Any) -> dict[str, Any]:
    if not isinstance(raw_stage, Mapping):
        raise ValueError(f"recombination.cross_level must be a mapping, got {raw_stage!r}")
    stage = dict(raw_stage)
    allowed = {
        "enable_merge",
        "class_agnostic",
        "iou_threshold",
        "covis_iou_threshold",
        "resolution_weight_power",
        "edge_fusion_mode",
        "class_voting_mode",
        "score_aggregation_mode",
        "enable_unresolved_cut_removal",
        "cut_tolerance_px",
    }
    unknown = set(stage) - allowed
    if unknown:
        raise ValueError(f"unknown recombination.cross_level options: {sorted(unknown)}")

    enable_merge = _norm_bool(stage.get("enable_merge", True), "recombination.cross_level.enable_merge")
    class_agnostic = _norm_bool(
        stage.get("class_agnostic", True), "recombination.cross_level.class_agnostic"
    )
    iou_threshold = _norm_finite_float(
        stage.get("iou_threshold", 0.45),
        "recombination.cross_level.iou_threshold",
        ge=0.0,
        le=1.0,
    )
    covis_iou = _norm_finite_float(
        stage.get("covis_iou_threshold", 0.35),
        "recombination.cross_level.covis_iou_threshold",
        ge=0.0,
        le=1.0,
    )
    res_power = _norm_finite_float(
        stage.get("resolution_weight_power", 0.5),
        "recombination.cross_level.resolution_weight_power",
        ge=0.0,
    )
    edge_mode = _norm_choice(
        stage.get("edge_fusion_mode", "weighted_mean"),
        _SATI_EDGE_FUSION_MODES,
        "recombination.cross_level.edge_fusion_mode",
    )
    voting_mode = _norm_choice(
        stage.get("class_voting_mode", "whole_weighted"),
        _SATI_CLASS_VOTING_MODES,
        "recombination.cross_level.class_voting_mode",
    )
    score_mode = _norm_choice(
        stage.get("score_aggregation_mode", "max_whole_preferred"),
        _SATI_SCORE_AGG_MODES,
        "recombination.cross_level.score_aggregation_mode",
    )
    cut_removal = _norm_bool(
        stage.get("enable_unresolved_cut_removal", True),
        "recombination.cross_level.enable_unresolved_cut_removal",
    )
    cut_tol = _norm_finite_float(
        stage.get("cut_tolerance_px", 2.5),
        "recombination.cross_level.cut_tolerance_px",
        ge=0.0,
    )
    if enable_merge and cut_removal and float(cut_tol) > _SATI_INTERNAL_SEAM_MIN_PX:
        raise ValueError(
            f"recombination.cross_level.cut_tolerance_px ({cut_tol}) "
            f"must be <= {_SATI_INTERNAL_SEAM_MIN_PX}"
        )

    if not enable_merge:
        return {"enable_merge": False}
    out: dict[str, Any] = {
        "enable_merge": True,
        "class_agnostic": class_agnostic,
        "iou_threshold": iou_threshold,
        "covis_iou_threshold": covis_iou,
        "resolution_weight_power": res_power,
        "edge_fusion_mode": edge_mode,
        "score_aggregation_mode": score_mode,
        "enable_unresolved_cut_removal": cut_removal,
    }
    if class_agnostic:
        out["class_voting_mode"] = voting_mode
    if cut_removal:
        out["cut_tolerance_px"] = cut_tol
    return out


def resolve_sati_options(options: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Resolve SATI detection options to canonical form with Ichthyolith Standard defaults.

    Matches SATI's supported inference contract (square ``nominal_slice_size``,
    pyramid ``level_policy``, per-slice ``prediction`` NMS/confidence, and two-stage
    ``covis_fusion`` ``recombination``). Defaults follow
    ``sati/configs/experiment/v1/coco_2026_11_18/standard.yaml``:
    - ``slicing``: ``nominal_slice_size=1024``, ``overlap_ratio=0.1``,
      ``level_policy={kind="start_then_geometric", start_scale=1/3,
      subsequent_downsample_factor=3, stop_when_long_side_lte_nominal=True}``,
      ``max_levels=None``, ``image_format="png"``.
    - ``prediction``: ``confidence_threshold=0.05``, ``iou=0.7``, ``agnostic_nms=False``.
    - ``recombination``: packaged ``covis_fusion`` defaults (class-agnostic intra/cross-level
      fusion, whole-view preference, and unresolved interior tile-cut removal enabled).

    Accepts either nested ``slicing``/``prediction``/``recombination`` dicts or flat
    convenience overrides for slicing and prediction fields. Unsupported keys (such as
    rectangular ``tile_size`` or ``max_det``) are rejected.
    """
    raw = dict(options or {})
    flat_slicing_keys = {
        "nominal_slice_size",
        "overlap_ratio",
        "max_levels",
        "image_format",
        "level_policy",
    }
    flat_prediction_keys = {"confidence_threshold", "iou", "agnostic_nms"}
    allowed_top = {"slicing", "prediction", "recombination"} | flat_slicing_keys | flat_prediction_keys
    unknown = set(raw) - allowed_top
    if unknown:
        raise ValueError(f"unknown sati options: {sorted(unknown)}")

    slicing_in = raw.get("slicing", {})
    if slicing_in is None:
        slicing_in = {}
    if not isinstance(slicing_in, Mapping):
        raise ValueError(f"slicing must be a mapping, got {slicing_in!r}")
    slicing_dict = dict(slicing_in)
    unknown_slicing = set(slicing_dict) - flat_slicing_keys
    if unknown_slicing:
        raise ValueError(f"unknown sati slicing options: {sorted(unknown_slicing)}")
    for key in flat_slicing_keys:
        if key in raw:
            if key in slicing_dict and slicing_dict[key] != raw[key]:
                raise ValueError(f"conflicting values for slicing.{key} and top-level {key}")
            slicing_dict[key] = raw[key]

    nominal_slice_size = _norm_pos_int(
        slicing_dict.get("nominal_slice_size", 1024), "slicing.nominal_slice_size"
    )
    overlap_ratio = _norm_finite_float(
        slicing_dict.get("overlap_ratio", 0.10), "slicing.overlap_ratio", ge=0.0, lt=1.0
    )
    max_levels_raw = slicing_dict.get("max_levels", None)
    max_levels = (
        None if max_levels_raw is None else _norm_pos_int(max_levels_raw, "slicing.max_levels")
    )
    image_format = _norm_choice(
        slicing_dict.get("image_format", "png"), _SATI_IMAGE_FORMATS, "slicing.image_format"
    )
    level_policy = _resolve_sati_level_policy(
        slicing_dict.get("level_policy", {}), max_levels=max_levels
    )

    pred_in = raw.get("prediction", {})
    if pred_in is None:
        pred_in = {}
    if not isinstance(pred_in, Mapping):
        raise ValueError(f"prediction must be a mapping, got {pred_in!r}")
    pred_dict = dict(pred_in)
    unknown_pred = set(pred_dict) - flat_prediction_keys
    if unknown_pred:
        raise ValueError(f"unknown sati prediction options: {sorted(unknown_pred)}")
    for key in flat_prediction_keys:
        if key in raw:
            if key in pred_dict and pred_dict[key] != raw[key]:
                raise ValueError(f"conflicting values for prediction.{key} and top-level {key}")
            pred_dict[key] = raw[key]

    prediction_resolved = {
        "confidence_threshold": _norm_finite_float(
            pred_dict.get("confidence_threshold", 0.05),
            "prediction.confidence_threshold",
            ge=0.0,
            le=1.0,
        ),
        "iou": _norm_finite_float(
            pred_dict.get("iou", 0.7),
            "prediction.iou",
            ge=0.0,
            le=1.0,
        ),
        "agnostic_nms": _norm_bool(
            pred_dict.get("agnostic_nms", False),
            "prediction.agnostic_nms",
        ),
    }

    recomb_in = raw.get("recombination", {})
    if recomb_in is None:
        recomb_in = {}
    if not isinstance(recomb_in, Mapping):
        raise ValueError(f"recombination must be a mapping, got {recomb_in!r}")
    recomb_dict = dict(recomb_in)
    unknown_recomb = set(recomb_dict) - {"intra_level", "cross_level"}
    if unknown_recomb:
        raise ValueError(f"unknown sati recombination options: {sorted(unknown_recomb)}")

    recombination_resolved = {
        "intra_level": _resolve_sati_intra_level(recomb_dict.get("intra_level", {})),
        "cross_level": _resolve_sati_cross_level(recomb_dict.get("cross_level", {})),
    }

    return {
        "slicing": {
            "nominal_slice_size": nominal_slice_size,
            "overlap_ratio": overlap_ratio,
            "max_levels": max_levels,
            "image_format": image_format,
            "level_policy": level_policy,
        },
        "prediction": prediction_resolved,
        "recombination": recombination_resolved,
    }
