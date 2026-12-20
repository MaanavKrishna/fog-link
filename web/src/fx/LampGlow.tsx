// The lamp's light: a smoke ring in the level colour that breathes and drifts like light in fog, behind the sharp
// disc. Desktop only (the phone keeps the CSS halo); still under reduced motion; paused when the tab is hidden.
import { useEffect, useState } from "react";
import { SmokeRing } from "@paper-design/shaders-react";
import { hasWebGL, useMedia, useReducedMotion, useTabVisible } from "./env";

const LEVEL: Record<string, string[]> = {
  low: ["#7FCFA0", "#1E9A55", "#FFFFFF"],
  medium: ["#F7CC7A", "#F0A21A", "#FFFFFF"],
  high: ["#EE8B7E", "#D4382A", "#FFFFFF"],
  far: ["#FFFFFF", "#E6F2EA", "#FFFFFF"],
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
