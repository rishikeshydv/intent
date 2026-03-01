"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { apiFetch } from "../../../lib/api";
import { Badge, Card, CardBody, CardHeader, Divider, Mono } from "../../../components/ui";
import { InlineRichText, RichText } from "../../../components/rich_text";

type ShareResponse = {
  token: string;
  url: string;
  is_public: boolean;
  created_at: string;
  updated_at: string;
  snapshot: any;
};

export default function SharePage() {
  const params = useParams();
  const token = String(params.token || "");

  const [data, setData] = useState<ShareResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    const load = async () => {
      try {
        const r = await apiFetch<ShareResponse>(`/public/share/${encodeURIComponent(token)}`);
        if (!cancelled) setData(r);
      } catch (e: any) {
        if (!cancelled) setErr(String(e?.message ?? e));
      }
    };

    load();
    return () => {
      cancelled = true;
    };
  }, [token]);

  const snap = data?.snapshot || {};
  const feature = typeof snap.feature === "object" && snap.feature ? snap.feature : {};
  const review = typeof snap.review === "object" && snap.review ? snap.review : {};
  const how = typeof review.how_to_test === "object" && review.how_to_test ? review.how_to_test : {};
  const verify = typeof snap.verification === "object" && snap.verification ? snap.verification : {};

  if (err) {
    return (
      <main className="animate-fadeUp">
        <Card>
          <CardHeader title="Shared Run" subtitle="This link is unavailable" />
          <CardBody>
            <div className="text-sm text-ink-700">{err}</div>
          </CardBody>
        </Card>
      </main>
    );
  }

  if (!data) {
    return (
      <main className="animate-fadeUp">
        <Card>
          <CardHeader title="Shared Run" subtitle="Loading..." />
          <CardBody>
            <div className="text-sm text-ink-600">Fetching shared build output.</div>
          </CardBody>
        </Card>
      </main>
    );
  }

  return (
    <main className="animate-fadeUp">
      <div className="mb-6">
        <div className="text-xs font-medium uppercase tracking-[0.2em] text-ink-500">Intent Share</div>
        <h1 className="mt-2 font-display text-3xl font-semibold tracking-tight text-ink-900">
          {String(feature.title || "Feature proposal")}
        </h1>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-ink-600">
          <Badge tone={verify.ok ? "ok" : "warn"}>{verify.ok ? "verification passed" : "verification failed"}</Badge>
          {snap.repo ? <Mono>{String(snap.repo)}</Mono> : null}
          {typeof feature.score === "number" ? <span>score {Number(feature.score).toFixed(3)}</span> : null}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Why this was built" subtitle="Model-selected feature rationale" />
          <CardBody>
            <div className="text-sm text-ink-800">
              <RichText text={String(feature.rationale || "No rationale provided.")} />
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Summary" subtitle="What changed in this run" />
          <CardBody>
            <div className="text-sm text-ink-800">
              <RichText text={String(review.summary || "No summary provided.")} />
            </div>
            {Array.isArray(review.what_changed) && review.what_changed.length ? (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink-800">
                {review.what_changed.slice(0, 10).map((x: any, i: number) => (
                  <li key={i}>
                    <InlineRichText text={String(x)} />
                  </li>
                ))}
              </ul>
            ) : null}
          </CardBody>
        </Card>
      </div>

      <Card className="mt-6">
        <CardHeader title="How to test" subtitle="Quick validation steps" />
        <CardBody>
          {Array.isArray(how.commands) && how.commands.length ? (
            <div className="grid gap-2">
              {how.commands.slice(0, 6).map((c: any, i: number) => (
                <div key={i} className="rounded-2xl bg-ink-900 p-3 ring-1 ring-black/10">
                  <pre className="whitespace-pre-wrap font-mono text-[12px] text-ink-50">{String(c?.cmd || "")}</pre>
                  {c?.expected ? (
                    <div className="mt-1 text-sm text-ink-200">Expected: {String(c.expected)}</div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <div className="text-sm text-ink-600">No command checks were shared.</div>
          )}

          {Array.isArray(how.manual_steps) && how.manual_steps.length ? (
            <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm text-ink-800">
              {how.manual_steps.slice(0, 8).map((x: any, i: number) => (
                <li key={i}>
                  <InlineRichText text={String(x)} />
                </li>
              ))}
            </ol>
          ) : null}

          <Divider />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm">
            <div className="text-ink-600">
              Built with Intent <span className="text-ink-400">→</span>{" "}
              <a href="https://tryintent.dev" className="underline" target="_blank" rel="noreferrer">
                tryintent.dev
              </a>
            </div>
            <Link href="/examples" className="text-ink-800 underline">
              See more examples
            </Link>
          </div>
        </CardBody>
      </Card>
    </main>
  );
}
