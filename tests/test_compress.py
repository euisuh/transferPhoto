import hashlib
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from compress import add_exif, capture_time, compress, exif_date, compress_tree, publish_file, require_heif_ffmpeg


HEIC_FIXTURE = Path(__file__).parent / "fixtures" / "tiled.heic"


class CompressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "originals"
        self.output = self.root / "compressed"
        self.source.mkdir()
        self.photo = self.source / "nested" / "photo.png"
        self.photo.parent.mkdir()
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc2=size=2560x1600", "-frames:v", "1", str(self.photo),
        ], check=True, capture_output=True)

    def test_recursive_compression_preserves_original_and_obeys_dimensions_and_size(self):
        original = hashlib.sha256(self.photo.read_bytes()).digest()
        self.assertEqual(compress_tree(self.source, self.output, edge=1280, max_bytes=40_000), [])
        photo = self.output / "nested" / "photo.png.jpg"
        self.assertLess(photo.stat().st_size, 40_000)
        dimensions = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(photo),
        ]))["streams"][0]
        self.assertLessEqual(max(dimensions.values()), 1280)
        self.assertEqual(original, hashlib.sha256(self.photo.read_bytes()).digest())
        before = photo.read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(compress_tree(self.source, self.output), [Path("nested/photo.png")])
        self.assertEqual(before, photo.read_bytes())

    def test_nested_output_and_invalid_limits_rejected(self):
        with self.assertRaisesRegex(ValueError, "not nested"):
            compress_tree(self.source, self.source / "output")
        with self.assertRaises(ValueError):
            compress_tree(self.source, self.output, max_bytes=10_000_001)

    def test_bad_image_is_reported_without_publishing_partial_output(self):
        self.photo.write_bytes(b"not a photo")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(compress_tree(self.source, self.output), [Path("nested/photo.png")])
        self.assertIn("FAILED", output.getvalue())
        self.assertFalse((self.output / "nested" / "photo.png.jpg").exists())

    def test_inaccessible_photo_is_reported(self):
        with patch.object(Path, "lstat", side_effect=PermissionError("inspection blocked")):
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(compress_tree(self.source, self.output), [Path("nested/photo.png")])
        self.assertIn("inspection blocked", output.getvalue())

    def test_heic_grid_is_assembled_or_rejected_by_older_ffmpeg(self):
        destination = self.output / "tiled.jpg"
        misnamed = self.source / "misnamed.jpg"
        misnamed.write_bytes(HEIC_FIXTURE.read_bytes())
        try:
            require_heif_ffmpeg("ffmpeg")
        except ValueError:
            if os.environ.get("REQUIRE_HEIF_ASSEMBLY") == "1":
                raise
            for source in (HEIC_FIXTURE, misnamed):
                with self.assertRaisesRegex(ValueError, "FFmpeg 8.1"):
                    compress(source, destination)
            self.assertFalse(destination.exists())
            return
        for source in (HEIC_FIXTURE, misnamed):
            destination = self.output / (source.name + ".jpg")
            compress(source, destination)
            dimensions = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(destination),
            ]))["streams"][0]
            self.assertEqual(dimensions, {"width": 1024, "height": 512})
        oversized = self.output / "over-limit.jpg"
        with patch("compress.MAX_PIXELS", 300_000), patch("compress.subprocess.run", wraps=subprocess.run) as calls:
            with self.assertRaisesRegex(ValueError, "grid exceeds pixel limit"):
                compress(misnamed, oversized)
            self.assertEqual(calls.call_count, 1)
            self.assertIn("-nofind_stream_info", calls.call_args.args[0])
        self.assertFalse(oversized.exists())

    def test_compression_retries_through_minimum_edge(self):
        destination = self.output / "small.jpg"

        def encode(command, **kwargs):
            scale = command[command.index("-filter_complex") + 1]
            size = 349 if "min(16,iw)" in scale else 350
            Path(command[-1]).write_bytes(b"x" * size)

        with patch("compress.subprocess.run", side_effect=encode):
            self.assertEqual(compress(self.photo, destination, edge=32768, max_bytes=350), 349)

    def test_nightly_version_uses_libavformat(self):
        for name, version in (("recent", b"62. 12.100"), ("old", b"62. 3.100")):
            with patch("compress.subprocess.check_output",
                       return_value=b"ffmpeg version N-123-test\nlibavformat " + version):
                if name == "recent":
                    require_heif_ffmpeg(name)
                else:
                    with self.assertRaisesRegex(ValueError, "FFmpeg 8.1"):
                        require_heif_ffmpeg(name)

    @unittest.skipIf(os.name == "nt", "Windows uses non-overwriting rename")
    def test_non_windows_copy_fallback_never_overwrites_and_cleans_up(self):
        destination = self.output / "photo.jpg"
        with patch("compress.os.link", side_effect=OSError("hard links unsupported")) as link:
            size = compress(self.photo, destination, edge=128)
            link.assert_called_once()
            self.assertEqual(destination.stat().st_size, size)
            original = destination.read_bytes()
            with self.assertRaises(FileExistsError):
                publish_file(self.photo, destination, allow_copy=True)
            self.assertEqual(destination.read_bytes(), original)
            destination.unlink()
            with patch("compress.shutil.copyfileobj", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    publish_file(self.photo, destination, allow_copy=True)
            self.assertFalse(destination.exists())

    def test_playlist_input_is_rejected_and_timeout_has_no_output(self):
        playlist = self.source / "playlist.jpg"
        playlist.write_text("ffconcat version 1.0\nfile 'nested/photo.png'\n")
        destination = self.output / "photo.jpg"
        with self.assertRaises(subprocess.CalledProcessError):
            compress(playlist, destination)
        with patch("compress.subprocess.run", side_effect=subprocess.TimeoutExpired("ffmpeg", 60)):
            with self.assertRaisesRegex(ValueError, "timed out"):
                compress(self.photo, destination)
        self.assertFalse(destination.exists())

    def test_truncated_jpeg_is_rejected(self):
        intact = self.root / "intact.jpg"
        compress(self.photo, intact, edge=640)
        content = intact.read_bytes()
        truncated = self.source / "truncated.jpg"
        truncated.write_bytes(content[:len(content) // 2])
        with self.assertRaises(subprocess.CalledProcessError):
            compress(truncated, self.output / "truncated.jpg")
        self.assertFalse((self.output / "truncated.jpg").exists())

    def test_scan_error_is_reported_alongside_success(self):
        blocked = self.source / "blocked"
        real_walk = os.walk

        def walk(folder, onerror, **kwargs):
            if kwargs:
                yield from real_walk(folder, onerror=onerror, **kwargs)
                return
            self.assertEqual(folder, self.source.resolve())
            onerror(PermissionError(13, "Permission denied", str(blocked.resolve())))
            yield str(self.photo.parent.resolve()), [], [self.photo.name]

        with patch("compress.os.walk", side_effect=walk), redirect_stdout(io.StringIO()) as report:
            self.assertEqual(compress_tree(self.source, self.output), [Path("blocked")])
        self.assertIn("FAILED blocked", report.getvalue())
        self.assertTrue((self.output / "nested" / "photo.png.jpg").is_file())

    def test_empty_photo_folder_is_not_reported_as_success(self):
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError, "No supported photos"):
            compress_tree(empty, self.output)

    def exif_jpeg(self, path, size, tags):
        """A JPEG with a standard-library-built EXIF block: tags = (orientation, DateTimeOriginal or None)."""
        import struct
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size={size}", "-frames:v", "1", "-update", "1", str(path)], check=True)
        orientation, stamp = tags
        entries = [(0x112, 3, 1, struct.pack(">HH", orientation, 0))]
        data = b""
        if stamp:
            entries.append((0x8769, 4, 1, struct.pack(">I", 8 + 2 + 12 * 2 + 4)))
            data = struct.pack(">H", 1) + struct.pack(">HHII", 0x9003, 2, 20, 8 + 2 + 24 + 4 + 18) \
                + struct.pack(">I", 0) + stamp.encode() + b"\0"
        ifd = struct.pack(">H", len(entries)) + b"".join(struct.pack(">HHI", *e[:3]) + e[3] for e in entries)
        body = b"Exif\0\0MM\0*" + struct.pack(">I", 8) + ifd + struct.pack(">I", 0) + data
        jpeg = path.read_bytes()
        path.write_bytes(jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + jpeg[2:])

    def probe(self, path, entries):
        return json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_frames", "-show_entries", entries, "-of", "json", str(path)]))["frames"][0]

    def test_exif_orientation_is_applied_not_lost_with_the_tag(self):
        photo = self.root / "rotated.jpg"
        self.exif_jpeg(photo, "400x200", (6, None))
        out = self.root / "out.jpg"
        compress(photo, out)
        frame = self.probe(out, "frame=width,height")
        self.assertEqual((frame["width"], frame["height"]), (200, 400))

    def test_heif_irot_rotation_is_applied_to_assembled_grid(self):
        out = self.root / "out.jpg"
        compress(HEIC_FIXTURE.with_name("tiled-irot.heic"), out)
        frame = self.probe(out, "frame=width,height")
        self.assertEqual((frame["width"], frame["height"]), (512, 1024))  # 1024x512 grid, irot=90 degrees

    def test_bad_date_in_first_tiff_header_does_not_hide_a_valid_later_one(self):
        valid = add_exif(b"\xff\xd8\xff\xd9", "2001:02:03 04:05:06")[12:-2]
        junk = add_exif(b"\xff\xd8\xff\xd9", "0000:00:00 00:00:00")[12:-2]
        path = self.root / "two.bin"
        path.write_bytes(b"xx" + junk + b"yy" + valid)
        self.assertEqual(exif_date(path), "2001:02:03 04:05:06")

    def test_jpeg_fill_bytes_before_marker_do_not_hide_exif_date(self):
        jpeg = add_exif(b"\xff\xd8\xff\xd9", "2001:02:03 04:05:06")
        path = self.root / "pad.jpg"
        path.write_bytes(b"\xff\xd8\xff\xff\xff\xfe\0\x02" + jpeg[2:])
        self.assertEqual(exif_date(path), "2001:02:03 04:05:06")

    def test_capture_date_survives_without_gps_and_sets_mtime_and_zip_time(self):
        import time, zipfile
        photo = self.root / "dated.jpg"
        self.exif_jpeg(photo, "320x240", (1, "2019:01:02 03:04:05"))
        out = self.root / "out.jpg"
        compress(photo, out)
        tags = self.probe(out, "frame_tags")["tags"]
        self.assertEqual([v for k, v in tags.items() if k.endswith("DateTimeOriginal")], ["2019:01:02 03:04:05"])
        self.assertNotIn(b"GPS", out.read_bytes())
        self.assertEqual(time.localtime(out.stat().st_mtime)[:6], (2019, 1, 2, 3, 4, 5))
        archive = self.root / "a.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.write(out, "out.jpg")
        with zipfile.ZipFile(archive) as bundle:
            stamp = bundle.infolist()[0].date_time  # ZIP stores 2-second resolution
        self.assertEqual(stamp[:5], (2019, 1, 2, 3, 4))
        self.assertIn(stamp[5], (4, 5))

    def test_heic_capture_date_is_read_from_exif_item(self):
        import time
        dated = HEIC_FIXTURE.with_name("tiled-exif.heic")
        self.assertEqual(time.localtime(capture_time(dated))[:6], (2019, 1, 2, 3, 4, 5))
        self.assertEqual(capture_time(HEIC_FIXTURE), HEIC_FIXTURE.stat().st_mtime)

    def test_pre_1980_date_survives_in_jpeg_and_zip_batch_does_not_crash(self):
        import time, zipfile, importlib.util
        spec = importlib.util.spec_from_file_location("portable", Path(__file__).parent.parent / "transfer_photos.py")
        portable = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(portable)
        photo = self.root / "old.jpg"
        self.exif_jpeg(photo, "320x240", (1, "1975:06:01 12:00:00"))
        out = self.root / "jpeg" / "old.jpg"
        compress(photo, out)
        self.assertEqual(time.localtime(capture_time(out))[:3], (1975, 6, 1))
        [archive] = portable.make_batches([out], self.root)
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(bundle.infolist()[0].date_time[0], 1980)
            extracted = bundle.read("old.jpg")
        self.assertIn(b"1975:06:01 12:00:00", extracted)

    def test_pre_1970_date_is_written_verbatim_on_every_platform(self):
        photo = self.root / "older.jpg"
        self.exif_jpeg(photo, "320x240", (1, "1965:06:01 12:00:00"))
        out = self.root / "jpeg" / "older.jpg"
        compress(photo, out)
        self.assertIn(b"1965:06:01 12:00:00", out.read_bytes())
        self.assertEqual(exif_date(out), "1965:06:01 12:00:00")

    def test_date_found_in_bare_tiff_png_and_webp_exif(self):
        import struct, zlib
        jpeg = self.root / "s.jpg"
        self.exif_jpeg(jpeg, "64x48", (1, "1999:12:31 23:59:58"))
        marked = add_exif(b"\xff\xd8\xff\xd9", "1999:12:31 23:59:58")
        tiff = marked[2 + 2 + 2 + 6:-2]
        self.assertEqual(tiff[:4], b"MM\0*")
        png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(tiff)) + b"eXIf" + tiff + struct.pack(">I", zlib.crc32(b"eXIf" + tiff))
        riff = b"WEBPEXIF" + struct.pack("<I", len(tiff)) + tiff
        for name, blob in (("a.tif", tiff), ("a.png", png), ("a.webp", b"RIFF" + struct.pack("<I", len(riff)) + riff)):
            path = self.root / name
            path.write_bytes(blob)
            self.assertEqual(exif_date(path), "1999:12:31 23:59:58", name)

    def test_malformed_exif_falls_back_to_mtime_without_raising(self):
        good = add_exif(b"\xff\xd8\xff\xd9", "2001:02:03 04:05:06")
        tiff = good[2 + 2 + 2 + 6:-2]
        app1 = lambda body: b"\xff\xd8\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body + b"\xff\xd9"
        cases = {
            "empty": b"",
            "soi only": b"\xff\xd8",
            "zero-length app1": b"\xff\xd8\xff\xe1\0\0\xff\xd9",
            "app1 length past end": b"\xff\xd8\xff\xe1\xff\xff" + b"Exif\0\0",
            "truncated ifd": app1(b"Exif\0\0" + tiff[:12]),
            "entry count 0xFFFF": app1(b"Exif\0\0" + tiff[:8] + b"\xff\xff" + tiff[10:22] + b"\x12\x34" + tiff[24:]),
            "ifd offset past end": app1(b"Exif\0\0" + tiff[:4] + b"\x7f\xff\xff\xff" + tiff[8:]),
            "date offset past end": app1(b"Exif\0\0" + tiff[:-20]),
            "non-ascii date": app1(b"Exif\0\0" + tiff[:-20] + b"\xff\xfe\xfd\xfc" * 5),
            "not a date": app1(b"Exif\0\0" + tiff[:-20] + b"abcd:ef:gh ij:kl:mn\0"),
            "bare header at end": b"junk" + tiff[:4],
        }
        for name, blob in cases.items():
            path = self.root / "bad.bin"
            path.write_bytes(blob)
            os.utime(path, (1_500_000_000, 1_500_000_000))
            with self.subTest(name):
                self.assertIsNone(exif_date(path))
                self.assertEqual(capture_time(path), 1_500_000_000)

    def test_undated_photo_falls_back_to_source_mtime(self):
        import time
        os.utime(self.photo, (1_500_000_000, 1_500_000_000))
        out = self.root / "out.jpg"
        compress(self.photo, out)
        self.assertEqual(int(out.stat().st_mtime), 1_500_000_000)

    def test_small_image_with_tight_budget_needs_few_ffmpeg_runs(self):
        photo = self.root / "small.png"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=500x500", "-frames:v", "1", str(photo)], check=True)
        real = subprocess.run
        runs = []
        def counting(command, **kwargs):
            if command[0] == "ffmpeg":
                runs.append(command)
            return real(command, **kwargs)
        with patch("compress.subprocess.run", side_effect=counting):
            size = compress(photo, self.root / "out.jpg", max_bytes=12_000)
        self.assertLess(size, 12_000)
        self.assertLessEqual(len(runs), 3)

    def test_max_bytes_must_be_positive(self):
        with self.assertRaisesRegex(ValueError, "at least 1"):
            compress(self.photo, self.root / "out.jpg", max_bytes=0)


if __name__ == "__main__":
    unittest.main()
