import { clsx } from "clsx";
import type { ReactNode, HTMLAttributes } from "react";

export function Card(
  props: HTMLAttributes<HTMLDivElement> & { children: ReactNode },
) {
  const { className, children, ...rest } = props;
  return (
    <div
      {...rest}
      className={clsx(
        "rounded-2xl bg-white/80 shadow-soft ring-1 ring-black/10 backdrop-blur-xl",
        className,
      )}
    >
      {children}
    </div>
  );
}
export function CardHeader(props: { title: string; subtitle?: string; right?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-black/10 px-5 py-4">
      <div>
        <div className="font-display text-lg font-semibold tracking-tight text-ink-800">{props.title}</div>
        {props.subtitle ? (
          <div className="mt-1 text-sm text-ink-500">{props.subtitle}</div>
        ) : null}
      </div>
      {props.right ? <div className="shrink-0">{props.right}</div> : null}
    </div>
  );
}

export function CardBody(props: { children: ReactNode; className?: string }) {
  return <div className={clsx("px-5 py-4", props.className)}>{props.children}</div>;
}

export function Button(props: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  variant?: "solid" | "ghost" | "danger";
  className?: string;
  type?: "button" | "submit";
}) {
  const v = props.variant ?? "solid";
  const base =
    "inline-flex items-center justify-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50";
  const styles =
    v === "solid"
      ? "bg-ink-900 text-ink-0 hover:bg-ink-800"
      : v === "danger"
        ? "bg-red-600 text-white hover:bg-red-700"
        : "bg-transparent text-ink-800 hover:bg-black/5 ring-1 ring-black/10";

  return (
    <button
      type={props.type ?? "button"}
      onClick={props.onClick}
      disabled={props.disabled}
      className={clsx(base, styles, props.className)}
    >
      {props.children}
    </button>
  );
}

export function Input(props: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  type?: string;
}) {
  return (
    <input
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      placeholder={props.placeholder}
      type={props.type ?? "text"}
      className="h-10 w-full rounded-xl bg-ink-50 px-3 text-sm text-ink-800 ring-1 ring-black/10 placeholder:text-ink-400 focus:outline-none focus:ring-2 focus:ring-cobalt-500"
    />
  );
}

export function Label(props: { children: ReactNode }) {
  return <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">{props.children}</div>;
}

export function Badge(props: { children: ReactNode; tone?: "ok" | "warn" | "neutral" | "bad" }) {
  const t = props.tone ?? "neutral";
  const cls =
    t === "ok"
      ? "bg-acid-400/30 text-ink-800 ring-1 ring-acid-600/40"
      : t === "bad"
        ? "bg-red-500/15 text-red-800 ring-1 ring-red-600/30"
        : t === "warn"
          ? "bg-amber-400/20 text-amber-900 ring-1 ring-amber-600/30"
          : "bg-black/5 text-ink-700 ring-1 ring-black/10";

  return (
    <span className={clsx("inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium", cls)}>
      {props.children}
    </span>
  );
}

export function Divider() {
  return <div className="h-px w-full bg-black/10" />;
}

export function Mono(props: { children: ReactNode; className?: string }) {
  return <span className={clsx("font-mono text-[12px]", props.className)}>{props.children}</span>;
}
