import { apiUrl } from "./api";

const API_KEY = process.env.NEXT_PUBLIC_API_KEY ?? "";
const SESSION_TOKEN_KEY = "intent.session.token";

export type AgentLogRow = {
  id: number;
  created_at: string;
  level: "info" | "warn" | "error" | string;
  message: string;
  data: Record<string, unknown>;
};

function parseSseChunks(
  buf: string,
  onEvent: (evt: { event?: string; data?: string }) => void,
): { rest: string } {
  const parts = buf.split("\n\n");
  const complete = parts.slice(0, -1);
  const rest = parts[parts.length - 1] ?? "";

  for (const chunk of complete) {
    const lines = chunk.split("\n");
    let event: string | undefined;
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) event = line.slice("event:".length).trim();
      if (line.startsWith("data:")) dataLines.push(line.slice("data:".length).trim());
    }
    const data = dataLines.length ? dataLines.join("\n") : undefined;
    onEvent({ event, data });
  }

  return { rest };
}

export function subscribeAgentLogs(
  agentRunId: string,
  afterId: number,
  onLog: (row: AgentLogRow) => void,
  onError?: (err: unknown) => void,
): { close: () => void } {
  const sessionToken =
    typeof window !== "undefined"
      ? (window.localStorage.getItem(SESSION_TOKEN_KEY) ?? "").trim()
      : "";
  const url = apiUrl(
    `/agent/runs/${encodeURIComponent(agentRunId)}/events?after_id=${afterId}`,
  );

  // EventSource cannot send Authorization headers. Only use it for truly public streams.
  if (!API_KEY && !sessionToken) {
    const es = new EventSource(url);
    const handler = (ev: MessageEvent) => {
      try {
        onLog(JSON.parse(ev.data) as AgentLogRow);
      } catch (e) {
        onError?.(e);
      }
    };

    es.addEventListener("log", handler as EventListener);
    es.onerror = (e) => onError?.(e);

    return {
      close: () => {
        es.removeEventListener("log", handler as EventListener);
        es.close();
      },
    };
  }

  // With an API key, we stream via fetch so we can send headers.
  const ac = new AbortController();

  (async () => {
    try {
      const res = await fetch(apiUrl(`/agent/runs/${agentRunId}/events?after_id=${afterId}`), {
        headers: {
          Accept: "text/event-stream",
          ...(API_KEY ? { "X-API-Key": API_KEY } : {}),
          ...(sessionToken ? { Authorization: `Bearer ${sessionToken}` } : {}),
        },
        signal: ac.signal,
        cache: "no-store",
      });

      if (!res.ok || !res.body) {
        throw new Error(`${res.status} ${res.statusText}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parsed = parseSseChunks(buf, ({ event, data }) => {
          if (event !== "log" || !data) return;
          try {
            onLog(JSON.parse(data) as AgentLogRow);
          } catch (e) {
            onError?.(e);
          }
        });
        buf = parsed.rest;
      }
    } catch (e) {
      if ((e as any)?.name === "AbortError") return;
      onError?.(e);
    }
  })();

  return { close: () => ac.abort() };
}
