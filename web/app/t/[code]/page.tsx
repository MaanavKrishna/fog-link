// Receiver view: the link a traveller sends to whoever meets them. The server reads the arrival range only to write
// the link preview; the page itself renders in the browser. Nothing personal is in the link or the page.
import type { Metadata } from "next";
import type { ReceiverView } from "@contracts/types";
import { ClientApp } from "../../../src/ClientApp";
import { en } from "../../../src/i18n/strings";

const API = process.env.FOGLINK_SERVER_API || process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8787";
/** Share codes are short and plain; anything else never reaches the API or the page. */
const CODE = /^[A-Za-z0-9_-]{4,32}$/;

const hm = (iso: string) =>
  new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata" }).format(new Date(iso));

async function viewFor(code: string): Promise<ReceiverView | null> {
  if (code === "sample" || code === "recorded") return null;
  try {
    const res = await fetch(`${API}/api/v2/share/${encodeURIComponent(code)}?lang=en`, {
      headers: process.env.FOGLINK_PREVIEW_SECRET ? { "x-foglink-preview": process.env.FOGLINK_PREVIEW_SECRET } : {},
      signal: AbortSignal.timeout(5000),
      next: { revalidate: 300 },
    });
    return res.ok ? ((await res.json()) as ReceiverView) : null;
  } catch {
    return null; // preview without times rather than a slow or failed page
  }
}

export async function generateMetadata({ params }: { params: Promise<{ code: string }> }): Promise<Metadata> {
  const { code } = await params;
  if (!CODE.test(code)) return { title: "Link does not work", robots: { index: false } };
  const v = await viewFor(code);
  const where = v?.placeName ?? v?.place;
  const title = v?.arrival && where ? `Arriving at ${where}, ${hm(v.arrival.earliest)} to ${hm(v.arrival.latest)}` : "Arrival time, kept up to date";
  const description = "When they arrive and when you should leave to meet them, checked through the night. No names, no ticket.";
  return {
    title,
    description,
    robots: { index: false },
    openGraph: { title: `${title} | ${en.appName}`, description, type: "website", images: [{ url: "/share.png", width: 1200, height: 630 }] },
  };
}

export default async function Receive({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  if (!CODE.test(code)) return <InvalidLink />;
  return <ClientApp view="receiver" sharedCode={code} />;
}

function InvalidLink() {
  return (
    <main className="page" lang="en">
      <a className="wordmark" href="/">
        {en.appName}
      </a>
      <h1 className="page-title" style={{ marginTop: "var(--s-7)" }}>
        This link does not work
      </h1>
      <p className="page-lead">It may have been cut short when it was copied, or come from an older version of this site. Ask for the link again.</p>
      <p className="page-lead" lang="hi" style={{ fontFamily: "var(--font-deva)" }}>
        यह लिंक काम नहीं कर रहा। हो सकता है कॉपी करते समय अधूरा रह गया हो या साइट के पुराने रूप का हो। लिंक दोबारा माँगिए।
      </p>
    </main>
  );
}
