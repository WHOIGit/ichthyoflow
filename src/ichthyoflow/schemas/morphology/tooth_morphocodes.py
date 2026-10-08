"""Generated tooth morphocode validators and static query-index fields.

Index columns store morphocodes, while the code-to-label map supports display.
DO NOT EDIT: run ``python scripts/generate_morphology_schemas.py``.
Source: teeth_coding.json (0ecff65368e239431a88aff8f599c8d1351d90f40cd33ea1a93a3e18bd15fcfb)
"""

from types import MappingProxyType
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from ..catalogue import Identifier
from .tooth_types import ToothType


TOOTH_MORPHOCODE_VERSION = "v1"
TOOTH_MORPHOCODE_SOURCE_SHA256 = "0ecff65368e239431a88aff8f599c8d1351d90f40cd33ea1a93a3e18bd15fcfb"
TOOTH_MORPHOTYPES: Mapping[str, str] = MappingProxyType({'Z1': 'Ichthyolith Type',
 'Z2': 'Degree of Fragmentation',
 'A1': 'Length',
 'A2': 'Depth',
 'A3': 'Overall Shape',
 'A4': '(Triangle) Shape Modifiers',
 'B1': 'Surface Texture',
 'B2': 'Add’l Modifiers',
 'B3': 'Modifier Location',
 'C1': 'Curve Size',
 'C2': 'Curve Location',
 'C3': 'Direction of Curve',
 'D1': 'Tooth Sections',
 'D2': 'Base cross-section',
 'E1': 'Cusp Number',
 'E2': 'Muti-cusp Symmetry',
 'E3': 'Cusp Relative Size',
 'E4': 'Cusp Curvature/Directionailty',
 'E5': 'Cusp Shape Similarity',
 'E6': 'Cusp Shape - inner/central',
 'E7': 'Cusp Shape - outer',
 'E8': 'Largest Cusp Relative Size',
 'E9': 'Cusp Arrangement on Tooth',
 'F1': 'Blade Number/Symmetry',
 'F2': 'Blade Width',
 'F3': 'Blade Location',
 'F4': 'Blade Length',
 'F5': 'Blade Shape',
 'F6': 'Blade Relative Location',
 'F7': 'Blade Features',
 'F8': 'Blade Feature Location',
 'G2': 'Blade Width',
 'G3': 'Blade Location',
 'G4': 'Blade Length',
 'G5': 'Blade Shape',
 'G6': 'Blade Relative Location',
 'G7': 'Blade Features',
 'G8': 'Blade Feature Location',
 'H1': 'Barb Length',
 'H2': 'Barb Vertical Location',
 'H3': 'Barb Placement',
 'H4': 'Barb Shape',
 'I1': 'Barb Length',
 'I2': 'Barb Vertical Location',
 'I3': 'Barb Placement',
 'I4': 'Barb Shape',
 'J1': 'Pulp Cavity Length',
 'J2': 'Pulp Cavity Width',
 'J3': 'Overall Pulp Cavity Shape',
 'J4': 'Pulp Cavity Additional Modifiers',
 'K1': 'Base Shape',
 'L1': 'Bottom part relative size (if two-part)',
 'L2': 'Bottom part modifiers',
 'M1': 'Tip Shape',
 'M2': 'Tip Material'})
TOOTH_MORPHOCODES: Mapping[str, frozenset[str]] = MappingProxyType({
    "Z1": frozenset(['Z1.1', 'Z1.2', 'Z1.3', 'Z1.4']),
    "Z2": frozenset(['Z2.1', 'Z2.2', 'Z2.3', 'Z2.4']),
    "A1": frozenset(['A1.0', 'A1.1', 'A1.2', 'A1.3', 'A1.4']),
    "A2": frozenset(['A2.0', 'A2.1', 'A2.2', 'A2.3', 'A2.4']),
    "A3": frozenset(['A3.0', 'A3.1', 'A3.2', 'A3.3', 'A3.4', 'A3.5', 'A3.6', 'A3.7', 'A3.8', 'A3.9']),
    "A4": frozenset(['A4.0', 'A4.1', 'A4.2', 'A4.3', 'A4.4', 'A4.5', 'A4.6']),
    "B1": frozenset(['B1.0', 'B1.1', 'B1.2', 'B1.3', 'B1.4', 'B1.5', 'B1.6', 'B1.7']),
    "B2": frozenset(['B2.0', 'B2.1', 'B2.2', 'B2.3']),
    "B3": frozenset(['B3.0', 'B3.1', 'B3.2', 'B3.3', 'B3.4', 'B3.5']),
    "C1": frozenset(['C1.0', 'C1.1', 'C1.2', 'C1.3', 'C1.4']),
    "C2": frozenset(['C2.0', 'C2.1', 'C2.2', 'C2.3']),
    "C3": frozenset(['C3.0', 'C3.1', 'C3.2', 'C3.3', 'C3.4', 'C3.5', 'C3.6']),
    "D1": frozenset(['D1.0', 'D1.1', 'D1.2', 'D1.3']),
    "D2": frozenset(['D2.0', 'D2.1', 'D2.2', 'D2.3', 'D2.4', 'D2.5']),
    "E1": frozenset(['E1.0', 'E1.1', 'E1.2', 'E1.3', 'E1.4', 'E1.5', 'E1.6']),
    "E2": frozenset(['E2.0', 'E2.1', 'E2.2']),
    "E3": frozenset(['E3.0', 'E3.1', 'E3.2', 'E3.3', 'E3.4']),
    "E4": frozenset(['E4.0', 'E4.1', 'E4.2', 'E4.3', 'E4.4']),
    "E5": frozenset(['E5.0', 'E5.1', 'E5.2', 'E5.3', 'E5.4']),
    "E6": frozenset(['E6.0', 'E6.1', 'E6.2', 'E6.3', 'E6.4']),
    "E7": frozenset(['E7.0', 'E7.1', 'E7.2', 'E7.3', 'E7.4']),
    "E8": frozenset(['E8.0', 'E8.1', 'E8.2', 'E8.3']),
    "E9": frozenset(['E9.0', 'E9.1', 'E9.2', 'E9.3']),
    "F1": frozenset(['F1.0', 'F1.1', 'F1.2', 'F1.3', 'F1.4', 'F1.5', 'F1.6']),
    "F2": frozenset(['F2.0', 'F2.1', 'F2.2', 'F2.3']),
    "F3": frozenset(['F3.0', 'F3.1', 'F3.2', 'F3.3', 'F3.4']),
    "F4": frozenset(['F4.0', 'F4.1', 'F4.2', 'F4.3', 'F4.4', 'F4.5']),
    "F5": frozenset(['F5.0', 'F5.1', 'F5.2', 'F5.3', 'F5.4']),
    "F6": frozenset(['F6.0', 'F6.1', 'F6.2', 'F6.3']),
    "F7": frozenset(['F7.0', 'F7.1', 'F7.2', 'F7.3']),
    "F8": frozenset(['F8.0', 'F8.1', 'F8.2', 'F8.3', 'F8.4']),
    "G2": frozenset(['G2.0', 'G2.1', 'G2.2', 'G2.3']),
    "G3": frozenset(['G3.0', 'G3.1', 'G3.2', 'G3.3', 'G3.4']),
    "G4": frozenset(['G4.0', 'G4.1', 'G4.2', 'G4.3', 'G4.4', 'G4.5']),
    "G5": frozenset(['G5.0', 'G5.1', 'G5.2', 'G5.3', 'G5.4']),
    "G6": frozenset(['G6.0', 'G6.1', 'G6.2', 'G6.3']),
    "G7": frozenset(['G7.0', 'G7.1', 'G7.2', 'G7.3']),
    "G8": frozenset(['G8.0', 'G8.1', 'G8.2', 'G8.3', 'G8.4']),
    "H1": frozenset(['H1.0', 'H1.1', 'H1.2', 'H1.3', 'H1.4', 'H1.5']),
    "H2": frozenset(['H2.0', 'H2.1', 'H2.2', 'H2.3']),
    "H3": frozenset(['H3.0', 'H3.1', 'H3.2', 'H3.3']),
    "H4": frozenset(['H4.0', 'H4.1', 'H4.2', 'H4.3']),
    "I1": frozenset(['I1.0', 'I1.2', 'I1.3', 'I1.4', 'I1.5']),
    "I2": frozenset(['I2.0', 'I2.1', 'I2.2', 'I2.3']),
    "I3": frozenset(['I3.0', 'I3.1', 'I3.2', 'I3.3']),
    "I4": frozenset(['I4.0', 'I4.1', 'I4.2', 'I4.3']),
    "J1": frozenset(['J1.0', 'J1.1', 'J1.2', 'J1.3', 'J1.4', 'J1.5', 'J1.6']),
    "J2": frozenset(['J2.0', 'J2.1', 'J2.2', 'J2.3', 'J2.4']),
    "J3": frozenset(['J3.0', 'J3.1', 'J3.2', 'J3.3', 'J3.4', 'J3.5', 'J3.6', 'J3.7', 'J3.8']),
    "J4": frozenset(['J4.0', 'J4.1', 'J4.2', 'J4.3', 'J4.4']),
    "K1": frozenset(['K1.0', 'K1.1', 'K1.2', 'K1.3', 'K1.4', 'K1.5', 'K1.6', 'K1.7']),
    "L1": frozenset(['L1.0', 'L1.1', 'L1.2', 'L1.3', 'L1.4', 'L1.5']),
    "L2": frozenset(['L2.0', 'L2.1', 'L2.2']),
    "M1": frozenset(['M1.0', 'M1.1', 'M1.2', 'M1.3', 'M1.4', 'M1.5', 'M1.6', 'M1.7', 'M1.8']),
    "M2": frozenset(['M2.0', 'M2.1', 'M2.2', 'M2.3', 'M2.4']),
})
TOOTH_MORPHOLABELS: Mapping[str, str] = MappingProxyType({'Z1.1': 'Tooth',
 'Z1.2': 'Denticle',
 'Z1.3': 'Other microfossil',
 'Z1.4': 'Excess image/artifact',
 'Z2.1': 'No fragmentation - outline good',
 'Z2.2': 'Some fragmentation - L/W good',
 'Z2.3': 'Moderate fragmentaiton - traits discernable',
 'Z2.4': "Significant fragmentation - can't code",
 'A1.0': 'Too broken to code',
 'A1.1': 'Squat',
 'A1.2': 'Medium',
 'A1.3': 'Long',
 'A1.4': 'Extra-long',
 'A2.0': 'Too broken to code',
 'A2.1': 'Flat',
 'A2.2': 'Mid-depth',
 'A2.3': 'Deep',
 'A2.4': 'Asymmetrical',
 'A3.0': 'Too broken to code',
 'A3.1': 'Triangle',
 'A3.2': 'Rectangle',
 'A3.3': 'Bulbous',
 'A3.4': 'Stalked',
 'A3.5': 'Half-dome',
 'A3.6': 'Oval/Egg',
 'A3.7': 'Asymmetrical Top',
 'A3.8': 'Asymmetrical Bottom',
 'A3.9': 'Multi-cusp',
 'A4.0': 'Not a triangle or too broken to code',
 'A4.1': 'Straight',
 'A4.2': 'Concave',
 'A4.3': 'Convex',
 'A4.4': 'Funnel',
 'A4.5': 'Right',
 'A4.6': 'Asymmetrical',
 'B1.0': 'Too broken to code',
 'B1.1': 'Smooth',
 'B1.2': 'Fingerprinted',
 'B1.3': 'Furrowed',
 'B1.4': 'Allen-wrench',
 'B1.5': 'Spiraling striation',
 'B1.6': 'Spiraling fingerprints',
 'B1.7': 'Dimpled',
 'B2.0': 'No modifiers or too broken to code',
 'B2.1': 'Cloudy',
 'B2.2': 'Slinky',
 'B2.3': 'Lipped',
 'B3.0': 'No Modifiers or too broken to code',
 'B3.1': 'Whole tooth',
 'B3.2': 'One side',
 'B3.3': 'Tip only',
 'B3.4': 'Middle only',
 'B3.5': 'Bottom only',
 'C1.0': 'Too broken to code',
 'C1.1': 'Uncurved',
 'C1.2': 'Minor curve',
 'C1.3': 'Major curve',
 'C1.4': 'Recurved',
 'C2.0': 'Uncurved or too broken to code',
 'C2.1': 'Whole-tooth',
 'C2.2': 'Tip-only',
 'C2.3': 'Base-only',
 'C3.0': 'Uncurved or too broken to code',
 'C3.1': 'Side-curve',
 'C3.2': 'Curl-curve',
 'C3.3': 'Multi-curve',
 'C3.4': 'Cone-curve',
 'C3.5': 'Spiral',
 'C3.6': 'Scoop',
 'D1.0': 'Too broken to code',
 'D1.1': 'One-part',
 'D1.2': 'Two-part',
 'D1.3': 'Three+ parts',
 'D2.0': 'Too broken to code',
 'D2.1': 'Cone',
 'D2.2': 'Triangle',
 'D2.3': 'Rectangle',
 'D2.4': 'Multi-pronged',
 'D2.5': 'Asymmetrical',
 'E1.0': 'Too broken to code',
 'E1.1': 'One cusp/Single point',
 'E1.2': '2 cusps',
 'E1.3': '3 cusps',
 'E1.4': '4 cusps',
 'E1.5': '5 cusps',
 'E1.6': '6 or more cusps',
 'E2.0': 'One cusp or too broken to code',
 'E2.1': 'Symmetrical',
 'E2.2': 'Asymmetrical',
 'E3.0': 'One cusp or too broken to code',
 'E3.1': 'Same size',
 'E3.2': 'Middle largest',
 'E3.3': 'Outer larger',
 'E3.4': 'Increasing in size along tooth',
 'E4.0': 'One cusp or too broken to code',
 'E4.1': 'Straight',
 'E4.2': 'Same direction curve',
 'E4.3': 'Outer cusps curve out',
 'E4.4': 'Outer cusps curve in',
 'E5.0': 'One cusp or too broken to code',
 'E5.1': 'All cusps same shape',
 'E5.2': 'Middle cusp different',
 'E5.3': 'Outer cusp different',
 'E5.4': 'All cusps different',
 'E6.0': 'One cusp or too broken to code',
 'E6.1': 'Rounded triangle',
 'E6.2': 'Pointed triangle',
 'E6.3': 'Flat-topped',
 'E6.4': 'Dome-shaped',
 'E7.0': 'One cusp or too broken to code',
 'E7.1': 'Rounded triangle',
 'E7.2': 'Pointed triangle',
 'E7.3': 'Flat-topped',
 'E7.4': 'Dome-shaped',
 'E8.0': 'One cusp or too broken to code',
 'E8.1': 'All same size',
 'E8.2': 'Largest <2x smallest',
 'E8.3': 'Largest >2x smallest',
 'E9.0': 'One cusp or too broken to code',
 'E9.1': 'Straight',
 'E9.2': 'Curved',
 'E9.3': 'Clustered/Clumped',
 'F1.0': 'Too broken to code',
 'F1.1': 'No blades',
 'F1.2': 'Symmetrical',
 'F1.3': 'Asymmetrical',
 'F1.4': 'Single',
 'F1.5': 'Multi-blade',
 'F1.6': 'Different cusps have different blades',
 'F2.0': 'No blades or too broken to code',
 'F2.1': 'Small',
 'F2.2': 'Medium',
 'F2.3': 'Large',
 'F3.0': 'No blades or too broken to code',
 'F3.1': 'Upper',
 'F3.2': 'Middle',
 'F3.3': 'Lower',
 'F3.4': 'Full-length',
 'F4.0': 'No blades or too broken to code',
 'F4.1': '(1/4)',
 'F4.2': '(1/3)',
 'F4.3': '(1/2)',
 'F4.4': '(3/4)',
 'F4.5': 'Full-length',
 'F5.0': 'No blades or too broken to code',
 'F5.1': 'Straight',
 'F5.2': 'Top-heavy',
 'F5.3': 'Middle-heavy',
 'F5.4': 'Bottom-heavy (flared)',
 'F6.0': 'No blades or too broken to code',
 'F6.1': 'Straight edge',
 'F6.2': 'Outer-curve or long edge',
 'F6.3': 'Inner-curve or short edge',
 'F7.0': 'No blades or too broken to code',
 'F7.1': 'No blade features',
 'F7.2': 'Bumps',
 'F7.3': 'Serrations',
 'F8.0': 'No blades/features or too broken to code',
 'F8.1': 'Upper',
 'F8.2': 'Middle',
 'F8.3': 'Lower',
 'F8.4': 'Full-length',
 'G2.0': 'No blades or too broken to code',
 'G2.1': 'Small',
 'G2.2': 'Medium',
 'G2.3': 'Large',
 'G3.0': 'No blades or too broken to code',
 'G3.1': 'Upper',
 'G3.2': 'Middle',
 'G3.3': 'Lower',
 'G3.4': 'Full-length',
 'G4.0': 'No blades or too broken to code',
 'G4.1': '(1/4)',
 'G4.2': '(1/3)',
 'G4.3': '(1/2)',
 'G4.4': '(3/4)',
 'G4.5': 'Full-length',
 'G5.0': 'No blades or too broken to code',
 'G5.1': 'Straight',
 'G5.2': 'Top-heavy',
 'G5.3': 'Middle-heavy',
 'G5.4': 'Bottom-heavy (flared)',
 'G6.0': 'No blades or too broken to code',
 'G6.1': 'Straight edge',
 'G6.2': 'Outer-curve or long edge',
 'G6.3': 'Inner-curve or short edge',
 'G7.0': 'No blades or too broken to code',
 'G7.1': 'No blade features',
 'G7.2': 'Bumps',
 'G7.3': 'Serrations',
 'G8.0': 'No blades/features or too broken to code',
 'G8.1': 'Upper',
 'G8.2': 'Middle',
 'G8.3': 'Lower',
 'G8.4': 'Full-length',
 'H1.0': 'Too broken to code',
 'H1.1': 'No barb(s)',
 'H1.2': '(1/4)',
 'H1.3': '(1/3)',
 'H1.4': '(1/2)',
 'H1.5': '(3/4)',
 'H2.0': 'No barb(s)',
 'H2.1': 'Top',
 'H2.2': 'Middle',
 'H2.3': 'Bottom',
 'H3.0': 'No barb(s)',
 'H3.1': 'Outer-curve',
 'H3.2': 'Inner-curve',
 'H3.3': 'Straight-edge',
 'H4.0': 'No barb(s)',
 'H4.1': 'Right triangle',
 'H4.2': 'Obtuse',
 'H4.3': 'Hooked',
 'I1.0': 'No barb(s)',
 'I1.2': '(1/4)',
 'I1.3': '(1/3)',
 'I1.4': '(1/2)',
 'I1.5': '(3/4)',
 'I2.0': 'No barb(s)',
 'I2.1': 'Top',
 'I2.2': 'Middle',
 'I2.3': 'Bottom',
 'I3.0': 'No barb(s)',
 'I3.1': 'Outer-curve',
 'I3.2': 'Inner-curve',
 'I3.3': 'Straight-edge',
 'I4.0': 'No barb(s)',
 'I4.1': 'Right triangle',
 'I4.2': 'Obtuse',
 'I4.3': 'Hooked',
 'J1.0': 'Cannot discern pulp cavity',
 'J1.1': 'Rootless',
 'J1.2': '(1/4)',
 'J1.3': '(1/3)',
 'J1.4': '(1/2)',
 'J1.5': '(3/4)',
 'J1.6': 'Full-length',
 'J2.0': 'Rootless or too broken to code',
 'J2.1': 'Thin',
 'J2.2': 'Medium',
 'J2.3': 'Wide',
 'J2.4': 'Total',
 'J3.0': 'Rootless or too broken to code',
 'J3.1': 'Straight',
 'J3.2': 'Concave',
 'J3.3': 'Convex',
 'J3.4': 'Dome',
 'J3.5': 'Funnel',
 'J3.6': 'Vase-shape',
 'J3.7': 'Flat-top',
 'J3.8': 'Asymmetrical',
 'J4.0': 'Rootless/no modifiers or too broken to code',
 'J4.1': 'Rough',
 'J4.2': 'Branching',
 'J4.3': 'Extended-tip',
 'J4.4': 'Radiating',
 'K1.0': 'Base not preserved',
 'K1.1': 'Flat',
 'K1.2': 'Flared',
 'K1.3': 'Tucked',
 'K1.4': 'Inward',
 'K1.5': 'Pointed',
 'K1.6': 'Asymmetrical',
 'K1.7': 'Hollow',
 'L1.0': 'One-part tooth or too broken to code',
 'L1.1': '(1/4)',
 'L1.2': '(1/3)',
 'L1.3': '(1/2)',
 'L1.4': '(2/3)',
 'L1.5': '(3/4)',
 'L2.0': 'One-part tooth or too broken to code',
 'L2.1': 'Straight',
 'L2.2': 'Flared',
 'M1.0': 'Tip not preserved/too broken to code',
 'M1.1': 'Pointed',
 'M1.2': 'Rounded/Dome',
 'M1.3': 'Flat',
 'M1.4': 'Bulbous',
 'M1.5': 'Flowery',
 'M1.6': 'Rake',
 'M1.7': 'Extended tip',
 'M1.8': 'Protruding',
 'M2.0': 'Tip not preserved/too broken to code',
 'M2.1': 'Tip material same as rest of tooth',
 'M2.2': 'Cap tip',
 'M2.3': 'Rim tip',
 'M2.4': 'Extended rim tip'})


class ToothMorphotypeIndex(BaseModel):
    """Columnar query row that stores tooth morphocodes, not labels."""

    model_config = ConfigDict(frozen=True)

    roiid: Identifier
    objid: Identifier
    morphotype_revision_id: Identifier
    taxonomy_version: Identifier
    tooth_Z1: str | None = None
    tooth_Z1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_Z2: str | None = None
    tooth_Z2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_A1: str | None = None
    tooth_A1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_A2: str | None = None
    tooth_A2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_A3: str | None = None
    tooth_A3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_A4: str | None = None
    tooth_A4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_B1: str | None = None
    tooth_B1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_B2: str | None = None
    tooth_B2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_B3: str | None = None
    tooth_B3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_C1: str | None = None
    tooth_C1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_C2: str | None = None
    tooth_C2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_C3: str | None = None
    tooth_C3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_D1: str | None = None
    tooth_D1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_D2: str | None = None
    tooth_D2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E1: str | None = None
    tooth_E1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E2: str | None = None
    tooth_E2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E3: str | None = None
    tooth_E3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E4: str | None = None
    tooth_E4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E5: str | None = None
    tooth_E5_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E6: str | None = None
    tooth_E6_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E7: str | None = None
    tooth_E7_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E8: str | None = None
    tooth_E8_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_E9: str | None = None
    tooth_E9_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F1: str | None = None
    tooth_F1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F2: str | None = None
    tooth_F2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F3: str | None = None
    tooth_F3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F4: str | None = None
    tooth_F4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F5: str | None = None
    tooth_F5_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F6: str | None = None
    tooth_F6_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F7: str | None = None
    tooth_F7_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_F8: str | None = None
    tooth_F8_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G2: str | None = None
    tooth_G2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G3: str | None = None
    tooth_G3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G4: str | None = None
    tooth_G4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G5: str | None = None
    tooth_G5_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G6: str | None = None
    tooth_G6_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G7: str | None = None
    tooth_G7_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_G8: str | None = None
    tooth_G8_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_H1: str | None = None
    tooth_H1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_H2: str | None = None
    tooth_H2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_H3: str | None = None
    tooth_H3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_H4: str | None = None
    tooth_H4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_I1: str | None = None
    tooth_I1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_I2: str | None = None
    tooth_I2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_I3: str | None = None
    tooth_I3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_I4: str | None = None
    tooth_I4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_J1: str | None = None
    tooth_J1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_J2: str | None = None
    tooth_J2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_J3: str | None = None
    tooth_J3_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_J4: str | None = None
    tooth_J4_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_K1: str | None = None
    tooth_K1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_L1: str | None = None
    tooth_L1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_L2: str | None = None
    tooth_L2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_M1: str | None = None
    tooth_M1_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_M2: str | None = None
    tooth_M2_conf: float | None = Field(default=None, ge=0, le=1)
    tooth_Type: ToothType | None = None
    tooth_Type_conf: float | None = Field(default=None, ge=0, le=1)
    full_inference: dict[str, Any] = Field(default_factory=dict)
    embedding: list[float] = Field(default_factory=list)
    embedding_model_id: Identifier | None = None
    embedding_dtype: str | None = None

    @field_validator('tooth_Z1', 'tooth_Z2', 'tooth_A1', 'tooth_A2', 'tooth_A3', 'tooth_A4', 'tooth_B1', 'tooth_B2', 'tooth_B3', 'tooth_C1', 'tooth_C2', 'tooth_C3', 'tooth_D1', 'tooth_D2', 'tooth_E1', 'tooth_E2', 'tooth_E3', 'tooth_E4', 'tooth_E5', 'tooth_E6', 'tooth_E7', 'tooth_E8', 'tooth_E9', 'tooth_F1', 'tooth_F2', 'tooth_F3', 'tooth_F4', 'tooth_F5', 'tooth_F6', 'tooth_F7', 'tooth_F8', 'tooth_G2', 'tooth_G3', 'tooth_G4', 'tooth_G5', 'tooth_G6', 'tooth_G7', 'tooth_G8', 'tooth_H1', 'tooth_H2', 'tooth_H3', 'tooth_H4', 'tooth_I1', 'tooth_I2', 'tooth_I3', 'tooth_I4', 'tooth_J1', 'tooth_J2', 'tooth_J3', 'tooth_J4', 'tooth_K1', 'tooth_L1', 'tooth_L2', 'tooth_M1', 'tooth_M2')
    @classmethod
    def validate_morphocode(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return value
        morphotype = info.field_name.removeprefix("tooth_")
        if value not in TOOTH_MORPHOCODES[morphotype]:
            raise ValueError(f"invalid tooth {morphotype} morphocode: {value!r}")
        return value
