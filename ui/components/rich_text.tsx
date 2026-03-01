import React, { Fragment } from "react";
import { clsx } from "clsx";

function isCodeLike(s: string): boolean {
  const t = (s ?? "").trim();
  if (!t) return false;
  if (t.length > 80) return false;
  if (/\s/.test(t)) return false;
  // Avoid turning normal quotes/contractions into code.
  return (
    t.includes("_") ||
    t.includes("/") ||
    t.includes(".") ||
    t.includes(":") ||
    t.includes("(") ||
    t.includes(")") ||
    t.includes("[") ||
    t.includes("]") ||
    t.includes("{") ||
    t.includes("}")
  );
}

function InlineCode(props: { children: string; className?: string }) {
  return (
    <code
      className={clsx(
        "rounded-md bg-black/5 px-1 py-0.5 font-mono text-[12px] text-ink-900 ring-1 ring-black/10",
        props.className,
      )}
    >
      {props.children}
    </code>
  );
}

function renderBoldAndQuotedCode(s: string): (string | React.ReactElement)[] {
  // Parse **bold** first; within non-bold segments also parse 'code-like' tokens.
  const parts = s.split("**");
  if (parts.length === 1) return [s];

  const out: (string | React.ReactElement)[] = [];
  for (let i = 0; i < parts.length; i++) {
    const seg = parts[i];
    const isBold = i % 2 === 1;
    if (!seg) continue;

    const nodes: (string | React.ReactElement)[] = [];
    // Parse single-quoted code-ish tokens inside this segment.
    // Example: 'src/main.py' or '_safe_json_loads'
    const re = /'([^'\n]{1,120})'/g;
    let last = 0;
    for (;;) {
      const m = re.exec(seg);
      if (!m) break;
      const before = seg.slice(last, m.index);
      if (before) nodes.push(before);
      const inner = m[1] ?? "";
      if (isCodeLike(inner)) {
        nodes.push(<InlineCode key={`${i}-${m.index}`}>{inner}</InlineCode>);
      } else {
        nodes.push(m[0]);
      }
      last = m.index + m[0].length;
    }
    const rest = seg.slice(last);
    if (rest) nodes.push(rest);

    if (isBold) {
      out.push(
        <strong key={`b-${i}`} className="font-semibold text-ink-900">
          {nodes}
        </strong>,
      );
    } else {
      out.push(...nodes);
    }
  }
  return out;
}

export function InlineRichText(props: { text: string; className?: string }) {
  const text = props.text ?? "";
  const pieces = text.split("`");
  const nodes: (string | React.ReactElement)[] = [];

  for (let i = 0; i < pieces.length; i++) {
    const seg = pieces[i] ?? "";
    const isCode = i % 2 === 1;
    if (!seg) continue;
    if (isCode) {
      nodes.push(<InlineCode key={`c-${i}`}>{seg}</InlineCode>);
    } else {
      nodes.push(...renderBoldAndQuotedCode(seg));
    }
  }

  return <span className={props.className}>{nodes}</span>;
}

export function RichText(props: { text: string; className?: string }) {
  const text = props.text ?? "";
  const blocks = text.split("```");

  return (
    <div className={props.className}>
      {blocks.map((b, i) => {
        const isCode = i % 2 === 1;
        if (!b) return null;
        if (isCode) {
          const code = b.replace(/^\w+\n/, ""); // strip optional language
          return (
            <pre
              key={i}
              className="overflow-auto rounded-2xl bg-ink-900 p-3 font-mono text-[12px] text-ink-50 ring-1 ring-black/10"
            >
              {code.trim()}
            </pre>
          );
        }

        const lines = b.split("\n");
        return (
          <Fragment key={i}>
            {lines.map((ln, j) => (
              <Fragment key={`${i}-${j}`}>
                <InlineRichText text={ln} />
                {j < lines.length - 1 ? <br /> : null}
              </Fragment>
            ))}
          </Fragment>
        );
      })}
    </div>
  );
}
