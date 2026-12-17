import json
from pathlib import Path

import pytest

OUT = Path(__file__).resolve().parent.parent / "out"
RAW = Path(__file__).resolve().parent.parent / "raw"


def load(name):
    return json.loads((OUT / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def airports():
    return load("airports.json")


@pytest.fixture(scope="session")
def sources():
    return load("sources.json")


@pytest.fixture(scope="session")
def schedule():
    return load("schedule.json")
