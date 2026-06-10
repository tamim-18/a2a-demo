import type { NextConfig } from "next";

const AGENT_BASE = process.env.AGENT_BASE || "http://localhost:9000";

const nextConfig: NextConfig = {
  async rewrites() {
    // Proxy /api/agent/* and /ws to the Python A2A host. Browser talks to
    // Next.js only — no CORS, no double-port for the user.
    return [
      { source: "/api/agent/:path*", destination: `${AGENT_BASE}/api/:path*` },
    ];
  },
};

export default nextConfig;
