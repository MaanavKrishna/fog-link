# Contract changelog

All changes are additive unless marked otherwise. v1 code keeps working.

## v1.1 (17 Dec 2026)
- `Rule.trigger?: RuleTrigger` and the `RuleTrigger` union: the situation, detected by code, that makes a rule apply.
- `FogPoint.variation?`: a TEMPO or PROB group worse than the prevailing forecast in that hour.
- `AirportFog.runwayVisualRange[].orLess` (always sent) and `trend?`.
- `PlanOption.airlineOnTimeMonth?` and `airlineOnTimeNote?`.
- `TripAssessment.rights[].legId?`.
- `GET /health` adds `dataFiles`.
- `POST /ticket/parse` adds `missing`; a time the message does not contain is sent as `""`.

## v1.1.1 (17 Dec 2026)
- Comments only: trigger delays are live departure delays; `flight-delayed-2h` follows the DGCA meal thresholds by
  block time; the first live `FogPoint.time` is the observation time; `AirportFog.band` is a placeholder when
  `visibilityM` is null.

## v1.2 (17 Dec 2026)
- Language: `lang?: Lang` in the bodies of `POST /trip/assess`, `/ticket/parse` and `/explain`, and `?lang=en|hi` on
  `GET /plan`, `/pulse`, `/rules` and `/examples`. Every sentence the API writes comes from code templates in that
  language (no text model). Rule text comes from the new `Rule.hi?`, written in the data file; `quote` stays English.
- `TripAssessment.assumptions: Assumption[]`: the "tight" margin and the transfer time used for each connection.
- `GET /examples` -> `ExampleTrip[]`: real DGCA schedule flights for tomorrow; train legs flagged in
  `illustrativeLegIds`.
- Plan option `exposure.reasons` now end with the on-time line, and say when Air India Express shows the Air India
  Group figure.

## v1.2.1 (17 Dec 2026)
- `POST /explain` also accepts `{ trip: { legs, transferMinutes? }, lang }`: the server assesses the trip itself, and
  only then may a configured text model reword the explanation. An `assessment` sent by the client is still accepted
  and explained from the template only. Exactly one of `trip` and `assessment`.
- Request bodies are strict: unknown fields are refused with 400.
