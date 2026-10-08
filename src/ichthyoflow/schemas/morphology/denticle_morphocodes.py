"""Generated denticle morphocode validators and static query-index fields.

Index columns store morphocodes, while the code-to-label map supports display.
DO NOT EDIT: run ``python scripts/generate_morphology_schemas.py``.
Source: denticle_coding.json (18b39e829510e591c78e1744c651a933369ea6655715334360b5cf802cd6e5a5)
"""

from types import MappingProxyType
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from ..catalogue import Identifier
from .denticle_types import DenticleType


DENTICLE_MORPHOCODE_VERSION = "v1"
DENTICLE_MORPHOCODE_SOURCE_SHA256 = "18b39e829510e591c78e1744c651a933369ea6655715334360b5cf802cd6e5a5"
DENTICLE_MORPHOTYPES: Mapping[str, str] = MappingProxyType({'Z1': 'Ichthyolith Type',
 'A1': 'Shape',
 'A2': 'Spades',
 'B1': 'Anterior shape (old Base)',
 'B2': 'Anterior Margin Macro Texture Description',
 'B3': 'Posterior Margin Micro Texture',
 'C1': 'Posterior shape (old Tip)',
 'C2': 'Posterior Margin Macro Texture Description',
 'C3': 'Posterior Margin Micro Texture',
 'D1': 'Planes of Symmetry',
 'E1': '# of cusps',
 'E2': 'Cusps definition',
 'E3': 'Cusp Similarity',
 'E4': 'Cusp Relative Length',
 'F1': 'Ridge System',
 'G1': 'Number of ridge segments',
 'G2': 'Number of independent ridges',
 'G3': 'Ridge outgrowths',
 'H1': 'Ridge Orientation',
 'I1': 'Central Ridge(s) or trough Disparity',
 'I2': 'Central Ridge Directionality',
 'I3': 'Central Ridge Width',
 'J1': 'Non-Central Ridge Directionality',
 'J2': 'Non Central Ridge Width',
 'K1': 'Central Ridge System Shape',
 'K2': 'Central Ridge System Shape planes of symmetry',
 'L1': 'Ridge length',
 'L2': 'Ridge Definition',
 'L3': 'Ridge/Ridge Height',
 'L4': 'Ridge/Trough Angularity',
 'M1': '# of depression',
 'M2': 'Depression(s) type',
 'M3': 'Location of depression',
 'M4': 'Shape of dimple(s)',
 'N1': 'Secondary Ridge Features',
 'N2': 'Surface Texture Location',
 'N3': 'Surface Texture Coverage',
 'O1': 'Overall base shape',
 'O2': 'Base width/length',
 'O3': 'Crown to base ratio',
 'O4': 'Number of Grooves',
 'O5': 'Root foramen opening shape',
 'O6': 'Root foramen location',
 'O7': 'Peduncle height:width',
 'O8': 'Crown:root angle',
 'O9': 'Base to crown connection location',
 'O10': 'Mound'})
DENTICLE_MORPHOCODES: Mapping[str, frozenset[str]] = MappingProxyType({
    "Z1": frozenset(['Z1.1', 'Z1.2', 'Z1.3', 'Z1.4']),
    "A1": frozenset(['A1.0', 'A1.1', 'A1.2', 'A1.3', 'A1.4', 'A1.5', 'A1.6', 'A1.7', 'A1.8', 'A1.9']),
    "A2": frozenset(['A2.0', 'A2.1', 'A2.2', 'A2.3', 'A2.4', 'A2.5', 'A2.6']),
    "B1": frozenset(['B1.0', 'B1.1', 'B1.2', 'B1.3', 'B1.4']),
    "B2": frozenset(['B2.0', 'B2.1', 'B2.2', 'B2.3', 'B2.4']),
    "B3": frozenset(['B3.0', 'B3.1', 'B3.2']),
    "C1": frozenset(['C1.0', 'C1.1', 'C1.2', 'C1.3', 'C1.4']),
    "C2": frozenset(['C2.0', 'C2.1', 'C2.2', 'C2.3', 'C2.4']),
    "C3": frozenset(['C3.0', 'C3.1', 'C3.2']),
    "D1": frozenset(['D1.0', 'D1.1', 'D1.2', 'D1.3', 'D1.4']),
    "E1": frozenset(['E1.0',
 'E1.1',
 'E1.2',
 'E1.3',
 'E1.4',
 'E1.5',
 'E1.6',
 'E1.7',
 'E1.8',
 'E1.9',
 'E1.10',
 'E1.11']),
    "E2": frozenset(['E2.0', 'E2.1', 'E2.2', 'E2.3']),
    "E3": frozenset(['E3.0', 'E3.1', 'E3.2', 'E3.3', 'E3.4']),
    "E4": frozenset(['E4.0', 'E4.1', 'E4.2', 'E4.3']),
    "F1": frozenset(['F1.0', 'F1.1', 'F1.2', 'F1.3', 'F1.4', 'F1.5', 'F1.6']),
    "G1": frozenset(['G1.0', 'G1.1', 'G1.2', 'G1.3', 'G1.4', 'G1.5', 'G1.6', 'G1.7', 'G1.8']),
    "G2": frozenset(['G2.0', 'G2.1', 'G2.2', 'G2.3', 'G2.4', 'G2.5', 'G2.6', 'G2.7']),
    "G3": frozenset(['G3.0', 'G3.1', 'G3.2', 'G3.3']),
    "H1": frozenset(['H1.0', 'H1.1', 'H1.2', 'H1.3', 'H1.4', 'H1.5', 'H1.6', 'H1.7', 'H1.8']),
    "I1": frozenset(['I1.0', 'I1.1', 'I1.2', 'I1.3', 'I1.4']),
    "I2": frozenset(['I2.0', 'I2.1', 'I2.2', 'I2.3']),
    "I3": frozenset(['I3.0', 'I3.1', 'I3.2', 'I3.3', 'I3.4', 'I3.5', 'I3.6']),
    "J1": frozenset(['J1.0', 'J1.1', 'J1.2', 'J1.3', 'J1.4', 'J1.5']),
    "J2": frozenset(['J2.0', 'J2.1', 'J2.2', 'J2.3', 'J2.4', 'J2.5', 'J2.6']),
    "K1": frozenset(['K1.0',
 'K1.1',
 'K1.2',
 'K1.3',
 'K1.4',
 'K1.5',
 'K1.6',
 'K1.7',
 'K1.8',
 'K1.9',
 'K1.10',
 'K1.11']),
    "K2": frozenset(['K2.0', 'K2.1', 'K2.2', 'K2.3', 'K2.4']),
    "L1": frozenset(['L1.0', 'L1.1', 'L1.2', 'L1.3', 'L1.4', 'L1.5']),
    "L2": frozenset(['L2.0', 'L2.1', 'L2.2', 'L2.3', 'L2.4']),
    "L3": frozenset(['L3.0', 'L3.1', 'L3.2', 'L3.3']),
    "L4": frozenset(['L4.0', 'L4.1', 'L4.2', 'L4.3', 'L4.4', 'L4.5']),
    "M1": frozenset(['M1.0', 'M1.1', 'M1.2', 'M1.3', 'M1.4', 'M1.5', 'M1.6', 'M1.7']),
    "M2": frozenset(['M2.0', 'M2.1', 'M2.2', 'M2.3']),
    "M3": frozenset(['M3.0', 'M3.1', 'M3.2', 'M3.3']),
    "M4": frozenset(['M4.0', 'M4.1', 'M4.2', 'M4.3', 'M4.4', 'M4.5', 'M4.6', 'M4.7']),
    "N1": frozenset(['N1.0', 'N1.1', 'N1.2', 'N1.3', 'N1.4', 'N1.5', 'N1.6', 'N1.7', 'N1.8']),
    "N2": frozenset(['N2.0', 'N2.1', 'N2.2', 'N2.3', 'N2.4', 'N2.5', 'N2.6', 'N2.7']),
    "N3": frozenset(['N3.0', 'N3.1', 'N3.2', 'N3.3']),
    "O1": frozenset(['O1.0',
 'O1.1',
 'O1.2',
 'O1.3',
 'O1.4',
 'O1.5',
 'O1.6',
 'O1.7',
 'O1.8',
 'O1.9',
 'O1.10',
 'O1.11',
 'O1.12']),
    "O2": frozenset(['O2.0', 'O2.1', 'O2.2', 'O2.3', 'O2.4']),
    "O3": frozenset(['O3.0', 'O3.1', 'O3.2', 'O3.3']),
    "O4": frozenset(['O4.0', 'O4.1', 'O4.2', 'O4.3', 'O4.4', 'O4.5', 'O4.6', 'O4.7']),
    "O5": frozenset(['O5.0', 'O5.1', 'O5.2', 'O5.3', 'O5.4', 'O5.5']),
    "O6": frozenset(['O6.0', 'O6.1', 'O6.2', 'O6.3']),
    "O7": frozenset(['O7.0', 'O7.1', 'O7.2', 'O7.3', 'O7.4']),
    "O8": frozenset(['O8.0', 'O8.1', 'O8.2', 'O8.3', 'O8.4']),
    "O9": frozenset(['O9.0', 'O9.1', 'O9.2', 'O9.3']),
    "O10": frozenset(['O10.0', 'O10.1', 'O10.2']),
})
DENTICLE_MORPHOLABELS: Mapping[str, str] = MappingProxyType({'Z1.1': 'Tooth',
 'Z1.2': 'Denticle',
 'Z1.3': 'Other microfossil',
 'Z1.4': 'Excess image/artifact',
 'A1.0': 'Too broken to code',
 'A1.1': 'Spine',
 'A1.2': 'Cruciform',
 'A1.3': 'Circular or oval',
 'A1.4': 'Spade',
 'A1.5': 'Diamond/Rectangle/(Can be asymmetrical/kite-like)',
 'A1.6': 'Elongated Asymmetrical',
 'A1.7': 'Irregular/ other',
 'A1.8': '"Fan-like"',
 'A1.9': 'Triangular or Arrow-like',
 'A2.0': 'Not a Spade/too broken to code',
 'A2.1': 'Rounded Spade',
 'A2.2': 'Squared Spade',
 'A2.3': 'Pointed Spade',
 'A2.4': 'Stretched Spade',
 'A2.5': 'Lobed Spade',
 'A2.6': 'Irregular',
 'B1.0': 'Too broken to code',
 'B1.1': 'Straight (flat)',
 'B1.2': 'Rounded',
 'B1.3': 'Pointed (vertex)',
 'B1.4': 'Denticle lacks directionality/Cannot discern anterior',
 'B2.0': 'Too broken to code',
 'B2.1': 'Smooth',
 'B2.2': 'Scalloped margin texture',
 'B2.3': 'Pointed margin texture',
 'B2.4': 'Anterior is a vertex',
 'B3.0': 'Too broken to code',
 'B3.1': 'Smooth',
 'B3.2': 'Distinct serrated',
 'C1.0': 'Too broken to code',
 'C1.1': 'Straight (flat)',
 'C1.2': 'Rounded',
 'C1.3': 'Pointed (vertex)',
 'C1.4': 'Denticle lacks directionality/Cannot discern posterior',
 'C2.0': 'Too broken to code',
 'C2.1': 'Smooth',
 'C2.2': 'Scalloped margin texture',
 'C2.3': 'Pointed margin texture',
 'C2.4': 'Posterior is a vertex',
 'C3.0': 'Too broken to code',
 'C3.1': 'Smooth',
 'C3.2': 'Distinct serrated',
 'D1.0': 'Too broken to code',
 'D1.1': 'nan',
 'D1.2': 'one',
 'D1.3': 'two',
 'D1.4': 'radial',
 'E1.0': 'Too broken to code',
 'E1.1': 'nan',
 'E1.2': 'one',
 'E1.3': 'two',
 'E1.4': 'three',
 'E1.5': 'four',
 'E1.6': 'five',
 'E1.7': 'six',
 'E1.8': 'seven',
 'E1.9': 'eight',
 'E1.10': 'nine',
 'E1.11': 'ten or more',
 'E2.0': 'No cusps or too broken to code',
 'E2.1': 'Ridges not associated with cusps',
 'E2.2': 'Cusps defined by ridges',
 'E2.3': 'Some cusps defined by ridges/some ridges associated with cusps',
 'E3.0': 'No cusps/one cusp or too broken to code',
 'E3.1': 'Cusps are same length/width/shape',
 'E3.2': 'Central cusp is distinct',
 'E3.3': 'cusps opposite each other are similar, cusps next to each other are distinct',
 'E3.4': 'Irregular',
 'E4.0': 'No cusps or too broken to code',
 'E4.1': '¼ > x',
 'E4.2': '¼ < x < ½',
 'E4.3': '½ < x',
 'F1.0': 'Too broken to code',
 'F1.1': 'Smooth',
 'F1.2': 'Linear (can tell directionality-anterior/posterior, ridges only curve in a '
         'max. 1 way-not wavy)',
 'F1.3': 'Geometric (Central branching pattern)',
 'F1.4': 'Meandering ridges (ridges curve or intersect in more than 1 way/direction)',
 'F1.5': 'Spine',
 'F1.6': 'Branching (can tell directionality but ridges curve or intersect in more '
         'than 1 way)',
 'G1.0': 'Too broken to code',
 'G1.1': 'nan',
 'G1.2': 'one',
 'G1.3': 'two',
 'G1.4': 'three',
 'G1.5': 'four',
 'G1.6': 'five',
 'G1.7': 'six-ten',
 'G1.8': 'eleven or more',
 'G2.0': 'Too broken to code',
 'G2.1': 'nan',
 'G2.2': 'one',
 'G2.3': 'two',
 'G2.4': 'three',
 'G2.5': 'four',
 'G2.6': 'five',
 'G2.7': 'six or more',
 'G3.0': 'no ridges or too broken to code',
 'G3.1': 'no ridge outgrowths',
 'G3.2': 'one ridge outgrowth',
 'G3.3': 'two ridge outgrowths',
 'H1.0': 'Only one Ridge/No Ridges or too broken to code',
 'H1.1': 'Parallel',
 'H1.2': 'Converges from anterior',
 'H1.3': 'Diverges from anterior',
 'H1.4': 'Diverges then converges',
 'H1.5': 'Ridges intesect/branch',
 'H1.6': 'Apex Radial (spine)',
 'H1.7': 'Irregular/other/no discernable anterior/posterior',
 'H1.8': 'Multiple',
 'I1.0': 'No ridges or too broken to code',
 'I1.1': 'No central ridge',
 'I1.2': 'Only one Ridge',
 'I1.3': 'Same as other ridges',
 'I1.4': 'Distinct shape/size from other ridges',
 'I2.0': 'None or too broken to code',
 'I2.1': 'Straight',
 'I2.2': 'Curved',
 'I2.3': 'Meandering',
 'I3.0': 'None or too broken to code',
 'I3.1': 'Parallel',
 'I3.2': 'Triangular widening from anterior',
 'I3.3': 'Triangular thinning from anterior',
 'I3.4': 'Diamond-like',
 'I3.5': 'Creates a Central Trough',
 'I3.6': 'Irregular',
 'J1.0': 'None/only one ridge or too broken to code',
 'J1.1': 'Straight',
 'J1.2': 'Concave Curved',
 'J1.3': 'Convex Curved',
 'J1.4': 'Meandering',
 'J1.5': 'Combination',
 'J2.0': 'None or too broken to code',
 'J2.1': 'Parallel',
 'J2.2': 'Triangular widening from anterior',
 'J2.3': 'Triangular thinning from anterior',
 'J2.4': 'Diamond-like',
 'J2.5': 'Creates Troughs',
 'J2.6': 'Irregular/ Combination',
 'K1.0': 'No Ridges or too broken to code',
 'K1.1': 'Ridges present but no central shape observed',
 'K1.2': 'Circular/oval',
 'K1.3': 'Triangular',
 'K1.4': 'Quadrilateral',
 'K1.5': 'Pentagonal',
 'K1.6': 'Hexagon',
 'K1.7': 'Heptagon',
 'K1.8': 'Mound',
 'K1.9': 'Octagon',
 'K1.10': 'Multiple',
 'K1.11': 'Irregular',
 'K2.0': 'No central shape or too broken to code',
 'K2.1': 'central shape but no plane of symmetry',
 'K2.2': 'one',
 'K2.3': 'two',
 'K2.4': 'radial',
 'L1.0': 'Too broken to code',
 'L1.1': 'No Ridges',
 'L1.2': 'Ridge length=lateral length',
 'L1.3': 'Ridge ends mid crown/ Ridge begins mid crown',
 'L1.4': 'Ridge begins and ends mid crown',
 'L1.5': 'Includes ridges described by a combination of 1,2,3',
 'L2.0': 'No Ridges or too broken to code',
 'L2.1': 'Not Clearly Defined',
 'L2.2': 'Clearly defined on part of the crown but gets shallower and does not extend '
         'to full length of denticle',
 'L2.3': 'Clearly Defined',
 'L2.4': 'Only the central ridge is clearly defined',
 'L3.0': 'None or too broken to code',
 'L3.1': 'Only one ridge',
 'L3.2': 'equal ridge heights',
 'L3.3': 'Variable ridge height',
 'L4.0': 'No ridges or too broken to code',
 'L4.1': 'Ridge profiles or trough are rounded',
 'L4.2': 'Ridge profiles or troughs are triangular',
 'L4.3': 'Ridge profiles or troughs are funnel shapes (rounded with a skinnier point)',
 'L4.4': 'Ridge profiles or troughs are variable or described by another shape',
 'L4.5': 'Ridge profiles or troughs are rectangular',
 'M1.0': 'Too broken to code',
 'M1.1': 'nan',
 'M1.2': 'one',
 'M1.3': 'two',
 'M1.4': 'three',
 'M1.5': 'four',
 'M1.6': 'five or more',
 'M1.7': 'Multiple depressions (>2) but denticle is broken so unable to discern '
         'precise number',
 'M2.0': 'No depression or too broken to code',
 'M2.1': 'Thumbprint (surface layer)',
 'M2.2': 'Open tunnel (partially covered)',
 'M2.3': 'Dimples (depressions surrounded by ridges)',
 'M3.0': 'No depression or too broken to code',
 'M3.1': 'Central depression',
 'M3.2': 'Close to edge depression',
 'M3.3': 'Both central and edge depressions',
 'M4.0': 'none or too broken to code',
 'M4.1': 'circle',
 'M4.2': 'Elongated',
 'M4.3': 'Teardrop (smooth curve)',
 'M4.4': 'Square/quadrilateral',
 'M4.5': 'Pentagon',
 'M4.6': 'Irregular',
 'M4.7': 'Multiple different shapes',
 'N1.0': 'Too broken to code',
 'N1.1': 'No Ridges',
 'N1.2': 'No secondary ridge features',
 'N1.3': 'Micro-reliefs on ridges',
 'N1.4': 'Honeycomb surface texture',
 'N1.5': 'Wavy surface texture',
 'N1.6': 'Honeycomb/wavey combination surface texture',
 'N1.7': 'Vertical protrusion(s) on ridges',
 'N1.8': 'Pockmarks',
 'N2.0': 'None/too broken to code',
 'N2.1': 'Ridges only',
 'N2.2': 'Crown and ridges',
 'N2.3': 'Crown except ridges',
 'N2.4': 'Anterior of crown only',
 'N2.5': 'Middle of crown only',
 'N2.6': 'Posterior of crown only',
 'N2.7': 'Edges of crown only',
 'N3.0': 'None/too broken to code',
 'N3.1': 'Less than 30%',
 'N3.2': 'Between 30% and 70%',
 'N3.3': 'Greater than 70%',
 'O1.0': 'Base not preserved/too broken to code',
 'O1.1': 'Kite shaped',
 'O1.2': 'Kite/cruciform shaped',
 'O1.3': 'Kite/cruciform shaped missing 1/4 of the cross ridges/extensions',
 'O1.4': 'Rhombus shaped',
 'O1.5': 'Rounded rhombus',
 'O1.6': 'Stretched rhombus',
 'O1.7': 'Trapazoid/rhombus hybrid (rhombus like but with a flat anterior edge)',
 'O1.8': 'Oval/oval like',
 'O1.9': 'Circular',
 'O1.10': 'Tree roots (irregular with many radiating ridges)',
 'O1.11': 'Mirrors crown shape',
 'O1.12': 'Base mirrors crown shape and there is no distinct separation between crown '
          'and base (no peduncle)',
 'O2.0': 'Base not preserved/too broken to code',
 'O2.1': 'Equal width and length',
 'O2.2': 'Wider than long',
 'O2.3': 'Longer than wide',
 'O2.4': 'Unequal width and length (no directionality)',
 'O3.0': 'Base not preserved/too broken to code',
 'O3.1': 'Crown and base have the same area',
 'O3.2': 'Crown has a larger area',
 'O3.3': 'Base has a larger area',
 'O4.0': 'Base not preserved/too broken to code',
 'O4.1': 'No grooves, completely rounded/smooth',
 'O4.2': 'One',
 'O4.3': 'Two',
 'O4.4': 'Three',
 'O4.5': 'Four',
 'O4.6': 'Five',
 'O4.7': 'Six (plus)',
 'O5.0': 'Base not preserved/too broken to code',
 'O5.1': 'No root opening',
 'O5.2': 'Rhombus',
 'O5.3': 'Elipse',
 'O5.4': 'Arc',
 'O5.5': 'Mirrors base shape with more rounded edges',
 'O6.0': 'No root opening or base not preserved/too broken to code',
 'O6.1': 'Center of base',
 'O6.2': 'Anterior of base',
 'O6.3': 'Posterior of base',
 'O7.0': 'Base not preserved/too broken to code',
 'O7.1': 'Equal width and height',
 'O7.2': 'Wider than height',
 'O7.3': 'Higher than width',
 'O7.4': 'No Peduncle (sits flat on surface)',
 'O8.0': 'Base not preserved/too broken to code',
 'O8.1': 'Perpendicular (Crown pointing directly up from base, e.g. spine)',
 'O8.2': 'Obtuse (Crown pointing away from base)',
 'O8.3': 'Parallel (Crown directly over Base)',
 'O8.4': 'Acute (Crown pointing towards base)',
 'O9.0': 'Base not preserved/too broken to code',
 'O9.1': 'at anterior of crown',
 'O9.2': 'at center of crown',
 'O9.3': 'at posterior of crown',
 'O10.0': 'Base not preserved/too broken to code',
 'O10.1': 'Not mounded',
 'O10.2': 'Mounded'})


class DenticleMorphotypeIndex(BaseModel):
    """Columnar query row that stores denticle morphocodes, not labels."""

    model_config = ConfigDict(frozen=True)

    roiid: Identifier
    objid: Identifier
    morphotype_revision_id: Identifier
    taxonomy_version: Identifier
    denticle_Z1: str | None = None
    denticle_Z1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_A1: str | None = None
    denticle_A1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_A2: str | None = None
    denticle_A2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_B1: str | None = None
    denticle_B1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_B2: str | None = None
    denticle_B2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_B3: str | None = None
    denticle_B3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_C1: str | None = None
    denticle_C1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_C2: str | None = None
    denticle_C2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_C3: str | None = None
    denticle_C3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_D1: str | None = None
    denticle_D1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_E1: str | None = None
    denticle_E1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_E2: str | None = None
    denticle_E2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_E3: str | None = None
    denticle_E3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_E4: str | None = None
    denticle_E4_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_F1: str | None = None
    denticle_F1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_G1: str | None = None
    denticle_G1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_G2: str | None = None
    denticle_G2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_G3: str | None = None
    denticle_G3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_H1: str | None = None
    denticle_H1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_I1: str | None = None
    denticle_I1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_I2: str | None = None
    denticle_I2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_I3: str | None = None
    denticle_I3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_J1: str | None = None
    denticle_J1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_J2: str | None = None
    denticle_J2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_K1: str | None = None
    denticle_K1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_K2: str | None = None
    denticle_K2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_L1: str | None = None
    denticle_L1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_L2: str | None = None
    denticle_L2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_L3: str | None = None
    denticle_L3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_L4: str | None = None
    denticle_L4_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_M1: str | None = None
    denticle_M1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_M2: str | None = None
    denticle_M2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_M3: str | None = None
    denticle_M3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_M4: str | None = None
    denticle_M4_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_N1: str | None = None
    denticle_N1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_N2: str | None = None
    denticle_N2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_N3: str | None = None
    denticle_N3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O1: str | None = None
    denticle_O1_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O2: str | None = None
    denticle_O2_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O3: str | None = None
    denticle_O3_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O4: str | None = None
    denticle_O4_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O5: str | None = None
    denticle_O5_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O6: str | None = None
    denticle_O6_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O7: str | None = None
    denticle_O7_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O8: str | None = None
    denticle_O8_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O9: str | None = None
    denticle_O9_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_O10: str | None = None
    denticle_O10_conf: float | None = Field(default=None, ge=0, le=1)
    denticle_Type: DenticleType | None = None
    denticle_Type_conf: float | None = Field(default=None, ge=0, le=1)
    full_inference: dict[str, Any] = Field(default_factory=dict)
    embedding: list[float] = Field(default_factory=list)
    embedding_model_id: Identifier | None = None
    embedding_dtype: str | None = None

    @field_validator('denticle_Z1', 'denticle_A1', 'denticle_A2', 'denticle_B1', 'denticle_B2', 'denticle_B3', 'denticle_C1', 'denticle_C2', 'denticle_C3', 'denticle_D1', 'denticle_E1', 'denticle_E2', 'denticle_E3', 'denticle_E4', 'denticle_F1', 'denticle_G1', 'denticle_G2', 'denticle_G3', 'denticle_H1', 'denticle_I1', 'denticle_I2', 'denticle_I3', 'denticle_J1', 'denticle_J2', 'denticle_K1', 'denticle_K2', 'denticle_L1', 'denticle_L2', 'denticle_L3', 'denticle_L4', 'denticle_M1', 'denticle_M2', 'denticle_M3', 'denticle_M4', 'denticle_N1', 'denticle_N2', 'denticle_N3', 'denticle_O1', 'denticle_O2', 'denticle_O3', 'denticle_O4', 'denticle_O5', 'denticle_O6', 'denticle_O7', 'denticle_O8', 'denticle_O9', 'denticle_O10')
    @classmethod
    def validate_morphocode(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return value
        morphotype = info.field_name.removeprefix("denticle_")
        if value not in DENTICLE_MORPHOCODES[morphotype]:
            raise ValueError(f"invalid denticle {morphotype} morphocode: {value!r}")
        return value
