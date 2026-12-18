"""Write out/manifest.json: for each output file, row count, build time, content hash, and the source
documents it was built from with their dates and content hashes. Also the airports with no fog history."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import OUT, RAW, read_json, write_json
from parse_schedule import BASE as SCHED_BASE
from parse_schedule import FILES as SCHED_FILES
from sources import BY_ID

IST = timezone(timedelta(hours=5, minutes=30))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, IST).isoformat(timespec="seconds")


def doc(path: Path, url: str, document_date: str | None, source_id: str) -> dict:
    d = {"sourceId": source_id, "url": url, "localFile": str(path.relative_to(RAW.parent)),
         "fetchedAt": mtime(path), "sha256": sha256(path)}
    if document_date:
        d["documentDate"] = document_date
    return d


def bundle(paths: list[Path], url: str, document_date: str | None, source_id: str, label: str) -> dict:
    """Many files from one source (e.g. archive CSVs): one entry with a hash over all of them."""
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return {"sourceId": source_id, "url": url, "localFile": label, "files": len(paths),
            "fetchedAt": max(mtime(p) for p in paths), "sha256": h.hexdigest(),
            **({"documentDate": document_date} if document_date else {})}


def traffic_docs() -> list[dict]:
    import build_on_time as bot
    return [doc(RAW / "dgca_traffic" / f"{month}.pdf", bot.S3_BASE + bot.quote(name), f"report for {month}",
                "dgca-traffic") for month, name in sorted(bot.REPORTS.items())]


def main() -> None:
    sched_docs = [doc(RAW / "dgca_sched" / f.replace("%20", "_"), SCHED_BASE + f, "2026-10-22", "dgca-schedule")
                  for f in SCHED_FILES]
    oa = doc(RAW / "ourairports" / "airports.csv", "https://davidmegginson.github.io/ourairports-data/airports.csv",
             None, "ourairports")
    iem_files = sorted((RAW / "iem").glob("*.csv"))
    sources_for = {
        "airports.json": [oa, doc(RAW / "cat3" / "pib_2004056.html", BY_ID["pib-cat3-2024-02-08"]["url"],
                                  "2024-02-08", "pib-cat3-2024-02-08")] + sched_docs,
        "fog_climatology.json": [bundle(iem_files, BY_ID["iem"]["url"], "winters 2023-24, 2024-25, 2025-26",
                                        "iem", "raw/iem/*.csv")],
        "schedule.json": sched_docs + [oa],
        "on_time.json": traffic_docs(),
        "rules.json": [
            doc(RAW / "rules" / "irctc_refund.pdf", BY_ID["irctc-refund-rules"]["url"], "2026-01-19", "irctc-refund-rules"),
            doc(RAW / "rules" / "car_m4.pdf", BY_ID["dgca-car-m4"]["url"], "2023-01-25", "dgca-car-m4"),
            doc(RAW / "rules" / "pib_2244597.html", BY_ID["pib-railways-2026-03-24"]["url"], "2026-03-24",
                "pib-railways-2026-03-24"),
        ],
        "on_time_fog_season.json": traffic_docs(),
        "sources.json": [],
        "stations.json": [
            bundle(sorted((RAW / "osm").glob("state_IN-*.json")) + sorted((RAW / "osm" / "tiles").glob("t*.json")),
                   "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "OSM data as of 2026-12-18", "osm",
                   "raw/osm/state_IN-*.json, raw/osm/tiles/*.json"),
            doc(RAW / "datameet" / "stations.json", "https://github.com/datameet/railways", "2016-08-08",
                "datameet-railways"),
            doc(RAW / "datameet" / "schedules.json", "https://github.com/datameet/railways", "2016-08-08",
                "datameet-railways"),
            doc(RAW / "naturalearth" / "ne_10m_admin_1_states_provinces.geojson",
                "https://github.com/nvkelso/natural-earth-vector", None, "natural-earth"),
            bundle(sorted((RAW / "iem_recent").glob("*.csv")), BY_ID["iem"]["url"], "2026-11-20 to 2026-12-18",
                   "iem", "raw/iem_recent/*.csv"),
        ],
        "station_code_aliases.json": [
            doc(RAW / "datameet" / "stations.json", "https://github.com/datameet/railways", "2016-08-08",
                "datameet-railways"),
            bundle(sorted((RAW / "osm").glob("state_IN-*.json")) + sorted((RAW / "osm" / "tiles").glob("t*.json")),
                   "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "OSM data as of 2026-12-18", "osm",
                   "raw/osm/state_IN-*.json, raw/osm/tiles/*.json")],
        "fog_model.json": [bundle(sorted((RAW / "iem_long").glob("*.csv")), BY_ID["iem"]["url"],
                                  "winters 2015-16 to 2025-26", "iem", "raw/iem_long/*.csv")],
        "fog_blend_weights.json": [bundle(sorted((RAW / "iem_long").glob("*.csv")), BY_ID["iem"]["url"],
                                          "winters 2015-16 to 2024-25", "iem", "raw/iem_long/*.csv")],
        "track_record_fog.json": [bundle(sorted((RAW / "iem_recent").glob("*.csv")), BY_ID["iem"]["url"],
                                         "2026-11-20 to 2026-12-18", "iem", "raw/iem_recent/*.csv")],
    }
    files = {}
    for name, srcs in sources_for.items():
        path = OUT / name
        data = read_json(name)
        files[name] = {"rows": len(data), "builtAt": mtime(path), "sha256": sha256(path), "sources": srcs}
    airports = {a["icao"]: a for a in read_json("airports.json")}
    no_hist = json.loads((RAW / "no_fog_history.json").read_text())
    manifest = {
        "generatedAt": datetime.now(IST).isoformat(timespec="seconds"),
        "files": files,
        "noFogHistory": [{"iata": airports[e["icao"]]["iata"], "icao": e["icao"], "reason": e["reason"]}
                         for e in no_hist if e["icao"] in airports],
    }
    print(write_json("manifest.json", manifest))
    for n, f in files.items():
        print(f"  {n:22} rows {f['rows']:5}  built {f['builtAt']}  sources {len(f['sources'])}")


if __name__ == "__main__":
    main()
