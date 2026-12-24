# Changelog

## Unreleased
- Portable sender: photo subfolders no longer skipped silently. The run fails unless `--recursive` or `--top-level-only` is passed.
- Portable sender: `--recursive` flattens names as `2019__IMG_1.jpg`.
- Portable sender: drive-root sources require `--output`; output inside the source is rejected.
- Portable sender: `--ffmpeg` accepts relative paths with a directory.
- Added `SECURITY.md`, `CONTRIBUTING.md` and a measurement issue form.

Earlier releases: see `docs/release-notes.md`.
