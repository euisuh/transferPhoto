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

from compress import compress, compress_tree, publish_file, require_heif_ffmpeg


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


if __name__ == "__main__":
    unittest.main()
