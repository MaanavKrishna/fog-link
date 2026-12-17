"use client";
// The interactive app reads the device's theme, language, saved trip and clock, none of which the server
// can know. It renders in the browser only, so the server HTML never disagrees with the first client render.
import dynamic from "next/dynamic";

const App = dynamic(() => import("./App").then((m) => m.App), {
  ssr: false,
  loading: () => (
    <div className="shell" aria-busy="true">
      <div className="skel" style={{ height: 56, marginTop: 14 }} />
      <div className="skel" style={{ height: 220, marginTop: 18 }} />
      <div className="skel" style={{ height: 180, marginTop: 14 }} />
    </div>
  ),
});

export function ClientApp({ sharedCode }: { sharedCode?: string }) {
  return <App sharedCode={sharedCode} />;
}
