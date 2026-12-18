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
  const started = Date.now();
  try {
    const res = await fetch(`${API}/api/trip/assess`, {
      method: "POST",
      // A server-only shared secret lets the API count previews apart from browsers (never NEXT_PUBLIC_).
      headers: {
        "content-type": "application/json",
        ...(process.env.FOGLINK_PREVIEW_SECRET ? { "x-foglink-preview": process.env.FOGLINK_PREVIEW_SECRET } : {}),
      },
      body: JSON.stringify({ legs: trip.legs, transferMinutes: trip.transferMinutes }),
      signal: AbortSignal.timeout(6000),
      next: { revalidate: 300 },
    });
    if (!res.ok) {
      console.warn(`[share preview] assess answered ${res.status}`);
      return null;
    }
    return ((await res.json()) as TripAssessment).headline ?? null;
  } catch (e) {
    console.warn(`[share preview] assess failed after ${Date.now() - started} ms: ${(e as Error).name}`);
    return null; // preview without a verdict rather than a slow or failed page
  }
}

export async function generateMetadata({ params }: { params: Promise<{ code: string }> }): Promise<Metadata> {
  const { code } = await params;
  const trip = decodeTrip(code);
  if (!trip) return { title: "Trip link does not work | Fog Link", robots: { index: false } };
  const legs = trip.legs.map((l) => `${l.number} ${l.from}→${l.to} ${formatIST(l.scheduledDep)}`).join(", ");
  const h = await verdictFor(code);
  const title = h ? `${VERDICT[h.verdict]}: ${legs} | Fog Link` : `${legs} | Fog Link`;
  const description = h
    ? `${h.text} Fog along the trip, the connection and the deadlines. Not for operational use.`
    : "Fog along the trip, the connection and the deadlines. Not for operational use.";
  return {
    title,
    description,
    robots: { index: false },
    openGraph: { title, description, type: "website", images: [{ url: "/share.png", width: 1200, height: 630 }] },
  };
}

export default async function SharedTrip({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  // Only a code that passes strict validation reaches the app. Anything else gets a plain page that
  // renders none of the code back.
  if (!decodeTrip(code)) return <InvalidLink />;
  return <ClientApp sharedCode={code} />;
}

function InvalidLink() {
  return (
    <main className="page" lang="en">
      <a className="wordmark" href="/">
        Fog Link
      </a>
      <h1 className="page-title" style={{ marginTop: "var(--s-7)" }}>
        This trip link does not work
      </h1>
      <p className="page-lead">It may have been cut short when it was copied. Ask for the link again, or check your own trip.</p>
      <p className="page-lead" lang="hi" style={{ fontFamily: "var(--font-deva)" }}>
        यह यात्रा लिंक काम नहीं कर रहा। हो सकता है कॉपी करते समय अधूरा रह गया हो। लिंक दोबारा माँगें या अपनी यात्रा जाँचें।
      </p>
      <p style={{ marginTop: "var(--s-6)", maxWidth: "20rem" }}>
        <a className="board" href="/" style={{ justifyContent: "center", textDecoration: "none" }}>
          Check a trip
        </a>
      </p>
    </main>
  );
}
