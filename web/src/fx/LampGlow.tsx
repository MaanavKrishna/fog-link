// The lamp's light: a smoke ring in the level colour that breathes and drifts like light in fog, behind the sharp
// disc. Desktop only (the phone keeps the CSS halo); still under reduced motion; paused when the tab is hidden.
import { useEffect, useState } from "react";
import { SmokeRing } from "@paper-design/shaders-react";
import { hasWebGL, useMedia, useReducedMotion, useTabVisible } from "./env";

// The dusk signals: periwinkle when steady, apricot when there is something to watch, coral red when serious.
const LEVEL: Record<string, string[]> = {
  low: ["#A2B0EE", "#6E7ED4", "#FFFFFF"],
  medium: ["#F8D3B0", "#F4BA87", "#FFFFFF"],
  high: ["#EE8B7E", "#DB2D27", "#FFFFFF"],
  far: ["#FFFFFF", "#E3E8F8", "#FFFFFF"],
};

export function LampGlow({ level, size = 420, className }: { level: string; size?: number; className?: string }) {
  const [ok, setOk] = useState(false);
  const reduced = useReducedMotion();
  const visible = useTabVisible();
  const wide = useMedia("(min-width: 1100px)");
  useEffect(() => setOk(hasWebGL()), []);
  if (!ok || !wide) return null;
  return (
    <div className={`fx-lamp ${className ?? ""}`} aria-hidden="true" style={{ width: size, height: size }}>
      <SmokeRing
        colors={LEVEL[level] ?? LEVEL.far}
        colorBack="#00000000"
        thickness={0.85}
        radius={0.18}
        innerShape={0.6}
        noiseScale={3.2}
        noiseIterations={8}
        speed={reduced || !visible ? 0 : 0.35}
        minPixelRatio={1}
        maxPixelCount={360_000}
        width="100%"
        height="100%"
      />
    </div>
  );
}
