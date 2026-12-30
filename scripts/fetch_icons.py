"""Download the pinned Fluent UI System Icons / Lucide SVGs into assets/icons (development-time only).

The app never touches the network for icons: run this once, commit the result.
    python scripts/fetch_icons.py
"""

from __future__ import annotations

import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FLUENT_TAG = "1.1.348"
ROOT = Path(__file__).resolve().parents[1] / "assets" / "icons"
FLUENT_RAW = f"https://raw.githubusercontent.com/microsoft/fluentui-system-icons/{FLUENT_TAG}"

# Fluent folder name -> file stem ("Arrow Swap" -> "arrow_swap"). Keep in sync with icon_manager.REGISTRY.
FLUENT = [
    "Home",
    "Arrow Swap",
    "Arrow Upload",
    "Arrow Download",
    "Cloud",
    "Folder",
    "Folder Open",
    "Folder Add",
    "Link",
    "Person",
    "Person Add",
    "History",
    "Settings",
    "Search",
    "Arrow Clockwise",
    "Pause",
    "Play",
    "Dismiss",
    "Arrow Counterclockwise",
    "Checkmark Circle",
    "Warning",
    "Error Circle",
    "Subtract",
    "Maximize",
    "Square Multiple",
    "More Horizontal",
    "Weather Sunny",
    "Weather Moon",
    "Desktop",
    "Add",
    "Checkmark",
    "Delete",
    "Document",
    "Chevron Right",
    "Chevron Down",
    "Info",
    "Laptop",
    "Sign Out",
    "Text Bullet List",
    "Hard Drive",
    "Flash",
    "Navigation",
    "Open",
    "Copy",
    "Clipboard Paste",
    "Arrow Sync",
]
SIZES_REGULAR = (16, 20, 24)
SIZES_FILLED = (20, 24)


def stem(name: str) -> str:
    return name.lower().replace(" ", "_")


def get(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(url, timeout=30) as r:  # noqa: S310 - fixed https GitHub URLs
            return r.read()
    except urllib.error.HTTPError:
        return None


def job(args: tuple[str, str, Path]) -> str | None:
    url, label, dest = args
    data = get(url)
    if data is None:
        return label
    dest.write_bytes(data)
    return None


def main() -> int:
    jobs = []
    for name in FLUENT:
        for variant, sizes in (("regular", SIZES_REGULAR), ("filled", SIZES_FILLED)):
            for s in sizes:
                fname = f"ic_fluent_{stem(name)}_{s}_{variant}.svg"
                url = f"{FLUENT_RAW}/assets/{urllib.parse.quote(name)}/SVG/{fname}"
                jobs.append((url, fname, ROOT / "fluent" / fname))
    (ROOT / "fluent").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        missing = [m for m in pool.map(job, jobs) if m]
    lic = get(f"{FLUENT_RAW}/LICENSE")
    if lic:
        (ROOT / "fluent" / "LICENSE.txt").write_bytes(lic)
    (ROOT / "VERSIONS.txt").write_text(
        f"Fluent UI System Icons {FLUENT_TAG} (MIT) - github.com/microsoft/fluentui-system-icons\n",
        encoding="utf-8",
    )
    print(f"fetched {len(jobs) - len(missing)}/{len(jobs)}")
    for m in missing:
        print("missing:", m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
