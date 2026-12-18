"""Every source the app cites, with the credit line to print. Written to out/sources.json."""

SOURCES = [
    {"id": "noaa-awc", "label": "Weather observations: NOAA/NWS Aviation Weather Center",
     "url": "https://aviationweather.gov", "freshness": "live"},
    {"id": "railradar", "label": "Train data: RailRadar (railradar.in), not affiliated with Indian Railways",
     "url": "https://railradar.in", "freshness": "live"},
    {"id": "aerodatabox", "label": "Flight data by AeroDataBox",
     "url": "https://aerodatabox.com", "freshness": "live"},
    {"id": "adsbfi", "label": "Aircraft positions: adsb.fi (https://adsb.fi)",
     "url": "https://adsb.fi", "freshness": "live"},
    {"id": "vrs-standing-data", "label": "Callsign routes: Virtual Radar Server standing data (CC0)",
     "url": "https://github.com/vradarserver/standing-data", "freshness": "history"},
    {"id": "iem", "label": "Iowa Environmental Mesonet of Iowa State University",
     "url": "https://mesonet.agron.iastate.edu/request/download.phtml", "freshness": "history",
     "asOf": "Winters 2023-24, 2024-25, 2025-26 (10 Dec to 10 Feb)"},
    {"id": "strands", "label": "Strands Agents SDK, Apache-2.0",
     "url": "https://github.com/strands-agents/harness-sdk", "freshness": "history"},
    {"id": "dgca-schedule",
     "label": ("Schedule: Directorate General of Civil Aviation, Approved Winter Schedule 2026 (Domestic), "
               "published 22/10/2026. Approved seasonal plan, not daily operations."),
     "url": "https://www.dgca.gov.in", "asOf": "2026-10-22", "freshness": "schedule"},
    {"id": "dgca-traffic",
     "label": "On-time performance: Directorate General of Civil Aviation, monthly domestic traffic reports",
     "url": "https://www.dgca.gov.in", "freshness": "history"},
    {"id": "dgca-car-m4",
     "label": ("Flight rules: DGCA Civil Aviation Requirements Section 3 Series M Part IV, "
               "Rev. 4 dated 25 Jan 2023"),
     "url": ("https://www.dgca.gov.in/digigov-portal/Upload?flag=iframeAttachView"
             "&attachId=we1PSlOuQhYdHcwKKrm7ew%3D%3D"),
     "asOf": "2023-01-25", "freshness": "history"},
    {"id": "irctc-refund-rules",
     "label": "Train rules: IRCTC, Refund Rules and TDR Filing (file dated 19 Jan 2026)",
     "url": "https://contents.irctc.co.in/en/REFUND%20RULES%20wef%2012-Nov-15.pdf",
     "asOf": "2026-01-19", "freshness": "history"},
    {"id": "pib-railways-2026-03-24",
     "label": "Press Information Bureau, Ministry of Railways release of 24 Mar 2026 (reforms)",
     "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2244597",
     "asOf": "2026-03-24", "freshness": "history"},
    {"id": "pib-cat3-2024-02-08",
     "label": ("Press Information Bureau, Ministry of Civil Aviation release of 8 Feb 2024: "
               "six airports certified for CAT III"),
     "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2004056",
     "asOf": "2024-02-08", "freshness": "history"},
    {"id": "ourairports", "label": "Airport locations: OurAirports (public domain)",
     "url": "https://ourairports.com/data/", "freshness": "history"},
    {"id": "osm", "label": "Station locations and Hindi names: © OpenStreetMap contributors (ODbL)",
     "url": "https://www.openstreetmap.org/copyright", "asOf": "2026-12-18", "freshness": "history"},
    {"id": "datameet-railways",
     "label": "Station codes, positions and stops (2016): datameet/railways, released under CC0",
     "url": "https://github.com/datameet/railways", "asOf": "2016-08-08", "freshness": "history"},
    {"id": "natural-earth", "label": "State boundaries: Natural Earth (public domain)",
     "url": "https://www.naturalearthdata.com", "freshness": "history"},
]

BY_ID = {s["id"]: s for s in SOURCES}


def ref(source_id: str) -> dict:
    return dict(BY_ID[source_id])


if __name__ == "__main__":
    from common import write_json
    print(write_json("sources.json", SOURCES))
