import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ShieldAlert } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { ErrorState, LoadingState } from "@/components/StateViews";
import { OriginBadge, ReviewStatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/services/api";
import { AskScheme } from "@/components/AskScheme";
import { RuleTree } from "@/components/RuleTree";

const Text = ({ title, body, note }: { title: string; body: string | null; note?: string }) =>
  body ? (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle>{note && <p className="text-xs text-muted-foreground">{note}</p>}</CardHeader>
      <CardContent><p className="whitespace-pre-line text-sm leading-relaxed">{body}</p></CardContent>
    </Card>
  ) : null;

export function SchemeDetailPage() {
  const { code = "" } = useParams();
  const q = useQuery({ queryKey: ["scheme", code], queryFn: () => api.scheme(code), retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 2 });
  if (q.isPending) return <LoadingState label="Loading scheme…" />;
  if (q.isError) {
    const nf = q.error instanceof ApiError && q.error.status === 404;
    return <div><Link to="/schemes" className="text-sm underline">← Back to catalogue</Link>
      {nf ? <ErrorState error={new ApiError(404, "This scheme does not exist.")} /> : <ErrorState error={q.error} onRetry={() => q.refetch()} />}</div>;
  }
  const s = q.data;
  const unreviewed = s.review_status === "candidate" || s.review_status === "pending_review";
  return (
    <div className="flex flex-col gap-4">
      <Link to="/schemes" className="flex items-center gap-1 text-sm underline"><ArrowLeft className="h-4 w-4" aria-hidden />Back to catalogue</Link>
      <div>
        <h1 className="text-xl font-semibold">{s.name}</h1>
        <p className="mt-1 text-xs text-muted-foreground">{s.scheme_code}</p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Badge tone={s.government_level === "central" ? "blue" : "neutral"}>{s.government_level === "central" ? "Central" : "State/UT"}</Badge>
          <ReviewStatusBadge status={s.review_status} /><OriginBadge origin={s.data_origin} />
          {s.categories.map((c) => <Badge key={c}>{c}</Badge>)}
        </div>
        <p className="mt-2 text-sm text-muted-foreground">{s.applicability}</p>
      </div>
      {unreviewed && (
        <div role="note" className="flex gap-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <ShieldAlert className="h-5 w-5 shrink-0" aria-hidden />
          <p>This record has <strong>not been verified</strong> against an official source. The text below is catalogue content kept as evidence; it is not a validated eligibility rule.</p>
        </div>
      )}
      <Card>
        <CardHeader><CardTitle>Structured eligibility rules</CardTitle></CardHeader>
        <CardContent>
          {s.rules.length === 0 ? (
            <p className="text-sm text-muted-foreground">No structured rule exists for this scheme. An evaluation would return <strong>UNKNOWN</strong>, never a guess.</p>
          ) : s.rules.map((r) => (
            <div key={r.rule_id} className="mb-3 last:mb-0">
              <p className="mb-1 text-sm font-medium">Version {r.version} · <ReviewStatusBadge status={r.status} />
                {r.effective_from && <span className="ml-2 text-xs text-muted-foreground">effective from {r.effective_from.slice(0, 10)}</span>}</p>
              <ul><RuleTree node={r.root} /></ul>
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Sources</CardTitle></CardHeader>
        <CardContent className="flex flex-col gap-3">
          {s.sources.length === 0 && <p className="text-sm text-muted-foreground">No sources recorded.</p>}
          {s.sources.map((src) => (
            <div key={src.id} className="text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="break-all font-medium">{src.url.startsWith("http") ? <a className="underline" href={src.url} target="_blank" rel="noopener noreferrer">{src.url}</a> : src.url}</span>
                <ReviewStatusBadge status={src.verification_status} />
              </div>
              <p className="text-xs text-muted-foreground">{src.source_type.replace("_", " ")}{src.retrieved_at ? "" : " · link not yet checked"}</p>
            </div>
          ))}
        </CardContent>
      </Card>
      <AskScheme schemeCode={s.scheme_code} sources={s.sources} />
      <Text title="Details" body={s.details} />
      <Text title="Benefits" body={s.benefits} />
      <Text title="Eligibility (catalogue text)" body={s.eligibility_text} note="Unstructured source text. Not used for automated decisions." />
      <Text title="Application process" body={s.application_process} />
      <Text title="Documents required" body={s.documents_text} />
    </div>
  );
}
