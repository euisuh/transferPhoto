"""Extract the verified upstream Pages site under its versioned public path."""
import argparse
import hashlib
import io
from pathlib import Path
import random
import shutil
import zipfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
args = parser.parse_args()

root = Path(__file__).resolve().parent.parent
vendor = root / "vendor" / "decimen"
archive = vendor / "decimen-v0.5.3-site.zip"
expected = next(line.split()[0] for line in (vendor / "SHA256SUMS.txt").read_text().splitlines()
                if line.split()[-1] == "./" + archive.name)
data = archive.read_bytes()
if hashlib.sha256(data).hexdigest() != expected:
    raise SystemExit("Vendored Decimen site checksum mismatch")

site = args.output / "decimen" / "v0.5.3"
with zipfile.ZipFile(io.BytesIO(data)) as bundle:
    bundle.extractall(site)
for name in ("LICENSE", "NOTICE"):
    shutil.copyfile(vendor / name, site / (name + ".txt"))
shutil.copyfile(root / "docs" / "receiver.html", site.parent / "setup-v0.5.3.html")
with zipfile.ZipFile(site.parent / "decimen-v0.5.3-self-test.zip", "w") as bundle:
    bundle.writestr(zipfile.ZipInfo("expected.txt"), "Decimen v0.5.3 optical transfer succeeded.\n")
with zipfile.ZipFile(site.parent / "calibration-v1.zip", "w") as bundle:
    payload = random.Random(1).getrandbits(8 * 512 * 1024).to_bytes(512 * 1024, "big")
    bundle.writestr(zipfile.ZipInfo("payload.bin"), payload)
