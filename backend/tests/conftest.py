from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from foglink.adapters.adsbfi import AdsbFi
from foglink.adapters.aerodatabox import AeroDataBox
from foglink.adapters.aviationweather import AviationWeather
from foglink.adapters.http import RecordedTransport, make_client
from foglink.adapters.railradar import RailRadar
from foglink.data import DataSet
from foglink.engine.contract import Leg
from foglink.service import Services
from foglink.store.local import SqliteStore

HERE = Path(__file__).parent
RECORDED = HERE / "recorded"
# The recorded weather was fetched at about this time.
RECORDED_AT = datetime(2026, 12, 17, 12, 45, tzinfo=UTC)


@pytest.fixture
def dataset() -> DataSet:
    # An empty data dir forces every file to the stand-ins, so tests never depend on data/out.
    return DataSet(HERE / "no-such-dir", HERE / "data")


@pytest.fixture
def store() -> SqliteStore:
    return SqliteStore(":memory:")


@pytest.fixture
def transport() -> RecordedTransport:
    return RecordedTransport(RECORDED)


@pytest.fixture
def make_services(dataset: DataSet, store: SqliteStore, transport: RecordedTransport) -> Callable[..., Services]:
    def build(now: datetime = RECORDED_AT, train_key: str | None = None, flight_key: str | None = None) -> Services:
        client = make_client(transport)
        return Services(
            data=dataset,
            store=store,
            weather=AviationWeather(client, store),
            trains=RailRadar(client, store, train_key),
            flights=AeroDataBox(client, store, flight_key),
            aircraft=AdsbFi(client, store),
            clock=lambda: now,
        )

    return build


def leg(
    id: str,
    mode: str,
    number: str,
    frm: str,
    to: str,
    dep: str,
    arr: str,
    linked: bool | None = None,
) -> Leg:
    return Leg(
        id=id,
        mode=mode,  # type: ignore[arg-type]
        number=number,
        from_=frm,
        to=to,
        scheduledDep=dep,
        scheduledArr=arr,
        linkedToPrevious=linked,
    )
