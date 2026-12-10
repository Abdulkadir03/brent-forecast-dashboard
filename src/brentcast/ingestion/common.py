"""Shared ingestion helpers: HTTP session with retries, raw-file writing, metadata, shape checks.

Design rules (from the requirements doc):
- timestamped raw files + retrieval metadata sidecar
- idempotent: identical content is not written twice
- fail loudly if a series changes shape
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from brentcast.paths import RAW

load_dotenv()


class SchemaError(RuntimeError):
    """Raised when a source returns data that does not look like what we expect."""


def get_key(name: str) -> str:
    key = os.getenv(name)
    if not key:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and add your key.")
    return key


def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=4, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


def content_hash(df: pd.DataFrame) -> str:
    return hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()


def latest_raw(source: str, series_id: str) -> Path | None:
    folder = RAW / source
    files = sorted(folder.glob(f"{series_id}_*.csv")) if folder.exists() else []
    return files[-1] if files else None


def save_raw(source: str, series_id: str, df: pd.DataFrame, url: str,
             extra_meta: dict | None = None) -> tuple[Path, bool]:
    """Write df as a timestamped CSV plus .meta.json. Returns (path, written).

    If the newest existing file for this series has identical content, nothing is written.
    `url` must NOT contain the API key.
    """
    folder = RAW / source
    folder.mkdir(parents=True, exist_ok=True)
    digest = content_hash(df)

    prev = latest_raw(source, series_id)
    if prev is not None:
        meta_path = prev.with_suffix(".meta.json")
        if meta_path.exists() and json.loads(meta_path.read_text()).get("sha256") == digest:
            return prev, False

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"{series_id}_{ts}.csv"
    df.to_csv(path, index=False)
    meta = {
        "source": source,
        "series_id": series_id,
        "retrieved_at_utc": ts,
        "url": url,
        "rows": int(len(df)),
        "first_date": str(df["date"].min().date()) if len(df) else None,
        "last_date": str(df["date"].max().date()) if len(df) else None,
        "sha256": digest,
        **(extra_meta or {}),
    }
    path.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    return path, True


def check_shape(df: pd.DataFrame, series_id: str, min_rows: int = 10) -> None:
    """Loud failure on unexpected structure."""
    if list(df.columns) != ["date", "value"]:
        raise SchemaError(f"{series_id}: expected columns ['date','value'], got {list(df.columns)}")
    if len(df) < min_rows:
        raise SchemaError(f"{series_id}: only {len(df)} rows returned")
    if not pd.api.types.is_datetime64_any_dtype(df["date"]):
        raise SchemaError(f"{series_id}: 'date' is not datetime")
    if not pd.api.types.is_numeric_dtype(df["value"]):
        raise SchemaError(f"{series_id}: 'value' is not numeric")
