import { NextResponse, type NextFetchEvent, type NextRequest } from "next/server";
import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

const isPublicRoute = createRouteMatcher([
  "/login(.*)",
  "/register(.*)",
  "/api(.*)",
  "/embed(.*)",
  "/widget.js",
]);

const protectDashboard = clerkMiddleware(async (auth, request) => {
  if (!isPublicRoute(request)) await auth.protect();
});

export default async function middleware(request: NextRequest, event: NextFetchEvent) {
  if (request.nextUrl.pathname.startsWith("/embed/")) {
    const widgetKey = request.nextUrl.pathname.split("/")[2];
    const apiBase = process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_BASE_URL;
    let frameAncestors = "'none'";
    if (apiBase && widgetKey) {
      try {
        const config = await fetch(`${apiBase}/public/widget/${encodeURIComponent(widgetKey)}/config`, {
          cache: "no-store", signal: AbortSignal.timeout(5000),
        });
        if (config.ok) {
          const data = await config.json();
          const domains: string[] = data.config.allowed_domains;
          const sources = domains.filter((domain) => domain === "*" || /^(?:\*\.)?[a-z0-9][a-z0-9.-]*$/.test(domain));
          frameAncestors = sources.includes("*") ? "*" : sources.map((domain) => `https://${domain} http://${domain}`).join(" ") || "'none'";
        }
      } catch {
        frameAncestors = "'none'";
      }
    }
    const response = NextResponse.next();
    response.headers.set("Content-Security-Policy", `frame-ancestors ${frameAncestors}`);
    response.headers.set("Cache-Control", "no-store");
    return response;
  }
  return protectDashboard(request, event);
}

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    // Always run for API routes
    "/(api|trpc)(.*)",
  ],
};
