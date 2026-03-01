import Link from "next/link";
import type { ReactNode } from "react";
import { Badge } from "../../components/ui";

export const metadata = {
  title: "Terms of Service · intent.ai",
};

function Clause(props: { title: string; children: ReactNode; n: number }) {
  return (
    <div className="rounded-2xl bg-white/85 p-5 ring-1 ring-black/10">
      <div className="inline-flex items-center gap-2 rounded-full bg-ink-100 px-2.5 py-1 text-xs font-medium text-ink-700">
        Clause {props.n}
      </div>
      <h2 className="mt-2 font-display text-xl font-semibold tracking-tight text-ink-900">{props.title}</h2>
      <div className="mt-2 text-sm leading-relaxed text-ink-700">{props.children}</div>
    </div>
  );
}

export default function TermsPage() {
  return (
    <main className="animate-fadeUp">
      <section className="relative mb-8 overflow-hidden rounded-3xl bg-gradient-to-br from-white/95 via-white/84 to-acid-500/12 p-7 ring-1 ring-black/10 md:p-9">
        <div className="pointer-events-none absolute -right-16 -top-10 h-52 w-52 rounded-full bg-acid-500/18 blur-3xl" />
        <div className="pointer-events-none absolute -left-14 bottom-0 h-44 w-44 rounded-full bg-cobalt-500/14 blur-3xl" />
        <div className="relative">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">Legal</Badge>
            <Badge tone="ok">Effective: February 21, 2026</Badge>
          </div>
          <h1 className="mt-3 font-display text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Terms of Service
          </h1>
          <p className="mt-3 max-w-4xl text-sm leading-relaxed text-ink-600">
            These Terms govern use of Intent. By using the service, you accept these Terms and any applicable order form.
            If terms conflict, the signed agreement controls.
          </p>
        </div>
      </section>

      <section className="mb-8 rounded-3xl bg-white/82 p-5 ring-1 ring-black/10">
        <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Agreement Snapshot</div>
        <div className="mt-4 grid gap-3 md:grid-cols-4">
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">You control integrations and repo scope.</div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">AI outputs require human review before merge.</div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">Abusive or unlawful use is prohibited.</div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">Liability is contractually limited.</div>
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-2">
        <Clause n={1} title="Eligibility and Account Responsibility">
          You must be authorized to connect data sources and repositories. You are responsible for your account, API
          actions, and all approvals executed from your workspace.
        </Clause>
        <Clause n={2} title="Acceptable Use">
          <ul className="list-disc space-y-1 pl-5">
            <li>No unlawful, deceptive, or abusive use of the platform.</li>
            <li>No attempts to bypass security controls or approval gates.</li>
            <li>No submission of data you lack legal rights to process.</li>
          </ul>
        </Clause>
        <Clause n={3} title="Integrations and Repository Actions">
          Connected systems are user-selected. Processing behavior depends on the active security mode. PR creation is
          available only in PR-scoped mode and requires explicit confirmation.
        </Clause>
        <Clause n={4} title="AI Outputs and Validation">
          Output quality can vary. You are responsible for testing, policy checks, and deployment decisions before any
          merge to production environments.
        </Clause>
        <Clause n={5} title="Intellectual Property">
          You retain rights in your data and repositories. Intent retains rights to the service and underlying platform.
        </Clause>
        <Clause n={6} title="Suspension and Termination">
          Intent may suspend service for material breach, security risk, legal obligation, or non-payment. You may stop
          using the service at any time, subject to contractual commitments.
        </Clause>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-[1.05fr_0.95fr]">
        <div className="rounded-3xl bg-gradient-to-br from-white/90 to-cobalt-500/8 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Disclaimers and Liability</div>
          <div className="mt-4 space-y-3 text-sm text-ink-700">
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Service is provided on an "as is" and "as available" basis, to the maximum extent allowed by law.
            </div>
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Intent does not guarantee error-free outputs or uninterrupted availability.
            </div>
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Aggregate liability is limited to fees paid in the previous 12 months, or USD 100 for free-tier users.
            </div>
          </div>
        </div>

        <div className="rounded-3xl bg-white/85 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Policy Links</div>
          <div className="mt-3 text-sm text-ink-700">
            Questions: <span className="font-medium text-ink-900">info@tryintent.dev</span>
          </div>
          <div className="mt-4 grid gap-2 text-sm">
            <Link href="/privacy" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Privacy Policy
            </Link>
            <Link href="/dpa" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Data Processing Addendum
            </Link>
            <Link href="/incident-response" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Incident Response
            </Link>
          </div>
        </div>
      </section>

      <section className="mb-[-3.5rem] rounded-2xl bg-white/80 px-4 py-3 ring-1 ring-black/10 text-sm text-ink-700">
        We may update these Terms over time; continued use after updates indicates acceptance.
      </section>
    </main>
  );
}
