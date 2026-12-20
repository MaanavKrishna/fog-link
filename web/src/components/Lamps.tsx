import { useId } from "react";
import { LAMP_DISTANCES_M, fogDensity, fogLayer, transmission } from "../lib/lamps";

export type SceneVariant = "station" | "airport";

// ---------- the world ----------
// Units are metres along the line of sight (d) and roughly metres across (lat) and up (h). The camera stands
// one unit above the platform or runway, looking down the line of lamps. Everything is drawn far to near, and
// after each slice of distance a layer of fog is laid over all that is behind it, so the fog thickens with
// distance exactly as the visibility says (see fogLayer). Glow is drawn last, because light scatters in fog.

const W = 1000;
const HT = 600;
const HORIZON = 360;
const VX = 520;
const BACK = 60; // the camera stands this far behind the zero line
const G = 15600;
const NEAR_K = G / (LAMP_DISTANCES_M[0] + BACK);

function P(d: number, lat: number, h = 0) {
  const k = G / (d + BACK);
  return { x: VX + lat * k, y: HORIZON + (1 - h) * k, k };
}
const pt = (d: number, lat: number, h = 0) => {
  const p = P(d, lat, h);
  return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
};
/** A quad between two distances; a and b are [lat, h] of its two long edges. */
function quad(dFar: number, dNear: number, a: [number, number], b: [number, number]) {
  return `${pt(dFar, a[0], a[1])} ${pt(dFar, b[0], b[1])} ${pt(dNear, b[0], b[1])} ${pt(dNear, a[0], a[1])}`;
}

const FAR = 7000;
const PLATFORM_END = 640; // the canopy and platform stop here; beyond it the line runs on poles
const BOARD_D = 46;

interface Lamp {
  d: number;
  lat: number;
  h: number;
  hanging: boolean;
}

function stationLamps(): Lamp[] {
  return LAMP_DISTANCES_M.map((d) => (d <= PLATFORM_END ? { d, lat: -0.35, h: 2.45, hanging: true } : { d, lat: -0.55, h: 2.9, hanging: false }));
}
function airportLamps(): Lamp[] {
  return LAMP_DISTANCES_M.flatMap((d) => [
    { d, lat: -1.55, h: 0.12, hanging: false },
    { d, lat: 1.55, h: 0.12, hanging: false },
  ]);
}

/** Slice boundaries, far to near: the far edge, the platform end, every lamp, the board, and the near edge. */
function boundaries(station: boolean): number[] {
  // Fine slices close by and coarser far away, so fog thickens smoothly instead of in bands.
  const even = Array.from({ length: 44 }, (_, i) => Math.round(((FAR + 30) * (i / 43) ** 2.7 - 30) * 10) / 10);
  const set = new Set<number>([...even, -52, ...LAMP_DISTANCES_M, ...(station ? [PLATFORM_END, BOARD_D] : [900, 1200])]);
  return [...set].sort((a, b) => b - a);
}

/**
 * The signature scene: a line of lamps receding to the horizon, fog swallowing them from the far end. Their
 * number and the thickness of the fog follow `visibilityM`. Decorative for assistive technology: the visibility is
 * always stated in text next to it. Animation uses transform and opacity only; `still` (or reduced motion) stops it.
 */
export function Lamps({
  visibilityM,
  variant = "airport",
  still = false,
  className = "",
  board,
  at,
  fogShare,
}: {
  visibilityM: number | null;
  variant?: SceneVariant;
  still?: boolean;
  className?: string;
  /** Station name for the platform board, Hindi above English as on Indian Railways boards. */
  board?: { hi: string; en: string };
  /** The moment shown, so the platform clock and the dawn light move as the arrival time moves. */
  at?: number;
  /** Instead of a visibility: how often it was foggy (0 to 1), from history. Thickens the fog for the picture
   *  only; no distance is implied, so captions must state the share, never metres. */
  fogShare?: number;
}) {
  const uid = useId().replace(/:/g, "");
  const id = (n: string) => `${uid}-${n}`;
  // A share of foggy hours drawn as fog: 0 shows clear air (5 km), 1 shows thick fog (100 m), on a log scale.
  const v = visibilityM ?? (fogShare === undefined ? null : 5000 * Math.pow(100 / 5000, Math.max(0, Math.min(1, fogShare))));
  const density = fogDensity(v);
  const station = variant === "station";
  const lamps = station ? stationLamps() : airportLamps();
  const B = boundaries(station);
  const slices = B.slice(0, -1).map((far, i) => ({ far, near: B[i + 1] }));
  const minutes = at === undefined ? null : istMinutes(at);
  const light = minutes === null ? 0 : daylight(minutes);
  const lit = [...lamps].sort((a, b) => b.d - a.d).filter((l) => transmission(l.d, v) >= 0.004);

  return (
    <div className={`scene ${className}`} data-variant={variant} data-still={still || undefined} style={{ ["--fog" as string]: density.toFixed(3) }} aria-hidden="true">
      <svg className="scene-svg" viewBox={`0 0 ${W} ${HT}`} preserveAspectRatio="xMidYMid slice" focusable="false">
        <defs>
          <linearGradient id={id("sky")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="c-sky-top" />
            <stop offset="0.82" className="c-sky-low" />
            <stop offset="1" className="c-sky-glow" />
          </linearGradient>
          <radialGradient id={id("halo")}>
            <stop offset="0" className="c-halo" stopOpacity="0.95" />
            <stop offset="0.1" className="c-halo" stopOpacity="0.6" />
            <stop offset="0.38" className="c-halo" stopOpacity="0.18" />
            <stop offset="1" className="c-halo" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={id("dawn")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="c-dawn-top" />
            <stop offset="0.75" className="c-dawn-mid" />
            <stop offset="1" className="c-dawn-low" />
          </linearGradient>
          <radialGradient id={id("pool")}>
            <stop offset="0" className="c-halo" stopOpacity="0.5" />
            <stop offset="1" className="c-halo" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={id("beam")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="c-halo" stopOpacity="0.45" />
            <stop offset="1" className="c-halo" stopOpacity="0" />
          </linearGradient>
          <linearGradient id={id("wet")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="c-halo" stopOpacity="0.5" />
            <stop offset="1" className="c-halo" stopOpacity="0" />
          </linearGradient>
        </defs>

        <rect width={W} height={HT} fill={`url(#${id("sky")})`} />
        {/* Dawn: the sky over the far end brightens as the shown time moves towards sunrise. */}
        <rect className="dawn" width={W} height={HORIZON + 4} fill={`url(#${id("dawn")})`} style={{ opacity: light }} />
        <path className="c-skyline" d={skyline()} />
        <rect y={HORIZON} width={W} height={HT - HORIZON} className="c-ground" />
        <rect className="fog-layer" width={W} height={HT} style={{ opacity: fogLayer(20000, FAR, v) }} />

        {slices.map(({ far, near }) => (
          <g key={far}>
            {station ? <StationSlice far={far} near={near} lamps={lamps} id={id} board={board} minutes={minutes} /> : <AirportSlice far={far} near={near} />}
            <rect className="fog-layer" width={W} height={HT} style={{ opacity: fogLayer(far, near, v) }} />
          </g>
        ))}

        {/* Light that reaches you through the fog: beams, halos and bulbs, nearest last. */}
        {lit.map((l) => {
          const t = transmission(l.d, v);
          const p = P(l.d, l.lat, l.h);
          const s = p.k / NEAR_K;
          const halo = (station ? 24 + 150 * density : 16 + 120 * density) * s + 5;
          const order = LAMP_DISTANCES_M.indexOf(l.d as (typeof LAMP_DISTANCES_M)[number]);
          const fl = P(l.d, l.lat - 0.85, 0);
          const fr = P(l.d, l.lat + 0.85, 0);
          return (
            <g key={`${l.d}:${l.lat}`} className="lamp" style={{ opacity: Math.min(1, t * 1.05) }}>
              <g className="lamp-on" style={{ ["--i" as string]: order + (l.lat > 0 ? 0.35 : 0) }}>
                {station && l.hanging && (
                  <polygon
                    className="beam"
                    points={`${(p.x - 5 * s).toFixed(1)},${p.y.toFixed(1)} ${(p.x + 5 * s).toFixed(1)},${p.y.toFixed(1)} ${fr.x.toFixed(1)},${fr.y.toFixed(1)} ${fl.x.toFixed(1)},${fl.y.toFixed(1)}`}
                    fill={`url(#${id("beam")})`}
                    style={{ opacity: 0.05 + 0.5 * density }}
                  />
                )}
                <circle className="glow" cx={p.x} cy={p.y} r={halo} fill={`url(#${id("halo")})`} />
                <ellipse className="bulb" cx={p.x} cy={p.y} rx={Math.max(1.2, (station ? 7 : 5) * s)} ry={Math.max(1, (station ? 3 : 3) * s)} />
              </g>
            </g>
          );
        })}
      </svg>
      <div className="fog-bank fog-bank-1" />
      <div className="fog-bank fog-bank-2" />
      <div className="fog-bank fog-bank-3" />
    </div>
  );
}

// ---------- station: platform, canopy, pillars, rails, the name board ----------

function step(d: number) {
  return d < 60 ? 1.6 : d < 200 ? 4 : d < 600 ? 12 : 40;
}

function StationSlice({
  far,
  near,
  lamps,
  id,
  board,
  minutes,
}: {
  far: number;
  near: number;
  lamps: Lamp[];
  id: (n: string) => string;
  board?: { hi: string; en: string };
  minutes: number | null;
}) {
  const out: React.ReactNode[] = [];
  out.push(<polygon key="bed" className="c-bed" points={quad(far, near, [0.6, -0.9], [6, -0.9])} />);
  const n0 = Math.max(near, -52);
  for (let d = n0; d < far; d += step(d)) {
    out.push(<polygon key={`s${d.toFixed(1)}`} className="c-sleeper" points={quad(Math.min(d + 0.3, far), d, [1.0, -0.88], [2.4, -0.88])} />);
  }
  for (const lat of [1.25, 2.15]) out.push(<polygon key={`r${lat}`} className="c-rail" points={quad(far, near, [lat - 0.035, -0.82], [lat + 0.035, -0.82])} />);
  if (near < PLATFORM_END) {
    const f = Math.min(far, PLATFORM_END);
    out.push(<polygon key="floor" className="c-platform" points={quad(f, near, [-4, 0], [0.6, 0])} />);
    out.push(<polygon key="stripe" className="c-stripe" points={quad(f, near, [0.4, 0.002], [0.5, 0.002])} />);
    out.push(<polygon key="roof" className="c-roof" points={quad(f, near, [-4, 2.9], [0.95, 2.9])} />);
    out.push(<polygon key="fascia" className="c-fascia" points={quad(f, near, [0.95, 2.9], [0.95, 2.62])} />);
  }
  if (far > PLATFORM_END) {
    out.push(<polygon key="verge" className="c-verge" points={quad(far, Math.max(near, PLATFORM_END), [-8, -0.9], [0.6, -0.9])} />);
  }
  for (const l of lamps.filter((x) => x.d === near)) {
    const s = P(l.d, 0).k / NEAR_K;
    if (l.hanging) {
      const top = P(l.d, l.lat, 2.9);
      const head = P(l.d, l.lat, l.h);
      const pb = P(l.d, -1.95, 0);
      const pt2 = P(l.d, -1.95, 2.9);
      const pw = Math.max(1, 0.2 * pb.k);
      out.push(<rect key="pillar" className="c-pillar" x={pb.x - pw / 2} y={pt2.y} width={pw} height={pb.y - pt2.y} />);
      out.push(<line key="rod" className="c-post" x1={top.x} y1={top.y} x2={head.x} y2={head.y} strokeWidth={Math.max(0.6, 2 * s)} />);
      out.push(<rect key="housing" className="c-post" x={head.x - 10 * s} y={head.y - 4.5 * s} width={20 * s} height={4.5 * s} rx={1.5 * s} />);
      const floor = P(l.d, l.lat, 0);
      out.push(<ellipse key="pool" className="pool" cx={floor.x} cy={floor.y} rx={1.5 * floor.k} ry={0.24 * floor.k} fill={`url(#${id("pool")})`} />);
      out.push(<rect key="wet" className="wet" x={floor.x - 3 * s} y={floor.y} width={6 * s} height={0.8 * floor.k} fill={`url(#${id("wet")})`} />);
    } else {
      const base = P(l.d, l.lat, -0.9);
      const head = P(l.d, l.lat, l.h);
      out.push(<line key="pole" className="c-post" x1={base.x} y1={base.y} x2={head.x} y2={head.y} strokeWidth={Math.max(0.5, 3 * s)} />);
    }
  }
  if (minutes !== null && near === BOARD_D) {
    // The platform clock, hanging beside the board, shows the moment the scene is drawn for.
    const c = P(BOARD_D, -0.05, 2.02);
    const r = 0.27 * c.k;
    const top = P(BOARD_D, -0.05, 2.9);
    const hr = ((minutes / 60) % 12) * 30;
    const mn = (minutes % 60) * 6;
    const hand = (deg: number, len: number) => {
      const a = ((deg - 90) * Math.PI) / 180;
      return { x2: c.x + Math.cos(a) * len, y2: c.y + Math.sin(a) * len };
    };
    out.push(
      <g key="clock" className="platform-clock">
        <line className="c-post" x1={top.x} y1={top.y} x2={c.x} y2={c.y - r} strokeWidth="2.4" />
        <circle className="c-clock-rim" cx={c.x} cy={c.y} r={r} />
        <circle className="c-clock" cx={c.x} cy={c.y} r={r * 0.86} />
        {Array.from({ length: 12 }, (_, i) => {
          const a = (i * 30 * Math.PI) / 180;
          return <line key={i} className="c-clock-hand" x1={c.x + Math.sin(a) * r * 0.7} y1={c.y - Math.cos(a) * r * 0.7} x2={c.x + Math.sin(a) * r * 0.8} y2={c.y - Math.cos(a) * r * 0.8} strokeWidth={i % 3 ? 1 : 2} />;
        })}
        <line className="c-clock-hand hand" x1={c.x} y1={c.y} {...hand(hr, r * 0.45)} strokeWidth="3.2" />
        <line className="c-clock-hand hand" x1={c.x} y1={c.y} {...hand(mn, r * 0.68)} strokeWidth="2" />
      </g>,
    );
  }
  if (board && near === BOARD_D) {
    const tl = P(BOARD_D, -1.85, 2.3);
    const br = P(BOARD_D, -0.45, 1.75);
    const w = br.x - tl.x;
    const h = br.y - tl.y;
    const r1 = P(BOARD_D, -1.6, 2.9);
    const r2 = P(BOARD_D, -0.7, 2.9);
    out.push(
      <g key="board">
        <line className="c-post" x1={r1.x} y1={r1.y} x2={r1.x} y2={tl.y} strokeWidth="2.4" />
        <line className="c-post" x1={r2.x} y1={r2.y} x2={r2.x} y2={tl.y} strokeWidth="2.4" />
        <rect className="c-sign" x={tl.x} y={tl.y} width={w} height={h} rx="2" />
        <rect className="c-sign-edge" x={tl.x + 4} y={tl.y + 4} width={w - 8} height={h - 8} rx="1.5" />
        {/* Hindi over English; with no Hindi name, the English name alone on one line. */}
        {board.hi.trim().toLowerCase() !== board.en.trim().toLowerCase() ? (
          <>
            <text className="c-sign-text sign-hi" x={tl.x + w / 2} y={tl.y + h * 0.47} textAnchor="middle" fontSize={h * 0.32}>
              {board.hi}
            </text>
            <text className="c-sign-text sign-en" x={tl.x + w / 2} y={tl.y + h * 0.83} textAnchor="middle" fontSize={h * 0.27}>
              {board.en.toUpperCase()}
            </text>
          </>
        ) : (
          <text className="c-sign-text sign-en" x={tl.x + w / 2} y={tl.y + h * 0.64} textAnchor="middle" fontSize={h * 0.32}>
            {board.en.toUpperCase()}
          </text>
        )}
      </g>,
    );
  }
  return <>{out}</>;
}

// ---------- airport: runway, markings, edge lights, tower ----------

function AirportSlice({ far, near }: { far: number; near: number }) {
  const out: React.ReactNode[] = [];
  out.push(<polygon key="grass" className="c-verge" points={quad(far, near, [-40, 0], [40, 0])} />);
  out.push(<polygon key="rwy" className="c-runway" points={quad(far, near, [-1.5, 0.001], [1.5, 0.001])} />);
  for (let d = Math.ceil(Math.max(near, 30) / 60) * 60; d < far; d += 60) {
    out.push(<polygon key={`c${d}`} className="c-marking" points={quad(Math.min(d + 30, far), d, [-0.04, 0.002], [0.04, 0.002])} />);
  }
  if (near <= 0 && far > 0) {
    for (const lat of [-1.3, -1.05, -0.8, 0.8, 1.05, 1.3]) out.push(<polygon key={`k${lat}`} className="c-marking" points={quad(Math.min(far, 24), Math.max(near, -6), [lat - 0.08, 0.002], [lat + 0.08, 0.002])} />);
  }
  if (near === 900) {
    const base = P(900, -7.5, 0);
    const top = P(900, -7.5, 9);
    const k = base.k;
    out.push(
      <g key="tower" className="c-structure">
        <rect x={base.x - 0.35 * k} y={top.y} width={0.7 * k} height={base.y - top.y} />
        <rect x={base.x - 1 * k} y={top.y - 1 * k} width={2 * k} height={1.2 * k} rx={0.2 * k} />
      </g>,
    );
  }
  if (near === 1200) {
    const a = P(1200, 6, 0);
    const b = P(1200, 20, 2.4);
    out.push(<rect key="terminal" className="c-structure" x={a.x} y={b.y} width={b.x - a.x} height={a.y - b.y} />);
  }
  return <>{out}</>;
}

/** Minutes past midnight in India for an instant. */
function istMinutes(at: number): number {
  const d = new Date(at + 5.5 * 3600_000);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
}

/** 0 at night to 1 in full day, for the sky's tint only: winter dawn in North India from about 06:15 to 07:45,
 *  dusk from about 17:15 to 18:30. Drawing only; nothing shown as a fact depends on it. */
export function daylight(minutes: number): number {
  const up = (minutes - 375) / 90;
  const down = (1110 - minutes) / 75;
  return Math.max(0, Math.min(1, up, down));
}

/** A soft, irregular horizon of trees and low buildings, the same every time. */
function skyline(): string {
  let d = `M0 ${HORIZON + 1}`;
  let seed = 11;
  const rnd = () => (seed = (seed * 9301 + 49297) % 233280) / 233280;
  for (let x = 0; x <= W; x += 9) {
    const h = 3 + rnd() * 10 + (rnd() > 0.9 ? 12 : 0);
    d += ` L${x} ${(HORIZON - h).toFixed(1)}`;
  }
  return `${d} L${W} ${HORIZON + 1} Z`;
}

export const LAMP_COUNT = LAMP_DISTANCES_M.length;
