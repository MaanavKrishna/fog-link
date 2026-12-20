import type { Metadata, Viewport } from "next";
import { en } from "../src/i18n/strings";
import "@fontsource-variable/wix-madefor-display";
import "@fontsource-variable/wix-madefor-text";
import "@fontsource-variable/anek-devanagari/wdth.css";
import "../src/styles/tw.css";
import "../src/styles/app.css";
import "../src/styles/pages/v2.css";
import "../src/styles/pages/v3.css";
import "../src/styles/pages/v3b.css";
import "../src/styles/pages/v3-station.css";
import "../src/styles/pages/v3-fog.css";
import "../src/styles/pages/v3-record.css";
import "../src/styles/pages/v3-rights.css";
import "../src/styles/fog.css";
import "../src/styles/motion.css";

// Link previews need absolute URLs; set FOGLINK_SITE_URL to the public origin when deploying.
const site = process.env.FOGLINK_SITE_URL ?? "http://localhost:5173";

export const metadata: Metadata = {
  metadataBase: new URL(site),
  title: { default: en.appName, template: `%s | ${en.appName}` },
  description: "A check of your whole trip on a fog night: will each train and flight run, how late, will your changes hold, when you arrive, when to leave, and what to do if it goes wrong.",
  icons: { icon: [{ url: "/favicon.svg", type: "image/svg+xml" }, { url: "/favicon-32.png", sizes: "32x32", type: "image/png" }], apple: "/apple-touch-icon.png" },
  appleWebApp: { capable: true, title: en.appName, statusBarStyle: "black-translucent" },
  openGraph: {
    title: en.appName,
    description: "Will your trip go to plan? Every leg checked: will it run, how late, will your changes hold, and what to do.",
    images: [{ url: "/share.png", width: 1200, height: 630, alt: en.appName }],
    type: "website",
  },
  twitter: { card: "summary_large_image", images: ["/share.png"] },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#E8ECEF",
};

// Set theme and language before first paint, from the device's saved choice, to avoid a flash.
const boot = `try{if(localStorage.getItem("foglink.lang")==="hi")document.documentElement.lang="hi"}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // The boot script sets lang before React loads; that difference is expected.
    <html lang="en" data-theme="light" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: boot }} />
      </head>
      <body>
        {children}
        <noscript>
          <p style={{ padding: 16 }}>{en.appName} needs JavaScript to read live fog and your trip.</p>
        </noscript>
      </body>
    </html>
  );
}
