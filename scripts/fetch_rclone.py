"""Download rclone for Windows (official downloads.rclone.org), verify SHA-256, place in assets/rclone.

Run at build time:  python scripts/fetch_rclone.py
The binary is not committed to git. Skipping this step is fine: DriveFlow then looks for rclone in
Settings / PATH and falls back to its built-in uploader.
"""

from __future__ import annotations

import hashlib
import io
import sys
import zipfile
from pathlib import Path

import requests

BASE = "https://downloads.rclone.org"
ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    version = requests.get(f"{BASE}/version.txt", timeout=30).text.strip().split()[-1]  # "rclone v1.xx.y"
    name = f"rclone-{version}-windows-amd64.zip"
    sums = requests.get(f"{BASE}/{version}/SHA256SUMS", timeout=30).text
    expected = next((line.split()[0] for line in sums.splitlines() if line.endswith(name)), None)
    if not expected:
        print(f"No checksum listed for {name}", file=sys.stderr)
        return 1
    data = requests.get(f"{BASE}/{version}/{name}", timeout=300).content
    actual = hashlib.sha256(data).hexdigest()
    if actual.lower() != expected.lower():
        print(f"Checksum mismatch for {name}: {actual} != {expected}", file=sys.stderr)
        return 1
    out = ROOT / "assets" / "rclone"
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        member = next(m for m in z.namelist() if m.endswith("/rclone.exe"))
        (out / "rclone.exe").write_bytes(z.read(member))
    print(f"rclone {version} verified and installed to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
