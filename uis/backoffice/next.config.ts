import type { NextConfig } from "next";

const dev = process.env.NODE_ENV !== "production";

/** The API addresses the browser may call, and the same ones over WebSocket. */
const apis = [
  process.env.NEXT_PUBLIC_API_URL,
  process.env.NEXT_PUBLIC_INVENTORY_API_URL,
  process.env.NEXT_PUBLIC_TELEMETRY_ENDPOINT,
]
  .filter((url) => url && URL.canParse(url))
  .map((url) => new URL(url!).origin);
const connect = [...new Set(apis.flatMap((origin) => [origin, origin.replace(/^http/, "ws")]))];

// The session token is in localStorage, so a script from elsewhere must not run, or send it anywhere but the API.
// Next.js writes inline scripts, hence 'unsafe-inline'. Its dev server also needs eval and its own WebSocket.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  `connect-src 'self' ${connect.join(" ")}${dev ? " ws://localhost:*" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  poweredByHeader: false,
  images: { unoptimized: true }, // not used, and its endpoint had the worst advisories of 2026 (A06, A10)
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "no-referrer" }, // /reset-password?token=...
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
