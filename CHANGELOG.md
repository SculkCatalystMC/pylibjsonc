# Changelog

## [Unreleased]

## [1.0.2]

### Added

- Publish a source distribution alongside wheels.
- Build and test every platform wheel from the source distribution.
- Include repository links, language classifiers, and package keywords in metadata.

## [1.0.1]

### Added

- Build and test Windows ARM64 wheels.

### Changed

- Require all eight platform wheels before publishing through GitHub Actions
  with PyPI publish attestations.

## [1.0.0]

### Added

- Parse and serialize JSONC while preserving object order and comments.
- Edit documents through live nodes, including value and object-key comments.
- Provide `load`, `loads`, `dump`, and `dumps` interfaces and Python type hints.
- Support merge patch, deep merge, and comment merging.
- Build CPython 3.12+ stable-ABI wheels for Windows, macOS, and Linux.
