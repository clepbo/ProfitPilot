import type { NextConfig } from "next";

// The browser only ever talks to this origin. Requests to /api/* are proxied
// server-side to the Django API, so session cookies stay first-party and the
// API needs no CORS rules. BACKEND_URL is a server-only variable.
const backendUrl = process.env.BACKEND_URL ?? "http://localhost:8000";

const isDev = process.env.NODE_ENV !== "production";

// Browsers upload data files straight to object storage with short-lived
// signed URLs, so the storage endpoint must be allowed in connect-src.
// Server-only and read at build time: the S3 API origin of the bucket, e.g.
// https://<account>.r2.cloudflarestorage.com (see docs/DEPLOYMENT.md).
function storageOrigin(): string {
  const raw = process.env.STORAGE_UPLOAD_ORIGIN ?? (isDev ? "http://localhost:8333" : "");
  if (!raw) return "";
  try {
    return new URL(raw).origin;
  } catch {
    throw new Error(`STORAGE_UPLOAD_ORIGIN is not a valid URL: ${raw}`);
  }
}
const uploadOrigin = storageOrigin();

// Next.js injects small inline scripts, so 'unsafe-inline' is needed until
// nonce-based CSP is added. The dev server additionally needs 'unsafe-eval'.
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  `connect-src 'self'${uploadOrigin ? ` ${uploadOrigin}` : ""}${isDev ? " ws:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "same-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
  },
};

export default nextConfig;
