import Link from "next/link";
import { CheckCircle2, CircleDot, Eye, FileLock2, KeyRound, ShieldCheck, XCircle } from "lucide-react";
import { Badge } from "../../components/ui";

type Status = "live" | "in_progress" | "planned";

type Capability = {
  label: string;
  mode0: boolean;
  mode1: boolean;
  mode2: boolean;
};

const CAPABILITIES: Capability[] = [
  { label: "Ingest feedback + produce decision artifacts", mode0: true, mode1: true, mode2: true },
  { label: "Read and index selected repositories", mode0: false, mode1: true, mode2: true },
  { label: "Generate patch proposal", mode0: false, mode1: true, mode2: true },
  { label: "Open pull requests", mode0: false, mode1: false, mode2: true },
  { label: "Direct push to default branch", mode0: false, mode1: false, mode2: false },
];

function StatusChip({ status }: { status: Status }) {
  if (status === "live") return <Badge tone="ok">Live</Badge>;
  if (status === "in_progress") return <Badge tone="warn">In Progress</Badge>;
  return <Badge tone="neutral">Planned</Badge>;
}

function CapabilityCell({ enabled }: { enabled: boolean }) {
  return (
    <div className="flex items-center justify-center">
      {enabled ? (
        <CheckCircle2 className="h-4 w-4 text-emerald-700" />
      ) : (
        <XCircle className="h-4 w-4 text-ink-400" />
      )}
    </div>
  );
}

function ModeColumn(props: { mode: string; title: string; detail: string; accent: string }) {
  return (
    <div className="relative overflow-hidden rounded-2xl bg-white/80 p-4 ring-1 ring-black/10">
      <div className={`pointer-events-none absolute right-0 top-0 h-16 w-16 rounded-full blur-2xl ${props.accent}`} />
      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">{props.mode}</div>
      <div className="mt-1 font-display text-lg font-semibold tracking-tight text-ink-900">{props.title}</div>
      <div className="mt-2 text-sm text-ink-600">{props.detail}</div>
    </div>
  );
}

export default function SecurityPage() {
  return (
    <main className="animate-fadeUp">
      <section className="relative mb-8 overflow-hidden rounded-3xl bg-gradient-to-br from-white/95 via-white/80 to-cobalt-500/10 p-7 ring-1 ring-black/10 md:p-9">
        <div className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-cobalt-500/20 blur-3xl" />
        <div className="pointer-events-none absolute -left-14 bottom-0 h-48 w-48 rounded-full bg-acid-500/18 blur-3xl" />
        <div className="relative grid gap-8 lg:grid-cols-[1.2fr_0.8fr]">
          <div>
            <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Trust Center</div>
            <h1 className="mt-2 font-display text-4xl font-semibold tracking-tight text-ink-900 md:text-5xl">
              Security by Policy, Not by Promise
            </h1>
            <p className="mt-4 max-w-2xl text-sm leading-relaxed text-ink-600 md:text-base">
              Intent enforces least-privilege access through runtime modes. Teams can start without code access, move to
              read-only reasoning, and enable PR workflows only after explicit confirmation.
            </p>
            <div className="mt-5 flex flex-wrap gap-2">
              <Badge tone="ok">OAuth Connectors</Badge>
              <Badge tone="ok">Scoped Repo Access</Badge>
              <Badge tone="ok">PR Confirmation Gate</Badge>
              <Badge tone="neutral">Audit Events</Badge>
            </div>
          </div>
          <div className="rounded-2xl bg-white/85 p-4 ring-1 ring-black/10">
            <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">Control Baseline</div>
            <div className="mt-3 space-y-3 text-sm text-ink-800">
              <div className="flex items-start gap-2">
                <ShieldCheck className="mt-0.5 h-4 w-4 text-cobalt-600" />
                <span>Direct push to default branch is blocked by policy.</span>
              </div>
              <div className="flex items-start gap-2">
                <KeyRound className="mt-0.5 h-4 w-4 text-cobalt-600" />
                <span>Mode2 requires run-scoped human confirmation before PR creation.</span>
              </div>
              <div className="flex items-start gap-2">
                <Eye className="mt-0.5 h-4 w-4 text-cobalt-600" />
                <span>Sensitive actions are tracked for audit and incident review.</span>
              </div>
              <div className="flex items-start gap-2">
                <FileLock2 className="mt-0.5 h-4 w-4 text-cobalt-600" />
                <span>Provider credentials are stored and handled server-side.</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="mb-8">
        <div className="mb-3 text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Mode Rail</div>
        <div className="grid gap-4 lg:grid-cols-3">
          <ModeColumn
            mode="Mode 0"
            title="Decision-Only"
            detail="No repository read. Analysis and planning outputs only."
            accent="bg-cobalt-500/25"
          />
          <ModeColumn
            mode="Mode 1"
            title="Read-Only Repo"
            detail="Repository indexing and patch proposals without write capability."
            accent="bg-amber-400/30"
          />
          <ModeColumn
            mode="Mode 2"
            title="PR Scoped"
            detail="PR workflows enabled only after explicit per-run approval."
            accent="bg-acid-500/25"
          />
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-[0.95fr_1.05fr]">
        <div className="rounded-3xl bg-white/80 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Runtime Enforcement</div>
          <div className="mt-4 space-y-4">
            <div className="relative pl-7">
              <CircleDot className="absolute left-0 top-0.5 h-4 w-4 text-cobalt-600" />
              <div className="font-medium text-ink-900">Least privilege onboarding</div>
              <div className="text-sm text-ink-600">Most teams start in mode0 or mode1 and unlock mode2 later.</div>
            </div>
            <div className="relative pl-7">
              <CircleDot className="absolute left-0 top-0.5 h-4 w-4 text-cobalt-600" />
              <div className="font-medium text-ink-900">Write actions require consent</div>
              <div className="text-sm text-ink-600">PR execution needs an explicit confirmation token.</div>
            </div>
            <div className="relative pl-7">
              <CircleDot className="absolute left-0 top-0.5 h-4 w-4 text-cobalt-600" />
              <div className="font-medium text-ink-900">Audit-first operations</div>
              <div className="text-sm text-ink-600">Approvals, denials, and outcomes are captured as security events.</div>
            </div>
          </div>
        </div>

        <div className="rounded-3xl bg-gradient-to-br from-white/90 to-white/70 p-5 ring-1 ring-black/10">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div>
              <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Control Matrix</div>
              <div className="mt-1 font-display text-2xl font-semibold tracking-tight text-ink-900">
                Capability by Mode
              </div>
            </div>
            <Badge tone="neutral">Policy Enforced</Badge>
          </div>
          <div className="overflow-x-auto">
            <div className="min-w-[620px]">
              <div className="grid grid-cols-[1.8fr_0.4fr_0.4fr_0.4fr] rounded-xl bg-ink-100/80 px-3 py-2 text-xs font-medium uppercase tracking-[0.14em] text-ink-600">
                <div>Capability</div>
                <div className="text-center">M0</div>
                <div className="text-center">M1</div>
                <div className="text-center">M2</div>
              </div>
              <div className="mt-2 divide-y divide-black/10 rounded-xl bg-white ring-1 ring-black/10">
                {CAPABILITIES.map((cap) => (
                  <div
                    key={cap.label}
                    className="grid grid-cols-[1.8fr_0.4fr_0.4fr_0.4fr] items-center px-3 py-3 text-sm text-ink-800"
                  >
                    <div>{cap.label}</div>
                    <CapabilityCell enabled={cap.mode0} />
                    <CapabilityCell enabled={cap.mode1} />
                    <CapabilityCell enabled={cap.mode2} />
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="mb-8 grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
        <div className="rounded-3xl bg-white/85 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Governance Timeline</div>
          <div className="mt-4 space-y-4 border-l border-black/10 pl-4">
            <div className="relative">
              <span className="absolute -left-[1.05rem] top-1 h-2.5 w-2.5 rounded-full bg-emerald-600" />
              <div className="text-sm font-medium text-ink-900">Runtime mode gate + PR confirmation</div>
              <div className="mt-1 text-sm text-ink-600">Live and enforced in current production workflow.</div>
            </div>
            <div className="relative">
              <span className="absolute -left-[1.05rem] top-1 h-2.5 w-2.5 rounded-full bg-emerald-600" />
              <div className="text-sm font-medium text-ink-900">Security event trail</div>
              <div className="mt-1 text-sm text-ink-600">Action-level logs for approvals and security profile changes.</div>
            </div>
            <div className="relative">
              <span className="absolute -left-[1.05rem] top-1 h-2.5 w-2.5 rounded-full bg-amber-500" />
              <div className="text-sm font-medium text-ink-900">SOC 2 Type I readiness</div>
              <div className="mt-1 text-sm text-ink-600">Control mapping and evidence process hardening.</div>
            </div>
            <div className="relative">
              <span className="absolute -left-[1.05rem] top-1 h-2.5 w-2.5 rounded-full bg-ink-400" />
              <div className="text-sm font-medium text-ink-900">SOC 2 Type II evidence period</div>
              <div className="mt-1 text-sm text-ink-600">Independent attestation after sustained control operation.</div>
            </div>
          </div>
        </div>

        <div className="rounded-3xl bg-gradient-to-br from-cobalt-500/10 via-white/90 to-acid-500/12 p-5 ring-1 ring-black/10">
          <div className="text-xs font-medium uppercase tracking-[0.18em] text-ink-500">Policy Documents</div>
          <div className="mt-4 grid gap-2">
            <Link href="/dpa" className="rounded-xl bg-white px-3 py-2 text-sm text-ink-900 ring-1 ring-black/10 hover:bg-ink-50">
              Data Processing Addendum
            </Link>
            <Link href="/privacy" className="rounded-xl bg-white px-3 py-2 text-sm text-ink-900 ring-1 ring-black/10 hover:bg-ink-50">
              Privacy Policy
            </Link>
            <Link href="/terms" className="rounded-xl bg-white px-3 py-2 text-sm text-ink-900 ring-1 ring-black/10 hover:bg-ink-50">
              Terms of Service
            </Link>
            <Link href="/incident-response" className="rounded-xl bg-white px-3 py-2 text-sm text-ink-900 ring-1 ring-black/10 hover:bg-ink-50">
              Incident Response
            </Link>
          </div>
          <div className="mt-5 flex flex-wrap gap-2">
            <StatusChip status="live" />
            <StatusChip status="in_progress" />
            <StatusChip status="planned" />
          </div>
        </div>
      </section>

      <section className="mb-[-3.5rem] rounded-2xl bg-white/80 px-4 py-3 ring-1 ring-black/10">
        <div className="text-sm text-ink-700">
          Security controls are documented publicly and can be reviewed in detail during enterprise diligence.
        </div>
      </section>
    </main>
  );
}
