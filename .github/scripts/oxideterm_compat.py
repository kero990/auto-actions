#!/usr/bin/env python3
"""Adapt upstream OxideTerm to build against GStreamer 1.14 on Debian 10.

The repository must not ship artifacts that require a glibc newer than 2.28,
so the build stays on buster (GStreamer 1.14).  Current upstream enables
gstreamer-video's ``v1_18`` feature, which requires GStreamer >= 1.18.

The edits are deliberately name-based instead of line-based so that upstream
formatting/moves do not break them:

* every GStreamer dependency drops its ``v1_XX`` feature flags;
* every use of a transfer-function enum variant added in GStreamer 1.18 is
  rewritten to the equivalent ``__Unknown(<numeric value>)``, which works on
  both 1.14 and newer releases.

Both operations are idempotent.  When upstream already targets 1.14 (or drops
the affected code), the script simply makes no changes.

Usage: oxideterm_compat.py [upstream-source-dir]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Features such as v1_16, v1_18, v1_20, v1_20_4 gate APIs by GStreamer version.
VERSION_FEATURE = re.compile(r"^v1_\d+(?:_\d+)?$")
FEATURES_ARRAY = re.compile(r"(features\s*=\s*\[)([^\]]*)(\])")

# Numeric values are ABI-stable in GstVideoTransferFunction (GStreamer 1.18):
#   13 = BT2020_10, 14 = SMPTE2084, 15 = ARIB_STD_B67, 16 = BT601.
TRANSFER_FUNCTIONS = {
    "Bt202010": 13,
    "Smpte2084": 14,
    "AribStdB67": 15,
    "Bt601": 16,
}
TRANSFER_FUNCTION_USE = re.compile(
    r"VideoTransferFunction::(Bt202010|Smpte2084|AribStdB67|Bt601)\b"
)

SKIP_DIRS = {".git", "target"}


def iter_files(root: Path, name: str):
    for path in root.rglob(name):
        if SKIP_DIRS.intersection(path.parts):
            continue
        yield path


def strip_gstreamer_version_features(root: Path) -> int:
    """Remove v1_XX entries from every features array on a gstreamer line."""
    changes = 0

    def clean(match: re.Match[str]) -> str:
        nonlocal changes
        raw = match.group(2)
        items = [item.strip() for item in raw.split(",") if item.strip()]
        kept = []
        for item in items:
            value = item.strip().strip("\"'")
            if VERSION_FEATURE.match(value):
                changes += 1
                continue
            kept.append(item)
        return f"{match.group(1)}{', '.join(kept)}{match.group(3)}"

    for manifest in iter_files(root, "Cargo.toml"):
        text = manifest.read_text(encoding="utf-8")
        lines = text.splitlines(keepends=True)
        updated = [
            FEATURES_ARRAY.sub(clean, line) if "gstreamer" in line.lower() else line
            for line in lines
        ]
        new_text = "".join(updated)
        if new_text != text:
            manifest.write_text(new_text, encoding="utf-8")
            print(f"updated dependency features: {manifest.relative_to(root)}")

    print(f"removed {changes} GStreamer version feature flag(s)")
    return changes


def rewrite_transfer_functions(root: Path) -> int:
    """Replace GStreamer 1.18 enum variants with version-independent values."""
    changes = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal changes
        changes += 1
        return f"VideoTransferFunction::__Unknown({TRANSFER_FUNCTIONS[match.group(1)]})"

    for source in iter_files(root, "*.rs"):
        text = source.read_text(encoding="utf-8")
        new_text = TRANSFER_FUNCTION_USE.sub(replace, text)
        if new_text != text:
            source.write_text(new_text, encoding="utf-8")
            print(f"rewrote transfer functions: {source.relative_to(root)}")

    print(f"rewrote {changes} GStreamer 1.18 transfer-function use(s)")
    return changes


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    if not (root / "Cargo.toml").is_file():
        print(f"error: no Cargo.toml under {root}", file=sys.stderr)
        return 1

    strip_gstreamer_version_features(root)
    rewrite_transfer_functions(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
