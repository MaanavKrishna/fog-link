"""Rebuild every file in out/. Downloads are cached in raw/, so reruns are fast and offline."""

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = ["sources.py", "build_airports.py", "build_rules.py", "fetch_iem.py", "build_climatology.py",
         "build_schedule.py", "build_on_time.py", "build_on_time_season.py", "fetch_iem_recent.py",
         "fetch_osm_stations.py", "build_stations.py", "build_manifest.py"]

if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    for step in STEPS:
        print(f"== {step}", flush=True)
        sys.argv = [step]
        runpy.run_path(str(HERE / step), run_name="__main__")
