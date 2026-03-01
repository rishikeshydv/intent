"use client";

import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { Card, CardBody, CardHeader, Button, Badge } from "./ui";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), { ssr: false });
const MonacoDiffEditor = dynamic(
  () => import("@monaco-editor/react").then((m) => m.DiffEditor),
  { ssr: false },
);

export type PatchFile = {
  path: string;
  action: "add" | "modify";
  content: string;
};

export type PatchPayload = {
  files: PatchFile[];
  commit_message?: string;
  pr_title?: string;
  pr_body?: string;
};

export function PatchEditor(props: {
  patch: PatchPayload;
  onChange: (patch: PatchPayload) => void;
  baseByPath?: Record<string, string>;
}) {
  const files = props.patch.files ?? [];
  const [active, setActive] = useState<string>(files[0]?.path ?? "");
  const [viewMode, setViewMode] = useState<"diff" | "edit">("diff");

  const activeFile = useMemo(
    () => files.find((f) => f.path === active) ?? files[0],
    [files, active],
  );

  function updateActiveContent(next: string) {
    const nextFiles = files.map((f) =>
      f.path === activeFile?.path ? { ...f, content: next } : f,
    );
    props.onChange({ ...props.patch, files: nextFiles });
  }

  const baseContent =
    (activeFile?.path ? props.baseByPath?.[activeFile.path] : undefined) ?? "";

  return (
    <Card>
      <CardHeader
        title="Patch"
        subtitle="Review and edit generated changes before creating a PR"
        right={<Badge tone="neutral">{files.length} file(s)</Badge>}
      />
      <CardBody className="grid gap-4 lg:grid-cols-[260px_1fr]">
        <div className="rounded-xl bg-ink-50 ring-1 ring-black/10">
          <div className="border-b border-black/10 px-3 py-2 text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
            Files
          </div>
          <div className="max-h-[420px] overflow-auto p-2">
            {files.map((f) => (
              <button
                key={f.path}
                onClick={() => setActive(f.path)}
                className={
                  "mb-1 flex w-full items-center justify-between rounded-lg px-2 py-2 text-left text-sm transition " +
                  (f.path === active
                    ? "bg-white ring-1 ring-black/10"
                    : "hover:bg-white/60")
                }
              >
                <span className="truncate pr-2 font-mono text-[12px] text-ink-800">
                  {f.path}
                </span>
                <Badge tone={f.action === "add" ? "ok" : "warn"}>
                  {f.action === "add" ? "new" : "modified"}
                </Badge>
              </button>
            ))}
            {files.length === 0 ? (
              <div className="px-2 py-2 text-sm text-ink-500">No files in patch.</div>
            ) : null}
          </div>
        </div>

        <div className="rounded-xl bg-white ring-1 ring-black/10">
          <div className="flex items-center justify-between gap-3 border-b border-black/10 px-3 py-2">
            <div className="truncate font-mono text-[12px] text-ink-700">
              {activeFile?.path ?? ""}
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant={viewMode === "diff" ? "solid" : "ghost"}
                onClick={() => setViewMode("diff")}
              >
                Diff
              </Button>
              <Button
                variant={viewMode === "edit" ? "solid" : "ghost"}
                onClick={() => setViewMode("edit")}
              >
                Edit
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  navigator.clipboard.writeText(
                    JSON.stringify(props.patch, null, 2),
                  );
                }}
              >
                Copy JSON
              </Button>
            </div>
          </div>
          <div className="h-[420px]">
            {viewMode === "diff" ? (
              <MonacoDiffEditor
                theme="vs"
                language={guessLanguage(activeFile?.path ?? "")}
                original={baseContent}
                modified={activeFile?.content ?? ""}
                options={{
                  minimap: { enabled: false },
                  fontSize: 13,
                  scrollBeyondLastLine: false,
                  wordWrap: "on",
                  fontFamily: "var(--font-mono)",
                  renderSideBySide: true,
                  originalEditable: false,
                  readOnly: true,
                }}
              />
            ) : (
              <MonacoEditor
                theme="vs"
                language={guessLanguage(activeFile?.path ?? "")}
                value={activeFile?.content ?? ""}
                onChange={(v) => updateActiveContent(v ?? "")}
                options={{
                  minimap: { enabled: false },
                  fontSize: 13,
                  scrollBeyondLastLine: false,
                  wordWrap: "on",
                  fontFamily: "var(--font-mono)",
                }}
              />
            )}
          </div>
        </div>
      </CardBody>
    </Card>
  );
}

function guessLanguage(path: string): string {
  const p = path.toLowerCase();
  if (p.endsWith(".ts") || p.endsWith(".tsx")) return "typescript";
  if (p.endsWith(".js") || p.endsWith(".jsx")) return "javascript";
  if (p.endsWith(".py")) return "python";
  if (p.endsWith(".md")) return "markdown";
  if (p.endsWith(".json")) return "json";
  if (p.endsWith(".yml") || p.endsWith(".yaml")) return "yaml";
  if (p.endsWith(".css")) return "css";
  if (p.endsWith(".html")) return "html";
  return "plaintext";
}
