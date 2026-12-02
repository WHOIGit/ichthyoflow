"""Rendering rules for staged ROI products.

RENDERER_VERSION is the single definition of the staging renderer version.
Increment it whenever *any* staged product is rendered differently, so new
renders land under a new ``roi_staging/v{n}/`` prefix and never share a key
with products made by the old rules.
"""

RENDERER_VERSION = 1
