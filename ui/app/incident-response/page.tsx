import Link from "next/link";
import { Badge } from "../../components/ui";

export const metadata = {
  title: "Incident Response · intent.ai",
};

function SeverityLane(props: { level: string; color: string; definition: string; target: string }) {
  return (
    <div className="rounded-2xl bg-white/85 p-4 ring-1 ring-black/10">
      <div className="flex items-center gap-2">
        <span className={`h-2.5 w-2.5 rounded-full ${props.color}`} />
        <span className="text-sm font-medium text-ink-900">{props.level}</span>
      </div>
      <div className="mt-2 text-sm text-ink-700">{props.definition}</div>
      <div className="mt-3 rounded-lg bg-ink-50 px-3 py-2 text-sm text-ink-700 ring-1 ring-black/10">
        {props.target}
      </div>
    </div>
  );
}

export default function IncidentResponsePage() {
  return (
    <main className="animate-fadeUp">
      <section className="relative mb-8 overflow-hidden rounded-3xl bg-gradient-to-br from-white/95 via-white/82 to-cobalt-500/10 p-7 ring-1 ring-black/10 md:p-9">
        <div className="pointer-events-none absolute -right-16 -top-10 h-52 w-52 rounded-full bg-cobalt-500/14 blur-3xl" />
        <div className="pointer-events-none absolute -left-14 bottom-0 h-44 w-44 rounded-full bg-acid-500/14 blur-3xl" />
        <div className="relative">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">Operations</Badge>
            <Badge tone="ok">Effective: February 21, 2026</Badge>
          </div>
          <h1 className="mt-3 font-display text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Incident Response Policy
          </h1>
          <p className="mt-3 max-w-4xl text-sm leading-relaxed text-ink-600">
            Intent applies a severity-based process for security and availability incidents, with defined ownership,
            containment procedures, and customer communication expectations.
          </p>
        </div>
      </section>

      <section className="mb-8">
        <div className="mb-3 text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Severity Model</div>
        <div className="grid gap-4 lg:grid-cols-3">
          <SeverityLane
            level="SEV-1"
            color="bg-red-600"
            definition="Active compromise, confirmed breach, or critical outage affecting core security or availability."
            target="Initial response target: within 30 minutes."
          />
          <SeverityLane
            level="SEV-2"
            color="bg-amber-500"
            definition="High-impact degradation with meaningful customer effect, but partial service remains available."
            target="Initial response target: within 2 hours."
          />
          <SeverityLane
            level="SEV-3"
            color="bg-cobalt-600"
            definition="Limited impact issue with workaround available or constrained blast radius."
            target="Initial response target: within 1 business day."
          />
        </div>
      </section>

      <section className="mb-8 rounded-3xl bg-white/84 p-5 ring-1 ring-black/10">
        <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Response Lifecycle</div>
        <div className="mt-4 grid gap-3 md:grid-cols-4">
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">
            <span className="font-medium text-ink-900">1. Detect + Triage:</span> On-call owner validates signal and assigns severity.
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">
            <span className="font-medium text-ink-900">2. Contain:</span> Access restrictions, rollback, or isolation reduces impact.
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">
            <span className="font-medium text-ink-900">3. Recover:</span> Root cause remediated and service integrity validated.
          </div>
          <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10 text-sm text-ink-800">
            <span className="font-medium text-ink-900">4. Review:</span> Post-incident analysis defines preventive controls.
          </div>
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
        <div className="rounded-3xl bg-gradient-to-br from-white/90 to-acid-500/8 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Communication Commitments</div>
          <div className="mt-4 space-y-3 text-sm text-ink-700">
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              For confirmed incidents involving customer data, affected customers are notified without undue delay.
            </div>
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Updates include known scope, mitigation status, and planned next communication window.
            </div>
            <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
              Material incidents receive a written post-incident summary after investigation.
            </div>
          </div>
        </div>

        <div className="rounded-3xl bg-white/85 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Contacts and References</div>
          <div className="mt-3 text-sm text-ink-700">
            Report incidents: <span className="font-medium text-ink-900">security@tryintent.dev</span>
          </div>
          <div className="mt-4 grid gap-2 text-sm">
            <Link href="/security" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Security Overview
            </Link>
            <Link href="/privacy" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Privacy Policy
            </Link>
            <Link href="/dpa" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Data Processing Addendum
            </Link>
            <Link href="/terms" className="rounded-lg bg-ink-50 px-3 py-2 text-ink-900 ring-1 ring-black/10 hover:bg-white">
              Terms of Service
            </Link>
          </div>
        </div>
      </section>

      <section className="mb-[-3.5rem] rounded-2xl bg-white/80 px-4 py-3 ring-1 ring-black/10 text-sm text-ink-700">
        Response targets are operational objectives and do not modify contractual SLAs unless explicitly agreed.
      </section>
    </main>
  );
}
