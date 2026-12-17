import type { Metadata, Viewport } from "next";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans-devanagari/400.css";
import "@fontsource/ibm-plex-sans-devanagari/500.css";
import "@fontsource/ibm-plex-sans-devanagari/600.css";
import "@fontsource/ibm-plex-sans-condensed/500.css";
import "@fontsource/ibm-plex-sans-condensed/600.css";
import "../src/styles.css";

export const metadata: Metadata = {
  title: "Fog Link",
  description: "See what tomorrow's fog means for your train and flight through Delhi, and what to do before each deadline.",
  icons: { icon: "/favicon.svg" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#E2E7EA" },
    { media: "(prefers-color-scheme: dark)", color: "#0D151D" },
  ],
};

// Set theme and language before first paint, from the device's saved choice, to avoid a flash.
const boot = `try{var t=localStorage.getItem("foglink.theme");if(!t)t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";document.documentElement.dataset.theme=t;if(localStorage.getItem("foglink.lang")==="hi")document.documentElement.lang="hi"}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // The boot script changes data-theme and lang before React loads; that difference is expected.
    <html lang="en" data-theme="light" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: boot }} />
      </head>
      <body>
        {children}
        <noscript>
          <p style={{ padding: 16 }}>Fog Link needs JavaScript to read live fog and your trip.</p>
        </noscript>
      </body>
    </html>
  );
}
