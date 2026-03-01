import Link from "next/link";
import type { ReactNode } from "react";
import { Badge } from "../../components/ui";

export const metadata = {
  title: "Data Processing Addendum · intent.ai",
};

function Clause(props: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-2xl bg-white/85 p-5 ring-1 ring-black/10">
      <h2 className="font-display text-xl font-semibold tracking-tight text-ink-900">{props.title}</h2>
      <div className="mt-2 text-sm leading-relaxed text-ink-700">{props.children}</div>
    </div>
  );
}

export default function DpaPage() {
  return (
    <main className="animate-fadeUp">
      <section className="relative mb-8 overflow-hidden rounded-3xl bg-gradient-to-br from-white/95 via-white/85 to-cobalt-500/10 p-7 ring-1 ring-black/10 md:p-9">
        <div className="pointer-events-none absolute -right-12 -top-10 h-52 w-52 rounded-full bg-cobalt-500/16 blur-3xl" />
        <div className="pointer-events-none absolute -left-10 bottom-0 h-40 w-40 rounded-full bg-acid-500/14 blur-3xl" />
        <div className="relative">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">Legal</Badge>
            <Badge tone="ok">Effective: February 21, 2026</Badge>
          </div>
          <h1 className="mt-3 font-display text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Data Processing Addendum (DPA)
          </h1>
          <p className="mt-3 max-w-4xl text-sm leading-relaxed text-ink-600">
            This DPA describes how Intent processes personal data for customers using feedback ingestion, reasoning, and
            optional repository workflows. Contract-specific terms in signed agreements supersede this summary where applicable.
          </p>
        </div>
      </section>

      <section className="mb-8 rounded-3xl bg-white/80 p-5 ring-1 ring-black/10">
        <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">DPA at a Glance</div>
        <div className="mt-4 grid gap-3 md:grid-cols-4">
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Controller</div>
            <div className="mt-1 text-sm font-medium text-ink-900">Customer</div>
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Processor</div>
            <div className="mt-1 text-sm font-medium text-ink-900">Intent</div>
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Purpose</div>
            <div className="mt-1 text-sm font-medium text-ink-900">Service delivery + security</div>
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">Retention</div>
            <div className="mt-1 text-sm font-medium text-ink-900">Minimized by policy</div>
          </div>
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-2">
        <Clause title="Roles and Instructions">
          Customer is the data controller and determines lawful processing basis. Intent acts as processor and processes
          personal data only under customer instruction, service delivery needs, security operations, and legal obligations.
        </Clause>
        <Clause title="Subject Matter and Duration">
          Processing covers ingestion, analysis artifacts, and optional repository artifacts under the selected security mode.
          Processing duration is tied to service usage plus required retention for security, fraud prevention, and law.
        </Clause>
      </section>

      <section className="mb-8 rounded-3xl bg-gradient-to-br from-white/90 via-white/80 to-acid-500/10 p-5 ring-1 ring-black/10">
        <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Processing Lifecycle</div>
        <div className="mt-4 grid gap-3 md:grid-cols-4">
          <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">1. Collect</div>
            <div className="mt-1 text-sm text-ink-800">Authorized data arrives through connected providers.</div>
          </div>
          <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">2. Process</div>
            <div className="mt-1 text-sm text-ink-800">Reasoning and artifact generation run under active mode policy.</div>
          </div>
          <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">3. Govern</div>
            <div className="mt-1 text-sm text-ink-800">Sensitive actions are gated and auditable per run.</div>
          </div>
          <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
            <div className="text-xs uppercase tracking-[0.12em] text-ink-500">4. Retire</div>
            <div className="mt-1 text-sm text-ink-800">Deletion and retention controls apply by policy and contract.</div>
          </div>
        </div>
      </section>

      <section className="mb-[-3rem] grid gap-4 lg:grid-cols-2">
        <Clause title="Data Categories">
          <ul className="list-disc space-y-1 pl-5">
            <li>Identity and account data (email, integration state, account metadata).</li>
            <li>Feedback content and metadata from authorized sources.</li>
            <li>Repository metadata and generated patch artifacts when repo mode is enabled.</li>
            <li>Operational and security logs for reliability and incident response.</li>
          </ul>
        </Clause>
        <Clause title="Subprocessors and Transfers">
          Intent may use subprocessors for hosting and model operations. Cross-border transfer safeguards are applied
          according to applicable law and contractual requirements.
        </Clause>
        <Clause title="Security Measures">
          Controls include encryption in transit, access controls, server-side credential storage, runtime policy gating,
          and event logging for sensitive operations.
        </Clause>
        <Clause title="Deletion and Incident Support">
          Customers may request deletion of credentials and service artifacts subject to legal retention requirements.
          For confirmed incidents affecting customer data, Intent provides notification and remediation updates.
        </Clause>
      </section>

    </main>
  );
}
