# Spec Delta

## Purpose

Defines versioned tooth and denticle multi-head classification contracts that
preserve taxonomy validity, inference detail, embeddings, and human lineage.

## ADDED Requirements

### Requirement: Tooth and denticle labels are taxonomy-versioned
The system SHALL validate tooth and denticle head values against versioned
taxonomy definitions derived from the approved coding references. The `Type`
head SHALL accept only leaf values from its corresponding taxonomy.

#### Scenario: Invalid Type label is rejected
- **WHEN** a classification contains a Type value that is not a taxonomy leaf
- **THEN** validation SHALL reject the record

### Requirement: Inference stores per-head winners and complete output
The system SHALL store a best label and confidence for every applicable
multi-head output using columns named `{taxon}_{head}` and
`{taxon}_{head}_conf`. It SHALL also retain the complete inference result as
JSON and the pre-classification embedding as an array with model metadata.

#### Scenario: Tooth inference is queryable by head
- **WHEN** a tooth classifier emits a Z1 winner and confidence
- **THEN** the persisted query record SHALL include `tooth_Z1` and
  `tooth_Z1_conf` along with the full inference JSON

### Requirement: Human morphology revisions preserve seed lineage
The system SHALL store human morphology labels using the same head fields as
inference results. A human revision seeded from inference SHALL reference it
through `parent_morphotype_revision_id`; a human revision coded from scratch
SHALL have no parent. Human label confidence fields SHALL be null.

#### Scenario: Human correction can be compared with its preannotation
- **WHEN** a reviewer corrects a seeded inference result
- **THEN** the human record SHALL retain the parent inference revision and
  the changed head values without confidence values

### Requirement: Human morphology revisions outrank inference
The current morphotype of an ROI-object association SHALL be its latest
human revision when one exists, and otherwise its latest inference revision.
An inference revision recorded after a human revision SHALL be retained but
SHALL NOT become current; it becomes current only through a later human
revision seeded from it.

#### Scenario: Re-run morphotype inference does not override a human label
- **WHEN** a tooth has a human morphotype revision and morphotype inference
  later runs on it again
- **THEN** the new inference revision SHALL be retained
- **AND** the human revision SHALL remain current
