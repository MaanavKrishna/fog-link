// A shared, read-only trip. The server decodes the trip from the path and asks the Python backend for the
// verdict, only to write the link preview (title and description). The page itself renders in the browser.
import type { Metadata } from "next";
import type { TripAssessment } from "@contracts/types";
import { ClientApp } from "../../../src/ClientApp";
import { decodeTrip } from "../../../src/lib/trip";
import { formatIST } from "../../../src/lib/time";

const API = process.env.FOGLINK_SERVER_API ?? process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8787";
const VERDICT: Record<TripAssessment["headline"]["verdict"], string> = {
  safe: "Safe",
  tight: "Tight",
  risky: "Risky",
  unknown: "Not sure yet",
};

async function verdictFor(code: string): Promise<TripAssessment["headline"] | null> {
  const trip = decodeTrip(code);
  if (!trip) return null;
  try {
    const res = await fetch(`${API}/api/trip/assess`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ legs: trip.legs, transferMinutes: trip.transferMinutes }),
      signal: AbortSignal.timeout(6000),
      next: { revalidate: 300 },
    });
    if (!res.ok) return null;
    return ((await res.json()) as TripAssessment).headline ?? null;
  } catch {
    return null; // preview without a verdict rather than a slow or failed page
  }
}

export async function generateMetadata({ params }: { params: Promise<{ code: string }> }): Promise<Metadata> {
  const { code } = await params;
  const trip = decodeTrip(code);
  if (!trip) return { title: "Fog Link: shared trip", robots: { index: false } };
  const legs = trip.legs.map((l) => `${l.number} ${l.from}→${l.to} ${formatIST(l.scheduledDep)}`).join(", ");
  const h = await verdictFor(code);
  const title = h ? `${VERDICT[h.verdict]}: ${legs} | Fog Link` : `${legs} | Fog Link`;
  const description = h
    ? `${h.text} Fog along the trip, the connection and the deadlines. Not for operational use.`
    : "Fog along the trip, the connection and the deadlines. Not for operational use.";
  return { title, description, robots: { index: false }, openGraph: { title, description, type: "website" } };
}

export default async function SharedTrip({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  return <ClientApp sharedCode={code} />;
}
