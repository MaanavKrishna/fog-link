import type { NextConfig } from "next";
import { fileURLToPath } from "node:url";

// The production build is a static export (web/out) served from S3 behind CloudFront: no server runs at request time.
// In development the browser calls /api on this origin and Next forwards it to the Python backend (or, with
// NEXT_PUBLIC_API_BASE set, calls that API directly). In production NEXT_PUBLIC_API_BASE names the API origin.
// Nothing secret belongs in a NEXT_PUBLIC_ variable: it is compiled into the browser bundle.
const devApi = process.env.FOGLINK_DEV_API ?? "http://localhost:8787";
const isDev = process.env.NODE_ENV !== "production";

function apiOrigin(): string | null {
  const v = process.env.NEXT_PUBLIC_API_BASE;
  if (!v) return null;
  const u = new URL(v); // throws at build time on a malformed value, which is what we want
  if (u.protocol !== "https:" && !isDev) throw new Error("NEXT_PUBLIC_API_BASE must be https in production");
  return u.origin;
}

const api = apiOrigin();

// Next injects small inline scripts to hand the page over to React, and the theme boot script is inline,
// so script-src needs 'unsafe-inline' (a nonce would force every page to render per request). React's
// style attributes need 'unsafe-inline' for styles. Fonts are bundled, so font-src stays 'self'.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "font-src 'self'",
  "img-src 'self' data:",
  // The spoken answer is an audio file served by the API.
  `media-src 'self' blob:${api ? ` ${api}` : ""}${isDev ? " http://localhost:*" : ""}`,
  "worker-src 'self'",
  "manifest-src 'self'",
  `connect-src 'self'${api ? ` ${api}` : ""}${isDev ? " ws: http://localhost:*" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(isDev ? [] : ["upgrade-insecure-requests"]),
].join("; ");

/**
 * The response headers every page must be served with. A static export cannot send headers, so the CloudFront
 * response-headers policy carries these values; `next dev` serves them locally. Kept here as the one source.
 */
export const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(self), geolocation=(), payment=(), usb=(), interest-cohort=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
];

const config: NextConfig = {
  reactStrictMode: true,
  // Type-check the app's own sources; Next's generated route validator fails the unused-import checks once a
  // route handler (the manifest) exists.
  typescript: { tsconfigPath: "tsconfig.check.json" },
  poweredByHeader: false,
  // No extra rule files written into the project, and no development overlay badge.
  agentRules: false,
  devIndicators: false,
  // Request URLs can carry watch tokens; do not write them to the server log.
  logging: { incomingRequests: false },
  experimental: { agentUpgrade: false, agentFeedback: false },
  // The shared contract lives one folder up (../contracts); let the bundler resolve it.
  turbopack: { root: fileURLToPath(new URL("..", import.meta.url)) },
  outputFileTracingRoot: fileURLToPath(new URL("..", import.meta.url)),
  // Static export: every page becomes <path>/index.html, plus 404.html. Nothing assumes a server.
  ...(isDev
    ? {
        async headers() {
          return [{ source: "/:path*", headers: securityHeaders }];
        },
        async rewrites() {
          if (api) return [];
          return [{ source: "/api/:path*", destination: `${devApi}/api/:path*` }];
        },
      }
    : { output: "export" as const }),
  trailingSlash: true,
  // In development the /api proxy must receive paths as written (no slash added), so the backend sees /api/health.
  skipTrailingSlashRedirect: isDev,
  images: { unoptimized: true },
};

export default config;
