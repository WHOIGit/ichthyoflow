"""Proposed interface for the external feature-extractor library.

The ichthyoflow feature task reads masks, heightmap cuts and pixel sizes from
S3 and the catalogue, hands them to ``extract_features`` as files or arrays,
and stores the returned feature dicts in a JSON column. The extractor itself
never touches S3 or the catalogue.

Conventions:
- Mask and heightmap are 2-D, the same shape and resolution, covering the
  same window.
- Heightmap values are assumed to be heights in micrometres; NaN or -1 means no data.
- ``*_pixels`` values are in pixel units (px, px^2). ``*_um`` values are in
  micrometres (um, um^2, um^3). When ``pixel_size_um`` is None, every value
  that needs it is None; the ``*_pixels`` values are still filled.
- Pixels may be non-square: x size ``pixel_size_um``, y size
  ``pixel_size_y_um`` (None = same as x). ``*_um`` values must account for it.
- A value that cannot be computed for an object gets None, not NaN or 0.

Features we are interested in (keys of ``FeatureOutput.features``):

  From the mask:
    length_pixels, length_um
    width_pixels, width_um
    perimeter_pixels, perimeter_um
    area_pixels (px^2), area_um2
    aspect_ratio        length / width
    circularity         4 * pi * area / perimeter^2 (1 for a disc)
    perimeter_rugosity  rugosity of the perimeter


  From the heightmap within the mask (None without a heightmap):
    depth_um            maximum height of the object
    volume_um3          heights integrated over the mask
    symetric_volume_um3 alternative volume calculation method
    surface_rugosity    3-D surface area over projected area

Further keys are welcome, these are just suggestions.
Every key should be described in ``FeatureBatchResult.feature_list`` 
to allow for reporting of methodology used, for provenance. 
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence, TypedDict

import numpy as np


@dataclass(frozen=True)
class FeatureInput:
    """One object to measure."""

    mask: np.ndarray | Path
    """Object mask, True / non-zero = object.
    - ``np.ndarray``: 2-D bool (or integer, positive non-zero = object).
    - ``Path`` to ``.png`` (single channel), ``.csv`` (numeric grid, no header), ``.npy``, or ``.npz`` (a single array)."""

    heightmap: np.ndarray | Path | None = None
    """Heights for the same window as ``mask``, um, NaN or -1 = no data.
    - ``np.ndarray``: 2-D float.
    - ``Path`` to ``.csv`` (numeric grid, no header), ``.npy``, or ``.npz`` (a single array).
    None when there is no heightmap; height-derived features are then None."""

    pixel_size_um: float | None = None
    """Pixel width (x) in micrometres. None when unknown."""

    pixel_size_y_um: float | None = None
    """Pixel height (y) in micrometres, only for non-square pixels.
    None = same as ``pixel_size_um``. Setting it without ``pixel_size_um`` is an error."""


@dataclass(frozen=True)
class FeatureOutput:
    """Result for one ``FeatureInput``."""

    features: dict[str, float | int | None] = field(default_factory=dict)
    """Feature name -> value. Empty when ``error`` is set."""
    error: str | None = None
    """Why the object failed; None on success."""
    warnings: list[str] = field(default_factory=list)
    """Non-fatal issues."""


@dataclass(frozen=True)
class FeatureDescription:
    """One feature column and how it is computed."""

    name: str
    """Key used in ``FeatureOutput.features``."""
    description: str
    """What it measures, its unit, and the method used 
    (e.g. "length of the long side of the minimum-area rotated ovoid")."""


@dataclass(frozen=True)
class FeatureBatchResult:
    """Everything ``extract_features`` returns for one call."""

    extractor_version: str
    """Version of the extractor package that produced the values."""
    feature_list: list[FeatureDescription]
    """Every feature key this version returns, inluding description."""
    options: dict[str, Any]
    """Processing arguments used on funuction call, with defaults filled in, JSON-serialisable.
    This is for recording provenance."""
    outputs: list[FeatureOutput]
    """One per input, in input order."""


def extract_features(
    inputs: Sequence[FeatureInput],
    options: Mapping[str, Any] | None = None,
) -> FeatureBatchResult:
    """Measure each input object.

    A failure on one object is reported in its ``FeatureOutput`` and does not
    stop the batch. Invalid ``options`` raise ``ValueError`` before any object
    is processed.
    """
    raise NotImplementedError
