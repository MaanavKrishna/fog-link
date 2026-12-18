import { describe, expect, it } from "vitest";
import type { Rule, TripAssessment } from "../api/types";
import { briefRows, deadlineText, groupRules, rightsT, spanText, tripRights } from "./RightsPage";
import { orderSources, sourceState } from "./HowPage";

const src = { id: "x", label: "X", url: "https://example.org", freshness: "history" as const };
const rule = (id: string, mode: Rule["mode"], trigger: Rule["trigger"], deadline: Rule["deadline"] = { kind: "none" }): Rule => ({
  id,
  mode,
  trigger,
  deadline,
  situation: id,
  entitlement: "",
  action: "",
  status: "settled",
  quote: "",
  source: src,
});

const t = rightsT("en");

describe("groupRules", () => {
  it("puts what happens on the day before what you choose, keeping data order inside a step", () => {
    const rules = [
      rule("cancel-a", "train", "user-cancels"),
      rule("late", "train", "train-late-over-3h"),
      rule("cancel-b", "train", "user-cancels"),
      rule("cancelled", "train", "train-cancelled"),
      rule("f-hotel", "flight", "flight-delayed-hotel"),
    ];
    const g = groupRules(rules, "train");
    expect(g.map((x) => x.key)).toEqual(["gTrainLate", "gTrainCancel"]);
    expect(g[0].rules.map((r) => r.id)).toEqual(["late", "cancelled"]);
    expect(g[1].rules.map((r) => r.id)).toEqual(["cancel-a", "cancel-b"]);
  });
  it("orders flight delays by threshold and puts unknown triggers last", () => {
    const g = groupRules(
      [rule("hotel", "flight", "flight-delayed-hotel"), rule("odd", "flight", undefined), rule("meals", "flight", "flight-delayed-2h"), rule("6h", "flight", "flight-delayed-over-6h")],
      "flight",
    );
    expect(g.map((x) => x.key)).toEqual(["gFlightDelay", "gOther"]);
    expect(g[0].rules.map((r) => r.id)).toEqual(["meals", "6h", "hotel"]);
  });
});

describe("deadlineText", () => {
  it("words each deadline from its anchor and offset", () => {
    expect(deadlineText(rule("a", "train", "train-late-over-3h", { kind: "before", anchor: "actualDeparture", offsetMinutes: 0 }), t)).toBe("Before the train actually leaves.");
    expect(deadlineText(rule("b", "train", "user-cancels", { kind: "before", anchor: "scheduledDeparture", offsetMinutes: 4320 }), t)).toBe("At least 72 hours before the scheduled departure.");
    expect(deadlineText(rule("c", "train", "user-cancels", { kind: "before", anchor: "scheduledDeparture", offsetMinutes: 30 }), t)).toBe("At least 30 minutes before the scheduled departure.");
    expect(deadlineText(rule("d", "train", "train-missed-connection", { kind: "within", anchor: "firstLegActualArrival", offsetMinutes: 180 }), t)).toBe(
      "Within 3 hours of the first train's actual arrival.",
    );
    expect(deadlineText(rule("e", "flight", "flight-cancelled"), t)).toBe("No fixed deadline in the rules.");
  });
  it("spans", () => {
    expect(spanText(60, t)).toBe("1 hour");
    expect(spanText(90, t)).toBe("90 minutes");
  });
});

describe("trip rights", () => {
  it("dedupes, splits now from if-it-happens, and folds legs per rule", () => {
    const r1 = rule("late", "train", "train-late-over-3h");
    const r2 = rule("cancel", "flight", "flight-cancelled");
    const a = {
      rights: [
        { rule: r1, applies: "now", deadline: "2026-12-19T22:00:00+05:30", legId: "a" },
        { rule: r1, applies: "now", deadline: "2026-12-19T22:00:00+05:30", legId: "a" },
        { rule: r2, applies: "if-it-happens", deadline: null, legId: "b" },
        { rule: r2, applies: "if-it-happens", deadline: null, legId: "c" },
      ],
    } as unknown as TripAssessment;
    const m = tripRights(a);
    expect(m.now).toHaveLength(1);
    expect(m.ifItHappens).toHaveLength(2);
    const rows = briefRows(m.ifItHappens);
    expect(rows).toHaveLength(1);
    expect(rows[0].legs.map((l) => l.legId)).toEqual(["b", "c"]);
  });
});

describe("how it works: source states", () => {
  const h = {
    ok: true as const,
    store: "local-sqlite",
    liveSources: { aviationweather: true, railradar: false, aerodatabox: false },
    dataFiles: { schedule: "data/out" as const, rules: "stand-in" as const, stations: "missing" as const },
  };
  it("reads live flags and data files, and says unknown when the service is down", () => {
    expect(sourceState("noaa-awc", h)).toEqual({ lit: "on", key: "live" });
    expect(sourceState("railradar", h)).toEqual({ lit: "off", key: "railOff" });
    expect(sourceState("aerodatabox", h)).toEqual({ lit: "off", key: "adbOff" });
    expect(sourceState("dgca-schedule", h)).toEqual({ lit: "on", key: "fileOk" });
    expect(sourceState("dgca-car-m4", h)).toEqual({ lit: "off", key: "fileStandIn" });
    expect(sourceState("osm", h)).toEqual({ lit: "off", key: "fileMissing" });
    expect(sourceState("adsbfi", h)).toBeNull(); // not in this health answer: say nothing
    expect(sourceState("pib-x", h)).toBeNull();
    expect(sourceState("noaa-awc", null)).toEqual({ lit: "unknown", key: "liveUnknown" });
  });
  it("orders live feeds, then built files, then other credits", () => {
    const s = (id: string) => ({ ...src, id });
    expect(orderSources([s("pib-x"), s("osm"), s("adsbfi"), s("iem"), s("noaa-awc")]).map((x) => x.id)).toEqual(["adsbfi", "noaa-awc", "osm", "iem", "pib-x"]);
  });
});
