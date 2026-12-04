# Spec Delta

## Purpose

Defines how workers obtain verified local copies of model files stored under
`s3://paleofishes/models/`. Models are single files; directory
exports are not supported.

## ADDED Requirements

### Requirement: Model files are read through a local cache
Workers SHALL read model files through amplify-storage-utils' `CachingStore`,
with ichthyoflow's S3 store as the main store and a local filesystem store as
the cache. ichthyoflow's S3 store SHALL implement amplify's `ObjectStore`
interface for this. The local cache SHALL live under `ICHTHYOFLOW_CACHE_DIR`
and mirror the bucket's key layout: an object at key `K` in
`s3://paleofishes/` is cached at `ICHTHYOFLOW_CACHE_DIR/K`.

#### Scenario: Cache location
- **WHEN** `ICHTHYOFLOW_CACHE_DIR` is `/cache` and a run uses `s3://paleofishes/models/sam2.1_hiera_large.pt`
- **THEN** the cached copy SHALL be `/cache/models/sam2.1_hiera_large.pt`

#### Scenario: Second run uses the cached file
- **WHEN** two runs on one worker use the same model file
- **THEN** only the first SHALL download it from S3

### Requirement: Cached files are verified by SHA-256
A cached file SHALL be used only if its SHA-256 matches the model reference.
A mismatched file SHALL be discarded and downloaded again.

#### Scenario: A corrupted cache entry is replaced
- **WHEN** a cached model file's SHA-256 does not match its model reference
- **THEN** the cache SHALL download it again and the run SHALL use the
  verified copy

### Requirement: Cache writes are atomic
The cache SHALL write a downloaded file to a temporary name in the cache
directory and rename it into place only after its SHA-256 is verified, so a
crash or a concurrent download never leaves a partial file at the final path.

#### Scenario: Two processes fetch the same model
- **WHEN** two worker processes download the same uncached model at once
- **THEN** each SHALL either find the complete verified file or write its own
  temporary file and rename it, and neither SHALL read a partial file

### Requirement: The cache returns file paths
The cache SHALL return a local file path for a model reference, so model
loaders that need a path (such as `build_sam2` or ultralytics) do not hold
the file in memory as bytes.

#### Scenario: Loading SAM2 from the cache
- **WHEN** a segmentation run loads its checkpoint
- **THEN** it SHALL pass the cache's local path to the model loader
