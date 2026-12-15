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


# Upstream encodes RandR monitors as ((screen_index << 32) | monitor_atom)
# in X11Display, but X11WindowState::new uses the whole display id as an X
# screen index.  Since monitor_atom is a server-assigned atom id, it is
# almost always larger than the number of screens, which panics during the
# first window creation:
#
#     index out of bounds: the len is 1 but the index is 314
#
# Decode the value instead, and fall back to the main screen when it does
# not name a real screen (e.g. display ids from a future encoding).
SCREEN_INDEX_USE = re.compile(
    r"\.display_id\s*\.map_or\(\s*x_main_screen_index\s*,"
    r"\s*\|did\|\s*u64::from\(did\)\s*as\s*usize\s*\)"
)
SCREEN_INDEX_REPLACEMENT = """.display_id.map_or(x_main_screen_index, |did| {
            // Display ids encode RandR monitors as
            // ((screen_index << 32) | monitor_atom); plain ids are screen
            // indices.  Only use values that actually name a screen.
            let raw = u64::from(did);
            let roots = xcb.setup().roots.len();
            let candidate = if raw < roots as u64 { raw } else { raw >> 32 };
            usize::try_from(candidate)
                .ok()
                .filter(|index| *index < roots)
                .unwrap_or(x_main_screen_index)
        })"""


def fix_x11_screen_index(root: Path) -> int:
    """Decode X11 display ids before using them as X screen indices."""
    changes = 0
    for source in iter_files(root, "*.rs"):
        text = source.read_text(encoding="utf-8")
        if "x_main_screen_index" not in text:
            continue
        new_text, count = SCREEN_INDEX_USE.subn(SCREEN_INDEX_REPLACEMENT, text)
        if count:
            source.write_text(new_text, encoding="utf-8")
            print(f"fixed X11 screen index lookup: {source.relative_to(root)}")
            changes += count

    print(f"fixed {changes} X11 screen index lookup(s)")
    return changes


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    if not (root / "Cargo.toml").is_file():
        print(f"error: no Cargo.toml under {root}", file=sys.stderr)
        return 1

    strip_gstreamer_version_features(root)
    rewrite_transfer_functions(root)
    fix_x11_screen_index(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
