"""Shared helpers for the data build scripts."""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
OUT = ROOT / "out"
USER_AGENT = "foglink-student-project"

RAW.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)


def fetch(url: str, dest: Path, *, sleep_after: float = 0.0, timeout: int = 180,
          method: str = "GET", data: dict | None = None, retries: int = 4) -> Path:
    """Download url to dest once; later runs reuse the cached file."""
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(retries):
        try:
            resp = requests.request(method, url, data=data, timeout=timeout,
                                    headers={"User-Agent": USER_AGENT})
            if resp.status_code == 200 and resp.content:
                tmp = dest.with_suffix(dest.suffix + ".part")
                tmp.write_bytes(resp.content)
                tmp.rename(dest)
                if sleep_after:
                    time.sleep(sleep_after)
                return dest
            last = f"HTTP {resp.status_code}: {resp.text[:200]}"
        except requests.RequestException as exc:  # network hiccup: back off and retry
            last = repr(exc)
        time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"download failed for {url}: {last}")


def write_json(name: str, obj) -> Path:
    path = OUT / name
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def read_json(name: str):
    return json.loads((OUT / name).read_text(encoding="utf-8"))
