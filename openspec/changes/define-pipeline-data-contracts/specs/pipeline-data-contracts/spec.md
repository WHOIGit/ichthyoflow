# Spec Delta

## Purpose

Defines durable identity, storage, and append-only catalogue contracts shared
by the image-ingestion, masking, and morphotype pipeline processes.

## ADDED Requirements

### Requirement: Pipeline identifiers preserve image and object lineage
The system SHALL represent a slide-section identifier (`ssid`), fullframe
identifier (`ffid`), ROI identifier (`roiid`), and physical object identifier
(`objid`). An `ffid` SHALL identify an image version of one slide section, an
`roiid` SHALL identify an ROI within one FFID, and an `objid` SHALL identify
the physical fossil across FFID versions in the same slide section.

#### Scenario: Reimaged slide section retains object identity
- **WHEN** two FFIDs depict the same slide section at different imaging versions
- **THEN** their ROI records MAY have different `roiid` values and SHALL be
  able to reference the same `objid`

### Requirement: ROI chip storage is coordinate-addressed
The system SHALL encode an ROI crop as `roi_coords`, a concatenation of four
zero-padded hexadecimal coordinate values in `x1`, `y1`, `x2`, `y2` order.
Coordinates SHALL use top-left-inclusive and bottom-right-exclusive pixels.
The chip object key SHALL be
`rois/{site}/{ssid}/revisions/{roiid}/{roi_coords}/{roiid}.{roi_coords}.chip.png`.

#### Scenario: Equivalent crop resolves to one object key
- **WHEN** the same FFID and canonical bounding-box coordinates are supplied
- **THEN** the system SHALL derive the same `roi_coords` and chip object key

### Requirement: Canonical object products are stored beside revisions
The system SHALL store canonical object products beneath
`rois/{site}/{ssid}/{objid}/`. The `{objid}` directory SHALL be a direct child
of `rois/{site}/{ssid}/`, alongside `revisions/`; the system SHALL NOT insert
a `database/` path segment.

#### Scenario: Canonical object and revision paths share a slide-section root
- **WHEN** the system writes a canonical product for an object
- **THEN** its key SHALL begin with `rois/{site}/{ssid}/{objid}/`
- **AND** an ROI revision for the same slide section SHALL begin with
  `rois/{site}/{ssid}/revisions/`

### Requirement: Mask products are content-addressed
The system SHALL derive `mask_hash` from the PNG mask bytes using a SHA-256
digest truncated to eight hexadecimal characters. Mask products SHALL be
stored beneath
`revisions/{roiid}/{roi_coords}/masks/{mask_hash}/` and the catalogue SHALL
retain the full SHA-256 checksum for collision detection.

#### Scenario: Distinct masks receive distinct product locations
- **WHEN** two masks have different PNG bytes for the same ROI crop
- **THEN** the system SHALL write their products beneath different
  `mask_hash` directories

### Requirement: Catalogue history is append-only and marked
The system SHALL retain every ROI and mask state as an append-only catalogue
record. `roi_mark` SHALL order ROI state changes for an `roiid` and
`roi_mask_mark` SHALL order accepted mask states for that ROI. Current state
SHALL be derived from the highest applicable mark rather than by overwriting
prior records.

#### Scenario: Class-only human correction reuses a chip
- **WHEN** a human changes an ROI class without changing its bounding box
- **THEN** the system SHALL append a new ROI record with a higher `roi_mark`
  and SHALL reference the existing chip object key

### Requirement: Exceptional multi-object ROIs retain separate identities
The system SHALL support more than one `objid` associated with an ROI when
objects cannot be separated into distinct ROI records. Each mask product and
morphotype record SHALL identify the associated `objid` in the catalogue.

#### Scenario: Two inseparable objects are independently masked
- **WHEN** a human assigns two object identities to one ROI
- **THEN** the system SHALL retain both associations and SHALL link each mask
  product to exactly one of those object identities
