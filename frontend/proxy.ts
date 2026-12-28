import { NextResponse, type NextRequest } from "next/server";
import { errorResponse, gateway, localHost } from "./lib/gateway";

export function proxy(req: NextRequest) {
  const port = process.env.SHIZHI_FRONTEND_PORT || process.env.PORT;
  if (!localHost(req.headers.get("host") || "", port)) {
    return errorResponse(403, "invalid_host", "请从本机地址打开拾知。");
  }
  if (req.nextUrl.pathname.startsWith("/api/")) {
    return gateway(req, {
      base: process.env.BACKEND_URL,
      port,
      demo: process.env.SHIZHI_DEMO === "1",
      development: process.env.NODE_ENV !== "production",
    });
  }
  if (req.method !== "GET" && req.method !== "HEAD") {
    return errorResponse(405, "read_only", "不支持这个操作。");
  }
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const dev = process.env.NODE_ENV === "development";
  const policy = [
    "default-src 'none'",
    "script-src 'self' 'nonce-" + nonce + "' 'strict-dynamic'" + (dev ? " 'unsafe-eval'" : ""),
    "style-src 'self' " + (dev ? "'unsafe-inline'" : "'nonce-" + nonce + "'"),
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'" + (dev ? " ws:" : ""),
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  const headers = new Headers(req.headers);
  headers.set("Content-Security-Policy", policy);
  headers.set("x-nonce", nonce);
  const page = NextResponse.next({ request: { headers } });
  page.headers.set("Content-Security-Policy", policy);
  const reading = process.env.NODE_ENV === "production" &&
    process.env.SHIZHI_DEMO !== "1" && req.method === "GET" &&
    ["/today", "/read", "/"].includes(req.nextUrl.pathname);
  page.headers.set(
    "Permissions-Policy",
    reading
      ? "camera=(), microphone=(self), geolocation=(), on-device-speech-recognition=(self)"
      : "camera=(), microphone=(), geolocation=()",
  );
  page.headers.set("Referrer-Policy", "no-referrer");
  page.headers.set("X-Content-Type-Options", "nosniff");
  page.headers.set("X-Frame-Options", "DENY");
  page.headers.set("Cache-Control", "private, no-store");
  return page;
}

export const config = { matcher: ["/((?!_next/static|_next/image|icon.svg|favicon.ico).*)"] };
