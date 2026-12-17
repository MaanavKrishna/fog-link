import type { NextConfig } from "next";
import { fileURLToPath } from "node:url";

// In development the browser calls /api on this origin and Next forwards it to the Python backend.
// In production NEXT_PUBLIC_API_BASE names the API origin and the browser calls it directly.
const devApi = process.env.FOGLINK_DEV_API ?? "http://localhost:8787";

const config: NextConfig = {
  reactStrictMode: true,
  // The shared contract lives one folder up (../contracts); let the bundler resolve it.
  turbopack: { root: fileURLToPath(new URL("..", import.meta.url)) },
  outputFileTracingRoot: fileURLToPath(new URL("..", import.meta.url)),
  async rewrites() {
    if (process.env.NEXT_PUBLIC_API_BASE) return [];
    return [{ source: "/api/:path*", destination: `${devApi}/api/:path*` }];
  },
};

export default config;
