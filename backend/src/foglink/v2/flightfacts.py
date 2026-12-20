"""Statements about a flight leg's two airports, never a probability of delay: the fog odds at each end at the
scheduled hour (model or climatology, as labelled), whether the arrival airport is on the official CAT III list
(airports.json and its source), fog-day counts from fog_climatology.json, the airline's DGCA fog-season on-time figure
at an airport (on_time_fog_season.json, monthly, not per flight), and the flight rules that apply if it happens."""

from __future__ import annotations

from typing import Any

from foglink.data import DataSet
from foglink.engine.contract import Lang
from foglink.v2.airport_names import airport_city
from foglink.v2.model import FlightLegInput, LegFact, RouteFogStop
from foglink.v2.risks import _fog_text
from foglink.v2.text import t

# rules.json ids, in this order. Only the rights that stand in fog: meals, hotel and compensation are not owed when
# the delay is due to weather (DGCA CAR, extraordinary circumstances), so they are not offered as "if it happens".
IF_IT_HAPPENS_RULES = ("flight-delay-6h", "flight-cancel-refund")


def flight_facts(leg: FlightLegInput, data: DataSet, route_fog: list[RouteFogStop], lang: Lang) -> list[LegFact]:
    out: list[LegFact] = []
    airline = leg.number.split(" ")[0].upper() if leg.number else ""
    for code, end in ((leg.from_, "dep"), (leg.to, "arr")):
        airport = data.airports.get(code)
        if airport is None:
            continue
        city = airport_city(code, airport.city, lang)
        stop = next((s for s in route_fog if s.legId == leg.id and s.code == code), None)
        fp = stop.fogProbability if stop is not None else None
        if fp is not None and fp.supersededBy is None:
            text, n = _fog_text(fp, city, lang)
            if n == 0:  # never "0 mornings in 10": past winters say it is rare; a model figure of 0 is left out
                if fp.method == "climatology":
                    out.append(
                        LegFact("fog-odds", t(lang, "fact.fog_rare", city=city), fp.label, fp.source, airport=code)
                    )
            else:
                out.append(LegFact("fog-odds", text, fp.label, fp.source, airport=code))
        if end == "arr":
            key = "fact.cat3" if airport.cat3 else "fact.not_cat3"
            out.append(LegFact("landing", t(lang, key, city=city), "history", airport.capabilitySource, airport=code))
        clim = data.climatology.get(airport.icao)
        if clim is not None and clim.days.total:
            text = t(
                lang,
                "fact.fog_days",
                n=clim.days.anyBelow550,
                total=clim.days.total,
                city=city,
                window=clim.window,
                first=clim.winters[0] if clim.winters else "",
                last=clim.winters[-1] if clim.winters else "",
            )
            out.append(LegFact("fog-days", text, "history", clim.source, airport=code))
        row = _on_time(data.on_time_fog_season, code, airline)
        if row is not None:
            season = row["fogSeason"]
            months = [str(i.get("month")) for i in season.get("inputs") or [] if isinstance(i, dict) and i.get("month")]
            period = f"{months[0]} to {months[-1]}" if months else "?"
            text = t(lang, "fact.airline_on_time", airline=airline, city=city, pct=season["onTimePct"], period=period)
            out.append(LegFact("airline-on-time", text, "history", data.source("dgca-traffic"), airport=code))
    rules = {r.id: r for r in data.rules}
    for rule_id in IF_IT_HAPPENS_RULES:
        rule = rules.get(rule_id)
        if rule is None:
            continue
        situation, entitlement = rule.situation, rule.entitlement
        if lang == "hi" and rule.hi is not None:
            situation, entitlement = rule.hi.situation, rule.hi.entitlement
        text = t(lang, "fact.rule", situation=situation.rstrip("."), entitlement=entitlement)
        out.append(LegFact("if-it-happens", text, "schedule", rule.source, ruleId=rule.id))
    return out


def _on_time(rows: list[dict[str, Any]], airport: str, airline: str) -> dict[str, Any] | None:
    for row in rows:
        season = row.get("fogSeason")
        if (
            row.get("airport") == airport
            and row.get("airline") == airline
            and isinstance(season, dict)
            and isinstance(season.get("onTimePct"), int | float)
        ):
            return row
    return None
