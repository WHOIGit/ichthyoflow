# Tasks

## 1. Shared data and storage contracts

- [x] 1.1 Create the `schemas/` package and shared catalogue models for `szid`, `ffid`, `roiid`, `objid`, S3 references, provenance, ROI actions, and marked append-only records; verify validation accepts canonical IDs and rejects malformed IDs.
- [ ] 1.2 Implement the canonical `roi_coords` encoder/decoder using fixed-width hexadecimal `x1`, `y1`, `x2`, `y2` coordinates; verify round trips at image bounds and produces the agreed 16-character value.
- [ ] 1.3 Implement fullframe, ROI-chip, hash-addressed mask, canonical-object, and special-object S3-key builders; verify generated keys match the agreed storage structure.
- [ ] 1.4 Implement ROI-to-object association records, including the exceptional multi-object ROI case; verify a normal association and two independently linked objects can be persisted without overwriting history.

## 2. Process schema modules

- [ ] 2.1 Add ingestion schemas for fullframe input, canonical products, detection candidates, ROI revisions, human ROI imports, and deletion actions; verify class-only edits reuse a chip reference and bbox edits require a new coordinate key.
- [ ] 2.2 Add mask and feature schemas for mask revisions, full mask checksums, mask-product references, feature dictionaries, and parent lineage; verify an eight-character S3 hash is checked against the full hash before reuse.
- [x] 2.3 Generate versioned tooth and denticle taxonomy modules from the coding references, including leaf-only Type values; verify every source label validates and an invalid Type label fails validation.
- [ ] 2.4 Add morphotype schemas and columnar index schemas for per-head labels/confidences, full inference JSON, embedding arrays, and human parent lineage; verify human records have null confidences and preserve their seed revision.

## 3. Catalogue and Improv integration

- [ ] 3.1 Implement append-only catalogue writers and readers for ROI state, mask state, object associations, and canonical-object selections; verify current state resolves from the highest applicable mark without mutating prior rows.
- [ ] 3.2 Register Improv image, provenance, and index tables for pipeline products and query projections; verify a round trip preserves full provenance payloads and indexed fields.
- [ ] 3.3 Implement full-checksum collision detection for abbreviated mask-hash S3 paths; verify a conflicting eight-character prefix cannot silently overwrite a different mask.

## 4. Prefect automated flows

- [ ] 4.1 Implement the ingestion flow and tasks for canonical fullframe products, detection, inference-revision persistence, ROI chip materialization, and downstream references; verify a retry returns durable references rather than image arrays.
- [ ] 4.2 Implement the mask/features flow and tasks for immutable mask-product persistence, mask-revision creation, and feature provenance writes; verify unchanged artifacts can be referenced by later mask marks.
- [ ] 4.3 Implement the morphotype flow and class routing for tooth and denticle models; verify each inference persists head winners, full output, and an embedding before optional review dispatch.
- [ ] 4.4 Record Prefect flow and task execution identifiers as provenance only; verify rerunning an identical scientific input does not alter S3 identity rules.

## 5. Label Studio review flows

- [ ] 5.1 Implement asynchronous ROI review-task creation and export import; verify accepted, corrected, created, deleted, and multi-object outcomes append the appropriate ROI history.
- [ ] 5.2 Implement asynchronous mask review-task creation and export import; verify a human-corrected mask appends a parent-linked revision and a new mask mark.
- [ ] 5.3 Implement asynchronous morphotype review-task creation and export import; verify the human result links to its inference seed and stores no confidence values.

## 6. Integration validation and documentation

- [ ] 6.1 Add end-to-end tests covering inference, human bbox correction, class-only correction, deletion, reimaging with shared object identity, and the exceptional multi-object ROI case; verify S3 keys and catalogue histories match the contracts.
- [ ] 6.2 Update the detailed pipeline Mermaid diagrams and `Pipeline/S3-structure.md` to match the implemented contracts; verify the documented paths and flow boundaries agree with generated schema examples.
- [ ] 6.3 Run the project test suite, schema validation tests, and `openspec validate define-pipeline-data-contracts --strict`; verify all checks pass.
