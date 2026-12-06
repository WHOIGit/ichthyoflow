"""Contracts for materializing ephemeral ``roi_staging/`` products from recipes.

Staged products are a cache: each is a fixed function of catalogue data (an
ROI state's box and, for mask products, ``mask_sha256``).  Catalogue records
hold recipes; the materialization step turns recipes into S3 references for
pixel-reading tasks, rendering anything missing in per-``ffid`` batches.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ichthyoflow.core.rendering import RENDERER_VERSION

from .catalogue import Checksum, Identifier, RoiStateRef, S3ObjectRef


class StagedProduct(StrEnum):
    """Products cached beneath a staging crop directory."""

    CHIP = "chip"
    HEIGHTMAP = "heightmap"
    MASK = "mask"
    MASKED = "masked"
    HEIGHTMAP_MASKED = "heightmap_masked"

    @property
    def requires_mask(self) -> bool:
        return self in {StagedProduct.MASK, StagedProduct.MASKED, StagedProduct.HEIGHTMAP_MASKED}


class StagingRecipe(BaseModel):
    """Everything needed to derive one staged product and its key."""

    model_config = ConfigDict(frozen=True)

    roi: RoiStateRef
    product: StagedProduct
    mask_sha256: Checksum | None = None

    @model_validator(mode="after")
    def validate_mask_input(self) -> "StagingRecipe":
        if self.product.requires_mask and self.mask_sha256 is None:
            raise ValueError(f"{self.product} requires mask_sha256")
        if not self.product.requires_mask and self.mask_sha256 is not None:
            raise ValueError(f"{self.product} does not take a mask")
        return self


class MaterializeRequest(BaseModel):
    """A batch of recipes to make available in ``roi_staging/``."""

    model_config = ConfigDict(frozen=True)

    recipes: list[StagingRecipe] = Field(min_length=1)

    def by_ffid(self) -> dict[Identifier, list[StagingRecipe]]:
        """Group recipes so each fullframe source is read once per batch."""
        groups: dict[Identifier, list[StagingRecipe]] = {}
        for recipe in self.recipes:
            groups.setdefault(recipe.roi.identity.ffid, []).append(recipe)
        return groups


class MaterializedProduct(BaseModel):
    """A staged product that exists, with the recipe it was derived from."""

    model_config = ConfigDict(frozen=True)

    recipe: StagingRecipe
    object: S3ObjectRef
    rendered: bool
    """True when this step rendered the product; False when it was reused."""


class MaterializeResult(BaseModel):
    """S3 references for materialized recipes in a ``MaterializeRequest``."""

    model_config = ConfigDict(frozen=True)

    renderer_version: int = Field(default=RENDERER_VERSION, ge=1)
    products: list[MaterializedProduct] = Field(default_factory=list)
    skipped: list[StagingRecipe] = Field(default_factory=list)
    """Recipes intentionally skipped (for example ROI heightmaps when the fullframe heightmap shape differs)."""
