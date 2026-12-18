"""Every output file matches contracts/types.ts, plus sanity numbers checked by hand."""

import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shapes  # noqa: E402
from conftest import RAW, load  # noqa: E402

CORE = ["DEL", "LKO", "JAI", "ATQ", "IXC", "VNS", "PAT", "CCU", "GAU", "SXR", "BLR", "BOM", "HYD", "MAA"]


# ---------- sources ----------
def test_sources_shape_and_unique(sources):
    for i, s in enumerate(sources):
        shapes.source_ref(s, f"sources[{i}]")
    assert len({s["id"] for s in sources}) == len(sources)


def test_plan_credit_lines_exact(sources):
    by = {s["id"]: s["label"] for s in sources}
    assert by["noaa-awc"] == "Weather observations: NOAA/NWS Aviation Weather Center"
    assert by["railradar"] == "Train data: RailRadar (railradar.in), not affiliated with Indian Railways"
    assert by["aerodatabox"] == "Flight data by AeroDataBox"
    assert by["iem"] == "Iowa Environmental Mesonet of Iowa State University"
    assert by["strands"] == "Strands Agents SDK, Apache-2.0"
    assert "© OpenStreetMap contributors" in by["osm"]


def test_every_embedded_source_is_listed(sources):
    ids = {s["id"] for s in sources}
    embedded = [a["capabilitySource"] for a in load("airports.json")]
    embedded += [c["source"] for c in load("fog_climatology.json").values()]
    embedded += [r["source"] for r in load("rules.json")]
    for s in embedded:
        assert s["id"] in ids
        assert s == next(x for x in sources if x["id"] == s["id"])


# ---------- airports ----------
def test_airports_shape(airports):
    for i, a in enumerate(airports):
        shapes.airport(a, f"airports[{i}]")
    assert len({a["iata"] for a in airports}) == len(airports)
    assert len({a["icao"] for a in airports}) == len(airports)


def test_core_airports_present(airports):
    have = {a["iata"] for a in airports}
    assert set(CORE) <= have


def test_cat3_only_official_six(airports):
    assert {a["iata"] for a in airports if a["cat3"]} == {"DEL", "LKO", "JAI", "ATQ", "BLR", "CCU"}
    for a in airports:
        if not a["cat3"]:
            assert "not confirmed" in a["capabilityNote"]


def test_known_coordinates(airports):
    by = {a["iata"]: a for a in airports}
    assert by["DEL"]["icao"] == "VIDP" and abs(by["DEL"]["lat"] - 28.57) < 0.05 and abs(by["DEL"]["lon"] - 77.10) < 0.05
    assert by["LKO"]["icao"] == "VILK" and abs(by["LKO"]["lat"] - 26.76) < 0.05


def test_every_delhi_destination_has_airport_or_is_known_gap(airports, schedule):
    have = {a["iata"] for a in airports}
    dests = {f["destination"] for f in schedule if f["origin"] == "DEL"}
    assert dests <= have
    pxn = next(a for a in airports if a["iata"] == "PXN")  # OurAirports VEPU, checked against Wikidata
    assert pxn["icao"] == "VEPU" and abs(pxn["lat"] - 25.7597) < 0.001 and abs(pxn["lon"] - 87.41) < 0.001


# ---------- fog climatology ----------
def test_climatology_shape():
    clim = load("fog_climatology.json")
    icaos = {a["icao"] for a in load("airports.json")}
    assert "VIDP" in clim
    for k, c in clim.items():
        assert k == c["icao"] and k in icaos
        shapes.fog_climatology(c, f"fog_climatology[{k}]")
        assert c["winters"] == ["2023-24", "2024-25", "2025-26"]
        assert 100 <= c["days"]["total"] <= 189
        assert min(h["reports"] for h in c["byHour"]) >= 60


def test_delhi_matches_independent_reference():
    c = load("fog_climatology.json")["VIDP"]
    assert c["reports"] == 9032 and c["days"]["total"] == 189
    h = {x["hourIST"]: x for x in c["byHour"]}
    assert h[8]["pctBelow550"] == 40.6 and h[8]["pctBelow200"] == 18.8
    assert h[14]["pctBelow550"] == 0.5
    assert c["days"]["anyBelow550"] == 38 + 25 + 31
    assert c["days"]["anyBelow200"] == 22 + 17 + 18
    ref = {0: (12.5, 6.6), 2: (22.8, 10.6), 4: (32.7, 15.8), 6: (37.7, 20.6), 9: (32.7, 13.3),
           10: (22.9, 4.5), 11: (9.6, 0.8), 12: (4.3, 0.0), 16: (0.0, 0.0), 20: (2.4, 0.3), 22: (7.1, 1.8)}
    for hr, (p550, p200) in ref.items():
        assert (h[hr]["pctBelow550"], h[hr]["pctBelow200"]) == (p550, p200), hr


def test_delhi_days_per_winter_from_raw():
    """Per-winter day counts (38, 25, 31) recomputed from the cached archive, when present."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "build"))
    if not (RAW / "iem" / "VIDP_2023-24.csv").exists():
        pytest.skip("raw archive not downloaded")
    from build_climatology import climatology
    _, stats = climatology("VIDP")
    got = [w["anyBelow550"] for w in stats["perWinter"].values()]
    assert got == [38, 25, 31]


def test_visibility_parser():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "build"))
    from build_climatology import visibility
    assert visibility("VIDP 091830Z 25004KT 3000 HZ NSC 14/08 Q1018 NOSIG") == 3000
    assert visibility("VIDP 100030Z 00000KT 0050 R28/0300N FG VV/// 08/08 Q1019") == 50
    assert visibility("VILK 100030Z VRB02KT 0100 FG") == 100
    assert visibility("VIDP 100030Z 27005G15KT 240V300 0800 BR") == 800
    assert visibility("VOBL 100030Z 09008KT CAVOK 18/12 Q1017") == 9999
    assert visibility("VIDP 100030Z 1200 BR") is None


# ---------- schedule ----------
def test_schedule_shape(schedule, airports):
    keep = {a["iata"] for a in airports}
    for i, f in enumerate(schedule):
        shapes.scheduled_flight(f, f"schedule[{i}]")
        assert f["origin"] in keep or f["destination"] in keep, f
        assert "2026-10-25" <= f["effectiveFrom"] and f["effectiveTo"] <= "2027-03-27", f


def test_schedule_no_duplicates(schedule):
    rows = Counter(tuple((k, tuple(v) if isinstance(v, list) else v) for k, v in sorted(f.items()))
                   for f in schedule)
    assert max(rows.values()) == 1


def test_schedule_airlines(schedule):
    counts = Counter(f["airline"] for f in schedule)
    assert set(counts) == {"6E", "AI", "IX", "QP", "9I", "S5", "SG"}
    assert counts["6E"] > 3000 and counts["IX"] > 1000 and counts["AI"] > 500


def test_day_of_week_convention(schedule):
    """1 = Monday: rows valid on one date must name that date's weekday (DGCA has a few off-by-one rows)."""
    single = [f for f in schedule if f["effectiveFrom"] == f["effectiveTo"]]
    bad = [f for f in single if date.fromisoformat(f["effectiveFrom"]).isoweekday() not in f["days"]]
    assert len(single) > 500
    assert len(bad) / len(single) < 0.03


def test_delhi_monday_21_dec_sanity(schedule):
    d = date(2026, 12, 21)
    deps = [f for f in schedule if f["origin"] == "DEL" and d.isoweekday() in f["days"]
            and f["effectiveFrom"] <= d.isoformat() <= f["effectiveTo"]]
    early = [f for f in deps if "04:00" <= f["depIST"] <= "09:59"]
    assert 470 <= len(deps) <= 530, len(deps)
    assert 140 <= len(early) <= 170, len(early)


def test_no_row_inside_another(schedule):
    from collections import defaultdict
    g = defaultdict(list)
    for f in schedule:
        g[(f["flightNo"], f["origin"], f["destination"], f["depIST"], f["arrIST"])].append(f)
    for rows in g.values():
        for a in rows:
            for b in rows:
                if a is not b:
                    inside = (b["effectiveFrom"] <= a["effectiveFrom"] and a["effectiveTo"] <= b["effectiveTo"]
                              and set(a["days"]) <= set(b["days"]))
                    assert not inside, (a, b)


def test_hand_checked_rows(schedule):
    """Rows read by eye in the DGCA PDF text."""
    want = [
        ("6E 762", "BOM", "DEL", "06:00", "08:10", [1, 2, 3, 4, 5, 6, 7]),
        ("6E 877", "DEL", "SXR", "06:45", "08:10", [1, 2, 3, 4, 5, 6, 7]),
        ("6E 933", "DEL", "MAA", "02:10", "05:00", [1, 2, 3, 4, 5, 6, 7]),
        ("AI 2710", "CCU", "DEL", "22:25", "00:45", [1, 2, 3, 4, 5, 6, 7]),
        ("6E 2380", "IXC", "DEL", "13:30", "14:30", [3]),
        ("QP 2017", "NMI", "LKO", "12:05", "14:15", [1, 2, 3, 4, 5, 6, 7]),
        ("6E 7894", "DEL", "RPR", "11:55", "14:40", [3, 6, 7]),  # DGCA lists final stop JGB
    ]
    for no, o, d, dep, arr, days in want:
        hit = [f for f in schedule if (f["flightNo"], f["origin"], f["destination"], f["depIST"],
                                       f["arrIST"], f["days"]) == (no, o, d, dep, arr, days)]
        assert hit, (no, o, d)


# ---------- on-time ----------
def test_on_time_shape_and_figures():
    allrecs = load("on_time.json")
    for i, r in enumerate(allrecs):
        shapes.on_time(r, f"on_time[{i}]")
    recs = [r for r in allrecs if r.get("kind") != "fog-season"]
    for i, r in enumerate(recs):
        shapes.on_time(r, f"on_time[{i}]")
    key = {(r["airport"], r["airline"], r["month"]): r for r in recs}
    assert len(key) == len(recs)
    assert {r["airport"] for r in recs} == {"DEL", "LKO"}
    assert key[("DEL", "ALL", "2025-12")]["onTimePct"] == 57.2
    assert key[("DEL", "ALL", "2026-01")]["onTimePct"] == 63.9
    assert key[("DEL", "ALL", "2026-02")]["onTimePct"] == 69.5
    assert key[("DEL", "ALL", "2026-10")]["onTimePct"] == 82.2
    # the 70.1 quoted for Dec 2024 is Air India Group at Delhi; the report has no all-airline figure
    assert key[("DEL", "AI", "2024-12")]["onTimePct"] == 70.1
    assert ("DEL", "ALL", "2024-12") not in key
    # Air India Express: DGCA publishes only the Air India Group figure, stored as AI with a note
    assert not [r for r in recs if r["airline"] == "IX"]
    for r in recs:
        if r["airline"] == "AI":
            assert "no separate Air India Express (IX) figure" in r["note"]
    # combined all-airline charts start in Dec 2025; earlier reports have none
    assert min(r["month"] for r in recs if r["airline"] == "ALL") == "2025-12"
    for r in recs:
        if r["month"] == "2025-12":
            assert "9.65%" in r.get("note", "")


# ---------- rules ----------
def test_rules_shape():
    rules = load("rules.json")
    for i, r in enumerate(rules):
        shapes.rule(r, f"rules[{i}]")
    assert len({r["id"] for r in rules}) == len(rules)
    assert all("trigger" in r for r in rules)


def test_unsettled_rules_marked():
    by = {r["id"]: r for r in load("rules.json")}
    for rid in ("train-late-3h", "train-missed-connection", "train-cancel-confirmed-flat",
                "train-cancel-confirmed-cutoff"):
        assert by[rid]["status"] == "unsettled"
    assert "72" in by["train-cancel-confirmed-flat"]["caveat"] and "48" in by["train-cancel-confirmed-flat"]["caveat"]
    assert "8 hours" in by["train-cancel-confirmed-cutoff"]["caveat"] and "4 hours" in by["train-cancel-confirmed-cutoff"]["caveat"]
    assert "removed" in by["train-late-3h"]["caveat"]
    assert "Linking" in by["train-missed-connection"]["caveat"]


def test_rule_deadlines():
    by = {r["id"]: r for r in load("rules.json")}
    assert by["train-late-3h"]["deadline"] == {"kind": "before", "anchor": "actualDeparture", "offsetMinutes": 0}
    assert by["train-missed-connection"]["deadline"] == {"kind": "within", "anchor": "firstLegActualArrival", "offsetMinutes": 180}
    assert by["train-cancel-rac-waitlist"]["deadline"]["offsetMinutes"] == 30


def _norm(s):
    return re.sub(r"\s+", " ", s.replace("’", "'")).strip()


def test_rule_quotes_are_verbatim():
    """Each quote appears in the source document's text (needs raw/rules from build_rules.py)."""
    import subprocess
    docs = {"irctc-refund-rules": RAW / "rules" / "irctc_refund.pdf", "dgca-car-m4": RAW / "rules" / "car_m4.pdf"}
    if not all(p.exists() for p in docs.values()):
        pytest.skip("rule documents not downloaded")
    text = {}
    for sid, p in docs.items():
        a = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True).stdout
        b = subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True).stdout
        text[sid] = (_norm(a), _norm(b))
    for r in load("rules.json"):
        t = text[r["source"]["id"]]
        assert _norm(r["quote"]) in t[0] or _norm(r["quote"]) in t[1], r["id"]


# ---------- stations ----------
def test_stations():
    st = load("stations.json")
    iata = {a["iata"] for a in load("airports.json")}
    assert len(st) >= 4000
    states = {"Delhi", "Punjab", "Haryana", "Chandigarh", "Rajasthan", "Uttar Pradesh", "Bihar", "Jharkhand",
              "West Bengal", "Uttarakhand", "Himachal Pradesh", "Jammu and Kashmir", "Madhya Pradesh", "Assam"}
    icao = {a["icao"]: a for a in load("airports.json")}
    for i, s in enumerate(st):
        shapes.station(s, f"stations[{i}]")
        assert s["nearestAirportIata"] in iata
        assert s["state"] in states, s["code"]
        assert icao[s["fogAirport"]["icao"]]["iata"] == s["fogAirport"]["iata"]
    by = {s["code"]: s for s in st}
    assert len(by) == len(st)  # one row per code
    # renamed stations under their current codes, not the 2016 ones; major stations all present
    assert {"PRYJ", "DDU", "RKMP", "VGLJ", "COB", "DHH"} <= set(by) and not {"MGS", "HBJ", "JHS"} & set(by)
    al = load("station_code_aliases.json")["aliases"]
    for a in al:  # an old code is left out only in favour of a station that is in the file
        assert a["code"] in by and a["oldCode"] not in by and a["distanceKm"] <= 0.5, a
    assert {"NDLS", "DLI", "NZM", "LKO", "CNB", "BSB", "PNBE", "HWH", "SDAH", "JP", "ASR", "JAT", "BPL", "GKP"} <= set(by)
    assert not any(re.search(r"\b(cabin|panel|block hut)\b", s["name"], re.I) for s in st)
    assert by["NDLS"]["fogAirport"]["icao"] == "VIDP" and by["NDLS"]["fogAirport"]["cadence"] == "half-hourly"
    assert by["NDLS"]["nearestAirportIata"] == "DEL" and by["LKO"]["nearestAirportIata"] == "LKO"
    assert abs(by["NDLS"]["lat"] - 28.642) < 0.01 and abs(by["NDLS"]["lon"] - 77.22) < 0.01


# ---------- manifest ----------
def test_manifest_matches_outputs():
    import hashlib
    from conftest import OUT
    m = load("manifest.json")
    assert set(m["files"]) >= {"airports.json", "fog_climatology.json", "schedule.json", "on_time.json",
                               "on_time_fog_season.json", "rules.json", "sources.json", "stations.json"}
    for name, f in m["files"].items():
        assert f["rows"] == len(load(name)), name
        assert f["sha256"] == hashlib.sha256((OUT / name).read_bytes()).hexdigest(), f"{name}: rebuild manifest"
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$", f["builtAt"])
        for s in f["sources"]:
            assert s["url"].startswith("https://") and len(s["sha256"]) == 64
    # every airport is either in the fog history or listed with a reason, never both
    clim = set(load("fog_climatology.json"))
    nohist = {e["icao"] for e in m["noFogHistory"]}
    assert not clim & nohist
    assert clim | nohist == {a["icao"] for a in load("airports.json")}
    assert all(e["reason"] for e in m["noFogHistory"])


# ---------- regressions from the independent audit (17 Dec 2026) ----------
def test_arrival_time_split_by_weekday(schedule):
    """IX 2214 CJB-BOM 22:10: Monday departures land 00:30, other days 00:35 (Mumbai arrival rows)."""
    rows = {(tuple(f["days"]), f["arrIST"]) for f in schedule
            if f["flightNo"] == "IX 2214" and f["origin"] == "CJB" and f["depIST"] == "22:10"}
    assert rows == {((1,), "00:30"), ((2, 3, 4, 5, 6, 7), "00:35")}
    rows = {(tuple(f["days"]), f["arrIST"]) for f in schedule
            if f["flightNo"] == "6E 6692" and f["origin"] == "AYJ" and f["destination"] == "HYD"}
    assert rows == {((2,), "13:50"), ((3, 4, 6), "14:00")}


def test_rules_not_overstated():
    by = {r["id"]: r for r in load("rules.json")}
    assert "zonal railway decides" in by["train-late-3h"]["entitlement"]
    assert "at least the flat per-passenger charge" in by["train-cancel-confirmed-cutoff"]["entitlement"]
    assert "when necessary" in by["flight-delay-hotel"]["entitlement"]
    assert "not verified by this project" in by["train-missed-connection"]["caveat"]
    assert "Applies in fog too" not in by["flight-cancel-refund"]["entitlement"]
    assert "covers only compensation" in by["flight-cancel-refund"]["entitlement"]
    for r in by.values():  # no rule promises cash compensation in weather
        if r["mode"] == "flight" and "compensation" in r["entitlement"].lower():
            assert "weather" in r["entitlement"] or "meteorological" in r["entitlement"]


def test_december_2025_note_is_sourced():
    for r in load("on_time.json"):
        if r["month"] == "2025-12" and r.get("kind") != "fog-season":
            assert "9.65%" in r["note"] and "6.92%" in r["note"]


def test_strands_url_current(sources):
    assert next(s for s in sources if s["id"] == "strands")["url"] == "https://github.com/strands-agents/harness-sdk"


def test_rules_hindi():
    """Every rule has Hindi text for the same fields; numbers and named terms survive translation."""
    for r in load("rules.json"):
        hi = r["hi"]
        want = {"situation", "entitlement", "action"} | ({"caveat"} if "caveat" in r else set())
        assert set(hi) == want, r["id"]
        for k in want:
            assert re.search(r"[ऀ-ॿ]", hi[k]), (r["id"], k)
            nums = lambda t: sorted(re.findall(r"\d[\d,.]*\d|\d", t.replace("2.5", "2.5")))  # noqa: E731
            assert nums(r[k]) == nums(hi[k]), (r["id"], k, nums(r[k]), nums(hi[k]))
            for term in ("IRCTC", "TDR", "DGCA", "PNR", "RAC", "GST"):
                assert (term in r[k]) <= (term in hi[k]), (r["id"], k, term)



# ---------- fog-season on-time ----------
def test_on_time_fog_season():
    recs = load("on_time_fog_season.json")
    raw = {(r["airport"], r["airline"], r["month"]): r["onTimePct"] for r in load("on_time.json")
           if r.get("kind") != "fog-season"}
    assert len({(r["airport"], r["airline"]) for r in recs}) == len(recs)
    for r in recs:
        shapes.keys(r, ["airport", "airline", "latest"], ["fogSeason", "note"], "season")
        lm = r["latest"]["month"]
        assert lm == max(m for (a, al, m) in raw if (a, al) == (r["airport"], r["airline"]))
        assert r["latest"]["onTimePct"] == raw[(r["airport"], r["airline"], lm)]
        if "fogSeason" in r:
            fs = r["fogSeason"]
            assert [i["month"] for i in fs["inputs"]] == ["2026-01", "2026-02"]
            for i in fs["inputs"]:
                assert i["onTimePct"] == raw[(r["airport"], r["airline"], i["month"])]
            assert fs["onTimePct"] == round(sum(i["onTimePct"] for i in fs["inputs"]) / 2, 1)
        else:
            assert not all((r["airport"], r["airline"], m) in raw for m in ("2026-01", "2026-02"))
    by = {(r["airport"], r["airline"]): r for r in recs}
    assert by[("DEL", "6E")]["fogSeason"]["onTimePct"] == 65.4  # (60.1 + 70.7) / 2, not Dec 2025's 50.8
    assert all(r["latest"]["month"] != "2025-12" for r in recs)
    # December 2025 stays in on_time.json with its sourced note
    assert raw[("DEL", "6E", "2025-12")] == 50.8



def test_fog_season_rows_in_on_time():
    """Contract v1.3: fog-season rows in on_time.json equal the derived file's means."""
    rows = [r for r in load("on_time.json") if r.get("kind") == "fog-season"]
    season = {(r["airport"], r["airline"]): r for r in load("on_time_fog_season.json") if "fogSeason" in r}
    assert len(rows) == len(season) == 10
    for r in rows:
        assert r["month"] == "2026-01/2026-02" and r["months"] == ["2026-01", "2026-02"]
        s = season[(r["airport"], r["airline"])]["fogSeason"]
        assert r["onTimePct"] == s["onTimePct"] and r["inputs"] == s["inputs"]
