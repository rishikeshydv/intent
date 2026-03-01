// NOTE: In production (Railway) we cannot rely on build-time env for the API base
// because Next.js in Docker bakes NEXT_PUBLIC_* at build time. Instead, the UI
// calls a same-origin proxy route (`/api/proxy/*`) and the server route reads
// `process.env.API_BASE` at runtime.
const API_KEY = process.env.NEXT_PUBLIC_API_KEY ?? "";
const SESSION_TOKEN_KEY = "intent.session.token";

export function apiUrl(path: string): string {
  if (!path.startsWith("/")) path = `/${path}`;
  return `/api/proxy${path}`;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit & { json?: unknown } = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  if (API_KEY && !headers.has("X-API-Key")) headers.set("X-API-Key", API_KEY);
  if (typeof window !== "undefined" && !headers.has("Authorization")) {
    const tok = window.localStorage.getItem(SESSION_TOKEN_KEY) ?? "";
    if (tok) headers.set("Authorization", `Bearer ${tok}`);
  }

  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }

  const res = await fetch(apiUrl(path), {
    ...init,
    headers,
    body,
    cache: "no-store",
  });

  const contentType = res.headers.get("content-type") || "";
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      if (contentType.includes("application/json")) {
        const j = await res.json();
        const d = j?.detail;
        if (typeof d === "string") {
          detail = d;
        } else if (d && typeof d === "object") {
          const msg = typeof d.message === "string" ? d.message : "";
          const code = typeof d.code === "string" ? d.code : "";
          detail = [msg, code ? `(${code})` : ""].filter(Boolean).join(" ").trim() || JSON.stringify(d);
        } else {
          detail = JSON.stringify(j);
        }
      } else {
        detail = await res.text();
      }
    } catch {}
    throw new Error(detail);
  }

  if (contentType.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}
