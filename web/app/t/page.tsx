// Receiver view: the link a traveller sends to whoever meets them. One static page serves every /t/<code>/ address
// (CloudFront sends /t/* here); the page reads the code from the address in the browser. The link preview is the
// same for every code: nothing personal is in the link or the page.
import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";
import { en } from "../../src/i18n/strings";

const title = "Arrival time, kept up to date";
const description = "When they arrive and when you should leave to meet them, checked through the night. No names, no ticket.";

export const metadata: Metadata = {
  title,
  description,
  robots: { index: false },
  openGraph: { title: `${title} | ${en.appName}`, description, type: "website", images: [{ url: "/share.png", width: 1200, height: 630 }] },
  twitter: { card: "summary_large_image", images: ["/share.png"] },
};

export default function Receive() {
  return <ClientApp view="receiver" />;
}
