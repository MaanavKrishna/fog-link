"use client";
// The interactive app reads the device's theme, language, saved trip and clock, none of which the server
// can know. It renders in the browser only, so the server HTML never disagrees with the first client render.
import dynamic from "next/dynamic";

const App = dynamic(() => import("./App").then((m) => m.App), {
  ssr: false,
  loading: () => <div className="app" aria-busy="true" />,
});

export type View = "home" | "plan" | "fog" | "rights" | "how" | "station" | "record" | "receiver";

export function ClientApp({ sharedCode, view = "home" }: { sharedCode?: string; view?: View }) {
  return <App sharedCode={sharedCode} view={view} />;
}
