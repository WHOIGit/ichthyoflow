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


def resolve_sam2plus_options(options: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Resolve segmentation options to canonical form with explicit pipeline defaults.

    Pipeline defaults (spec): ``patch_size=[1024, 1024]``, ``mask_size_threshold=1``,
    ``fill_holes=False``, ``margin=0``, ``margin_mode="pixels"``, ``multimask_output=False``,
    ``fullframe_resize=None``.
    """
    raw = dict(options or {})
    allowed_top = {"fullframe_resize", "subpatching", "postprocess", "multimask_output", "patch_size",
                   "mask_size_threshold", "fill_holes", "margin", "margin_mode"}
    unknown = set(raw) - allowed_top
    if unknown:
        raise ValueError(f"unknown sam2plus options: {sorted(unknown)}")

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
            resize = [resize, resize]
        elif isinstance(resize, (list, tuple)) and len(resize) == 2:
            resize = _norm_pair(resize, "fullframe_resize")
        elif isinstance(resize, float):
            if not math.isfinite(resize) or resize <= 0.0 or resize > 1.0:
                raise ValueError("fullframe_resize float scale must be in (0, 1]")
            resize = _canonicalize_value(resize)
        else:
            raise ValueError(f"invalid fullframe_resize: {resize!r}")

    return {
        "fullframe_resize": resize,
        "multimask_output": bool(raw.get("multimask_output", False)),
        "subpatching": sub_resolved,
        "postprocess": post_resolved,
    }


def resolve_sati_options(options: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Resolve SATI detection options to canonical form with explicit defaults."""
    raw = dict(options or {})
    allowed = {
        "score_threshold",
        "iou_threshold",
        "tile_size",
        "tile_overlap",
        "imgsz",
        "max_det",
        "agnostic_nms",
    }
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError(f"unknown sati options: {sorted(unknown)}")

    return {
        "score_threshold": _canonicalize_value(float(raw.get("score_threshold", 0.25))),
        "iou_threshold": _canonicalize_value(float(raw.get("iou_threshold", 0.45))),
        "tile_size": _norm_pair(raw.get("tile_size", 1024), "tile_size"),
        "tile_overlap": _canonicalize_value(float(raw.get("tile_overlap", 0.2))),
        "imgsz": int(raw.get("imgsz", 1024)),
        "max_det": int(raw.get("max_det", 1000)),
        "agnostic_nms": bool(raw.get("agnostic_nms", False)),
    }
