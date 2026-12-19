import type { MetadataRoute } from "next";
import { en } from "../src/i18n/strings";

// Written once at build time into the static export.
export const dynamic = "force-static";

// Installable on a phone's home screen, which iPhones need before they allow web notifications.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: en.appName,
    short_name: en.appName,
    description: "When to leave home on a fog night, for your whole trip by train and plane.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#0A0E26",
    theme_color: "#0A0E26",
    lang: "en",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
