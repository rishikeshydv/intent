import { NextRequest } from "next/server";

export const runtime = "nodejs";

type RouteParams = { path: string[] };
type Ctx = { params: Promise<RouteParams> };

function getApiBase(): string {
  // Prefer runtime env (works on Railway for Docker builds).
  const base =
    process.env.API_BASE ||
    process.env.NEXT_PUBLIC_API_BASE ||
    "http://127.0.0.1:8000";
  return base.replace(/\/+$/, "");
}

function hopByHopHeader(name: string): boolean {
  // https://www.rfc-editor.org/rfc/rfc7230#section-6.1
  const n = name.toLowerCase();
  return (
    n === "connection" ||
    n === "keep-alive" ||
    n === "proxy-authenticate" ||
    n === "proxy-authorization" ||
    n === "te" ||
    n === "trailer" ||
    n === "transfer-encoding" ||
    n === "upgrade" ||
    n === "host" ||
    n === "content-length"
  );
}

async function proxy(req: NextRequest, ctx: Ctx): Promise<Response> {
  const params = await ctx.params;
  const base = getApiBase();
  const path = (params.path || []).map(encodeURIComponent).join("/");
  const url = new URL(`${base}/${path}${req.nextUrl.search}`);

  const headers = new Headers();
  req.headers.forEach((value, key) => {
    if (hopByHopHeader(key)) return;
    headers.set(key, value);
  });

  // Optional server-side API key (keeps secrets out of client JS).
  const serverKey =
    process.env.UI_API_KEY ||
    process.env.API_KEY ||
    process.env.NEXT_PUBLIC_API_KEY ||
    "";
  if (serverKey && !headers.has("x-api-key")) headers.set("x-api-key", serverKey);

  const method = req.method.toUpperCase();
  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer();

  const upstream = await fetch(url, {
    method,
    headers,
    body,
    cache: "no-store",
    redirect: "manual",
  });

  const outHeaders = new Headers(upstream.headers);
  outHeaders.delete("content-length");
  outHeaders.set("cache-control", "no-store");

  return new Response(upstream.body, {
    status: upstream.status,
    headers: outHeaders,
  });
}

export async function GET(req: NextRequest, ctx: Ctx) {
  return proxy(req, ctx);
}
export async function POST(req: NextRequest, ctx: Ctx) {
  return proxy(req, ctx);
}
export async function PUT(req: NextRequest, ctx: Ctx) {
  return proxy(req, ctx);
}
export async function PATCH(req: NextRequest, ctx: Ctx) {
  return proxy(req, ctx);
}
export async function DELETE(req: NextRequest, ctx: Ctx) {
  return proxy(req, ctx);
}
export async function OPTIONS(req: NextRequest, ctx: Ctx) {
  return proxy(req, ctx);
}
