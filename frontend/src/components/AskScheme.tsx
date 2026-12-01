import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError, api } from "@/services/api";
import type { Source } from "@/types/api";

export function AskScheme({ schemeCode, sources = [] }: { schemeCode: string; sources?: Source[] }) {
  const [q, setQ] = useState("");
  const ask = useMutation({ mutationFn: () => api.ragAsk({ question: q.trim(), scheme_code: schemeCode }) });
  const a = ask.data;
  return (
    <Card>
      <CardHeader><CardTitle>Ask about this scheme</CardTitle>
        <p className="text-xs text-muted-foreground">Answers are retrieved from indexed documents with citations. This never changes any rule or eligibility result.</p></CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <div className="flex gap-2">
          <Input aria-label="Your question" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. What documents are required?" />
          <Button disabled={q.trim().length < 3 || ask.isPending} onClick={() => ask.mutate()}>Ask</Button>
        </div>
        {ask.isError && <p role="alert" className="text-destructive">{ask.error instanceof ApiError ? ask.error.message : "Something went wrong."}</p>}
        {a && (
          <div className="flex flex-col gap-2" aria-live="polite">
            <p className={a.answerable ? "whitespace-pre-line" : "font-medium"}>{a.answer}</p>
            {a.caveats.map((c, i) => <p key={i} className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">{c}</p>)}
            {!a.answerable && a.reason_code === "NO_DOCUMENTS" && sources.some((source) => /^https?:\/\//i.test(source.url)) && (
              <div className="rounded-md border border-border bg-muted/40 p-3">
                <p className="text-sm font-medium">Documents have not been indexed for question answering yet.</p>
                <p className="mt-1 text-xs text-muted-foreground">You can still open the scheme sources currently recorded in the catalogue. These links are not proof that the eligibility rules have been reviewed.</p>
                <ul className="mt-2 flex flex-col gap-1">
                  {sources.filter((source) => /^https?:\/\//i.test(source.url)).map((source) => (
                    <li key={source.id} className="text-xs"><a className="break-all text-primary underline" href={source.url} target="_blank" rel="noreferrer">Open recorded source</a> <Badge tone={source.verification_status === "verified" || source.verification_status === "approved" ? "green" : "amber"}>{source.verification_status.replaceAll("_", " ")}</Badge></li>
                  ))}
                </ul>
              </div>
            )}
            {a.citations.length > 0 && (
              <section aria-label="Supporting sources" className="rounded-md border border-border">
                <details>
                  <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs font-medium">
                    <span>Supporting information ({new Set(a.citations.map((c) => c.source_url).filter(Boolean)).size || a.citations.length})</span>
                    <span className="font-normal text-muted-foreground">{a.citations.length} relevant excerpt(s) · expand to inspect</span>
                  </summary>
                  <ol className="border-t border-border px-3 py-2">
                    {Array.from(a.citations.reduce((groups, citation) => {
                      const key = citation.source_url || `${citation.scheme_code}:${citation.field}:${citation.n}`;
                      const current = groups.get(key) ?? [];
                      current.push(citation);
                      groups.set(key, current);
                      return groups;
                    }, new Map<string, typeof a.citations>()).values()).map((group, groupIndex) => {
                      const first = group[0];
                      const reviewed = group.every((c) => c.verification_status === "approved" || c.verification_status === "verified");
                      const sourceHref = first.source_url && /^https?:\/\//i.test(first.source_url) ? first.source_url : null;
                      return (
                        <li key={first.source_url || `${first.scheme_code}-${first.field}-${groupIndex}`} className="py-2 first:pt-0 last:pb-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{first.scheme_name}</span>
                            <Badge tone={reviewed ? "green" : "amber"}>{first.verification_status ?? "no source"}</Badge>
                            {group.length > 1 && <span className="text-muted-foreground">{group.length} excerpts from this source</span>}
                          </div>
                          <div className="mt-2 space-y-2">
                            {group.map((c) => (
                              <div key={c.n} className="rounded bg-muted/50 px-2 py-1.5">
                                <p className="text-[11px] text-muted-foreground">[{c.n}] {c.field.replaceAll("_", " ")}{c.page_start ? ` · page ${c.page_start}` : ""}</p>
                                <p className="mt-1 whitespace-pre-line text-xs">{c.snippet}</p>
                              </div>
                            ))}
                          </div>
                          {sourceHref ? <a className="mt-2 inline-block break-all text-xs text-primary underline" href={sourceHref} target="_blank" rel="noreferrer">Open source</a>
                            : first.source_url ? <p className="mt-2 break-all text-xs text-muted-foreground">{first.source_url}</p> : null}
                        </li>
                      );
                    })}
                  </ol>
                </details>
              </section>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
