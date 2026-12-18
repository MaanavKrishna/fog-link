"""Every method and path the backend serves must have an API Gateway route in infra (a missing DELETE route once
left watches impossible to stop on the deployed stack)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from foglink.api.app import create_app
from foglink.service import Services

STACK = Path(__file__).resolve().parents[2] / "infra" / "lib" / "foglink-stack.ts"


def _infra_routes() -> list[tuple[str, str]]:
    text = STACK.read_text()
    out = []
    for block in re.finditer(r"addRoutes\(\{\s*path:\s*\"([^\"]+)\",\s*methods:\s*\[([^\]]*)\]", text):
        for method in re.findall(r"HttpMethod\.(\w+)", block.group(2)):
            out.append((method, block.group(1)))
    return out


def _matches(route_path: str, served: str) -> bool:
    """API Gateway matching: {proxy+} is greedy, {name} is one segment."""
    pattern = re.escape(route_path)
    pattern = re.sub(r"\\\{\w+\\\+\\\}", ".+", pattern)
    pattern = re.sub(r"\\\{\w+\\\}", "[^/]+", pattern)
    concrete = re.sub(r"\{\w+\}", "x", served)
    return re.fullmatch(pattern, concrete) is not None


def test_every_served_method_is_routed(make_services: Callable[..., Services]) -> None:
    if not STACK.exists():
        pytest.skip("infra folder not present")
    routes = _infra_routes()
    assert ("DELETE", "/api/v2/watch/{watchId}") in routes and ("GET", "/api/{proxy+}") in routes
    s = make_services()
    app = create_app(lambda: s)
    missing = []
    for r in app.routes:
        if not isinstance(r, APIRoute) or not r.path.startswith("/api/"):
            continue
        for method in (r.methods or set()) - {"HEAD", "OPTIONS"}:
            if r.path.startswith("/api/watch") and method == "DELETE":
                continue  # v1 watch: routed only when infra deploys it (watchEnabled), tested in infra
            if not any(m == method and _matches(p, r.path) for m, p in routes):
                missing.append(f"{method} {r.path}")
    assert missing == []
