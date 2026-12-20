// The motion system's small pieces. Every one keeps the real text in the DOM, animates only transform, opacity and
// filter, and does nothing under reduced motion (the CSS in motion.css switches the animations off).
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";

/**
 * Text that clears like fog: each word comes in from a soft blur to sharp, in order. The whole sentence is the
 * accessible text; the total run is capped (900 ms by default), so long text streams faster.
 */
export function StreamText({ text, cap = 900, step = 45, className, lang }: { text: string; cap?: number; step?: number; className?: string; lang?: string }) {
  const words = text.split(/(\s+)/);
  const n = words.filter((w) => w.trim()).length || 1;
  const gap = Math.min(step, cap / n);
  let k = 0;
  return (
    <span className={`st ${className ?? ""}`} lang={lang}>
      {words.map((w, i) =>
        w.trim() ? (
          <span key={i} className="st-w" style={{ animationDelay: `${Math.round(k++ * gap)}ms` }}>
            {w}
          </span>
        ) : (
          w
        ),
      )}
    </span>
  );
}

/** A value that rolls like a drum when it changes: the old one slides up and out, the new one up and in. */
export function Roll({ value, className }: { value: ReactNode; className?: string }) {
  const key = typeof value === "string" || typeof value === "number" ? String(value) : undefined;
  const [prev, setPrev] = useState<ReactNode>(null);
  const last = useRef<{ k?: string; v: ReactNode }>({ k: key, v: value });
  useEffect(() => {
    if (last.current.k !== key) {
      setPrev(last.current.v);
      last.current = { k: key, v: value };
      const id = setTimeout(() => setPrev(null), 400);
      return () => clearTimeout(id);
    }
  }, [key, value]);
  return (
    <span className={`roll ${className ?? ""}`}>
      {prev !== null && (
        <span className="roll-out" aria-hidden="true">
          {prev}
        </span>
      )}
      <span key={key} className={prev !== null ? "roll-in" : undefined}>
        {value}
      </span>
    </span>
  );
}

/**
 * A sliding indicator under the selected item of a row (the trip rail, the header nav): it travels to whichever
 * element inside `box` matches `selector`. Returns the style for the indicator.
 */
export function useSlider(box: RefObject<HTMLElement | null>, selector: string, deps: unknown[]): React.CSSProperties {
  const [s, setS] = useState<React.CSSProperties>({ opacity: 0 });
  useLayoutEffect(() => {
    const measure = () => {
      const b = box.current;
      const el = b?.querySelector<HTMLElement>(selector);
      if (!b || !el) return setS({ opacity: 0 });
      const r = el.getBoundingClientRect();
      const o = b.getBoundingClientRect();
      setS({ opacity: 1, width: 100, transformOrigin: "left center", transform: `translateX(${r.left - o.left + b.scrollLeft}px) scaleX(${r.width / 100})` });
    };
    measure();
    window.addEventListener("resize", measure);
    document.fonts?.ready.then(measure).catch(() => {});
    return () => window.removeEventListener("resize", measure);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return s;
}

/**
 * One pointer listener for the whole page: rows under the pointer get a soft spotlight (--mx/--my), the primary
 * button leans 2 to 4 px toward the pointer, and the lamp shifts slightly with it. Fine pointers only.
 */
export function usePointerFx() {
  useEffect(() => {
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let mag: HTMLElement | null = null;
    const move = (e: PointerEvent) => {
      const t = e.target as HTMLElement | null;
      const spot = t?.closest<HTMLElement>(".br, .cr, .rk-note, .try-row, .opt, .vd-a, .v3st-row, .v3f-row, .flamp");
      if (spot) {
        const r = spot.getBoundingClientRect();
        spot.style.setProperty("--mx", `${e.clientX - r.left}px`);
        spot.style.setProperty("--my", `${e.clientY - r.top}px`);
      }
      const b = t?.closest<HTMLElement>(".board:not(:disabled)");
      if (mag && mag !== b) {
        mag.style.removeProperty("--tx");
        mag.style.removeProperty("--ty");
      }
      mag = b ?? null;
      if (b) {
        const r = b.getBoundingClientRect();
        const dx = (e.clientX - (r.left + r.width / 2)) / (r.width / 2);
        const dy = (e.clientY - (r.top + r.height / 2)) / (r.height / 2);
        b.style.setProperty("--tx", `${(dx * 3).toFixed(2)}px`);
        b.style.setProperty("--ty", `${(dy * 2).toFixed(2)}px`);
      }
      const lamp = document.querySelector<HTMLElement>(".fz-lamp");
      if (lamp) {
        const px = e.clientX / window.innerWidth - 0.5;
        const py = e.clientY / window.innerHeight - 0.5;
        lamp.style.setProperty("--px", `${(px * 10).toFixed(1)}px`);
        lamp.style.setProperty("--py", `${(py * 8).toFixed(1)}px`);
      }
    };
    document.addEventListener("pointermove", move, { passive: true });
    return () => document.removeEventListener("pointermove", move);
  }, []);
}
