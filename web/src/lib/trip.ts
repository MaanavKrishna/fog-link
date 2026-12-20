import type { Leg } from "../api/types";
import { addDays, istDate, istHour, istIso } from "./time";
import { PLACE_NAMES } from "../mocks/places";

export interface SavedTrip {
  legs: Leg[];
  transferMinutes?: number;
  /** Set for the built-in examples, so the interface labels the trip as an example. */
  example?: string;
  /** Leg ids whose times are illustrative (not from a timetable or schedule), shown with an "example time" mark. */
  illustrative?: string[];
}

/**
 * Example trips for first-time visitors. Times are illustrative, not taken from a timetable, and are
 * labelled as such on screen. They start tonight (or tomorrow night after 20:00) so countdowns run.
 */
export function exampleTrip(kind: "train-flight" | "two-trains", now = Date.now()): SavedTrip {
  const today = istDate(now);
  const d0 = istHour(now) >= 20 ? addDays(today, 1) : today;
  const d1 = addDays(d0, 1);
  const leg = (id: string, mode: Leg["mode"], number: string, from: string, to: string, dep: string, arr: string, extra: Partial<Leg> = {}): Leg => ({
    id,
    mode,
    number,
    from,
    to,
    fromName: PLACE_NAMES[from],
    toName: PLACE_NAMES[to],
    scheduledDep: dep,
    scheduledArr: arr,
    ...extra,
  });
  if (kind === "train-flight") {
    return {
      example: kind,
      illustrative: ["ex1-train", "ex1-flight"],
      legs: [
        leg("ex1-train", "train", "12230", "LKO", "NDLS", istIso(d0, "22:00"), istIso(d1, "07:05"), { classOrFare: "3A" }),
        leg("ex1-flight", "flight", "6E 2135", "DEL", "BLR", istIso(d1, "10:20"), istIso(d1, "13:10")),
      ],
    };
  }
  return {
    example: kind,
    illustrative: ["ex2-train-a", "ex2-train-b"],
    legs: [
      leg("ex2-train-a", "train", "12230", "LKO", "NDLS", istIso(d0, "22:00"), istIso(d1, "07:05"), { classOrFare: "3A" }),
      leg("ex2-train-b", "train", "12013", "NDLS", "ASR", istIso(d1, "08:30"), istIso(d1, "14:35"), { classOrFare: "CC", linkedToPrevious: false }),
    ],
  };
}
