// Small browser facts the effects need: reduced motion, a phone-sized screen, WebGL, and whether the tab is visible.
import { useEffect, useState } from "react";

export function useMedia(query: string): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const m = window.matchMedia(query);
    const set = () => setOn(m.matches);
    set();
    m.addEventListener("change", set);
    return () => m.removeEventListener("change", set);
  }, [query]);
  return on;
}

export const useReducedMotion = () => useMedia("(prefers-reduced-motion: reduce)");
export const usePhone = () => useMedia("(max-width: 760px)");

export function useTabVisible(): boolean {
  const [on, setOn] = useState(true);
  useEffect(() => {
    const set = () => setOn(document.visibilityState === "visible");
    set();
    document.addEventListener("visibilitychange", set);
    return () => document.removeEventListener("visibilitychange", set);
  }, []);
  return on;
}

let gl: boolean | null = null;
/** True when a WebGL2 context can be made; checked once. */
export function hasWebGL(): boolean {
  if (gl !== null) return gl;
  try {
    const c = document.createElement("canvas");
    gl = !!c.getContext("webgl2");
  } catch {
    gl = false;
  }
  return gl;
}
