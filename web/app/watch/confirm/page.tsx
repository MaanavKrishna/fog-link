import type { Metadata } from "next";
import { WatchPage } from "../../../src/WatchPage";

// The link carries a one-time token: never index it, never send this address as a referrer.
export const metadata: Metadata = {
  title: "Fog Link: watch my trip",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function Page() {
  return <WatchPage mode="confirm" />;
}
