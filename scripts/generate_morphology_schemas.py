"""Generate versioned Pydantic morphology schemas from bundled JSON references."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from pprint import pformat


ROOT = Path(__file__).resolve().parents[1]
REFERENCE_DIR = ROOT / "morphology_references"
OUTPUT_DIR = ROOT / "src/ichthyoflow/schemas/morphology"


def _read_json(filename: str) -> tuple[dict, str]:
    path = REFERENCE_DIR / filename
    payload = path.read_bytes()
    return json.loads(payload), hashlib.sha256(payload).hexdigest()


def _render_set(values: list[str]) -> str:
    return "frozenset(" + pformat(values, width=88, sort_dicts=False) + ")"


def _render_mapping(values: dict[str, str]) -> str:
    return "MappingProxyType(" + pformat(values, width=88, sort_dicts=False) + ")"


def _render_type_module(
    *, module_name: str, constant_prefix: str, source_filename: str
) -> str:
    source, checksum = _read_json(source_filename)
    values = [item["value"] for item in source["items"]]
    constant = f"{constant_prefix}_TYPE_VALUES"
    validator = f"validate_{constant_prefix.lower()}_type"
    annotation = f"{constant_prefix.title()}Type"
    return f'''\
"""Generated {constant_prefix.lower()} Type taxonomy validator.

DO NOT EDIT: run ``python scripts/generate_morphology_schemas.py``.
Source: {source_filename} ({checksum})
"""

from typing import Annotated

from pydantic import AfterValidator


{constant}_VERSION = "v1"
{constant}_SOURCE_SHA256 = "{checksum}"
{constant} = {_render_set(values)}


def {validator}(value: str) -> str:
    """Validate one leaf label from the approved Type taxonomy."""
    if value not in {constant}:
        raise ValueError("invalid {constant_prefix.lower()} Type label: {{value!r}}")
    return value


{annotation} = Annotated[str, AfterValidator({validator})]
'''


def _render_morphocode_module(
    *,
    domain: str,
    source_filename: str,
    type_module: str,
    type_annotation: str,
) -> str:
    source, checksum = _read_json(source_filename)
    morphotype_codes = {
        morphotype: [
            entry["morphocode"] for entry in definition["classes"].values()
        ]
        for morphotype, definition in source.items()
    }
    morphotypes = {
        morphotype: definition["category_name"]
        for morphotype, definition in source.items()
    }
    morpholabels = {
        entry["morphocode"]: entry["label"]
        for definition in source.values()
        for entry in definition["classes"].values()
    }
    prefix = domain.upper()
    class_name = f"{domain.title()}MorphotypeIndex"
    code_sets = "\n".join(
        f'    "{morphotype}": {_render_set(codes)},'
        for morphotype, codes in morphotype_codes.items()
    )
    fields = "\n".join(
        f"    {domain}_{morphotype}: str | None = None\n"
        f"    {domain}_{morphotype}_conf: float | None = Field(default=None, ge=0, le=1)"
        for morphotype in morphotype_codes
    )
    morphotype_fields = ", ".join(
        repr(f"{domain}_{morphotype}") for morphotype in morphotype_codes
    )
    return f'''\
"""Generated {domain} morphocode validators and static query-index fields.

Index columns store morphocodes, while the code-to-label map supports display.
DO NOT EDIT: run ``python scripts/generate_morphology_schemas.py``.
Source: {source_filename} ({checksum})
"""

from types import MappingProxyType
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from ..catalogue import Identifier
from .{type_module} import {type_annotation}


{prefix}_MORPHOCODE_VERSION = "v1"
{prefix}_MORPHOCODE_SOURCE_SHA256 = "{checksum}"
{prefix}_MORPHOTYPES: Mapping[str, str] = {_render_mapping(morphotypes)}
{prefix}_MORPHOCODES: Mapping[str, frozenset[str]] = MappingProxyType({{
{code_sets}
}})
{prefix}_MORPHOLABELS: Mapping[str, str] = {_render_mapping(morpholabels)}


class {class_name}(BaseModel):
    """Columnar query row that stores {domain} morphocodes, not labels."""

    model_config = ConfigDict(frozen=True)

    roiid: Identifier
    objid: Identifier
    morphotype_revision_id: Identifier
    taxonomy_version: Identifier
{fields}
    {domain}_Type: {type_annotation} | None = None
    {domain}_Type_conf: float | None = Field(default=None, ge=0, le=1)
    full_inference: dict[str, Any] = Field(default_factory=dict)
    embedding: list[float] = Field(default_factory=list)
    embedding_model_id: Identifier | None = None
    embedding_dtype: str | None = None

    @field_validator({morphotype_fields})
    @classmethod
    def validate_morphocode(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return value
        morphotype = info.field_name.removeprefix("{domain}_")
        if value not in {prefix}_MORPHOCODES[morphotype]:
            raise ValueError(f"invalid {domain} {{morphotype}} morphocode: {{value!r}}")
        return value
'''


def main() -> None:
    outputs = {
        "tooth_types.py": _render_type_module(
            module_name="tooth_types",
            constant_prefix="TOOTH",
            source_filename="tooth.Type.Taxonomy.flat.json",
        ),
        "denticle_types.py": _render_type_module(
            module_name="denticle_types",
            constant_prefix="DENTICLE",
            source_filename="denticle.Type.Taxonomy.flat.json",
        ),
        "tooth_morphocodes.py": _render_morphocode_module(
            domain="tooth",
            source_filename="teeth_coding.json",
            type_module="tooth_types",
            type_annotation="ToothType",
        ),
        "denticle_morphocodes.py": _render_morphocode_module(
            domain="denticle",
            source_filename="denticle_coding.json",
            type_module="denticle_types",
            type_annotation="DenticleType",
        ),
    }
    for filename, contents in outputs.items():
        (OUTPUT_DIR / filename).write_text(contents, encoding="utf-8")


if __name__ == "__main__":
    main()
