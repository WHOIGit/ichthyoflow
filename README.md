# Ichthyoflow pipeline

Pipeline contracts and Prefect workflows for cataloguing ichthyolith ROIs,
masks, features and morphotypes from microscope fullframes.

![Pipeline overview](design/diagrams/overview.drawio.png)

Start with the design overview: [`design/OVERVIEW.md`](design/OVERVIEW.md).
It links to:

- [`design/FLOWS.md`](design/FLOWS.md): process diagrams and the Prefect task contracts
- [`design/SCHEMAS.md`](design/SCHEMAS.md): class diagrams of the Pydantic schemas
- [`design/ROI-DB.md`](design/ROI-DB.md): catalogue tables ([diagram](design/diagrams/roi-db.png))
- [`design/S3-STRUCTURE.md`](design/S3-STRUCTURE.md): object-store layout

Authoritative requirements live in
[`openspec/changes/define-pipeline-data-contracts/`](openspec/changes/define-pipeline-data-contracts/).

The Prefect functions have not been implemented yet; the schemas in
`src/ichthyoflow/schemas/` define the intended task boundaries.
