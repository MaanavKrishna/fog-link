"""Build out/on_time.json from DGCA monthly domestic air traffic reports.

Source: Directorate General of Civil Aviation (DGCA), Government of India, monthly
"Traffic Data" reports, section "On-Time Performance (Scheduled Domestic Airlines)".
DGCA site policy allows reproduction free of charge with the source acknowledged.

Where the URLs come from: dgca.gov.in > Aviation Data and Statistics > Air Traffic
(portal menu id 4264/4206). The portal loads that list with a POST to
https://www.dgca.gov.in/digigov-portal/scan? (ruleBookId=4264, contentId=4206,
serviceName=getParentData); each entry's data-url, minus the "jsp/dgca/" prefix,
is a key in the public S3 bucket below. Listing read on 17 Dec 2026; the newest
report then was October 2026.

What the reports contain (checked by hand in the extracted text):
- Dec 2024: OTP at four metro airports (BLR, DEL, HYD, BOM), per airline only.
- Jan 2025, Feb 2025: six metro airports (adds CCU, MAA), per airline only.
- Dec 2025: six metro airports, per airline plus a combined chart
  ("OTP of Metro Airports").
- Jan 2026 onward: ten major airports, including Lucknow, per airline plus a
  combined chart ("OTP of Ten Major Airports").
The combined chart is emitted as airline "ALL"; it is never computed here.
"Air India Group" (Dec 2024: "Air India*", footnoted as including Air India
Express) is emitted as "AI" with a note saying so.

Run: cd data && uv run python build/build_on_time.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW, fetch, write_json  # noqa: E402

S3_BASE = ("https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/"
           "aviationDataStatistics/airTransport/domestic/airTraffic/")

# month -> file name as listed by DGCA (see module docstring)
REPORTS: dict[str, str] = {
    "2024-12": "Traffic Data Report December 24.pdf",
    "2025-01": "traffic report January 25.pdf",
    "2025-02": "traffic Data February 25.pdf",
    "2025-12": "traffic Data Dec 25.pdf",
    "2026-01": "traffic Data Jan 26_260227_201115.pdf",
    "2026-02": "Traffic Data Feb 26.pdf",
    "2026-03": "TrafficDataMar26.pdf",
    "2026-04": "TrafficReportApril2026.pdf",
    "2026-05": "traffic Data May 26.pdf",
    "2026-06": "traffic Data June 26.pdf",
    "2026-07": "traffic Data July 26.pdf",
    "2026-08": "traffic Data August 26.pdf",
    "2026-09": "traffic Data Sep 26.pdf",
    "2026-10": "traffic Data Oct 26.pdf",
}

AIRPORTS = ("DEL", "LKO")

# chart heading in the PDF (lower-case, letters only) -> IATA airline code
AIRLINE_HEADINGS = {
    "airindia": "AI",
    "airindiagroup": "AI",
    "allianceair": "9I",
    "spicejet": "SG",
    "indigo": "6E",
    "akasaair": "QP",
}

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]

NOTE_DEC_2025 = ("December 2025 is not a normal month: the DGCA report for it gives IndiGo a 9.65% "
                 "cancellation rate against 6.92% for all airlines (IndiGo 1.25% in January 2026), "
                 "from disruption at that one airline.")
NOTE_AI = ("Air India Group: Air India and Air India Express combined, as reported by DGCA. "
           "DGCA publishes no separate Air India Express (IX) figure; this group figure is the only one.")

RAW_DIR = RAW / "dgca_traffic"

ROW_RE = re.compile(r"^\s*([A-Z]{3})\s+(\d{1,3}\.\d)\s*$")
COMBINED_RE = re.compile(r"^\s*OTP of .*Airports\s*$")
NETWORK_RE = re.compile(r"^\s*OTP at .*Airports\s*$")
VIZ_RE = re.compile(r"airlines viz\.?\s+(.*?)\s+at\s+(?:six metro|major|metro|ten major)", re.S | re.I)


def pdf_text(pdf: Path) -> str:
    txt = pdf.with_suffix(".txt")
    if not txt.exists() or txt.stat().st_mtime < pdf.stat().st_mtime:
        subprocess.run(["pdftotext", "-layout", str(pdf), str(txt)], check=True)
    return txt.read_text(encoding="utf-8", errors="replace")


def otp_section(text: str, month: str) -> str:
    start = text.find("On-Time Performance (Scheduled Domestic Airlines)")
    end = text.find("Reasons for delay have been analysed", start)
    if start < 0 or end < 0:
        raise ValueError(f"{month}: OTP section not found")
    section = text[start:end]
    name = MONTH_NAMES[int(month[5:]) - 1]
    if f"month of {name}" not in section and f"month of\n{name}" not in section:
        raise ValueError(f"{month}: OTP section does not name {name}")
    return section


def parse_charts(section: str, month: str) -> dict[str, dict[str, float]]:
    """Return {chart: {airport: pct}}; chart is an IATA airline code or "ALL"."""
    charts: dict[str, dict[str, float]] = {}
    ambiguous: set[tuple[str, str]] = set()
    current: str | None = None
    for line in section.splitlines():
        heading = re.sub(r"[^a-z]", "", line.lower())
        if COMBINED_RE.match(line):
            current = "ALL"
        elif NETWORK_RE.match(line):
            current = None  # airline-wise network chart, no airport rows
        elif heading in AIRLINE_HEADINGS and not re.search(r"\d", line):
            current = AIRLINE_HEADINGS[heading]
        else:
            m = ROW_RE.match(line)
            if m and current:
                airport, pct = m.group(1), float(m.group(2))
                if not 0 <= pct <= 100:
                    raise ValueError(f"{month}: {current} {airport} value {pct} out of range")
                chart = charts.setdefault(current, {})
                if airport in chart or (current, airport) in ambiguous:
                    # The PDF itself lists this airport twice in one chart (seen: Aug 2026,
                    # Alliance Air, GAU). Neither value can be trusted, so drop both.
                    print(f"  warning {month}: {current} lists {airport} twice; dropped")
                    chart.pop(airport, None)
                    ambiguous.add((current, airport))
                    continue
                chart[airport] = pct
            continue
        if current and current in charts:
            raise ValueError(f"{month}: chart {current} appears twice")
    for code in ("AI", "9I", "SG", "6E", "QP"):
        if code not in charts:
            raise ValueError(f"{month}: no airport chart for {code}")
    return charts


def combined_note(section: str) -> str:
    m = VIZ_RE.search(section)
    names = " ".join(m.group(1).split()) if m else "the scheduled domestic airlines listed in the report"
    return f"DGCA combined figure for {names}."


def build() -> list[dict]:
    records: list[dict] = []
    for month, name in REPORTS.items():
        pdf = fetch(S3_BASE + quote(name), RAW_DIR / f"{month}.pdf")
        section = otp_section(pdf_text(pdf), month)
        charts = parse_charts(section, month)
        print(f"{month}: charts {sorted(charts)}; airports "
              f"{sorted({a for c in charts.values() for a in c})}")
        order = ["ALL"] + [c for c in charts if c != "ALL"]
        for airport in AIRPORTS:
            for code in order:
                pct = charts.get(code, {}).get(airport)
                if pct is None:
                    continue
                notes = []
                if code == "ALL":
                    notes.append(combined_note(section))
                if code == "AI":
                    notes.append(NOTE_AI)
                if month == "2025-12":
                    notes.append(NOTE_DEC_2025)
                rec = {"airport": airport, "airline": code, "month": month, "onTimePct": pct}
                if notes:
                    rec["note"] = " ".join(notes)
                records.append(rec)
    return records


def main() -> None:
    records = build()
    for rec in records:
        if rec["onTimePct"] == 0.0:
            zero = "Printed as 0.0 in the DGCA report; treat as no usable figure."
            rec["note"] = f"{rec['note']} {zero}" if rec.get("note") else zero
    path = write_json("on_time.json", records)
    print(f"wrote {len(records)} records to {path}")


if __name__ == "__main__":
    main()
