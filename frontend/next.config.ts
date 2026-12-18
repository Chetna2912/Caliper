import type { NextConfig } from "next";

const staticExport = process.env.CALIPER_STATIC_EXPORT === "1";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  devIndicators: false,
  ...(staticExport
    ? {
        output: "export" as const,
        images: { unoptimized: true },
      }
    : {}),
};

export default nextConfig;
