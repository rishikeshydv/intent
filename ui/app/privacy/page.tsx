import Link from "next/link";
import type { ReactNode } from "react";
import { Badge } from "../../components/ui";

export const metadata = {
  title: "Privacy Policy · intent.ai",
};

function Block(props: { title: string; children: ReactNode; accent?: string }) {
  return (
    <div className="relative overflow-hidden rounded-2xl bg-white/85 p-5 ring-1 ring-black/10">
      {props.accent ? <div className={`pointer-events-none absolute -right-10 -top-10 h-24 w-24 rounded-full blur-2xl ${props.accent}`} /> : null}
      <h2 className="relative font-display text-xl font-semibold tracking-tight text-ink-900">{props.title}</h2>
      <div className="relative mt-2 text-sm leading-relaxed text-ink-700">{props.children}</div>
    </div>
  );
}

export default function PrivacyPage() {
  return (
    <main className="animate-fadeUp">
      <section className="relative mb-8 overflow-hidden rounded-3xl bg-gradient-to-br from-white/95 via-white/80 to-cobalt-500/12 p-7 ring-1 ring-black/10 md:p-9">
        <div className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-cobalt-500/16 blur-3xl" />
        <div className="pointer-events-none absolute -left-12 bottom-0 h-44 w-44 rounded-full bg-acid-500/16 blur-3xl" />
        <div className="relative">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">Legal</Badge>
            <Badge tone="ok">Effective: February 21, 2026</Badge>
          </div>
          <h1 className="mt-3 font-display text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Privacy Policy
          </h1>
          <p className="mt-3 max-w-4xl text-sm leading-relaxed text-ink-600">
            This policy explains what data Intent collects, why it is processed, and how users can exercise privacy rights.
            Where enterprise agreements provide stricter terms, those terms control.
          </p>
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-2">
        <Block title="What We Collect" accent="bg-cobalt-500/20">
          <ul className="list-disc space-y-1 pl-5">
            <li>Account data like name, email, and authentication metadata.</li>
            <li>Integration data including provider and repository connection details.</li>
            <li>Authorized content inputs and generated run artifacts.</li>
            <li>Operational telemetry used for reliability and abuse prevention.</li>
          </ul>
        </Block>
        <Block title="How We Use Data" accent="bg-acid-500/20">
          <ul className="list-disc space-y-1 pl-5">
            <li>Deliver analysis, planning, and code-assist workflows.</li>
            <li>Authenticate users and enforce runtime security mode policies.</li>
            <li>Detect abuse, investigate incidents, and improve product quality.</li>
            <li>Communicate service updates and support responses.</li>
          </ul>
        </Block>
      </section>

      <section className="mb-8 rounded-3xl bg-white/82 p-5 ring-1 ring-black/10">
        <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Data Governance</div>
        <div className="mt-4 grid gap-3 md:grid-cols-3">
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Sharing</div>
            <div className="mt-1 text-sm text-ink-800">
              We do not sell personal data. Data may be shared with subprocessors for service operation or legal obligations.
            </div>
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Retention</div>
            <div className="mt-1 text-sm text-ink-800">
              Data is retained only as needed for service delivery, security, compliance, and contractual obligations.
            </div>
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Transfers</div>
            <div className="mt-1 text-sm text-ink-800">
              For cross-border processing, legal and technical safeguards are applied as required by applicable law.
            </div>
          </div>
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-[1.05fr_0.95fr]">
        <div className="rounded-3xl bg-gradient-to-br from-white/90 to-cobalt-500/8 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Your Rights and Requests</div>
          <div className="mt-4 space-y-3 text-sm text-ink-700">
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Depending on region, you may request access, correction, deletion, or restriction of personal data.
            </div>
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              We verify request authenticity before processing privacy requests.
            </div>
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Policy updates will be posted with a revised effective date.
            </div>
          </div>
        </div>

        <div className="rounded-3xl bg-white/85 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Contact</div>
          <div className="mt-3 text-sm text-ink-700">
            Submit privacy requests at <span className="font-medium text-ink-900">privacy@tryintent.dev</span>.
          </div>
          <div className="mt-4 grid gap-2 text-sm">
            <Link href="/dpa" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Data Processing Addendum
            </Link>
            <Link href="/incident-response" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Incident Response
            </Link>
            <Link href="/terms" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Terms of Service
            </Link>
          </div>
        </div>
      </section>

      <section className="mb-[-3.5rem] rounded-2xl bg-white/80 px-4 py-3 ring-1 ring-black/10 text-sm text-ink-700">
        Continued use after policy updates indicates acceptance of the latest version.
      </section>
    </main>
  );
}
