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
