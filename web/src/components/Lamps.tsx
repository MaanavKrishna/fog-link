import { useId } from "react";
import { HORIZON_Y, LAMP_DISTANCES_M, VANISH_X, fogDensity, lampRow, project } from "../lib/lamps";

export type SceneVariant = "station" | "airport";

/**
 * The signature scene: a line of lamps receding to the horizon, with fog swallowing them from the far end.
 * The number of lamps you can see and the thickness of the fog follow `visibilityM`.
 * Purely decorative for assistive technology: the visibility is always stated in text next to it.
 * Animation uses transform and opacity only; with `still` (or reduced motion) nothing moves.
 */
export function Lamps({
  visibilityM,
  variant = "airport",
  still = false,
  className = "",
}: {
  visibilityM: number | null;
  variant?: SceneVariant;
  still?: boolean;
  className?: string;
}) {
  const uid = useId().replace(/:/g, "");
  const density = fogDensity(visibilityM);
  const station = variant === "station";
  // Station: one row of platform lamps on posts. Airport: two rows of runway edge lights low on the ground.
  const rows = station ? [lampRow(visibilityM, -1.0)] : [lampRow(visibilityM, -0.72), lampRow(visibilityM, 0.72)];
  const id = (n: string) => `${uid}-${n}`;
  const far = 9000;
  const pt = (d: number, lat: number) => {
    const p = project(d, lat);
    return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
  };

  return (
    <div
      className={`scene ${className}`}
      data-variant={variant}
      data-still={still || undefined}
      style={{ ["--fog" as string]: density.toFixed(3) }}
      aria-hidden="true"
    >
      <svg className="scene-svg" viewBox="0 0 1000 600" preserveAspectRatio="xMidYMax slice" focusable="false">
        <defs>
          <linearGradient id={id("sky")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="sky-top" />
            <stop offset="1" className="sky-low" />
          </linearGradient>
          <linearGradient id={id("ground")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="ground-far" />
            <stop offset="1" className="ground-near" />
          </linearGradient>
          <linearGradient id={id("veil")} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="veil" stopOpacity="0.55" />
            <stop offset={(HORIZON_Y / 600 - 0.02).toFixed(3)} className="veil" stopOpacity="1" />
            <stop offset={(HORIZON_Y / 600 + 0.07).toFixed(3)} className="veil" stopOpacity="0.92" />
            <stop offset="1" className="veil" stopOpacity="0.08" />
          </linearGradient>
          <radialGradient id={id("halo")}>
            <stop offset="0" className="halo" stopOpacity="0.95" />
            <stop offset="0.18" className="halo" stopOpacity="0.55" />
            <stop offset="0.5" className="halo" stopOpacity="0.16" />
            <stop offset="1" className="halo" stopOpacity="0" />
          </radialGradient>
          <radialGradient id={id("pool")}>
            <stop offset="0" className="halo" stopOpacity="0.5" />
            <stop offset="1" className="halo" stopOpacity="0" />
          </radialGradient>
        </defs>

        <rect width="1000" height="600" fill={`url(#${id("sky")})`} />
        <rect y={HORIZON_Y} width="1000" height={600 - HORIZON_Y} fill={`url(#${id("ground")})`} />
        {/* A low line of trees and buildings at the horizon, only visible when the air is clear. */}
        <path className="skyline" d={skyline()} />

        {station ? (
          <g className="ground-marks">
            {/* Platform slab and its yellow edge, rails to the right of it. */}
            <polygon className="platform" points={`${pt(far, -3.2)} ${pt(far, -0.62)} ${pt(-20, -0.62)} ${pt(-20, -3.2)}`} />
            <polyline className="platform-edge" points={`${pt(far, -0.62)} ${pt(-20, -0.62)}`} />
            {[-0.3, 0.22].map((lat) => (
              <polyline key={lat} className="rail" points={`${pt(far, lat)} ${pt(-20, lat)}`} />
            ))}
            {sleepers().map((d) => (
              <polyline key={d} className="sleeper" points={`${pt(d, -0.42)} ${pt(d, 0.36)}`} />
            ))}
          </g>
        ) : (
          <g className="ground-marks">
            <polygon className="runway" points={`${pt(far, -0.66)} ${pt(far, 0.66)} ${pt(-25, 0.66)} ${pt(-25, -0.66)}`} />
            {centreline().map(([a, b]) => (
              <polygon key={a} className="centreline" points={`${pt(a, -0.025)} ${pt(b, -0.025)} ${pt(b, 0.025)} ${pt(a, 0.025)}`} />
            ))}
          </g>
        )}

        {rows.map((row, r) => (
          <g key={r} className="lamps">
            {row.map((l, i) => {
              const g = geom(l, station);
              return (
                <g key={l.d} className="lamp" style={{ opacity: l.opacity }}>
                  <g className="lamp-on" style={{ ["--i" as string]: i + r * 0.5 }}>
                    {station && (
                      <>
                        <line className="post" x1={l.x} y1={l.y} x2={l.x} y2={g.headY} strokeWidth={Math.max(0.6, 5 * l.s)} />
                        <line className="post" x1={l.x} y1={g.headY} x2={g.cx + 4 * l.s} y2={g.headY} strokeWidth={Math.max(0.5, 4 * l.s)} />
                        <ellipse className="pool" cx={g.cx + 8 * l.s} cy={l.y + 4 * l.s} rx={150 * l.s + 2} ry={24 * l.s + 1} fill={`url(#${id("pool")})`} />
                      </>
                    )}
                    <ellipse className="bulb" cx={g.cx} cy={g.cy} rx={g.rx} ry={g.ry} />
                  </g>
                </g>
              );
            })}
          </g>
        ))}

        <rect className="veil-layer" width="1000" height="600" fill={`url(#${id("veil")})`} />

        {/* Light scatters in fog: the glow sits above the veil, so lamps swallowed by fog still glow faintly. */}
        {rows.map((row, r) => (
          <g key={r} className="glows">
            {row.map((l, i) => {
              const g = geom(l, station);
              const halo = (station ? 44 + 150 * density : 44 + 160 * density) * l.s + 5;
              return (
                <g key={l.d} className="lamp" style={{ opacity: l.opacity }}>
                  <g className="lamp-on" style={{ ["--i" as string]: i + r * 0.5 }}>
                    <circle className="halo-disc" cx={g.cx} cy={g.cy} r={halo} fill={`url(#${id("halo")})`} />
                    <ellipse className="core" cx={g.cx} cy={g.cy} rx={g.rx * 0.7} ry={g.ry * 0.7} />
                  </g>
                </g>
              );
            })}
          </g>
        ))}
      </svg>
      <div className="fog-bank fog-bank-1" />
      <div className="fog-bank fog-bank-2" />
      <div className="fog-bank fog-bank-3" />
      <div className="scene-fade" />
    </div>
  );
}

function geom(l: { x: number; y: number; s: number }, station: boolean) {
  const headY = l.y - (station ? 250 * l.s : 0);
  return {
    headY,
    cx: l.x + (station ? 22 * l.s : 0),
    cy: headY + (station ? 6 * l.s : -3 * l.s),
    rx: Math.max(1.4, (station ? 10 : 9) * l.s),
    ry: Math.max(1.1, (station ? 6 : 5.5) * l.s),
  };
}

function sleepers(): number[] {
  const out: number[] = [];
  for (let d = -10; d < 700; d += d < 100 ? 6 : d < 300 ? 12 : 30) out.push(d);
  return out;
}

function centreline(): [number, number][] {
  const out: [number, number][] = [];
  for (let d = 40; d < 3000; d += 60) out.push([d, d + 30]);
  return out;
}

/** A soft, irregular horizon of trees and low buildings, the same every time. */
function skyline(): string {
  let d = `M0 ${HORIZON_Y + 1}`;
  let seed = 7;
  const rnd = () => ((seed = (seed * 9301 + 49297) % 233280) / 233280);
  for (let x = 0; x <= 1000; x += 14) {
    const nearVanish = Math.abs(x - VANISH_X) < 60 ? 0.3 : 1;
    const h = (2 + rnd() * 9 + (rnd() > 0.86 ? 8 : 0)) * nearVanish;
    d += ` L${x} ${(HORIZON_Y - h).toFixed(1)}`;
  }
  return `${d} L1000 ${HORIZON_Y + 1} Z`;
}

/** For tests and copy: the lamps are counted at these distances. */
export const LAMP_COUNT = LAMP_DISTANCES_M.length;
