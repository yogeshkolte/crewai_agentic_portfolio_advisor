/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  // Allow LAN / phone dev access (http://<mac-ip>:3000) without Next.js 16 blocking /_next/static chunks.
  allowedDevOrigins: ["localhost", "127.0.0.1", "192.168.*.*", "10.*.*.*", "172.16.*.*", "*.local"],
  experimental: {
    agentUpgrade: "security",
  },
};

export default nextConfig;
