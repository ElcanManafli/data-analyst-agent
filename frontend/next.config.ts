import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  async headers() {
    const backend = new URL(process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").origin;
    const devSocket = process.env.NODE_ENV === "development" ? " ws://127.0.0.1:* ws://localhost:*" : "";
    return [
      {
        source: "/demo",
        headers: [{ key: "Content-Security-Policy",
          value: "default-src 'self'; script-src 'self' 'unsafe-inline'" +
            (process.env.NODE_ENV === "development" ? " 'unsafe-eval'" : "") +
            "; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' " +
            backend + devSocket + "; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'" }],
      },
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Strict-Transport-Security", value: "max-age=63072000" },
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
          { key: "Content-Security-Policy-Report-Only", value: "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; connect-src 'self' http://localhost:8000 https:; font-src 'self' data: https:; frame-ancestors 'self'; base-uri 'self'; form-action 'self'" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
