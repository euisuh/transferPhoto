import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent


class TransferReportTests(unittest.TestCase):
    def test_published_calibration_and_report(self):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_receiver.py"), str(work / "site")],
                           check=True, capture_output=True)
            reference = work / "site" / "decimen" / "calibration-v1.zip"
            with zipfile.ZipFile(reference) as bundle:
                self.assertEqual(bundle.getinfo("payload.bin").file_size, 512 * 1024)
                self.assertIsNone(bundle.testzip())
            data = reference.read_bytes()
            received = work / "received.zip"
            received.write_bytes(data)
            command = [sys.executable, str(ROOT / "tools" / "transfer_report.py"), str(reference), str(received),
                       "--phone", "Test phone", "--chrome", "123", "--screen", "60 Hz",
                       "--bytes-per-frame", "1465", "--fps", "24", "--seconds", "20"]
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            report = json.loads(result.stdout)
            self.assertEqual(report["bytes_per_second"], len(data) // 20)
            self.assertEqual(report["sha256"], hashlib.sha256(data).hexdigest())
            received.write_bytes(data[:-1] + b"x")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Received file differs", result.stderr)
