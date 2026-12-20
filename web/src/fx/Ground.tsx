// The ground: one fixed canvas of slow mist behind everything, drawn by a mesh-gradient shader in the fog greys.
// Costs are capped (pixel count, pixel ratio), it pauses when the tab is hidden, holds one still frame under
// reduced motion, and the CSS ground underneath shows wherever WebGL is missing or the canvas fails.
import { useEffect, useState } from "react";
import { MeshGradient } from "@paper-design/shaders-react";
import { hasWebGL, usePhone, useReducedMotion, useTabVisible } from "./env";

const MIST = ["#FFFFFF", "#E4E9ED", "#CFD7DE", "#F3F6F8", "#D8DFE5", "#FAFBFC"];

export function Ground() {
  const [ok, setOk] = useState(false);
  const reduced = useReducedMotion();
  const phone = usePhone();
  const visible = useTabVisible();
  useEffect(() => setOk(hasWebGL()), []);
  if (!ok) return null;
  return (
    <div className="fx-ground" aria-hidden="true">
      <MeshGradient
        colors={MIST}
        distortion={0.85}
        swirl={0.4}
        grainMixer={0}
        grainOverlay={0.06}
        speed={reduced || !visible ? 0 : 0.22}
        scale={phone ? 1.2 : 0.8}
        minPixelRatio={1}
        maxPixelCount={phone ? 400_000 : 1_000_000}
        width="100%"
        height="100%"
      />
    </div>
  );
}
