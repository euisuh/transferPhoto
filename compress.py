#!/usr/bin/env python3
"""Compress a photo tree into a separate tree without modifying originals."""
import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".heif", ".avif"}
MAX_BYTES = 10_000_000
IMAGE_DEMUXERS = "jpeg_pipe,png_pipe,apng,webp_pipe,webp,tiff_pipe,bmp_pipe"
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs",
               b"mif1", b"msf1", b"mif2", b"miaf", b"avif", b"avis"}
MAX_PIXELS = 100_000_000
MAX_EXIF_SCAN = 64 * 1024 * 1024


def is_photo(path):
    return path.suffix.lower() in EXTENSIONS and stat.S_ISREG(path.lstat().st_mode)


@lru_cache(maxsize=4)
def require_heif_ffmpeg(ffmpeg):
    try:
        version = subprocess.check_output([ffmpeg, "-version"], timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Could not check FFmpeg version. HEIC/HEIF requires FFmpeg 8.1 or newer.") from error
    match = re.match(rb"ffmpeg version (?:n)?(\d+)\.(\d+)", version)
    if match:
        if tuple(map(int, match.groups())) >= (8, 1):
            return
    else:
        library = re.search(rb"^libavformat\s+(\d+)\s*\.\s*(\d+)", version, re.MULTILINE)
        if library and tuple(map(int, library.groups())) >= (62, 12):
            return
    raise ValueError("HEIC/HEIF and AVIF require FFmpeg 8.1 or newer to assemble tiled photos.")


def is_heif(source):
    with source.open("rb") as image:
        header = image.read(8)
        if header[4:] != b"ftyp":
            return False
        size = int.from_bytes(header[:4], "big")
        header_size = 8
        if size == 1:
            size = int.from_bytes(image.read(8), "big")
            header_size = 16
        # shortcut: cap ftyp at 64 KiB, revisit if real camera files exceed it.
        if not header_size + 8 <= size <= 65536:
            return False
        brands = image.read(size - header_size)
    return brands[:4] in HEIF_BRANDS or any(
        brands[offset:offset + 4] in HEIF_BRANDS for offset in range(8, len(brands), 4)
    )


def check_heif_grid(source, ffmpeg):
    ffprobe = tool(ffmpeg, "ffprobe")
    try:
        metadata = subprocess.check_output([
            str(ffprobe), "-v", "error", "-nofind_stream_info",
            "-format_whitelist", "mov,heif", "-protocol_whitelist", "file",
            "-show_entries", "stream_group=type:stream_group_component=coded_width,coded_height,width,height",
            "-of", "json", str(source),
        ], stderr=subprocess.PIPE, timeout=10)
        for group in json.loads(metadata).get("stream_groups", []):
            if group["type"] != "Tile Grid":
                continue
            grid, = group["components"]
            dimensions = (grid["coded_width"], grid["coded_height"], grid["width"], grid["height"])
            if min(dimensions) < 1 or max(dimensions[0] * dimensions[1], dimensions[2] * dimensions[3]) > MAX_PIXELS:
                raise ValueError(f"HEIF grid exceeds pixel limit ({MAX_PIXELS:,}) or has invalid dimensions")
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("Could not inspect HEIF grid. Use the ffprobe supplied alongside FFmpeg.") from error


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


def tool(ffmpeg, name):
    executable = shutil.which(ffmpeg)
    if executable is None:
        raise ValueError("FFmpeg was not found")
    return str(Path(executable).resolve().with_name(name + (".exe" if os.name == "nt" else "")))


def tiff_date(tiff):
    """DateTimeOriginal string from a TIFF/EXIF block (ExifIFD tag 0x9003), else None."""
    end = {b"MM": ">", b"II": "<"}[tiff[:2]]
    def ifd(offset, wanted):
        for i in range(struct.unpack_from(end + "H", tiff, offset)[0]):
            tag, kind, count, value = struct.unpack_from(end + "HHII", tiff, offset + 2 + 12 * i)
            if tag == wanted:
                return kind, count, value
    pointer = ifd(struct.unpack_from(end + "I", tiff, 4)[0], 0x8769)
    entry = pointer and ifd(pointer[2], 0x9003)
    if not entry or entry[:2] != (2, 20):
        return None
    return tiff[entry[2]:entry[2] + 19].decode("ascii")


def exif_date(source):
    """EXIF DateTimeOriginal as 'YYYY:MM:DD HH:MM:SS', else None. Never raises on malformed input.

    Parsed in Python (no FFmpeg decode, so the demuxer allowlist and pixel limit are untouched).
    JPEG: APP1 segment. Everything else (HEIF, PNG eXIf, WebP EXIF, TIFF): any TIFF header, with or
    without the optional Exif prefix; tiff_date accepts only a well-formed DateTimeOriginal entry.
    """
    try:
        with source.open("rb") as image:
            data = image.read(MAX_EXIF_SCAN)
        if data[:2] == b"\xff\xd8":
            i = 2
            while data[i] == 0xff:
                while data[i + 1] == 0xff:  # legal 0xFF fill bytes before a marker
                    i += 1
                if data[i + 1] == 0xda:
                    return None
                length = struct.unpack_from(">H", data, i + 2)[0]
                if data[i + 1] == 0xe1 and data[i + 4:i + 10] == b"Exif\0\0":
                    candidates = [data[i + 10:i + 2 + length]]
                    break
                i += 2 + length
            else:
                return None
        else:
            headers = re.finditer(rb"MM\0\*|II\*\0", data)
            candidates = (data[m.start():] for _, m in zip(range(16), headers))
        for tiff in candidates:
            try:
                tag = tiff_date(tiff)
                if tag:
                    time.strptime(tag, "%Y:%m:%d %H:%M:%S")  # reject non-dates
                    return tag
            except (ValueError, KeyError, IndexError, struct.error):
                continue
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        pass
    return None


def to_epoch(stamp, fallback):
    """Local-time epoch for an EXIF date string, or fallback (Windows mktime fails before 1970)."""
    try:
        return time.mktime(time.strptime(stamp, "%Y:%m:%d %H:%M:%S"))
    except (TypeError, ValueError, OverflowError, OSError):
        return fallback


def capture_time(source):
    """EXIF DateTimeOriginal as epoch seconds, else the file's mtime."""
    return to_epoch(exif_date(source), source.stat().st_mtime)


def add_exif(jpeg, stamp):
    """Insert an EXIF block holding only Orientation=1 and DateTimeOriginal (no GPS or camera data)."""
    stamp = stamp.encode() + b"\0"
    tiff = (b"MM\0*" + struct.pack(">I", 8)
            + struct.pack(">H", 2) + struct.pack(">HHIHH", 0x112, 3, 1, 1, 0)
            + struct.pack(">HHII", 0x8769, 4, 1, 38) + struct.pack(">I", 0)
            + struct.pack(">H", 1) + struct.pack(">HHII", 0x9003, 2, 20, 56) + struct.pack(">I", 0)
            + stamp)
    body = b"Exif\0\0" + tiff
    if jpeg[:2] != b"\xff\xd8" or len(stamp) != 20:
        return jpeg
    return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + jpeg[2:]


def jpeg_size(data):
    """(width, height) from the first SOF marker."""
    i = 2
    while i + 9 < len(data):
        marker = data[i + 1]
        if data[i] == 0xff and 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
            return struct.unpack(">HH", data[i + 5:i + 9])[::-1]
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    raise ValueError("No JPEG dimensions found")


def compress(source, destination, edge=2048, quality=3, max_bytes=MAX_BYTES, ffmpeg="ffmpeg"):
    if max_bytes < 1:
        raise ValueError("max_bytes must be at least 1")
    source = source.resolve()
    heif = is_heif(source)
    if heif:
        require_heif_ffmpeg(ffmpeg)
        check_heif_grid(source, ffmpeg)
    stamp = exif_date(source)
    mtime = source.stat().st_mtime
    when = to_epoch(stamp, mtime)
    stamp = stamp or time.strftime("%Y:%m:%d %H:%M:%S", time.localtime(mtime))
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Output already exists: {destination}")
    with source.open("rb") as image:
        # FFmpeg can prefer the sequence demuxer for otherwise valid JPEGs.
        input_format = ["-f", "jpeg_pipe"] if image.read(2) == b"\xff\xd8" else []
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        candidate = Path(temporary) / "photo.jpg"
        while True:
            scale = f"scale=w='min({edge},iw)':h='min({edge},ih)':force_original_aspect_ratio=decrease"
            try:
                subprocess.run([
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror", "-y",
                    "-format_whitelist", "mov,heif" if heif else IMAGE_DEMUXERS, "-protocol_whitelist", "file",
                    "-max_pixels", str(MAX_PIXELS), "-err_detect", "explode", *input_format, "-i", str(source),
                    "-frames:v", "1",
                    # FFmpeg feeds assembled HEIF grids from an internal complex filtergraph.
                    "-filter_complex", scale, "-map_metadata", "-1",
                    "-c:v", "mjpeg", "-q:v", str(quality),
                    "-pix_fmt", "yuvj420p", "-update", "1", str(candidate),
                ], check=True, capture_output=True, timeout=60)
            except subprocess.TimeoutExpired as error:
                raise ValueError("FFmpeg timed out after 60 seconds") from error
            data = candidate.read_bytes()
            # Dates only: the capture time keeps phone galleries in order; GPS stays stripped.
            stamped = add_exif(data, stamp)
            if len(stamped) < max_bytes:
                candidate.write_bytes(stamped)
                os.utime(candidate, (when, when))
                publish_file(candidate, destination, allow_copy=True)
                return destination.stat().st_size
            if edge <= 16:
                break
            # Output size scales with area: jump to the edge that should fit, 5% margin.
            try:
                edge = min(edge - 1, int(max(jpeg_size(data)) * (max_bytes / len(data)) ** 0.5 * 0.95))
            except ValueError:
                edge = int(edge * 0.8)
            edge = max(16, edge)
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
