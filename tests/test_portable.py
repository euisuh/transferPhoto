import hashlib
from html.parser import HTMLParser
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("portable_sender", ROOT / "transfer_photos.py")
portable = importlib.util.module_from_spec(spec)
spec.loader.exec_module(portable)


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "src"  # outputs go beside it, never inside
        self.root.mkdir()

    def test_only_one_script_with_isolated_standard_python_prepares_verified_zip(self):
        script = self.root / "transfer_photos.py"
        shutil.copyfile(ROOT / "transfer_photos.py", script)
        source = self.root / "photos with spaces"
        source.mkdir()
        photo = source / "여행 photo.png"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc2=size=640x480", "-frames:v", "1", str(photo)], check=True, capture_output=True)
        original = photo.read_bytes()
        # Nested photos must not silently enter this flat-folder transfer.
        nested = source / "nested"
        nested.mkdir()
        shutil.copyfile(photo, nested / "do-not-send.png")
        output = self.root / "prepared"
        result = subprocess.run([sys.executable, "-I", "-S", str(script), str(source),
                                 "--output", str(output), "--no-open", "--top-level-only", "--batch-mib", "1",
                                 "--bytes-per-second", "30000", "--batch-seconds", "30"], cwd=self.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("QR Photo Transfer " + portable.VERSION, result.stdout)
        self.assertIn("SKIPPED 1 subfolder(s) (not scanned): nested", (output / "TRANSFER-STEPS.txt").read_text())
        self.assertEqual(photo.read_bytes(), original)
        archives = list(output.glob("*.zip"))
        self.assertEqual(len(archives), 1)
        self.assertLessEqual(archives[0].stat().st_size, portable.BATCH_BYTES)
        self.assertLessEqual(archives[0].stat().st_size, 900_000)
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), ["여행 photo.png.jpg"])
            self.assertEqual(archive.read(archive.namelist()[0]), (output / "jpeg" / "여행 photo.png.jpg").read_bytes())
            self.assertLess(len(archive.read(archive.namelist()[0])), 10_000_000)
        self.assertEqual(hashlib.sha256((output / "sender.html").read_bytes()).hexdigest(), portable.SENDER_SHA256)
        self.assertTrue((output / "LICENSE.decimen").is_file())
        self.assertTrue((output / "NOTICE.decimen").is_file())
        self.assertIn("https://euisuh.github.io/transferPhoto/decimen/v0.5.3/receive/", (output / "TRANSFER-STEPS.txt").read_text())
        result = subprocess.run([sys.executable, "-I", "-S", str(script), str(source),
                                 "--output", str(output), "--no-open"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(photo.read_bytes(), original)

    def test_version_requires_no_input(self):
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "transfer_photos.py"), "--version"],
                                check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), portable.VERSION)

    @unittest.skipIf(os.name == "nt", "Windows uses non-overwriting rename")
    def test_zip_can_publish_without_hard_links(self):
        photo = self.root / "photo.jpg"
        photo.write_bytes(b"photo")
        with patch.object(portable.os, "link", side_effect=PermissionError) as link:
            [archive] = portable.make_batches([photo], self.root)
        link.assert_called_once()
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(bundle.read(photo.name), b"photo")

    def test_overlong_filename_fails_fast_and_manifest_lists_hashes(self):
        # Keep the filename within Linux's 255-byte limit while its ZIP headers exceed the batch limit.
        long_name = self.root / (("여" * 80) + ".jpg")
        good = self.root / "good.jpg"
        long_name.touch()
        good.touch()
        output = self.root.parent / "output"
        calls = []

        def compress(source, destination, edge, quality, max_bytes, ffmpeg):
            calls.append(source.name)
            destination.parent.mkdir(exist_ok=True)
            return destination.write_bytes(b"jpeg")

        with patch.object(portable, "compress", compress), patch.object(portable, "MIB", 550):
            _, archives, failures = portable.prepare(self.root, output, batch_mib=1)
        self.assertEqual(calls, ["good.jpg"])
        self.assertIn("filename too long for batch limit", failures[0])
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest[0]["photos"], {"good.jpg.jpg": hashlib.sha256(b"jpeg").hexdigest()})
        self.assertEqual((manifest[0]["batch"], manifest[0]["of"], manifest[0]["zip"]), (1, 1, archives[0].name))
        self.assertEqual(manifest[0]["sources"]["good.jpg.jpg"]["sha256"], hashlib.sha256(b"").hexdigest())
        self.assertEqual(manifest[0]["settings"]["edge"], 2048)

    def test_verify_reports_missing_and_mismatched_extracted_files(self):
        folder = self.root / "extracted"
        folder.mkdir()
        (folder / "a.jpg").write_bytes(b"a")
        (folder / "b.jpg").write_bytes(b"changed")
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps([{"batch": 1, "of": 1, "zip": "photos-001.zip", "photos": {
            name: hashlib.sha256(data).hexdigest() for name, data in
            (("a.jpg", b"a"), ("b.jpg", b"b"), ("c.jpg", b"c"))}}]))
        self.assertEqual(portable.verify(folder, manifest), (1, ["c.jpg"], ["b.jpg"]))
        script = ROOT / "transfer_photos.py"
        result = subprocess.run([sys.executable, "-I", "-S", str(script), "--verify", str(folder),
                                 "--manifest", str(manifest)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING c.jpg", result.stdout)
        self.assertIn("MISMATCH b.jpg", result.stdout)
        (folder / "b.jpg").write_bytes(b"b")
        (folder / "c.jpg").write_bytes(b"c")
        self.assertEqual(portable.verify(folder, manifest), (3, [], []))

    def test_verify_accepts_any_matching_duplicate_and_rejects_empty_manifest(self):
        folder = self.root / "dups"
        (folder / "old").mkdir(parents=True)
        (folder / "new").mkdir()
        (folder / "old" / "a.jpg").write_bytes(b"stale")
        (folder / "new" / "a.jpg").write_bytes(b"a")
        manifest = self.root / "m.json"
        manifest.write_text(json.dumps([{"batch": 1, "of": 1, "zip": "z", "photos": {
            "a.jpg": hashlib.sha256(b"a").hexdigest()}}]))
        self.assertEqual(portable.verify(folder, manifest), (1, [], []))
        manifest.write_text(json.dumps([{"batch": 1, "of": 1, "zip": "z", "photos": {}}]))
        with self.assertRaisesRegex(ValueError, "no photos"):
            portable.verify(folder, manifest)

    def test_batches_split_at_actual_size_including_unicode_zip_headers(self):
        photos = []
        for name in ("one.jpg", "여행.jpg", "three.jpg"):
            photo = self.root / name
            photo.write_bytes(b"x" * 1000)
            photos.append(photo)
        output = self.root / "batches"
        output.mkdir()
        archives = portable.make_batches(photos, output, limit=2208)
        self.assertEqual(len(archives), 2)
        self.assertEqual(archives[0].stat().st_size, 2208)
        recovered = []
        for archive in archives:
            self.assertLessEqual(archive.stat().st_size, 2208)
            with zipfile.ZipFile(archive) as bundle:
                recovered.extend(bundle.namelist())
                self.assertIsNone(bundle.testzip())
        self.assertEqual(recovered, [photo.name for photo in photos])
        with self.assertRaisesRegex(ValueError, "exceeds batch limit"):
            portable.make_batches(photos, output, limit=1000)

    def test_missing_ffmpeg_fails_before_creating_output(self):
        photo = self.root / "photo.jpg"
        photo.write_bytes(b"placeholder")
        output = self.root.parent / "output"
        with self.assertRaisesRegex(ValueError, "FFmpeg not found"):
            portable.prepare(self.root, output, ffmpeg="ffmpeg-does-not-exist-for-test")
        self.assertFalse(output.exists())

    def test_old_ffmpeg_refuses_heif_before_creating_output(self):
        shutil.copyfile(ROOT / "tests" / "fixtures" / "tiled.heic", self.root / "misnamed.jpg")
        output = self.root.parent / "output"
        with patch.object(portable, "find_ffmpeg", return_value="test-old-ffmpeg"), \
             patch.object(portable.subprocess, "check_output", return_value=b"ffmpeg version 7.1.3-static\n"):
            with self.assertRaisesRegex(ValueError, "FFmpeg 8.1"):
                portable.prepare(self.root, output)
        self.assertFalse(output.exists())

    def test_old_ffmpeg_still_processes_other_photos_in_mixed_folder(self):
        shutil.copyfile(ROOT / "tests" / "fixtures" / "tiled.heic", self.root / "misnamed.jpg")
        photo = self.root / "good.heic"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64",
                        "-frames:v", "1", "-f", "image2", "-c:v", "mjpeg", str(photo)],
                       check=True, capture_output=True)
        with patch.object(portable, "require_heif_ffmpeg", side_effect=ValueError("Requires FFmpeg 8.1")):
            _, archives, failures = portable.prepare(self.root, self.root.parent / "output")
        self.assertEqual(failures, ["misnamed.jpg: Requires FFmpeg 8.1"])
        with zipfile.ZipFile(archives[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["good.heic.jpg"])

    def test_inaccessible_photo_is_reported_alongside_saved_zip(self):
        blocked = self.root.resolve() / "blocked.jpg"
        blocked.touch()
        (self.root / "good.jpg").touch()
        original_lstat = Path.lstat

        def lstat(path):
            if path == blocked:
                raise PermissionError("inspection blocked")
            return original_lstat(path)

        def compress(source, destination, *args):
            destination.parent.mkdir()
            return destination.write_bytes(b"jpeg")

        output = self.root.parent / "output"
        with patch.object(Path, "lstat", lstat), patch.object(portable, "compress", compress):
            _, archives, failures = portable.prepare(self.root, output)
        self.assertEqual(len(archives), 1)
        self.assertEqual(failures, ["blocked.jpg: inspection blocked"])
        self.assertEqual((output / "errors.txt").read_text(), failures[0])

    def test_measured_rate_controls_zip_sizes_and_estimates(self):
        for name in ("a.jpg", "b.jpg"):
            (self.root / name).touch()
        output = self.root.parent / "output"

        def compress(source, destination, edge, quality, max_bytes, ffmpeg):
            self.assertLess(max_bytes, 1024)
            destination.parent.mkdir(exist_ok=True)
            return destination.write_bytes(b"x" * 600)

        with patch.object(portable, "compress", compress):
            _, archives, failures = portable.prepare(self.root, output, batch_seconds=2, bytes_per_second=512)
        self.assertEqual(failures, [])
        self.assertEqual(len(archives), 2)
        self.assertTrue(all(archive.stat().st_size <= 1024 for archive in archives))
        steps = (output / "TRANSFER-STEPS.txt").read_text()
        self.assertIn("estimates at 512 bytes/sec", steps)
        self.assertEqual(steps.count("(~2 s)"), 2)

    def test_invalid_time_budget_fails_before_creating_output(self):
        output = self.root.parent / "output"
        with self.assertRaisesRegex(ValueError, "requires positive seconds"):
            portable.prepare(self.root, output, batch_seconds=2)
        with self.assertRaisesRegex(ValueError, "at least 1024 bytes"):
            portable.prepare(self.root, output, batch_seconds=2, bytes_per_second=5)
        self.assertFalse(output.exists())

    def test_sender_has_no_external_script_or_stylesheet_assets(self):
        external = []
        class Assets(HTMLParser):
            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if tag == "script" and values.get("src"):
                    external.append(values["src"])
                if tag == "link" and values.get("rel") == "stylesheet":
                    external.append(values.get("href"))
        portable.unpack_sender(self.root)
        Assets().feed((self.root / "sender.html").read_text(encoding="utf-8"))
        self.assertEqual(external, [])

    def test_relative_path_entries_are_ignored(self):
        executable = self.root / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        executable.touch()
        executable.chmod(0o755)
        with patch.dict(os.environ, {"PATH": os.pathsep.join(["", ".", "relative"])}):
            self.assertIsNone(portable.find_ffmpeg("ffmpeg"))
            self.assertEqual(portable.find_ffmpeg(str(executable)), str(executable.resolve()))
        with patch.dict(os.environ, {"PATH": str(self.root)}):
            self.assertEqual(portable.find_ffmpeg("ffmpeg"), str(executable.resolve()))

    def fake_compress(self, source, destination, edge, quality, max_bytes, ffmpeg):
        destination.parent.mkdir(exist_ok=True)
        return destination.write_bytes(b"jpeg")

    def test_subfolder_photos_fail_unless_recursive_or_top_level_only(self):
        (self.root / "loose.jpg").touch()
        (self.root / "2019").mkdir()
        (self.root / "2019" / "IMG_1.jpg").touch()
        (self.root / "empty").mkdir()
        with patch.object(portable, "compress", self.fake_compress):
            with self.assertRaisesRegex(ValueError, "Subfolders contain photos.*2019"):
                portable.prepare(self.root, self.root.parent / "o1")
            self.assertFalse((self.root.parent / "o1").exists())
            _, archives, _ = portable.prepare(self.root, self.root.parent / "o2", top_level_only=True)
            _, recursive, _ = portable.prepare(self.root, self.root.parent / "o3", recursive=True)
        with zipfile.ZipFile(archives[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["loose.jpg.jpg"])
        with zipfile.ZipFile(recursive[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["2019__IMG_1.jpg.jpg", "loose.jpg.jpg"])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs POSIX permissions as non-root")
    def test_unreadable_subfolder_is_reported_in_both_modes(self):
        (self.root / "a.jpg").touch()
        locked = self.root / "locked"
        locked.mkdir()
        (locked / "b.jpg").touch()
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        for index, options in enumerate(({}, {"recursive": True}, {"top_level_only": True})):
            with patch.object(portable, "compress", self.fake_compress):
                _, archives, failures = portable.prepare(self.root, self.root.parent / ("s%d" % index), **options)
            self.assertEqual([failure.split(":")[0] for failure in failures], ["locked"], options)
            with zipfile.ZipFile(archives[0]) as bundle:
                self.assertEqual(bundle.namelist(), ["a.jpg.jpg"])

    def test_scope_flags_are_mutually_exclusive(self):
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "transfer_photos.py"), str(self.root),
                                 "--recursive", "--top-level-only"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("not allowed with", result.stderr)

    def test_earlier_output_folder_is_skipped_and_listed(self):
        (self.root / "loose.jpg").touch()
        old = self.root / "qr-photos-old"
        (old / "jpeg").mkdir(parents=True)
        (old / "jpeg" / "x.jpg.jpg").touch()
        (old / "manifest.json").write_text("[]")
        (old / "sender.html").write_text("")
        with patch.object(portable, "compress", self.fake_compress):
            for index, options in enumerate(({}, {"recursive": True})):
                output = self.root.parent / ("e%d" % index)
                _, archives, failures = portable.prepare(self.root, output, **options)
                self.assertEqual(failures, [])
                with zipfile.ZipFile(archives[0]) as bundle:
                    self.assertEqual(bundle.namelist(), ["loose.jpg.jpg"])
                self.assertIn("SKIPPED 1 earlier output folder(s): qr-photos-old", (output / "TRANSFER-STEPS.txt").read_text())

    def test_earlier_output_without_manifest_is_skipped_after_interrupted_run(self):
        (self.root / "x.jpg").touch()
        parent = self.root.parent
        def interrupt(*args):
            raise KeyboardInterrupt
        with patch.object(portable, "compress", interrupt), self.assertRaises(KeyboardInterrupt):
            portable.prepare(self.root, parent / "partial")
        self.assertFalse((parent / "partial" / "manifest.json").exists())
        shutil.move(str(parent / "partial"), str(self.root / "qr-photos-old"))  # user later scans the parent folder
        with patch.object(portable, "compress", self.fake_compress):
            _, archives, failures = portable.prepare(self.root, parent / "out", recursive=True)
        self.assertEqual(failures, [])
        with zipfile.ZipFile(archives[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["x.jpg.jpg"])
        self.assertIn("SKIPPED 1 earlier output folder(s): qr-photos-old", (parent / "out" / "TRANSFER-STEPS.txt").read_text())

    def test_symlinked_photo_and_folder_are_reported_not_dropped(self):
        other = self.root.parent / "other"
        other.mkdir()
        (other / "b.jpg").touch()
        (self.root / "x.jpg").touch()
        try:
            os.symlink(other / "b.jpg", self.root / "l.jpg")
            os.symlink(other, self.root / "linked", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not permitted")
        with patch.object(portable, "compress", self.fake_compress):
            _, archives, failures = portable.prepare(self.root, self.root.parent / "o", recursive=True)
        self.assertEqual(sorted(f.split(":")[0] for f in failures), ["l.jpg", "linked"])
        with zipfile.ZipFile(archives[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["x.jpg.jpg"])

    def test_verify_ignores_jpeg_folder_inside_the_output_folder(self):
        output = self.root / "out"
        (output / "jpeg").mkdir(parents=True)
        (output / "jpeg" / "a.jpg").write_bytes(b"a")
        (output / "manifest.json").write_text(json.dumps([{"batch": 1, "of": 1, "zip": "z", "photos": {
            "a.jpg": hashlib.sha256(b"a").hexdigest()}}]))
        self.assertEqual(portable.verify(output), (0, ["a.jpg"], []))

    def test_since_manifest_sends_only_new_or_changed_photos(self):
        (self.root / "a.jpg").write_bytes(b"1")
        (self.root / "b.jpg").write_bytes(b"2")
        def compress(source, destination, *args):
            destination.parent.mkdir(exist_ok=True)
            return destination.write_bytes(source.read_bytes())
        with patch.object(portable, "compress", compress):
            _, first, _ = portable.prepare(self.root, self.root.parent / "r1")
            self.assertEqual(portable.prepare(self.root, self.root.parent / "r2", since=[self.root.parent / "r1" / "manifest.json"]),
                             (None, [], []))
            self.assertFalse((self.root.parent / "r2").exists())  # nothing new: no output folder left behind
            (self.root / "b.jpg").write_bytes(b"changed")
            (self.root / "c.jpg").write_bytes(b"3")
            _, second, _ = portable.prepare(self.root, self.root.parent / "r3", since=[self.root.parent / "r1" / "manifest.json"])
        with zipfile.ZipFile(second[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["b.jpg.jpg", "c.jpg.jpg"])
        self.assertIn("UNCHANGED 1", (self.root.parent / "r3" / "TRANSFER-STEPS.txt").read_text())

    def test_since_skips_unchanged_sources_before_compress_and_ignores_mtime_and_batch_size(self):
        (self.root / "a.jpg").write_bytes(b"1")
        calls = []
        def compress(source, destination, *args):
            calls.append(source.name)
            destination.parent.mkdir(exist_ok=True)
            return destination.write_bytes(source.read_bytes())
        first_manifest = self.root.parent / "r1" / "manifest.json"
        with patch.object(portable, "compress", compress):
            portable.prepare(self.root, self.root.parent / "r1")
            os.utime(self.root / "a.jpg", ns=(1_000_000_000, 1_000_000_000))  # copied folder: same bytes, new mtime
            self.assertEqual(portable.prepare(self.root, self.root.parent / "r2", batch_mib=1, since=[first_manifest])[0], None)
            self.assertEqual(calls, ["a.jpg"])  # compress ran only for the first run
            portable.prepare(self.root, self.root.parent / "r3", edge=1024, since=[first_manifest])  # settings changed
        self.assertEqual(calls, ["a.jpg", "a.jpg"])

    def test_since_mixed_unchanged_and_failed_reports_both_and_exits_nonzero(self):
        (self.root / "a.jpg").write_bytes(b"1")
        def compress(source, destination, *args):
            destination.parent.mkdir(exist_ok=True)
            return destination.write_bytes(source.read_bytes())
        with patch.object(portable, "compress", compress):
            portable.prepare(self.root, self.root.parent / "r1")
            (self.root / "bad.jpg").write_bytes(b"x")
            (self.root / "bad.jpg").chmod(0)
            self.addCleanup((self.root / "bad.jpg").chmod, 0o600)
            if os.access(self.root / "bad.jpg", os.R_OK):
                self.skipTest("cannot make an unreadable file")
            with self.assertRaisesRegex(ValueError, "Nothing new: 1 unchanged, 1 failed"):
                portable.prepare(self.root, self.root.parent / "r2", since=[self.root.parent / "r1" / "manifest.json"])

    def test_since_cli_with_nothing_new_exits_zero(self):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240",
                        "-frames:v", "1", str(self.root / "p.png")], check=True, capture_output=True)
        run = lambda out, *extra: subprocess.run([sys.executable, "-I", "-S", str(ROOT / "transfer_photos.py"), str(self.root),
                                                  "--output", str(self.root.parent / out), "--no-open", *extra],
                                                 capture_output=True, text=True)
        self.assertEqual(run("r1").returncode, 0)
        second = run("r2", "--since", str(self.root.parent / "r1" / "manifest.json"))
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("Nothing new: 1 unchanged, 0 failed", second.stdout)
        self.assertFalse((self.root.parent / "r2").exists())

    def test_real_ffmpeg_second_run_marks_photo_unchanged(self):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240",
                        "-frames:v", "1", str(self.root / "p.png")], check=True, capture_output=True)
        portable.prepare(self.root, self.root.parent / "r1")
        self.assertIsNone(portable.prepare(self.root, self.root.parent / "r2",
                                           since=[self.root.parent / "r1" / "manifest.json"])[0])

    def test_verify_rejects_missing_folder_instead_of_listing_everything_missing(self):
        manifest = self.root / "m.json"
        manifest.write_text(json.dumps([{"batch": 1, "of": 1, "zip": "z", "photos": {"a.jpg": "0"}}]))
        with self.assertRaisesRegex(ValueError, "Folder does not exist"):
            portable.verify(self.root / "typo", manifest)
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "transfer_photos.py"), "--verify",
                                 str(self.root / "typo"), "--manifest", str(manifest)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("RESEND", result.stdout)

    def test_is_link_detects_mount_point_reparse_tag_without_path_is_junction(self):
        class Info:
            st_reparse_tag = portable.MOUNT_POINT_TAG
        with patch.object(portable.os, "name", "nt"), patch.object(portable.os, "lstat", return_value=Info()), \
                patch.object(Path, "is_symlink", return_value=False):
            self.assertTrue(portable.is_link(self.root))
            Info.st_reparse_tag = 0
            self.assertFalse(portable.is_link(self.root))

    @unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
    def test_junction_folder_is_reported_not_followed(self):
        (self.root / "x.jpg").touch()
        loop = self.root / "loop"
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(loop), str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with patch.object(portable, "compress", self.fake_compress):
            _, archives, failures = portable.prepare(self.root, self.root.parent / "o", recursive=True)
        self.assertEqual([f.split(":")[0] for f in failures], ["loop"])
        with zipfile.ZipFile(archives[0]) as bundle:
            self.assertEqual(bundle.namelist(), ["x.jpg.jpg"])

    def test_case_only_flattened_name_collision_is_reported_clearly(self):
        (self.root / "A").mkdir()
        (self.root / "A" / "x.jpg").touch()
        (self.root / "a__x.jpg").touch()
        with patch.object(portable, "compress", self.fake_compress):
            _, archives, failures = portable.prepare(self.root, self.root.parent / "c1", recursive=True)
        self.assertEqual(len(failures), 1)
        self.assertIn("name collides with", failures[0])
        self.assertEqual(len(archives), 1)

    def test_verify_cli_lists_zips_to_resend(self):
        folder = self.root / "extracted"
        folder.mkdir()
        (folder / "a.jpg").write_bytes(b"a")
        manifest = self.root / "manifest.json"
        digest = lambda data: hashlib.sha256(data).hexdigest()
        manifest.write_text(json.dumps([
            {"batch": 1, "of": 3, "zip": "photos-001.zip", "photos": {"a.jpg": digest(b"a")}},
            {"batch": 2, "of": 3, "zip": "photos-002.zip", "photos": {"b.jpg": digest(b"b")}},
            {"batch": 3, "of": 3, "zip": "photos-003.zip", "photos": {"c.jpg": digest(b"c")}}]))
        (folder / "c.jpg").write_bytes(b"bad")
        result = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "transfer_photos.py"), "--verify", str(folder),
                                 "--manifest", str(manifest)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("RESEND photos-002.zip, photos-003.zip", result.stdout)

    def test_nested_only_folder_is_not_silently_empty_and_names_must_not_collide(self):
        (self.root / "a").mkdir()
        (self.root / "a" / "b.jpg").touch()
        with self.assertRaisesRegex(ValueError, "Subfolders contain photos"):
            portable.prepare(self.root, self.root.parent / "o4")
        (self.root / "a__b.jpg").touch()
        with patch.object(portable, "compress", self.fake_compress):
            _, archives, failures = portable.prepare(self.root, self.root.parent / "o5", recursive=True)
        self.assertEqual(len(failures), 1)
        self.assertIn("name collides", failures[0])

    def test_drive_root_and_output_inside_source_are_rejected(self):
        anchor = Path(self.root.anchor)
        with self.assertRaisesRegex(ValueError, "drive root"):
            portable.prepare(anchor, None)
        (self.root / "photo.jpg").touch()
        with self.assertRaisesRegex(ValueError, "inside it"):
            portable.prepare(self.root, self.root / "out")

    def test_relative_ffmpeg_path_with_directory_resolves_from_cwd(self):
        folder = self.root / "bin"
        folder.mkdir()
        executable = folder / "ffmpeg"
        executable.touch()
        executable.chmod(0o755)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        self.assertEqual(portable.find_ffmpeg(os.path.join("bin", "ffmpeg")), str(executable.resolve()))

    def test_inaccessible_default_output_explains_output_flag(self):
        (self.root / "photo.jpg").touch()
        with patch.object(portable.tempfile, "mkdtemp", side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, "Pass --output"):
                portable.prepare(self.root)

    def test_interrupted_zip_is_never_published_and_can_be_retried(self):
        photo = self.root / "photo.jpg"
        photo.write_bytes(b"photo")
        output = self.root / "batches"
        output.mkdir()
        with patch.object(zipfile.ZipFile, "write", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                portable.make_batches([photo], output)
        self.assertEqual(list(output.iterdir()), [])
        [archive] = portable.make_batches([photo], output)
        with self.assertRaises(FileExistsError):
            portable.make_batches([photo], output)
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(bundle.read("photo.jpg"), b"photo")


if __name__ == "__main__":
    unittest.main()
