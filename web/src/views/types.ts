import type { Leg, Origin, TripAssessment } from "../api/types";
import type { SavedTrip } from "../lib/trip";

/** What every secondary page receives from the app shell. */
export interface PageProps {
  /** Current time, refreshed every second. */
  now: number;
  /** The traveller's saved trip, if any (never a shared, read-only one). */
  trip: SavedTrip | null;
  /** The latest assessment of that trip, when the API has answered. */
  assessment?: { a: TripAssessment; origin: Origin };
  /** Put this flight into the trip (replacing a flight on the same route, if any) and open the trip. */
  onUseFlight: (leg: Leg) => void;
}
