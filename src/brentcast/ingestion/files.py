"""Manual downloads (Baker Hughes rig count, EIA STEO editions, OPEC MOMR, ...).

Download the file in your browser, then register it. Registration copies it, unchanged, to
data/raw/manual/<key>_<timestamp>.<ext> with a .meta.json (source URL, sha256, dates).
Identical files are not stored twice. Raw third-party files stay out of Git (see .gitignore).
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from brentcast.paths import RAW

MANUAL = RAW / "manual"


def register_file(key: str, path: str | Path, url: str, note: str = "") -> tuple[Path, bool]:
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(src)
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    MANUAL.mkdir(parents=True, exist_ok=True)
    for meta_file in MANUAL.glob(f"{key}_*.meta.json"):
        if json.loads(meta_file.read_text()).get("sha256") == digest:
            return meta_file.with_name(meta_file.name.replace(".meta.json", src.suffix)), False
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = MANUAL / f"{key}_{ts}{src.suffix}"
    shutil.copy2(src, dest)
    dest.with_suffix(".meta.json").write_text(json.dumps({
        "key": key, "original_name": src.name, "url": url, "note": note,
        "registered_at_utc": ts, "bytes": src.stat().st_size, "sha256": digest}, indent=2))
    return dest, True
