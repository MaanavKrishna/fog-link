// The lamps: how far you can see, drawn as a line of lamps receding into fog.
// Pure numbers only, so the mapping from visibility to what is drawn can be tested.

/**
 * Distance of each lamp from the viewer, in metres. Close lamps are about 100 m apart so low visibility reads
 * clearly (50 m shows one lamp, 300 m shows three); far lamps spread out to the horizon (5,000 m shows them all).
 */
export const LAMP_DISTANCES_M = [30, 120, 240, 400, 600, 850, 1150, 1500, 2000, 2600, 3400, 4500] as const;

/** Visibility at or above which the whole line is visible and the air reads as clear. */
export const CLEAR_M = 5000;
/** Visibility at or below which the fog is at its thickest on screen. */
export const DENSE_M = 50;

/** How many lamps can be seen at this visibility: every lamp at or nearer than the visibility distance. */
export function visibleLampCount(visibilityM: number | null): number {
  if (visibilityM === null || !Number.isFinite(visibilityM)) return 0;
  const v = Math.max(0, visibilityM);
  return LAMP_DISTANCES_M.filter((d) => d <= v).length;
}

/**
 * Opacity of a lamp at distance `d` for visibility `v`. Follows the way contrast fades with distance in fog
 * (exp(-2.4d/v), close to Koschmieder's exp(-3.9d/v)), but a lamp within the visibility distance never falls below 0.28 so it can
 * still be counted, and a lamp beyond it fades to nothing within a further quarter of the distance.
 */
export function lampOpacity(d: number, visibilityM: number | null): number {
  const v = visibilityM === null || !Number.isFinite(visibilityM) ? 1000 : Math.max(1, visibilityM);
  if (d <= v) return Math.max(0.28, Math.min(1, Math.exp((-2.4 * d) / v)));
  const over = (d - v) / (0.25 * v);
  return over >= 1 ? 0 : 0.28 * (1 - over);
}

/** Fog density 0 (clear to the horizon) to 1 (thickest), on a log scale between 5,000 m and 50 m. */
export function fogDensity(visibilityM: number | null): number {
  if (visibilityM === null || !Number.isFinite(visibilityM)) return 0.4;
  const v = Math.min(CLEAR_M, Math.max(DENSE_M, visibilityM));
  return 1 - Math.log10(v / DENSE_M) / Math.log10(CLEAR_M / DENSE_M);
}

export interface LampPoint {
  d: number;
  /** Ground point of the lamp in a 1000 x 600 drawing. */
  x: number;
  y: number;
  /** Scale at this distance: 1 at the nearest lamp. */
  s: number;
  opacity: number;
}

/** Where the horizon and vanishing point sit in the 1000 x 600 drawing. */
export const HORIZON_Y = 228;
export const VANISH_X = 500;
const CAMERA_BACK = 40; // metres behind the first lamp
const GROUND_K = (480 - HORIZON_Y) * (LAMP_DISTANCES_M[0] + CAMERA_BACK);

/** Perspective projection of a point `lateral` units to the side of the line of sight at distance d. */
export function project(d: number, lateral: number) {
  const k = 1 / (d + CAMERA_BACK);
  const near = 1 / (LAMP_DISTANCES_M[0] + CAMERA_BACK);
  return { x: VANISH_X + lateral * GROUND_K * k, y: HORIZON_Y + GROUND_K * k, s: k / near };
}

/** The lamps of one row, projected, with their opacity for this visibility. */
export function lampRow(visibilityM: number | null, lateral: number): LampPoint[] {
  return LAMP_DISTANCES_M.map((d) => {
    const p = project(d, lateral);
    return { d, ...p, opacity: lampOpacity(d, visibilityM) };
  });
}

// ---------- layered fog (scene v2) ----------

/** Extinction used for drawing: light that crosses `metres` of air with this visibility keeps exp(-2.4 m / v). */
const K = 2.4;

/** Opacity of the fog layer laid over everything farther than `near`, for the air between `far` and `near`. */
export function fogLayer(far: number, near: number, visibilityM: number | null): number {
  const v = visibilityM === null || !Number.isFinite(visibilityM) ? 1000 : Math.max(1, visibilityM);
  const metres = Math.max(0, far - Math.max(0, near));
  return 1 - Math.exp((-K * metres) / v);
}

/** Share of a lamp's light that reaches you through the fog. */
export function transmission(d: number, visibilityM: number | null): number {
  const v = visibilityM === null || !Number.isFinite(visibilityM) ? 1000 : Math.max(1, visibilityM);
  return Math.exp((-K * Math.max(0, d)) / v);
}
