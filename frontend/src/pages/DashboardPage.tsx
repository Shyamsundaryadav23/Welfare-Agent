import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ErrorState, LoadingState } from "@/components/StateViews";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useHealth } from "@/hooks/useHealth";
import { api } from "@/services/api";
import { STATUS_LABEL, fmtNumber } from "@/utils/format";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card>
      <CardContent className="pt-4">
        <p className="text-sm text-muted-foreground">{label}</p>
        <p className="text-2xl font-semibold">{value}</p>
        {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
      </CardContent>
    </Card>
  );
}

export function DashboardPage() {
  const health = useHealth();
  const research = useQuery({ queryKey: ["stats", "research"], queryFn: () => api.schemeStats("myscheme_import") });
  const synthetic = useQuery({
    queryKey: ["stats", "synthetic"], queryFn: () => api.schemeStats("synthetic_fixture"), enabled: !!health.data?.demo_mode,
  });

  if (research.isPending) return <LoadingState label="Loading dataset summary…" />;
  if (research.isError) return <ErrorState error={research.error} onRetry={() => research.refetch()} />;
  const s = research.data;
  const reviewed = (s.by_review_status.verified ?? 0) + (s.by_review_status.approved ?? 0);
  const top = Object.entries(s.by_category).slice(0, 10).map(([name, count]) => ({ name, count }));

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-semibold">Research dataset overview</h1>
        <p className="text-sm text-muted-foreground">
          Imported catalogue records are <strong>unverified candidates</strong>. Only manually reviewed schemes may be used for eligibility experiments.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Catalogue schemes (candidates)" value={fmtNumber(s.total)} hint={`${fmtNumber(s.by_level.central ?? 0)} Central · ${fmtNumber(s.by_level.state ?? 0)} State`} />
        <Stat label="Verified or approved" value={fmtNumber(reviewed)} hint="Target: ≈50 manually verified schemes" />
        <Stat label="With structured rules" value={fmtNumber(s.structured_rule_count)} hint="Others evaluate to UNKNOWN" />
        {synthetic.data && <Stat label="Synthetic demo schemes" value={fmtNumber(synthetic.data.total)} hint="Fictional · demo mode only" />}
      </div>
      <Card>
        <CardHeader><CardTitle>Review status</CardTitle></CardHeader>
        <CardContent>
          <ul className="flex flex-wrap gap-x-8 gap-y-1 text-sm">
            {Object.entries(s.by_review_status).map(([k, v]) => (
              <li key={k}><span className="text-muted-foreground">{STATUS_LABEL[k] ?? k}:</span> <strong>{fmtNumber(v)}</strong></li>
            ))}
          </ul>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Schemes by primary category (top 10)</CardTitle></CardHeader>
        <CardContent>
          <div className="h-80" role="img" aria-label="Bar chart of scheme counts by primary category">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={top} layout="vertical" margin={{ left: 40 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                <XAxis type="number" allowDecimals={false} />
                <YAxis type="category" dataKey="name" width={190} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="count" fill="#1e40af" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
