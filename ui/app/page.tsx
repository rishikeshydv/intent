"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, GitBranch, Mail, ShieldCheck, Zap } from "lucide-react";

export default function HomePage() {
  const [hasSession, setHasSession] = useState(false);

  useEffect(() => {
    const readSession = () => {
      try {
        setHasSession(!!window.localStorage.getItem("intent.session.token"));
      } catch {
        setHasSession(false);
      }
    };
    readSession();
    window.addEventListener("storage", readSession);
    return () => window.removeEventListener("storage", readSession);
  }, []);

  return (
    <main className="animate-fadeUp">
      <section className="mb-10">
        <div className="relative overflow-hidden rounded-3xl border border-black/10 bg-gradient-to-br from-[#fffaf4] via-[#fffefc] to-[#eef7ff] p-5 shadow-soft md:p-8">
          <div className="pointer-events-none absolute -left-16 top-10 h-40 w-40 rounded-full bg-[#ffc887]/18 blur-3xl" />
          <div className="pointer-events-none absolute right-4 top-6 h-32 w-32 rounded-full bg-[#8fd1ff]/14 blur-3xl" />
          <div className="pointer-events-none absolute bottom-8 left-1/3 h-24 w-24 rounded-full bg-[#b9f49f]/12 blur-2xl" />

          <div className="relative max-w-5xl">
            <div className="inline-flex items-center gap-2 rounded-full border border-black/10 bg-white/90 px-3 py-1 text-xs font-medium font-semibold text-ink-600">
              <span className="inline-flex h-1.5 w-1.5 rounded-full bg-acid-500" />
              For founders who outgrew no-code
            </div>

            <h1 className="mt-5 max-w-4xl font-display text-[2.8rem] font-semibold leading-[0.92] tracking-tight text-ink-900 sm:text-[3.6rem] md:text-[4.9rem]">
              You talk to customers.
              <br />
              <span className="text-ink-500">Your dev doesn't.</span>
            </h1>

            <p className="mt-4 max-w-2xl text-sm leading-relaxed text-ink-600 md:text-base">
              You validated the idea. You have paying users. But every feature they ask for gets lost between your inbox, a Slack message, and a half-written ticket. Intent reads your feedback and opens the PR — you just approve it.
            </p>

            <div className="mt-6 flex flex-wrap items-center gap-2">
              {!hasSession ? (
                <Link
                  href="/console"
                  className="inline-flex items-center gap-2 rounded-xl bg-ink-900 px-3.5 py-2 text-sm font-medium text-ink-0 hover:bg-ink-800"
                >
                  Start Intent
                  <ArrowRight className="h-4 w-4" />
                </Link>
              ) : (
                <Link
                  href="/console#runs"
                  className="inline-flex items-center gap-2 rounded-xl bg-ink-900 px-3.5 py-2 text-sm font-medium text-ink-0 hover:bg-ink-800"
                >
                  Open Dashboard
                  <ArrowRight className="h-4 w-4" />
                </Link>
              )}
              <Link
                href="/examples"
                className="inline-flex items-center gap-2 rounded-xl bg-white px-3.5 py-2 text-sm font-medium text-ink-800 ring-1 ring-black/10 hover:bg-ink-50"
              >
                See Real Runs
              </Link>
              <Link
                href="/security"
                className="inline-flex items-center gap-2 rounded-xl bg-white px-3.5 py-2 text-sm font-medium text-ink-800 ring-1 ring-black/10 hover:bg-ink-50"
              >
                Security & Trust
              </Link>
            </div>

            <div className="mt-9 max-w-4xl rounded-3xl border border-black/10 bg-white/88 p-4 shadow-soft md:p-5">
              <div className="mb-3 flex items-center justify-between gap-3">
                <div className="text-xs font-medium uppercase tracking-[0.16em] text-ink-500">Built for graduates of</div>
                <div className="text-xs text-ink-500">Now shipping real PRs</div>
              </div>

              <div className="relative overflow-hidden rounded-2xl border border-black/10 bg-gradient-to-br from-white via-[#f9fbff] to-[#f6fffb] p-5 md:p-6">
                <div className="pointer-events-none absolute left-8 top-6 h-20 w-20 rounded-full bg-[#8fd1ff]/12 blur-2xl" />
                <div className="pointer-events-none absolute right-8 top-8 h-16 w-16 rounded-full bg-[#ffc887]/12 blur-2xl" />
                <div className="pointer-events-none absolute bottom-6 left-1/2 h-16 w-16 -translate-x-1/2 rounded-full bg-[#b9f49f]/10 blur-2xl" />

                <div className="relative">
                  <div className="mb-5 inline-flex items-center gap-2 rounded-full bg-white/90 px-3 py-1 text-[11px] font-medium uppercase tracking-[0.16em] text-ink-600 ring-1 ring-black/10">
                    <span className="inline-flex h-1.5 w-1.5 rounded-full bg-acid-500" />
                    You validated the idea. Now ship what customers ask.
                  </div>

                  <div className="flex flex-wrap items-center gap-3">
                    {[
                      { src: "/logo/lovable.png", alt: "Lovable", w: 100, h: 28 },
                      { src: "/logo/bolt.png",    alt: "Bolt",    w: 80,  h: 28 },
                      { src: "/logo/v0.svg",      alt: "v0",      w: 44,  h: 28 },
                      { src: "/logo/replit.png",  alt: "Replit",  w: 80,  h: 28 },
                      { src: "/logo/cursor.png",  alt: "Cursor",  w: 88,  h: 28 },
                    ].map(({ src, alt, w, h }) => (
                      <div
                        key={alt}
                        className="flex h-10 items-center justify-center rounded-xl border border-black/10 bg-white px-3 shadow-[0_4px_10px_rgba(0,0,0,0.04)]"
                      >
                        <Image src={src} alt={alt} width={w} height={h} className="h-5 w-auto object-contain opacity-80" />
                      </div>
                    ))}

                    <div className="flex items-center gap-1.5 text-ink-300">
                      <ArrowRight className="h-4 w-4" />
                    </div>

                    <div className="flex h-10 items-center justify-center gap-2 rounded-xl border border-black/10 bg-ink-900 px-3 shadow-[0_4px_10px_rgba(0,0,0,0.10)]">
                      <Image src="/logo/github.svg" alt="GitHub" width={18} height={18} className="h-4 w-4 invert" />
                      <span className="text-xs font-semibold text-white">Pull Request</span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section id="how" className="mb-[-3rem]">
        <div className="relative overflow-hidden rounded-3xl border border-black/10 bg-white/85 p-6 shadow-soft md:p-8">
          <div className="pointer-events-none absolute -right-20 -top-20 h-56 w-56 rounded-full bg-cobalt-500/10 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -left-20 h-56 w-56 rounded-full bg-acid-500/10 blur-3xl" />

          <div className="relative">
            <div className="text-xs font-medium uppercase tracking-[0.22em] text-ink-500">How it works</div>
            <div className="mt-2 font-display text-3xl font-semibold tracking-tight text-ink-900 md:text-[2.25rem]">
              One loop. Inbox to PR.
            </div>
            <p className="mt-3 max-w-2xl text-sm leading-relaxed text-ink-600">
              Intent handles every step between what your customers say and what your devs review.
            </p>
          </div>

          <div className="relative mt-6 overflow-hidden rounded-3xl border border-black/10 bg-gradient-to-br from-white via-ink-50/70 to-[#eef7ff] p-4 md:p-5">
            <div className="pointer-events-none absolute inset-0 opacity-25 [background-image:linear-gradient(to_right,rgba(0,0,0,0.03)_1px,transparent_1px),linear-gradient(to_bottom,rgba(0,0,0,0.03)_1px,transparent_1px)] [background-size:24px_24px]" />

            <div className="relative grid gap-4">
              <div className="rounded-2xl border border-black/10 bg-white/82 p-3.5 shadow-[0_8px_22px_rgba(0,0,0,0.04)]">
                <div className="grid gap-3 lg:grid-cols-[11rem_1fr] lg:items-center">
                  <div className="flex items-center gap-2 rounded-2xl bg-ink-50 px-3 py-2.5 ring-1 ring-black/10">
                    <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-cobalt-500/15 text-cobalt-700">
                      <Mail className="h-4 w-4" />
                    </span>
                    <div>
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Input</div>
                      <div className="text-sm font-semibold text-ink-900">Customer inbox</div>
                    </div>
                  </div>

                  <div className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr] md:items-center">
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Sources</div>
                      <div className="mt-2 flex flex-wrap gap-2 text-xs">
                        <span className="rounded-full bg-ink-50 px-2 py-1 ring-1 ring-black/10">Gmail</span>
                        <span className="rounded-full bg-ink-50 px-2 py-1 ring-1 ring-black/10">Outlook</span>
                        <span className="rounded-full bg-ink-50 px-2 py-1 ring-1 ring-black/10">Slack</span>
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Filter noise</div>
                      <div className="mt-2 space-y-1.5">
                        <div className="h-2 rounded-full bg-ink-900/10" />
                        <div className="h-2 w-[82%] rounded-full bg-ink-900/10" />
                        <div className="h-2 w-[64%] rounded-full bg-[#8fd1ff]/45" />
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-ink-900 p-3 text-white shadow-[0_8px_20px_rgba(15,23,42,0.12)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-300">Output</div>
                      <div className="mt-2 text-sm font-semibold">What customers actually said</div>
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-black/10 bg-white/82 p-3.5 shadow-[0_8px_22px_rgba(0,0,0,0.04)]">
                <div className="grid gap-3 lg:grid-cols-[11rem_1fr] lg:items-center">
                  <div className="flex items-center gap-2 rounded-2xl bg-ink-50 px-3 py-2.5 ring-1 ring-black/10">
                    <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-acid-500/20 text-ink-900">
                      <Zap className="h-4 w-4" />
                    </span>
                    <div>
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Reasoning</div>
                      <div className="text-sm font-semibold text-ink-900">What to build next</div>
                    </div>
                  </div>

                  <div className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr] md:items-center">
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Find patterns</div>
                      <div className="mt-2 flex flex-wrap gap-2">
                        <span className="h-3 w-3 rounded-full bg-[#8fd1ff]" />
                        <span className="h-3 w-3 rounded-full bg-[#8fd1ff]" />
                        <span className="h-3 w-3 rounded-full bg-[#ffb86b]" />
                        <span className="h-3 w-3 rounded-full bg-[#b9f49f]" />
                        <span className="h-3 w-3 rounded-full bg-ink-900/65" />
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Rank by impact</div>
                      <div className="mt-2 space-y-1.5">
                        <div className="h-2 w-[92%] rounded-full bg-[#8fd1ff]" />
                        <div className="h-2 w-[77%] rounded-full bg-[#b9f49f]" />
                        <div className="h-2 w-[61%] rounded-full bg-[#ffb86b]" />
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">The right feature</div>
                      <div className="mt-2 h-2 rounded-full bg-ink-100">
                        <div className="h-full w-[88%] rounded-full bg-gradient-to-r from-[#8fd1ff] via-ink-900 to-[#b9f49f]" />
                      </div>
                      <div className="mt-2 text-xs text-ink-500">with the why included</div>
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-black/10 bg-white/82 p-3.5 shadow-[0_8px_22px_rgba(0,0,0,0.04)]">
                <div className="grid gap-3 lg:grid-cols-[11rem_1fr] lg:items-center">
                  <div className="flex items-center gap-2 rounded-2xl bg-ink-50 px-3 py-2.5 ring-1 ring-black/10">
                    <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-ink-900/10 text-ink-900">
                      <GitBranch className="h-4 w-4" />
                    </span>
                    <div>
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Execution</div>
                      <div className="text-sm font-semibold text-ink-900">Code, ready to review</div>
                    </div>
                  </div>

                  <div className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr] md:items-center">
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Step</div>
                      <div>
                        <div className="text-sm font-semibold text-ink-900">Read your repo</div>
                        <div className="mt-1 text-xs text-ink-500">understand existing code</div>
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Step</div>
                      <div>
                        <div className="text-sm font-semibold text-ink-900">Write the patch</div>
                        <div className="mt-1 text-xs text-ink-500">tested, retry if needed</div>
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-white p-3 shadow-[0_4px_14px_rgba(0,0,0,0.03)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Step</div>
                      <div>
                        <div className="text-sm font-semibold text-ink-900">Explain the diff</div>
                        <div className="mt-1 text-xs text-ink-500">in plain English</div>
                      </div>
                    </div>
                    <ArrowRight className="mx-auto hidden h-4 w-4 text-ink-350 md:block" />
                    <div className="flex min-h-[88px] flex-col justify-between rounded-2xl border border-black/10 bg-ink-900 p-3 text-white shadow-[0_8px_20px_rgba(15,23,42,0.12)]">
                      <div className="text-[11px] uppercase tracking-[0.14em] text-ink-300">Step</div>
                      <div>
                        <div className="text-sm font-semibold">PR, your approval</div>
                        <div className="mt-1 flex items-center gap-1 text-xs text-ink-200">
                          <ShieldCheck className="h-3.5 w-3.5" />
                          you decide to merge
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
