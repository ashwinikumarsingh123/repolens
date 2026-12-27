import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

// Vercel uses the Render origin at runtime. Keep local development on the existing FastAPI URL.
const backend =
  process.env.REPOLENS_API_URL ||
  (process.env.VERCEL ? undefined : process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000");
const readPath = /^\/api\/(?:health|repos(?:\/[\w-]+(?:\/graph)?)?|jobs\/[\w-]+\/stream)$/;

async function forward(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const analyze = pathname === "/api/repos/analyze";
  if (!analyze && !readPath.test(pathname)) {
    return Response.json({ detail: "Unknown API endpoint." }, { status: 404 });
  }
  if (request.method !== (analyze ? "POST" : "GET") && request.method !== "HEAD") {
    return Response.json({ detail: "Method not allowed." }, { status: 405 });
  }
  if (analyze && request.headers.get("content-type")?.split(";")[0] !== "application/json") {
    return Response.json({ detail: "Expected a JSON repository URL." }, { status: 415 });
  }
  if (!backend) {
    return Response.json({ detail: "The hosted RepoLens API is not configured." }, { status: 503 });
  }

  try {
    const upstream = await fetch(new URL(pathname + search, backend), {
      method: request.method,
      headers: analyze ? { "Content-Type": "application/json" } : undefined,
      body: analyze ? await request.text() : undefined,
      cache: "no-store",
      redirect: "error",
      signal: request.signal,
    });

    // Preserve progress events and keepalives as they arrive, including on long jobs.
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "application/json",
        "Cache-Control": "no-store, no-transform",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    return Response.json({ detail: "The RepoLens API is unavailable on the host." }, { status: 502 });
  }
}

export { forward as GET, forward as HEAD, forward as POST };
