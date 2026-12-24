# Changelog

## Unreleased
- Portable sender: unreadable subfolders are reported as failures via `os.walk`; `--recursive`/`--top-level-only` are mutually exclusive; earlier output folders are skipped; case-only name collisions are reported as collisions; `--verify` prints a `RESEND` list of ZIPs.
- Portable sender: photo subfolders no longer skipped silently. The run fails unless `--recursive` or `--top-level-only` is passed.
- Portable sender: `--recursive` flattens names as `2019__IMG_1.jpg`.
- Portable sender: drive-root sources require `--output`; output inside the source is rejected.
- Portable sender: `--ffmpeg` accepts relative paths with a directory.
- Added `SECURITY.md`, `CONTRIBUTING.md` and a measurement issue form.

Earlier releases: see `docs/release-notes.md`.
