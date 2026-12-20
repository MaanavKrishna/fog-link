// Development only (?riskfixture with `pnpm dev`): lays example risk fields over a real answer, to shape the screens
// before the API sends them. Figures are the ones quoted for 11905 and 12230; never used in a production build.
import type { JourneyAssessment } from "./types";

export function withRiskFixture(a: JourneyAssessment): JourneyAssessment {
  const hi = a.journey.lang === "hi";
  const legs = a.legs.map((l) => {
    const leg = a.journey.legs.find((x) => x.id === l.legId);
    if (leg?.kind !== "train") return l;
    const history =
      leg.number === "11905"
        ? { runs: 14, onTimeRuns: 6, averageLateMinutes: 41, worstLateMinutes: 190, cancelledRuns: 3, cancelledOf: 14, label: "history" }
        : { runs: 72, onTimeRuns: 43, averageLateMinutes: 30, worstLateMinutes: 204, cancelledRuns: 0, label: "history" };
    return { ...l, history };
  });
  const handovers = a.handovers.map((h) => ({ ...h, absorbMinutes: h.verdict === "safe" ? 65 : 10 }));
  const firstTrain = a.journey.legs.find((l) => l.kind === "train");
  const risks = [
    firstTrain && {
      kind: "cancellation",
      level: "medium",
      text: hi ? `ट्रेन ${firstTrain.number} हाल के दर्ज फेरों में कुछ बार रद्द हुई` : `Train ${firstTrain.number} was cancelled on some recent runs`,
      count: { n: 3, of: 14, unit: "runs" },
      legId: firstTrain.id,
      label: "history",
    },
    a.handovers.some((h) => h.verdict !== "safe") && {
      kind: "tight-change",
      level: "medium",
      text: hi ? "बेंगलुरु में फ़्लाइट बदलने का समय कम है" : "The flight change at Bengaluru is short",
      label: "estimate",
    },
    { kind: "flight-fog", level: "low", text: hi ? "सुबह की उड़ान पर कोहरा" : "Fog at departure time", count: { n: 1, of: 10, unit: "mornings" }, label: "history" },
  ].filter(Boolean);
  const trips = a.trips?.map((t, i) => ({
    ...t,
    risks:
      i === 1
        ? [{ kind: "fog", level: "high", text: hi ? "अंबाला-अमृतसर रास्ते पर जनवरी की शाम घना कोहरा" : "Dense fog on the Ambala-Amritsar line on January evenings", count: { n: 6, of: 10, unit: "mornings" } }]
        : i === 2
        ? [{ kind: "flight-fog", level: "medium", text: hi ? "अमृतसर में सुबह कोहरे से उड़ान देर" : "Morning fog delays flights at Amritsar", count: { n: 4, of: 10, unit: "mornings" } }]
        : [],
  }));
  return { ...a, legs, handovers, trips, risks } as unknown as JourneyAssessment;
}
