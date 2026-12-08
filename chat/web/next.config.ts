import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // Phone / LAN access to `next dev` (http://<mac-ip>:3000); without it Next.js blocks dev assets.
  allowedDevOrigins: ["localhost", "127.0.0.1", "192.168.*.*", "10.*.*.*", "172.16.*.*", "*.local"],
  experimental: {
    agentUpgrade: "security",
    // Bulk CSV imports go through Server Actions; allow a little more than the 1 MB default.
    serverActions: { bodySizeLimit: "2mb" },
  },
};

export default nextConfig;
