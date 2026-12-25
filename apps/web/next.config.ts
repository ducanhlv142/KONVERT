import type { NextConfig } from "next";

// The browser only talks to this origin; /api is proxied to FastAPI. That keeps the session
// cookie first-party and CORS out of the picture. (Rewrites are resolved at build time.)
const api = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  // For the Docker image. It needs links, which Windows allows only to administrators.
  output: process.platform === "win32" ? undefined : "standalone",
  compress: false, // gzip would buffer Server-Sent Events
  poweredByHeader: false,
  experimental: { proxyTimeout: 600_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
};

export default config;
