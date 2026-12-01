import { Fragment, type ReactNode } from "react";

/**
 * Renders the small Markdown subset a language model typically emits (paragraphs, bullet / numbered lists, **bold**, *italic*,
 * `code`). It builds React elements only: model text is NEVER injected as HTML, and links are never made clickable (a model can
 * write any URL; verifiable source links come exclusively from the backend's citation list). `[label](url)` renders as `label`.
 */
const TOKEN = /(\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*|`[^`\n]+`|\[[^\]\n]+\]\([^)\n]*\))/g;

function inline(text: string): ReactNode[] {
  return text.split(TOKEN).filter((part) => part !== "").map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) return <code key={i} className="rounded bg-muted px-1">{part.slice(1, -1)}</code>;
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return <em key={i}>{part.slice(1, -1)}</em>;
    const link = /^\[([^\]]+)\]\([^)]*\)$/.exec(part);
    if (link) return <Fragment key={i}>{link[1]}</Fragment>;
    return <Fragment key={i}>{part}</Fragment>;
  });
}

type Block = { kind: "p"; lines: string[] } | { kind: "ul" | "ol"; items: string[] };

function parse(text: string): Block[] {
  const blocks: Block[] = [];
  for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const last = blocks[blocks.length - 1];
    if (!line.trim()) { blocks.push({ kind: "p", lines: [] }); continue; }
    if (bullet) {
      if (last?.kind === "ul") last.items.push(bullet[1]); else blocks.push({ kind: "ul", items: [bullet[1]] });
    } else if (numbered) {
      if (last?.kind === "ol") last.items.push(numbered[1]); else blocks.push({ kind: "ol", items: [numbered[1]] });
    } else if (last?.kind === "p") last.lines.push(line.replace(/^#{1,6}\s+/, ""));
    else blocks.push({ kind: "p", lines: [line.replace(/^#{1,6}\s+/, "")] });
  }
  return blocks.filter((b) => b.kind !== "p" || b.lines.length > 0);
}

export function SafeMarkdown({ text, className }: { text: string; className?: string }) {
  return (
    <div className={className ?? "flex flex-col gap-2 text-sm"}>
      {parse(text).map((block, i) => block.kind === "p" ? (
        <p key={i} className="whitespace-pre-line">{block.lines.map((l, j) => <Fragment key={j}>{j > 0 && "\n"}{inline(l)}</Fragment>)}</p>
      ) : block.kind === "ul" ? (
        <ul key={i} className="list-disc pl-5">{block.items.map((it, j) => <li key={j}>{inline(it)}</li>)}</ul>
      ) : (
        <ol key={i} className="list-decimal pl-5">{block.items.map((it, j) => <li key={j}>{inline(it)}</li>)}</ol>
      ))}
    </div>
  );
}
