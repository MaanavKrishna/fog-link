"""Plain-Python checks mirroring contracts/types.ts. Each check raises AssertionError with a path."""

import re

FRESHNESS = {"live", "forecast", "history", "schedule", "sample"}
ANCHORS = {"scheduledDeparture", "actualDeparture", "scheduledArrival", "actualArrival",
           "firstLegActualArrival"}
TRIGGERS = {"train-late-over-3h", "train-cancelled", "train-missed-connection", "user-cancels",
            "flight-delayed-2h", "flight-delayed-over-6h", "flight-delayed-hotel", "flight-cancelled",
            "missed-onward-flight"}
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
YMD = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def keys(obj, required, optional=(), where=""):
    assert isinstance(obj, dict), f"{where}: not an object"
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    assert not missing, f"{where}: missing {sorted(missing)}"
    assert not extra, f"{where}: unexpected {sorted(extra)}"


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def source_ref(s, where):
    keys(s, ["id", "label", "url", "freshness"], ["asOf"], where)
    assert all(isinstance(s[k], str) and s[k] for k in ("id", "label", "url")), where
    assert s["url"].startswith("https://"), where
    assert s["freshness"] in FRESHNESS, where
    if "asOf" in s:
        assert isinstance(s["asOf"], str), where


def airport(a, where):
    keys(a, ["iata", "icao", "name", "city", "lat", "lon", "cat3", "capabilityNote",
             "capabilitySource"], where=where)
    assert re.fullmatch(r"[A-Z]{3}", a["iata"]), where
    assert re.fullmatch(r"[A-Z]{4}", a["icao"]), where
    assert isinstance(a["name"], str) and a["name"] and isinstance(a["city"], str) and a["city"], where
    assert is_num(a["lat"]) and 6 <= a["lat"] <= 37, where
    assert is_num(a["lon"]) and 68 <= a["lon"] <= 98, where
    assert isinstance(a["cat3"], bool), where
    assert isinstance(a["capabilityNote"], str) and a["capabilityNote"], where
    source_ref(a["capabilitySource"], where + ".capabilitySource")


def fog_climatology(c, where):
    keys(c, ["icao", "window", "winters", "reports", "days", "byHour", "source"], where=where)
    assert isinstance(c["winters"], list) and all(isinstance(w, str) for w in c["winters"]), where
    assert isinstance(c["reports"], int) and c["reports"] > 0, where
    keys(c["days"], ["total", "anyBelow550", "anyBelow200"], where=where + ".days")
    assert all(isinstance(v, int) for v in c["days"].values()), where
    assert 0 <= c["days"]["anyBelow200"] <= c["days"]["anyBelow550"] <= c["days"]["total"], where
    assert [h["hourIST"] for h in c["byHour"]] == list(range(24)), where
    for h in c["byHour"]:
        keys(h, ["hourIST", "reports", "pctBelow1000", "pctBelow550", "pctBelow200"], where=where)
        assert isinstance(h["reports"], int), where
        assert 0 <= h["pctBelow200"] <= h["pctBelow550"] <= h["pctBelow1000"] <= 100, where
    assert sum(h["reports"] for h in c["byHour"]) == c["reports"], where
    source_ref(c["source"], where + ".source")


def scheduled_flight(f, where):
    keys(f, ["flightNo", "airline", "airlineName", "origin", "destination", "depIST", "arrIST",
             "days", "effectiveFrom", "effectiveTo"], ["aircraft"], where)
    assert re.fullmatch(r"[A-Z0-9]{2} \d{1,4}[A-Z]?", f["flightNo"]), where
    assert f["flightNo"].startswith(f["airline"] + " "), where
    assert re.fullmatch(r"[A-Z]{3}", f["origin"]) and re.fullmatch(r"[A-Z]{3}", f["destination"]), where
    assert f["origin"] != f["destination"], where
    assert HHMM.match(f["depIST"]) and HHMM.match(f["arrIST"]), where
    assert f["days"] and f["days"] == sorted(set(f["days"])) and all(d in range(1, 8) for d in f["days"]), where
    assert YMD.match(f["effectiveFrom"]) and YMD.match(f["effectiveTo"]), where
    assert f["effectiveFrom"] <= f["effectiveTo"], where


def on_time(r, where):
    keys(r, ["airport", "airline", "month", "onTimePct"], ["note", "kind", "months", "inputs"], where)
    assert re.fullmatch(r"[A-Z]{3}", r["airport"]), where
    assert r["airline"] == "ALL" or re.fullmatch(r"[A-Z0-9]{2}", r["airline"]), where
    assert is_num(r["onTimePct"]) and 0 <= r["onTimePct"] <= 100, where
    ym = r"\d{4}-(0[1-9]|1[0-2])"
    if r.get("kind") == "fog-season":
        assert r["month"] == "/".join(r["months"]), where
        assert all(re.fullmatch(ym, m) for m in r["months"]), where
        assert [i["month"] for i in r["inputs"]] == r["months"], where
    else:
        assert r.get("kind", "month") == "month" and "months" not in r and "inputs" not in r, where
        assert re.fullmatch(ym, r["month"]), where


def rule(r, where):
    keys(r, ["id", "mode", "situation", "entitlement", "action", "deadline", "status", "quote",
             "source"], ["caveat", "trigger", "hi"], where)
    if "trigger" in r:
        assert r["trigger"] in TRIGGERS, where
    assert r["mode"] in ("train", "flight"), where
    for k in ("id", "situation", "entitlement", "action", "quote"):
        assert isinstance(r[k], str) and r[k], f"{where}.{k}"
    d = r["deadline"]
    assert d.get("kind") in ("before", "within", "none"), where
    if d["kind"] == "none":
        keys(d, ["kind"], where=where + ".deadline")
    else:
        keys(d, ["kind", "anchor", "offsetMinutes"], where=where + ".deadline")
        assert d["anchor"] in ANCHORS, where
        assert isinstance(d["offsetMinutes"], int) and d["offsetMinutes"] >= 0, where
    assert r["status"] in ("settled", "unsettled"), where
    if r["status"] == "unsettled":
        assert isinstance(r.get("caveat"), str) and r["caveat"], f"{where}: unsettled needs caveat"
    source_ref(r["source"], where + ".source")


def station(s, where):
    keys(s, ["code", "name", "lat", "lon", "nearestAirportIata"],
         ["nameHi", "state", "fogAirport", "fogAirportDistant", "sources", "stateApproximate"], where=where)
    assert re.fullmatch(r"[A-Z]{1,5}", s["code"]), where
    assert isinstance(s["name"], str) and s["name"], where
    assert is_num(s["lat"]) and 20 <= s["lat"] <= 37, where
    assert is_num(s["lon"]) and 68 <= s["lon"] <= 97.5, where
    if "nameHi" in s:
        assert re.search(r"[\u0900-\u097F]", s["nameHi"]), where  # Devanagari
    if "fogAirport" in s:
        f = s["fogAirport"]
        keys(f, ["icao", "iata", "distanceKm", "cadence", "medianGapMinutes", "morningCoverage", "fogMethod"],
             where=where)
        assert f["cadence"] in ("half-hourly", "hourly", "sparse"), where
        assert f["fogMethod"] in ("model", "climatology", "no fog history"), where
        assert 0.5 <= f["morningCoverage"] <= 1 and f["distanceKm"] >= 0, where
        assert s["fogAirportDistant"] == (f["distanceKm"] > 75), where
    if "sources" in s:
        assert s["sources"] and set(s["sources"]) <= {"osm", "datameet"}, where
