import { Badge } from "@/components/ui/badge";
import { EligibilityResults } from "@/components/EligibilityResults";
import { SafeMarkdown } from "@/components/SafeMarkdown";
import type { ChatLanguage, ChatReply } from "@/types/api";

/** Only http(s) links from the backend's citation list are ever clickable; anything else is shown as plain text. */
export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}

const STRINGS: Record<ChatLanguage, Record<string, string>> = {
  en: { sources: "Supporting information", verified: "reviewed source", unverified: "source not yet reviewed", status: "Source review", open: "View source",
        evidenceOnly: "Source excerpts", noEvidence: "Evidence not found", notIndexed: "Documents unavailable", unavailable: "Temporarily unavailable",
        invalid: "Answer not verified", proposal: "Review before saving", clarify: "More information needed", recorded: "Change saved",
        eligibility: "Scheme assessment", profileSummary: "Saved profile", multiIntent: "Combined guidance", note: "Note", model: "Prepared by" },
  hi: { sources: "सहायक जानकारी", verified: "समीक्षित स्रोत", unverified: "स्रोत की समीक्षा बाकी है", status: "स्रोत समीक्षा", open: "स्रोत देखें",
        evidenceOnly: "स्रोत अंश", noEvidence: "प्रमाण नहीं मिला", notIndexed: "दस्तावेज़ उपलब्ध नहीं", unavailable: "सेवा अभी उपलब्ध नहीं",
        invalid: "उत्तर सत्यापित नहीं", proposal: "सहेजने से पहले समीक्षा करें", clarify: "और जानकारी चाहिए", recorded: "बदलाव सहेजा गया",
        eligibility: "योजना का आकलन", profileSummary: "सहेजी हुई प्रोफ़ाइल", multiIntent: "संयुक्त मार्गदर्शन", note: "टिप्पणी", model: "तैयार किया गया" },
};

function badge(reply: ChatReply, s: Record<string, string>): { label: string; tone: "green" | "amber" | "red" | "blue" } | null {
  switch (reply.status) {
    case "answered": return { label: s.verified, tone: "green" };
    case "answered_unverified": return { label: s.unverified, tone: "amber" };
    case "evidence_only": return { label: s.evidenceOnly, tone: "amber" };
    case "no_evidence": return { label: s.noEvidence, tone: "amber" };
    case "no_documents": return { label: s.notIndexed, tone: "amber" };
    case "provider_unavailable": case "retrieval_unavailable": return { label: s.unavailable, tone: "red" };
    case "invalid_model_response": return { label: s.invalid, tone: "red" };
    case "proposal": return { label: s.proposal, tone: "blue" };
    case "needs_clarification": return { label: s.clarify, tone: "amber" };
    case "change_recorded": return { label: s.recorded, tone: "green" };
    case "eligibility": return { label: s.eligibility, tone: "blue" };
    case "profile_summary": return { label: s.profileSummary, tone: "blue" };
    case "multi_intent": return { label: s.multiIntent, tone: "blue" };
    default: return null;
  }
}

export function ChatBubble({ reply }: { reply: ChatReply }) {
  const s = STRINGS[reply.language] ?? STRINGS.en;
  const b = badge(reply, s);
  const caveats = [...new Set(reply.caveats.filter(Boolean))];
  return (
    <div lang={reply.language} className="flex flex-col gap-3">
      {b && <div><Badge tone={b.tone}>{b.label}</Badge></div>}
      {(!reply.eligibility || reply.meta?.render_text_with_eligibility === true) && <SafeMarkdown text={reply.text} />}
      {reply.degraded && <p role="note" className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs text-amber-950">Some supporting information could not be retrieved. Treat this response as incomplete and check the sources shown below.</p>}
      {caveats.length > 0 && <p role="note" className="rounded-lg border border-amber-200/80 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950">{caveats.join(" ")}</p>}
      {reply.eligibility && <div className="text-foreground"><EligibilityResults response={reply.eligibility} /></div>}
      {reply.citations.length > 0 && (
        <section aria-label={s.sources} className="overflow-hidden rounded-xl border border-teal-200/80 bg-gradient-to-br from-teal-50/50 to-white shadow-sm">
          <details>
            <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-3 py-3 text-sm font-semibold text-slate-800">
              <span>{s.sources} ({reply.citations.length})</span>
              <span className="text-xs font-normal text-muted-foreground">{new Set(reply.citations.map((c) => c.source_url).filter(Boolean)).size || reply.citations.length} source(s) · open to inspect</span>
            </summary>
            <div className="border-t border-teal-100 px-3 py-2">
              {Array.from(reply.citations.reduce((groups, citation) => {
                const key = citation.source_url || `${citation.scheme_code}:${citation.field}:${citation.n}`;
                const current = groups.get(key) ?? [];
                current.push(citation);
                groups.set(key, current);
                return groups;
              }, new Map<string, typeof reply.citations>()).values()).map((group, groupIndex) => {
                const first = group[0];
                const href = safeHref(first.source_url);
                const isReviewed = group.every((c) => c.verification_status === "verified" || c.verification_status === "approved");
                return (
                  <div key={first.source_url || `${first.scheme_code}-${first.field}-${groupIndex}`} className="py-2 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-medium">{first.document_title || first.scheme_name}</p>
                      <Badge tone={isReviewed ? "green" : "amber"}>{isReviewed ? s.verified : s.unverified}</Badge>
                      {group.length > 1 && <span className="text-xs text-muted-foreground">{group.length} relevant excerpts</span>}
                    </div>
                    <div className="mt-1 space-y-2">
                      {group.map((c) => (
                        <div key={c.n} className="rounded-lg border border-border/70 bg-white px-3 py-2">
                          <p className="text-[11px] text-muted-foreground">[{c.n}] {c.field.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase())}{c.page_start ? ` · Page ${c.page_start}` : ""}</p>
                          <p className="mt-1 line-clamp-3 whitespace-pre-line text-xs">{c.snippet}</p>
                        </div>
                      ))}
                    </div>
                    {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-xs text-primary underline">{s.open}</a>
                      : first.source_url ? <p className="mt-2 break-all text-xs text-muted-foreground">{first.source_url}</p> : null}
                  </div>
                );
              })}
            </div>
          </details>
        </section>
      )}
      {reply.disclaimer && <p className="text-xs text-muted-foreground">{reply.disclaimer}</p>}
    </div>
  );
}
