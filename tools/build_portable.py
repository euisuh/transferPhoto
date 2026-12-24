"""Build the standard-library-only transfer_photos.py from vendored release assets."""
import argparse
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--version", default="dev", help="Version to embed in generated scripts")
args = parser.parse_args()

root = Path(__file__).resolve().parent.parent
vendor = root / "vendor" / "decimen"
sender = (vendor / "decimen-v0.5.3-sender.html").read_bytes()
checksums = (vendor / "SHA256SUMS.txt").read_text(encoding="utf-8")
expected = next(line.split()[0] for line in checksums.splitlines()
                if line.split()[-1].endswith("decimen-v0.5.3-sender.html"))
if hashlib.sha256(sender).hexdigest() != expected:
    raise ValueError("Vendored Decimen sender checksum mismatch")
assets = {"sender.html": sender.decode("utf-8"),
          "LICENSE.decimen": (vendor / "LICENSE").read_text(encoding="utf-8"),
          "NOTICE.decimen": (vendor / "NOTICE").read_text(encoding="utf-8"),
          "DECIMEN_SOURCE.txt": "Decimen v0.5.3, unmodified standalone sender\n"
          "https://github.com/bashalarmistalt/decimen-optical-transfer/tree/v0.5.3\n"
          "https://github.com/bashalarmistalt/decimen-optical-transfer/releases/tag/v0.5.3\n"
          "SHA-256: " + expected + "\n"}
encoded = base64.b85encode(zlib.compress(json.dumps(assets, ensure_ascii=False).encode("utf-8"), 9)).decode("ascii")
source = (root / "compress.py").read_text(encoding="utf-8")
lines = source.splitlines()
parts = ["\n".join(lines[(getattr(node, "decorator_list", []) or [node])[0].lineno - 1:node.end_lineno])
         for node in ast.parse(source).body
         if (isinstance(node, ast.FunctionDef) and node.name in {"compress", "publish_file", "is_photo", "is_heif", "require_heif_ffmpeg", "check_heif_grid", "tool", "capture_time", "exif_date", "to_epoch", "tiff_date", "add_exif", "jpeg_size"}) or
         (isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in {"EXTENSIONS", "MAX_BYTES", "MAX_PIXELS", "MAX_EXIF_SCAN", "IMAGE_DEMUXERS", "HEIF_BRANDS"}
                                              for target in node.targets))]
template = (root / "portable_sender.py.in").read_text(encoding="utf-8")
script = template.replace("# @COMPRESSOR@", "\n\n".join(parts)).replace('"@ASSETS@"', repr(encoded))
script = script.replace('"@VERSION@"', repr(args.version))
compile(script, "transfer_photos.py", "exec")
for name in ("transfer_photos.py", "transfer_photos.txt"):
    (root / name).write_bytes(script.encode("utf-8"))
print("Built transfer_photos.py: %s bytes" % format(len(script.encode("utf-8")), ","))
