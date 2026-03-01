"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetch } from "../../lib/api";
import { Badge, Card, CardBody, CardHeader, Mono } from "../../components/ui";

type ExampleRow = {
  token: string;
  url: string;
  updated_at: string;
  created_at: string;
  build_id?: string;
  repo?: string;
  title: string;
  score?: number | null;
  summary?: string;
  verification_ok?: boolean;
};

export default function ExamplesPage() {
  const [rows, setRows] = useState<ExampleRow[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      try {
        const res = await apiFetch<{ examples: ExampleRow[] }>("/public/examples?limit=10");
        if (!cancelled) setRows(Array.isArray(res.examples) ? res.examples : []);
      } catch (e: any) {
        if (!cancelled) setErr(String(e?.message ?? e));
      }
    };

    load();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="animate-fadeUp">
      <div className="mb-6">
        <div className="text-xs font-medium uppercase tracking-[0.2em] text-ink-500">Intent Examples</div>
        <h1 className="mt-2 font-display text-3xl font-semibold tracking-tight text-ink-900">
          Public build gallery
        </h1>
        <p className="mt-2 max-w-2xl text-sm text-ink-600">
          Real anonymized agent runs you can open, inspect, and copy from.
        </p>
      </div>

      {err ? (
        <Card className="mb-4">
          <CardBody>
            <div className="text-sm text-red-700">{err}</div>
          </CardBody>
        </Card>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2">
        {rows.map((r) => (
          <Card key={r.token}>
            <CardHeader
              title={String(r.title || "Feature proposal")}
              subtitle={r.updated_at ? new Date(r.updated_at).toLocaleString() : ""}
              right={<Badge tone={r.verification_ok ? "ok" : "warn"}>{r.verification_ok ? "passed" : "failed"}</Badge>}
            />
            <CardBody>
              <div className="space-y-2 text-sm text-ink-700">
                <div className="line-clamp-3">{String(r.summary || "No summary available.")}</div>
                <div className="flex flex-wrap items-center gap-2 text-xs text-ink-500">
                  {r.repo ? <Mono>{String(r.repo)}</Mono> : null}
                  {typeof r.score === "number" ? <span>score {Number(r.score).toFixed(3)}</span> : null}
                  {r.build_id ? <span>run {String(r.build_id)}</span> : null}
                </div>
                <div className="pt-1">
                  <Link href={`/share/${encodeURIComponent(r.token)}`} className="text-sm font-medium text-ink-900 underline">
                    Open shared run
                  </Link>
                </div>
              </div>
            </CardBody>
          </Card>
        ))}
      </div>

      {!rows.length && !err ? (
        <Card>
          <CardBody>
            <div className="text-sm text-ink-600">
              No public examples yet. Publish a run from the run detail page to show it here.
            </div>
          </CardBody>
        </Card>
      ) : null}
    </main>
  );
}
