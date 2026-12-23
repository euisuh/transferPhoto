"""Report measured throughput after verifying a received calibration ZIP."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("received", type=Path)
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--phone", required=True)
    parser.add_argument("--chrome", required=True)
    parser.add_argument("--screen", required=True)
    parser.add_argument("--bytes-per-frame", type=int, required=True)
    parser.add_argument("--fps", type=int, required=True)
    parser.add_argument("--codes", type=int, default=1)
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < 1:
        parser.error("--seconds must be finite and at least 1")
    if min(args.bytes_per_frame, args.fps, args.codes) < 1:
        parser.error("Frame settings must be positive")
    try:
        reference = args.original.read_bytes()
        received = args.received.read_bytes()
    except OSError as error:
        parser.error(str(error))
    if not reference or reference != received:
        parser.error("Received file differs from the reference or is empty")
    print(json.dumps({
        "sha256": hashlib.sha256(reference).hexdigest(),
        "bytes": len(reference),
        "seconds": args.seconds,
        "bytes_per_second": int(len(reference) / args.seconds),
        "phone": args.phone,
        "chrome": args.chrome,
        "screen": args.screen,
        "bytes_per_frame": args.bytes_per_frame,
        "fps": args.fps,
        "codes": args.codes,
    }, indent=2))


if __name__ == "__main__":
    main()
