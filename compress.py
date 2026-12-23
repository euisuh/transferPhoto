#!/usr/bin/env python3
"""Compress a photo tree into a separate tree without modifying originals."""
import argparse
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".heif", ".avif"}
MAX_BYTES = 10_000_000
IMAGE_DEMUXERS = "jpeg_pipe,png_pipe,apng,webp_pipe,webp,tiff_pipe,bmp_pipe,mov,heif"
HEIF_EXTENSIONS = {".heic", ".heif"}


def is_photo(path):
    return path.suffix.lower() in EXTENSIONS and stat.S_ISREG(path.lstat().st_mode)


@lru_cache(maxsize=4)
def require_heif_ffmpeg(ffmpeg):
    try:
        version = subprocess.check_output([ffmpeg, "-version"], timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Could not check FFmpeg version. HEIC/HEIF requires FFmpeg 8.1 or newer.") from error
    match = re.match(rb"ffmpeg version (?:n)?(\d+)\.(\d+)", version)
    if not match or tuple(map(int, match.groups())) < (8, 1):
        raise ValueError("HEIC/HEIF requires FFmpeg 8.1 or newer to assemble tiled photos.")


def publish_file(candidate, destination, allow_copy=False):
    if os.name == "nt":
        # Same-volume Windows rename works on FAT/exFAT and refuses replacement.
        candidate.rename(destination)
        return
    try:
        os.link(candidate, destination)
    except FileExistsError:
        raise
    except OSError:
        if not allow_copy:
            raise
        with candidate.open("rb") as source:
            target = destination.open("xb")
            try:
                with target:
                    shutil.copyfileobj(source, target)
            except BaseException:
                destination.unlink()
                raise


def compress(source, destination, edge=2048, quality=3, max_bytes=MAX_BYTES, ffmpeg="ffmpeg"):
    heif = source.suffix.lower() in HEIF_EXTENSIONS
    if heif:
        require_heif_ffmpeg(ffmpeg)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Output already exists: {destination}")
    source = source.resolve()
    with source.open("rb") as image:
        # FFmpeg can prefer the sequence demuxer for otherwise valid JPEGs.
        input_format = ["-f", "jpeg_pipe"] if image.read(2) == b"\xff\xd8" else []
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        candidate = Path(temporary) / "photo.jpg"
        for _ in range(20):
            scale = f"scale=w='min({edge},iw)':h='min({edge},ih)':force_original_aspect_ratio=decrease"
            try:
                subprocess.run([
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror", "-y",
                    "-format_whitelist", IMAGE_DEMUXERS, "-protocol_whitelist", "file",
                    "-max_pixels", "100000000", "-err_detect", "explode", *input_format, "-i", str(source),
                    "-frames:v", "1",
                    # FFmpeg feeds assembled HEIF grids from an internal complex filtergraph.
                    "-filter_complex" if heif else "-vf", scale, "-map_metadata", "-1",
                    "-c:v", "mjpeg", "-q:v", str(quality),
                    "-pix_fmt", "yuvj420p", "-update", "1", str(candidate),
                ], check=True, capture_output=True, timeout=60)
            except subprocess.TimeoutExpired as error:
                raise ValueError("FFmpeg timed out after 60 seconds") from error
            if candidate.stat().st_size < max_bytes:
                publish_file(candidate, destination, allow_copy=True)
                return destination.stat().st_size
            edge = max(16, int(edge * 0.8))
        raise ValueError(f"Cannot compress below {max_bytes} bytes: {source}")


def compress_tree(source, output, edge=2048, quality=3, max_bytes=MAX_BYTES):
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.is_dir():
        raise ValueError("Input must be a folder")
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("Input and output folders must be separate, not nested")
    if not 16 <= edge <= 32768 or not 1 <= quality <= 31 or not 1024 <= max_bytes <= MAX_BYTES:
        raise ValueError("Use edge 16–32768, quality 1–31, max-bytes 1024–10000000")
    failures, count = [], 0
    def scan_error(error):
        relative = Path(error.filename).relative_to(source)
        failures.append(relative)
        print(f"FAILED {relative}: {error}")

    photos = (Path(folder) / name
              for folder, _, names in os.walk(source, onerror=scan_error)
              for name in names)
    for photo in sorted(photos):
        relative = photo.relative_to(source)
        destination = output / relative.parent / (relative.name + ".jpg")
        try:
            if not is_photo(photo):
                continue
            size = compress(photo, destination, edge, quality, max_bytes)
            count += 1
            print(f"{relative}: {photo.stat().st_size:,} -> {size:,} bytes")
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            detail = error.stderr.decode(errors="replace") if isinstance(error, subprocess.CalledProcessError) else str(error)
            failures.append(relative)
            print(f"FAILED {relative}: {detail}")
    print(f"{count} compressed; {len(failures)} failed")
    if not count and not failures:
        raise ValueError("No supported photos found in input folder")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--edge", type=int, default=2048, help="Maximum long edge; never upscale")
    parser.add_argument("--quality", type=int, default=3, help="FFmpeg JPEG quality: 1 best, 31 lowest")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="Strict upper bound")
    args = parser.parse_args()
    try:
        failures = compress_tree(args.source, args.output, args.edge, args.quality, args.max_bytes)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
