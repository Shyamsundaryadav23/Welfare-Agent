import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { EmptyState, ErrorState, LoadingState } from "@/components/StateViews";
import { OriginBadge, ReviewStatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { useDebounce } from "@/hooks/useDebounce";
import { useHealth } from "@/hooks/useHealth";
import { useHasRole } from "@/app/auth";
import { api } from "@/services/api";
import type { DataOrigin, GovernmentLevel, ReviewStatus } from "@/types/api";
import { STATUS_LABEL, fmtNumber } from "@/utils/format";

const PAGE_SIZE = 20;

export function SchemesPage() {
  const [params, setParams] = useSearchParams();
  const health = useHealth();
  const canSeeResearchCohort = useHasRole("ADMIN", "RESEARCHER");
  const get = (k: string) => params.get(k) ?? "";
  const [search, setSearch] = useState(get("q"));
  const debounced = useDebounce(search);

  const set = (k: string, v: string) =>
    setParams((p) => { const n = new URLSearchParams(p); v ? n.set(k, v) : n.delete(k); if (k !== "page") n.delete("page"); return n; }, { replace: true });

  useEffect(() => { if (debounced !== get("q")) set("q", debounced); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [debounced]);

  const page = Math.max(1, Number(get("page")) || 1);
  const query = {
    q: get("q"), level: get("level") as GovernmentLevel | "", category: get("category"),
    review_status: get("review_status") as ReviewStatus | "", data_origin: get("origin") as DataOrigin | "",
    selected_cohort_50: canSeeResearchCohort && get("selected_cohort_50") === "true", page, page_size: PAGE_SIZE,
  };
  const list = useQuery({ queryKey: ["schemes", query], queryFn: () => api.schemes(query), placeholderData: (prev) => prev });
  const stats = useQuery({ queryKey: ["stats", "research"], queryFn: () => api.schemeStats("myscheme_import"), staleTime: 5 * 60_000 });
  const categories = Object.keys(stats.data?.by_category ?? {}).sort();
  const pages = list.data ? Math.max(1, Math.ceil(list.data.total / PAGE_SIZE)) : 1;

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">Scheme catalogue</h1>
      <div className="flex flex-wrap gap-2" role="search">
        <div className="relative min-w-64 flex-1">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
          <Input aria-label="Search schemes" placeholder="Search name, code or tag…" className="pl-8" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <Select aria-label="Government level" value={get("level")} onChange={(e) => set("level", e.target.value)}>
          <option value="">All levels</option><option value="central">Central</option><option value="state">State</option>
        </Select>
        <Select aria-label="Category" value={get("category")} onChange={(e) => set("category", e.target.value)} className="max-w-56">
          <option value="">All categories</option>
          {categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </Select>
        <Select aria-label="Review status" value={get("review_status")} onChange={(e) => set("review_status", e.target.value)}>
          <option value="">Any status</option>
          {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
        {canSeeResearchCohort && <label className="flex h-9 items-center gap-2 rounded-md border border-border bg-card px-3 text-sm">
          <input
            type="checkbox"
            aria-label="Only selected 50 research schemes"
            checked={get("selected_cohort_50") === "true"}
            onChange={(e) => set("selected_cohort_50", e.target.checked ? "true" : "")}
          />
          Selected 50 research cohort
        </label>}
        {health.data?.demo_mode && (
          <Select aria-label="Data origin" value={get("origin")} onChange={(e) => set("origin", e.target.value)}>
            <option value="">Research data</option><option value="synthetic_fixture">Synthetic demo</option>
          </Select>
        )}
      </div>

      <Card>
        {list.isPending ? <LoadingState label="Loading schemes…" />
          : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} />
          : list.data.items.length === 0 ? <EmptyState title="No schemes match these filters" hint="Try a different search term or clear a filter." />
          : (
            <ul className="divide-y divide-border">
              {list.data.items.map((s) => (
                <li key={s.scheme_code}>
                  <Link to={`/schemes/${encodeURIComponent(s.scheme_code)}`} className="flex flex-col gap-1.5 p-4 hover:bg-muted">
                    <span className="font-medium">{s.name}</span>
                    <span className="flex flex-wrap items-center gap-1.5">
                      <Badge tone={s.government_level === "central" ? "blue" : "neutral"}>{s.government_level === "central" ? "Central" : "State/UT"}</Badge>
                      <ReviewStatusBadge status={s.review_status} />
                      <OriginBadge origin={s.data_origin} />
                      {s.tags.includes("research_cohort_50") && <Badge tone="purple">Selected research cohort</Badge>}
                      <span className="text-xs text-muted-foreground">{s.categories.join(" · ")}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
      </Card>

      {list.data && list.data.total > 0 && (
        <div className="flex items-center justify-between text-sm">
          <span className="text-muted-foreground" aria-live="polite">{fmtNumber(list.data.total)} schemes · page {page} of {fmtNumber(pages)}</span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => set("page", String(page - 1))}><ChevronLeft className="h-4 w-4" aria-hidden />Previous</Button>
            <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => set("page", String(page + 1))}>Next<ChevronRight className="h-4 w-4" aria-hidden /></Button>
          </div>
        </div>
      )}
    </div>
  );
}
