"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { apiFetch } from "../../../lib/api";
import { subscribeAgentLogs, type AgentLogRow } from "../../../lib/sse";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  Divider,
  Input,
  Label,
  Mono,
} from "../../../components/ui";
import { PatchEditor, type PatchPayload } from "../../../components/patch_editor";
import { InlineRichText, RichText } from "../../../components/rich_text";

type AgentRun = {
  id: string;
  created_at: string;
  status: string;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
};

type PatchArtifact = {
  id: string;
  created_at: string;
  payload: PatchPayload;
};

type PatchBaseArtifact = {
  files: Array<{ path: string; base_content: string }>;
};

type ReviewPackArtifact = {
  id: string;
  created_at: string;
  payload: any;
};

type VerificationArtifact = {
  id: string;
  created_at: string;
  kind?: string;
  payload: any;
};

type DecisionPackArtifact = {
  id: string;
  created_at: string;
  payload: any;
};

type SharePayload = {
  token: string;
  url: string;
  is_public: boolean;
  created_at: string;
  updated_at: string;
  snapshot?: any;
};

async function fireConfetti() {
  const mod = await import("canvas-confetti");
  const confetti = mod.default;
  const base = {
    origin: { y: 0.65 },
    startVelocity: 40,
    ticks: 220,
    zIndex: 9999,
  };

  confetti({ ...base, particleCount: 90, spread: 70, scalar: 1.0 });
  confetti({ ...base, particleCount: 55, spread: 110, scalar: 0.9 });
  confetti({ ...base, particleCount: 40, spread: 140, scalar: 0.8 });
}

export default function RunPage() {
  const params = useParams();
  const router = useRouter();
  const id = String(params.id);

  const [run, setRun] = useState<AgentRun | null>(null);
  const [logs, setLogs] = useState<AgentLogRow[]>([]);
  const [patchArt, setPatchArt] = useState<PatchArtifact | null>(null);
  const [patch, setPatch] = useState<PatchPayload | null>(null);
  const [patchBaseByPath, setPatchBaseByPath] = useState<Record<string, string>>({});
  const [patchBaseLoaded, setPatchBaseLoaded] = useState(false);
  const [reviewArt, setReviewArt] = useState<ReviewPackArtifact | null>(null);
  const [verifyArt, setVerifyArt] = useState<VerificationArtifact | null>(null);
  const [decisionArt, setDecisionArt] = useState<DecisionPackArtifact | null>(null);

  const [email, setEmail] = useState("");
  const [draft, setDraft] = useState(true);
  const [confirmationToken, setConfirmationToken] = useState("");
  const [confirmationExpiresAt, setConfirmationExpiresAt] = useState("");
  const [prUrl, setPrUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [share, setShare] = useState<SharePayload | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");

  const lastLogId = useRef(0);
  const prUrlRef = useRef<string | null>(null);
  const confettiForPrRef = useRef<string | null>(null);

  const topFeature = useMemo(() => {
    const tf = (run?.output as any)?.top_feature;
    return tf && typeof tf === "object" ? (tf as any) : null;
  }, [run]);

  const runMode = useMemo(() => {
    const inp = (run?.input as any)?.security_mode;
    const out = (run?.output as any)?.security_mode;
    const m = String(inp || out || "mode2").toLowerCase();
    return m;
  }, [run]);

  const canCreatePrInMode = runMode === "mode2";

  useEffect(() => {
    prUrlRef.current = prUrl;
  }, [prUrl]);

  useEffect(() => {
    if (!prUrl) return;
    if (confettiForPrRef.current === prUrl) return;
    confettiForPrRef.current = prUrl;
    fireConfetti().catch(() => {});
  }, [prUrl]);

  useEffect(() => {
    const saved = localStorage.getItem("intent.email") ?? "";
    if (saved) setEmail(saved);
  }, []);

  useEffect(() => {
    setPatchBaseByPath({});
    setPatchBaseLoaded(false);
  }, [id]);

  useEffect(() => {
    if (!id) return;

    let sub: { close: () => void } | null = null;

    const tick = async () => {
      try {
        const r = await apiFetch<AgentRun>(`/agent/runs/${encodeURIComponent(id)}`);
        setRun(r);
        const runPrUrl = (r?.output as any)?.pr_url;
        if (runPrUrl && String(runPrUrl) && prUrlRef.current !== String(runPrUrl)) {
          setPrUrl(String(runPrUrl));
        }

        const p = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/patch`);
        if (p?.payload && !patchArt) {
          setPatchArt(p as PatchArtifact);
          setPatch((p as PatchArtifact).payload);
        }
        if (p?.payload && !patchBaseLoaded) {
          const pb = await apiFetch<PatchBaseArtifact>(`/agent/runs/${encodeURIComponent(id)}/patch/base`);
          const m: Record<string, string> = {};
          for (const f of pb?.files ?? []) {
            if (!f?.path) continue;
            m[String(f.path)] = String(f.base_content || "");
          }
          setPatchBaseByPath(m);
          setPatchBaseLoaded(true);
        }

        const rp = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/review_pack`);
        if (rp?.payload) {
          setReviewArt(rp as ReviewPackArtifact);
        }

        const dp = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/decision_pack`);
        if (dp?.payload) {
          setDecisionArt(dp as DecisionPackArtifact);
        }

        const v = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/verification`);
        if (v?.payload) {
          setVerifyArt(v as VerificationArtifact);
        }

        const s = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/share`);
        if (s?.token) {
          setShare(s as SharePayload);
        }
      } catch (e: any) {
        setErr(String(e?.message ?? e));
      }
    };

    tick();
    const poll = setInterval(tick, 2500);

    sub = subscribeAgentLogs(
      id,
      lastLogId.current,
      (row) => {
        lastLogId.current = Math.max(lastLogId.current, row.id);
        setLogs((prev) => [...prev, row].slice(-500));
      },
      (e) => {
        console.error(e);
      },
    );

    return () => {
      clearInterval(poll);
      sub?.close();
    };
  }, [id]);

  async function createPr() {
    setErr(null);
    setPrUrl(null);
    if (!canCreatePrInMode) {
      setErr(`PR creation is disabled in ${runMode}.`);
      return;
    }
    if (!email) {
      setErr("Missing email (go back and set Identity email).");
      return;
    }
    if (!patch) {
      setErr("No patch available yet.");
      return;
    }
    if (!confirmationToken.trim()) {
      setErr("Approve PR action first (mode2 confirmation required).");
      return;
    }

    setBusy("pr");
    try {
      const res = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/pr`, {
        method: "POST",
        json: {
          email,
          draft,
          patch,
          confirmation_token: confirmationToken.trim(),
        },
      });
      const url = res?.pr?.html_url ? String(res.pr.html_url) : null;
      setPrUrl(url);
      setConfirmationToken("");
      setConfirmationExpiresAt("");
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  }

  async function approvePrAction() {
    setErr(null);
    if (!email) {
      setErr("Missing email.");
      return;
    }
    if (!canCreatePrInMode) {
      setErr(`PR approval is not required in ${runMode}.`);
      return;
    }
    setBusy("approve-pr");
    try {
      const res = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/pr/approve`, {
        method: "POST",
        json: { email, ttl_minutes: 20 },
      });
      setConfirmationToken(String(res?.confirmation_token || ""));
      setConfirmationExpiresAt(String(res?.expires_at || ""));
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  }

  async function createShareLink(isPublic = false) {
    setErr(null);
    setBusy("share");
    try {
      const res = await apiFetch<SharePayload>(`/agent/runs/${encodeURIComponent(id)}/share`, {
        method: "POST",
        json: { public: isPublic },
      });
      setShare(res);
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  }

  async function setSharePublic(nextPublic: boolean) {
    setErr(null);
    setBusy("share-public");
    try {
      const res = await apiFetch<SharePayload>(
        `/agent/runs/${encodeURIComponent(id)}/share/publish`,
        {
          method: "POST",
          json: { public: nextPublic },
        },
      );
      setShare((prev) => ({ ...(prev || ({} as SharePayload)), ...res }));
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  }

  async function inviteTeammate() {
    setErr(null);
    const teammate = inviteEmail.trim();
    if (!teammate) {
      setErr("Enter teammate email first.");
      return;
    }
    setBusy("invite");
    try {
      const res = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/invite`, {
        method: "POST",
        json: { teammate_email: teammate, inviter_email: email || undefined },
      });
      const s = await apiFetch<any>(`/agent/runs/${encodeURIComponent(id)}/share`);
      if (s?.token) setShare(s as SharePayload);
      const mailto = String(res?.mailto_url || "");
      if (mailto) {
        window.location.href = mailto;
      }
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  }

  async function downloadDecisionPackMarkdown() {
    setErr(null);
    try {
      const md = await apiFetch<string>(
        `/agent/runs/${encodeURIComponent(id)}/decision_pack/markdown`,
      );
      const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
      const u = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = u;
      a.download = `decision-pack-${id.slice(0, 8)}.md`;
      a.click();
      URL.revokeObjectURL(u);
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    }
  }

  return (
    <main className="animate-fadeUp">
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <div className="text-xs font-medium uppercase tracking-[0.22em] text-ink-500">
            Agent Run
          </div>
          <div className="mt-1 font-display text-2xl font-semibold tracking-tight text-ink-900">
            Run Detail
          </div>
          <div className="mt-2 text-sm text-ink-600">
            <Mono>{id}</Mono>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="ghost" onClick={() => router.push("/")}>Back</Button>
          <Badge
            tone={
              run?.status === "failed"
                ? "bad"
                : run?.status === "awaiting_review"
                  ? "ok"
                  : "neutral"
            }
          >
            {run?.status ?? "loading"}
          </Badge>
        </div>
      </div>

      {err ? (
        <div className="mb-4 rounded-xl bg-red-500/10 px-3 py-2 text-sm text-red-800 ring-1 ring-red-600/20">
          {err}
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Overview" subtitle="What the agent is doing and why" />
          <CardBody>
            <div className="grid gap-3">
              <div className="grid gap-1">
                <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                  Created
                </div>
                <div className="text-sm text-ink-800">
                  {run?.created_at ? new Date(run.created_at).toLocaleString() : "..."}
                </div>
              </div>

              <div className="grid gap-1">
                <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                  Repo
                </div>
                <div className="text-sm text-ink-800">
                  <Mono>{(run?.output as any)?.repo ?? "(not set)"}</Mono>
                </div>
              </div>

              <div className="grid gap-1">
                <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                  Security Mode
                </div>
                <div className="text-sm text-ink-800">
                  <Badge tone="neutral">{runMode}</Badge>
                </div>
              </div>

              {topFeature ? (
                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Top Feature
                  </div>
                  <div className="mt-2 text-sm font-medium text-ink-900">
                    {String(topFeature.title ?? "")}
                  </div>
                  <div className="mt-1 text-sm text-ink-600">
                    {String(topFeature.rationale ?? "")}
                  </div>
                </div>
              ) : null}

              <Divider />

              <div className="grid gap-2">
                <Label>Email (for PR)</Label>
                <Input value={email} onChange={setEmail} placeholder="you@domain.com" />
                <div className="flex items-center gap-3">
                  <label className="flex items-center gap-2 text-sm text-ink-700">
                    <input
                      type="checkbox"
                      checked={draft}
                      onChange={(e) => setDraft(e.target.checked)}
                    />
                    Create as draft PR
                  </label>
                </div>
                <Button onClick={createPr} disabled={busy === "pr" || !patch || !canCreatePrInMode}>
                  {busy === "pr" ? "Creating PR..." : "Create PR from Patch"}
                </Button>
                {canCreatePrInMode ? (
                  <div className="grid gap-2 rounded-xl bg-ink-50 px-3 py-2 text-sm text-ink-700 ring-1 ring-black/10">
                    <div>
                      Mode2 requires explicit per-run confirmation before PR creation.
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button variant="ghost" onClick={approvePrAction} disabled={busy === "approve-pr"}>
                        {busy === "approve-pr" ? "Approving..." : "Approve PR Action"}
                      </Button>
                      {confirmationToken ? <Badge tone="ok">Confirmed</Badge> : <Badge tone="warn">Not confirmed</Badge>}
                    </div>
                    {confirmationExpiresAt ? (
                      <div className="text-xs text-ink-500">
                        Expires: {new Date(confirmationExpiresAt).toLocaleString()}
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <div className="rounded-xl bg-amber-400/15 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-600/30">
                    PR creation is disabled in <Mono>{runMode}</Mono>.
                  </div>
                )}
                {prUrl ? (
                  <div className="rounded-xl bg-acid-400/20 px-3 py-2 text-sm text-ink-800 ring-1 ring-acid-600/30">
                    PR created:{" "}
                    <a
                      className="underline"
                      href={prUrl}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {prUrl}
                    </a>
                  </div>
                ) : null}
              </div>

              <Divider />

              <div className="grid gap-2">
                <Label>Shareable Review Link</Label>
                {share?.url ? (
                  <div className="rounded-xl bg-ink-50 px-3 py-2 text-sm text-ink-800 ring-1 ring-black/10">
                    <a href={share.url} className="underline" target="_blank" rel="noreferrer">
                      {share.url}
                    </a>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <Button
                        variant="ghost"
                        onClick={() => {
                          navigator.clipboard?.writeText(share.url);
                        }}
                      >
                        Copy Link
                      </Button>
                      <label className="flex items-center gap-2 text-sm text-ink-700">
                        <input
                          type="checkbox"
                          checked={!!share.is_public}
                          onChange={(e) => setSharePublic(e.target.checked)}
                          disabled={busy === "share-public"}
                        />
                        Publish in <Mono>/examples</Mono>
                      </label>
                    </div>
                  </div>
                ) : (
                  <Button onClick={() => createShareLink(false)} disabled={busy === "share"}>
                    {busy === "share" ? "Creating link..." : "Create Share Link"}
                  </Button>
                )}

                <div className="mt-1 grid gap-2">
                  <Label>Invite teammate to review</Label>
                  <Input
                    value={inviteEmail}
                    onChange={setInviteEmail}
                    placeholder="teammate@company.com"
                  />
                  <Button onClick={inviteTeammate} disabled={busy === "invite"}>
                    {busy === "invite" ? "Preparing invite..." : "Invite Teammate"}
                  </Button>
                </div>
              </div>
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="Live Logs"
            subtitle="Streaming output from the agent run"
            right={<Badge tone="neutral">{logs.length}</Badge>}
          />
          <CardBody>
            <div className="max-h-[520px] overflow-auto rounded-2xl bg-ink-900 p-3 font-mono text-[12px] text-ink-50 ring-1 ring-black/10">
              {logs.length === 0 ? (
                <div className="text-ink-300">Waiting for logs...</div>
              ) : (
                logs.map((l) => (
                  <div key={l.id} className="mb-2">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className={levelColor(l.level)}>[{l.level}]</span>
                      <span className="text-ink-200">
                        {new Date(l.created_at).toLocaleTimeString()}
                      </span>
                      <span className="text-ink-50">{l.message}</span>
                    </div>
                    {l.data && Object.keys(l.data).length ? (
                      <pre className="mt-1 whitespace-pre-wrap text-ink-200">
                        {JSON.stringify(l.data, null, 2)}
                      </pre>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          </CardBody>
        </Card>
      </div>

      <div className="my-8">
        <Divider />
      </div>

      {decisionArt?.payload ? (
        <Card className="mb-6">
          <CardHeader
            title="Decision Pack"
            subtitle="Spec + tasks from fresh feedback for PM review"
            right={<Badge tone="ok">ready</Badge>}
          />
          <CardBody>
            <div className="grid gap-4">
              <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                  Proposal
                </div>
                <div className="mt-2 text-sm font-medium text-ink-900">
                  {String(decisionArt.payload.title || "Feature proposal")}
                </div>
                <div className="mt-1 text-sm text-ink-700">
                  <RichText text={String(decisionArt.payload.rationale || "(no rationale)")} />
                </div>
              </div>

              {Array.isArray(decisionArt.payload.tasks) && decisionArt.payload.tasks.length ? (
                <div>
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Tasks
                  </div>
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-800">
                    {decisionArt.payload.tasks.slice(0, 12).map((t: any, i: number) => (
                      <li key={i}>
                        <InlineRichText text={String(t)} />
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {decisionArt.payload.deliberation ? (
                <div className="grid gap-3 rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Structured Deliberation
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="rounded-xl bg-white p-3 ring-1 ring-black/5">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">Problem</div>
                      <div className="mt-2 text-sm text-ink-800">
                        <RichText text={String(decisionArt.payload.deliberation?.problem_statement || "(not set)")} />
                      </div>
                      <div className="mt-2 text-xs text-ink-600">
                        Affected: {String(decisionArt.payload.deliberation?.who_is_affected || "(not set)")}
                      </div>
                    </div>
                    <div className="rounded-xl bg-white p-3 ring-1 ring-black/5">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">Scope</div>
                      <div className="mt-2 flex flex-wrap gap-2 text-xs">
                        <Badge tone="neutral">
                          {String(decisionArt.payload.deliberation?.scope?.class || "unknown")}
                        </Badge>
                        <Badge tone="neutral">
                          blast: {String(decisionArt.payload.deliberation?.blast_radius?.level || "unknown")}
                        </Badge>
                        {typeof decisionArt.payload.deliberation?.confidence_0_1 === "number" ? (
                          <Badge tone="neutral">
                            conf {(Number(decisionArt.payload.deliberation.confidence_0_1) * 100).toFixed(0)}%
                          </Badge>
                        ) : null}
                      </div>
                      {Array.isArray(decisionArt.payload.deliberation?.codebase_areas) &&
                      decisionArt.payload.deliberation.codebase_areas.length ? (
                        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink-800">
                          {decisionArt.payload.deliberation.codebase_areas.slice(0, 6).map((x: any, i: number) => (
                            <li key={i}>
                              <InlineRichText text={String(x)} />
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    {Array.isArray(decisionArt.payload.deliberation?.why_build) &&
                    decisionArt.payload.deliberation.why_build.length ? (
                      <div>
                        <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                          Why Build
                        </div>
                        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-800">
                          {decisionArt.payload.deliberation.why_build.slice(0, 4).map((x: any, i: number) => (
                            <li key={i}>
                              <InlineRichText text={String(x)} />
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    {Array.isArray(decisionArt.payload.deliberation?.why_not_now) &&
                    decisionArt.payload.deliberation.why_not_now.length ? (
                      <div>
                        <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                          Why Not / Risks
                        </div>
                        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-800">
                          {decisionArt.payload.deliberation.why_not_now.slice(0, 4).map((x: any, i: number) => (
                            <li key={i}>
                              <InlineRichText text={String(x)} />
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                  {decisionArt.payload.deliberation?.smallest_safe_change ? (
                    <div className="rounded-xl bg-white p-3 ring-1 ring-black/5">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Smallest Safe Change
                      </div>
                      <div className="mt-2 text-sm text-ink-800">
                        <RichText text={String(decisionArt.payload.deliberation.smallest_safe_change)} />
                      </div>
                    </div>
                  ) : null}
                  {Array.isArray(decisionArt.payload.repo_impact_hypothesis?.likely_files) &&
                  decisionArt.payload.repo_impact_hypothesis.likely_files.length ? (
                    <div className="rounded-xl bg-white p-3 ring-1 ring-black/5">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Repo Impact Hypothesis (Likely Files)
                      </div>
                      <div className="mt-2 grid gap-2">
                        {decisionArt.payload.repo_impact_hypothesis.likely_files.slice(0, 8).map((f: any, i: number) => (
                          <div key={i} className="rounded-xl bg-ink-50 p-2 ring-1 ring-black/5">
                            <div className="text-sm font-medium text-ink-900">
                              <Mono>{String(f?.path || "(unknown file)")}</Mono>
                            </div>
                            {f?.why ? (
                              <div className="mt-1 text-xs text-ink-600">{String(f.why)}</div>
                            ) : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-2">
                <Button variant="ghost" onClick={downloadDecisionPackMarkdown}>
                  Export Markdown
                </Button>
              </div>
            </div>
          </CardBody>
        </Card>
      ) : null}

      {reviewArt?.payload ? (
        <Card className="mb-6">
          <CardHeader
            title="Review Pack"
            subtitle="What changed, how to test, and what to look at before PR"
            right={<Badge tone="ok">ready</Badge>}
          />
          <CardBody>
            <div className="grid gap-4">
              {reviewArt.payload.summary ? (
                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Summary
                  </div>
                  <div className="mt-2 text-sm text-ink-800">
                    <RichText text={String(reviewArt.payload.summary)} />
                  </div>
                </div>
              ) : null}

              {Array.isArray(reviewArt.payload.what_changed) && reviewArt.payload.what_changed.length ? (
                <div>
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    What Changed
                  </div>
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-800">
                    {reviewArt.payload.what_changed.slice(0, 12).map((x: any, i: number) => (
                      <li key={i}>
                        <InlineRichText text={String(x)} />
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {reviewArt.payload.scope_check ? (
                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Scope Check
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2 text-xs">
                    {reviewArt.payload.scope_check?.requested_scope_class ? (
                      <Badge tone="neutral">
                        requested: {String(reviewArt.payload.scope_check.requested_scope_class)}
                      </Badge>
                    ) : null}
                    <Badge tone="neutral">
                      actual files: {String(reviewArt.payload.scope_check?.actual_changed_files ?? 0)}
                    </Badge>
                    {typeof reviewArt.payload.scope_check?.within_requested_scope === "boolean" ? (
                      <Badge tone={reviewArt.payload.scope_check.within_requested_scope ? "ok" : "warn"}>
                        {reviewArt.payload.scope_check.within_requested_scope ? "within scope" : "scope exceeded"}
                      </Badge>
                    ) : null}
                  </div>
                  {Array.isArray(reviewArt.payload.scope_check?.repo_impact_hypothesis?.likely_files) &&
                  reviewArt.payload.scope_check.repo_impact_hypothesis.likely_files.length ? (
                    <div className="mt-3 grid gap-2">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Expected Likely Files
                      </div>
                      {reviewArt.payload.scope_check.repo_impact_hypothesis.likely_files
                        .slice(0, 6)
                        .map((f: any, i: number) => (
                          <div key={i} className="rounded-xl bg-white p-2 ring-1 ring-black/5">
                            <div className="text-sm text-ink-900">
                              <Mono>{String(f?.path || "(unknown)")}</Mono>
                            </div>
                            {f?.why ? <div className="mt-1 text-xs text-ink-600">{String(f.why)}</div> : null}
                          </div>
                        ))}
                    </div>
                  ) : null}
                  {reviewArt.payload.scope_check?.context_quality ? (
                    <div className="mt-3 rounded-xl bg-white p-3 ring-1 ring-black/5">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Context Quality Telemetry
                      </div>
                      <div className="mt-2 flex flex-wrap gap-2 text-xs">
                        <Badge tone="neutral">
                          retrieved {String(reviewArt.payload.scope_check.context_quality?.retrieval_selected_count ?? 0)}
                        </Badge>
                        <Badge tone="neutral">
                          patch files {String(reviewArt.payload.scope_check.context_quality?.patch_file_count ?? 0)}
                        </Badge>
                        <Badge tone="neutral">
                          overlap {String(reviewArt.payload.scope_check.context_quality?.overlap_count ?? 0)}
                        </Badge>
                        {typeof reviewArt.payload.scope_check.context_quality?.retrieval_hit_rate_on_patch_files === "number" ? (
                          <Badge tone="neutral">
                            hit rate{" "}
                            {Math.round(
                              Number(reviewArt.payload.scope_check.context_quality.retrieval_hit_rate_on_patch_files) * 100,
                            )}
                            %
                          </Badge>
                        ) : null}
                      </div>
                      {Array.isArray(reviewArt.payload.scope_check.context_quality?.patch_files_not_in_retrieval) &&
                      reviewArt.payload.scope_check.context_quality.patch_files_not_in_retrieval.length ? (
                        <div className="mt-2 text-xs text-ink-600">
                          Patch files outside retrieved context:{" "}
                          {reviewArt.payload.scope_check.context_quality.patch_files_not_in_retrieval
                            .slice(0, 5)
                            .map((x: any) => String(x))
                            .join(", ")}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}

              {reviewArt.payload.how_to_test ? (
                <div>
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    How To Test
                  </div>
                  {Array.isArray(reviewArt.payload.how_to_test?.commands) &&
                  reviewArt.payload.how_to_test.commands.length ? (
                    <div className="mt-2 grid gap-2">
                      {reviewArt.payload.how_to_test.commands.slice(0, 6).map((c: any, i: number) => {
                        const cmd = String(c?.cmd ?? "");
                        return (
                          <div key={i} className="rounded-2xl bg-ink-900 p-3 ring-1 ring-black/10">
                            <div className="flex items-center justify-between gap-3">
                              <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-300">
                                Command
                              </div>
                              <Button
                                variant="ghost"
                                onClick={() => {
                                  navigator.clipboard?.writeText(cmd);
                                }}
                              >
                                Copy
                              </Button>
                            </div>
                            <pre className="mt-2 whitespace-pre-wrap font-mono text-[12px] text-ink-50">
                              {cmd}
                            </pre>
                            {c?.why ? (
                              <div className="mt-2 text-sm text-ink-200">
                                <span className="text-ink-300">Why:</span> {String(c.why)}
                              </div>
                            ) : null}
                            {c?.expected ? (
                              <div className="mt-1 text-sm text-ink-200">
                                <span className="text-ink-300">Expected:</span> {String(c.expected)}
                              </div>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  ) : null}

                  {Array.isArray(reviewArt.payload.how_to_test?.manual_steps) &&
                  reviewArt.payload.how_to_test.manual_steps.length ? (
                    <ul className="mt-3 list-decimal space-y-1 pl-5 text-sm text-ink-800">
                      {reviewArt.payload.how_to_test.manual_steps.slice(0, 8).map((x: any, i: number) => (
                        <li key={i}>
                          <InlineRichText text={String(x)} />
                        </li>
                      ))}
                    </ul>
                  ) : null}

                  {Array.isArray(reviewArt.payload.how_to_test?.notes) &&
                  reviewArt.payload.how_to_test.notes.length ? (
                    <div className="mt-3 rounded-2xl bg-ink-50 p-3 text-sm text-ink-700 ring-1 ring-black/10">
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Notes
                      </div>
                      <ul className="mt-2 list-disc space-y-1 pl-5">
                        {reviewArt.payload.how_to_test.notes.slice(0, 8).map((x: any, i: number) => (
                          <li key={i}>
                            <InlineRichText text={String(x)} />
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {reviewArt.payload.facts?.verification ? (
                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Verification
                  </div>
                  <div className="mt-2 text-sm text-ink-800">
                    {String(reviewArt.payload.facts.verification.summary ?? "(no summary)")}
                  </div>
                  {Array.isArray(reviewArt.payload.facts.verification.outputs) &&
                  reviewArt.payload.facts.verification.outputs.length ? (
                    <div className="mt-2 grid gap-1 text-sm text-ink-700">
                      {reviewArt.payload.facts.verification.outputs.slice(0, 6).map((o: any, i: number) => (
                        <div key={i}>
                          <Mono>{String(o?.label ?? "check")}</Mono>{" "}
                          <span className="text-ink-500">exit</span>{" "}
                          <Mono>{String(o?.code ?? "")}</Mono>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}

              {reviewArt.payload.facts?.diff_stat ? (
                <div className="rounded-2xl bg-ink-900 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-300">
                    Diff Stat
                  </div>
                  <pre className="mt-2 whitespace-pre-wrap font-mono text-[12px] text-ink-50">
                    {String(reviewArt.payload.facts.diff_stat)}
                  </pre>
                </div>
              ) : null}
            </div>
          </CardBody>
        </Card>
      ) : (
        <Card className="mb-6">
          <CardHeader
            title="Review Pack"
            subtitle="Preparing an explanation of what changed and how to test"
            right={<Badge tone="neutral">pending</Badge>}
          />
          <CardBody>
            <div className="text-sm text-ink-600">
              {runMode === "mode0"
                ? "Mode0 does not access codebases, so no review pack is generated."
                : "This will appear once the agent has generated a patch and collected verification + diff facts."}
            </div>
          </CardBody>
        </Card>
      )}

      {verifyArt?.payload ? (
        <Card className="mb-6">
          <CardHeader
            title="Verification (Latest)"
            subtitle="The most recent test/build output the agent ran"
            right={
              <Badge tone={verifyArt.payload.ok ? "ok" : "warn"}>
                {verifyArt.payload.ok ? "passed" : "failed"}
              </Badge>
            }
          />
          <CardBody>
            <div className="grid gap-3">
              <div className="text-sm text-ink-800">
                {String(verifyArt.payload.summary ?? "(no summary)")}
              </div>
              {Array.isArray(verifyArt.payload.outputs) && verifyArt.payload.outputs.length ? (
                <div className="grid gap-2">
                  {verifyArt.payload.outputs.slice(0, 6).map((o: any, i: number) => (
                    <div key={i} className="rounded-2xl bg-ink-900 p-3 ring-1 ring-black/10">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-300">
                          {String(o?.label ?? "check")}
                        </div>
                        <div className="text-xs text-ink-200">
                          exit <Mono className="text-ink-50">{String(o?.code ?? "")}</Mono>
                        </div>
                      </div>
                      {Array.isArray(o?.cmd) ? (
                        <pre className="mt-2 whitespace-pre-wrap font-mono text-[12px] text-ink-50">
                          {String(o.cmd.join(" "))}
                        </pre>
                      ) : null}
                      {o?.output ? (
                        <pre className="mt-2 max-h-[220px] overflow-auto whitespace-pre-wrap font-mono text-[12px] text-ink-200">
                          {String(o.output)}
                        </pre>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          </CardBody>
        </Card>
      ) : null}

      {patch ? <PatchEditor patch={patch} onChange={setPatch} baseByPath={patchBaseByPath} /> : null}

      {!patch ? (
        <Card>
          <CardHeader
            title="Patch"
            subtitle="Generated patch will appear here once ready"
          />
          <CardBody>
            <div className="text-sm text-ink-500">
              {runMode === "mode0"
                ? "Mode0 intentionally skips code generation and patch output."
                : "No patch yet. When the run reaches "}
              {runMode === "mode0" ? null : <Mono>awaiting_review</Mono>}
              {runMode === "mode0" ? null : ", the patch editor will load."}
            </div>
          </CardBody>
        </Card>
      ) : null}
    </main>
  );
}

function levelColor(level: string): string {
  if (level === "error") return "text-red-300";
  if (level === "warn") return "text-amber-300";
  return "text-acid-400";
}
