"""Local entry point: `uv run foglink` serves the API on http://localhost:8787."""

from __future__ import annotations

import os

import uvicorn

from foglink.api.app import create_app

app = create_app()


def run() -> None:
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8787")))
