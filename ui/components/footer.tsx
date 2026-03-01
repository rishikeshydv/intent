import Link from "next/link";

export function Footer() {
  const year = new Date().getFullYear();

  return (
    <footer className="mt-14 border-t border-black/10 bg-ink-50/60">
      <div className="mx-auto flex max-w-6xl flex-col gap-3 px-5 py-8 md:flex-row md:items-center md:justify-between">
        <div className="text-sm text-ink-600">
          <span className="font-display font-semibold tracking-tight text-ink-900">
            intent.dev
          </span>
          <span className="mx-2 text-ink-400">·</span>
          <span>© {year}</span>
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          <Link
            href="/security"
            className="text-ink-700 underline decoration-black/20 underline-offset-4 hover:text-ink-900 hover:decoration-black/40"
          >
            Security
          </Link>
          <Link
            href="/dpa"
            className="text-ink-700 underline decoration-black/20 underline-offset-4 hover:text-ink-900 hover:decoration-black/40"
          >
            DPA
          </Link>
          <Link
            href="/incident-response"
            className="text-ink-700 underline decoration-black/20 underline-offset-4 hover:text-ink-900 hover:decoration-black/40"
          >
            Incident Response
          </Link>
          <Link
            href="/privacy"
            className="text-ink-700 underline decoration-black/20 underline-offset-4 hover:text-ink-900 hover:decoration-black/40"
          >
            Privacy Policy
          </Link>
          <Link
            href="/terms"
            className="text-ink-700 underline decoration-black/20 underline-offset-4 hover:text-ink-900 hover:decoration-black/40"
          >
            Terms of Service
          </Link>
        </div>
      </div>
    </footer>
  );
}
