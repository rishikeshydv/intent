"use client";

import Link from "next/link";
import Image from "next/image";
function Wordmark() {
  return (
    <span className="inline-flex items-baseline font-display font-semibold tracking-[-0.02em] text-ink-900">
      <span className="relative text-[20px] sm:text-[22px]">
        <span className="relative z-10">intent</span>
        <span
          aria-hidden="true"
          className="pointer-events-none absolute -inset-x-1 bottom-[0.18em] h-[0.62em] rounded-md bg-acid-500/22 blur-[0.2px]"
        />
      </span>
      <span className="mx-[0.12em] text-[20px] text-ink-400 sm:text-[22px]">
        .
      </span>
      <span className="relative text-[20px] sm:text-[22px]">
        <span className="bg-gradient-to-r from-cobalt-500 via-ink-900 to-ink-900 bg-clip-text text-transparent">
          dev
        </span>
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-0 right-0 -bottom-[0.08em] h-[2px] rounded-full bg-gradient-to-r from-acid-500/75 to-cobalt-500/65 opacity-75"
        />
      </span>
    </span>
  );
}

export function Topbar() {
  return (
    <header className="sticky top-0 z-30 -mx-5 mb-8 border-b border-black/10 bg-ink-50/70 px-5 py-4 backdrop-blur-xl">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="inline-flex items-baseline rounded-lg px-2 py-1 bg-transparent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink-400 focus-visible:ring-offset-2 data-[active]:bg-ink-100/50"
            aria-label="Intent home"
          >
            <Image
              src="/logo/intent-full-logo.png"
              alt="Intent logo"
              width={140}
              height={140}
              className="mr-1 rounded-sm"
            />
            {/* <Wordmark /> */}
          </Link>
        </div>
      </div>
    </header>
  );
}
