import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Activity, AlertTriangle, ArrowRight, Clock3, Download, ShieldCheck, BookOpen, ClipboardCheck, History, SearchCheck } from "lucide-react";
import { useAuth } from "@/app/auth";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { EmptyState, ErrorState, LoadingState } from "@/components/StateViews";
import { OriginBadge, ReviewStatusBadge } from "@/components/StatusBadge";
import { api, ApiError } from "@/services/api";
import type { Citizen, CitizenEvent, CitizenState, Evaluation, ReviewStatus, SchemeSummary, Transition } from "@/types/api";
import { STATUS_LABEL, fmtDate, fmtNumber } from "@/utils/format";
import { citizenLabel, citizenValue, conditionLogicContext, eventLabel, outcomeLabel, transitionLabel } from "@/utils/citizen-display";

function PageHeading({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: React.ReactNode }) {
  return <div className="flex flex-col gap-3 border-b border-border pb-5 sm:flex-row sm:items-end sm:justify-between"><div><p className="text-xs font-semibold uppercase tracking-[0.14em] text-primary">{eyebrow}</p><h1 className="mt-1 text-2xl font-semibold tracking-tight">{title}</h1><p className="mt-1 max-w-3xl text-sm text-muted-foreground">{description}</p></div>{action}</div>;
}
function useRelevantCitizen() {
  const { state } = useAuth();
  return useQuery({ queryKey: ["workspace-citizens", state.status === "authenticated" ? state.user.role : "anonymous"], queryFn: api.citizens, enabled: state.status === "authenticated" });
}
function CitizenSelect({ citizens, value, onChange }: { citizens: Citizen[]; value: string; onChange: (v: string) => void }) {
  return <div className="flex flex-col gap-1"><Label htmlFor="citizen-select">Profile</Label><Select id="citizen-select" value={value} onChange={(e) => onChange(e.target.value)}><option value="">Select a profile</option>{citizens.map(c => <option key={c.id} value={c.id}>{c.display_name} · {c.synthetic_ref}</option>)}</Select></div>;
}


export function TimelinePage() {
  const citizens = useRelevantCitizen(); const [selected, setSelected] = useState("");
  const id = selected || citizens.data?.[0]?.id || "";
  const states = useQuery({ queryKey: ["timeline-states", id], queryFn: () => api.citizenStates(id), enabled: !!id });
  const events = useQuery({ queryKey: ["timeline-events", id], queryFn: () => api.citizenEvents(id), enabled: !!id });
  if (citizens.isPending) return <LoadingState label="Loading profiles…" />;
  if (citizens.isError) return <ErrorState error={citizens.error} onRetry={() => citizens.refetch()} />;
  return <div className="flex flex-col gap-5"><PageHeading eyebrow="Your activity" title="Your profile history" description="See how the details you have shared have changed over time. Earlier records are kept so you can review what was different." action={citizens.data.length > 1 ? <div className="w-full sm:w-72"><CitizenSelect citizens={citizens.data} value={id} onChange={setSelected} /></div> : undefined} />
    {!id ? <EmptyState title="No citizen profile available" hint="Create or seed a synthetic profile before reviewing its history." /> : <>
      <Card><CardHeader><CardTitle>Saved profile versions</CardTitle><p className="text-sm text-muted-foreground">Each confirmed update creates a new version. Earlier versions are not overwritten.</p></CardHeader><CardContent>{states.isPending ? <LoadingState /> : states.isError ? <ErrorState error={states.error} onRetry={() => states.refetch()} /> : states.data.length === 0 ? <EmptyState title="No state history yet" hint="A state appears after a profile is initialized or a confirmed change is recorded." /> : <ol className="relative ml-2 border-l border-border pl-6">{[...states.data].sort((a,b)=>b.version-a.version).map((s,i)=><li key={s.id} className="relative pb-7 last:pb-0"><span className="absolute -left-[31px] top-1 flex h-5 w-5 items-center justify-center rounded-full border border-border bg-background"><span className="h-2 w-2 rounded-full bg-primary" /></span><div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold">Profile version {s.version}</h3>{i===0 && <Badge tone="green">Most recent</Badge>}</div><p className="mt-1 text-xs text-muted-foreground">Effective from {fmtDate(s.valid_from)} · saved on {fmtDate(s.recorded_at)}</p><dl className="mt-3 grid gap-x-5 gap-y-2 sm:grid-cols-2">{Object.entries(s.attributes).map(([k,v])=><div key={k} className="rounded-md bg-muted/70 px-3 py-2"><dt className="text-xs text-muted-foreground">{citizenLabel(k)}</dt><dd className="mt-0.5 break-words text-sm font-medium">{citizenValue(k, v)}</dd></div>)}</dl></li>)}</ol>}</CardContent></Card>
      <Card><CardHeader><CardTitle>Profile activity</CardTitle><p className="text-sm text-muted-foreground">Your starting profile and later confirmed updates. The effective date tells you when a change applies; the saved date tells you when it was recorded.</p></CardHeader><CardContent>{events.isPending ? <LoadingState /> : events.isError ? <ErrorState error={events.error} onRetry={() => events.refetch()} /> : events.data.length===0 ? <EmptyState title="No events recorded" hint="Confirmed events will appear here with effective and recorded dates." /> : <ul className="divide-y divide-border">{events.data.map(e=><li key={e.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:items-start sm:justify-between"><div><p className="font-medium">{eventLabel(e.event_type)}</p><p className="text-sm text-muted-foreground">{e.event_type === "initial_state" ? "Your first saved profile is the reference point for future comparisons." : Object.keys(e.payload ?? {}).map(citizenLabel).join(", ") || "Change details saved"}</p></div><p className="text-xs text-muted-foreground">Applies from {fmtDate(e.effective_at)} · saved on {fmtDate(e.recorded_at)}</p></li>)}</ul>}</CardContent></Card>
    </>}</div>;
}

type JourneyChange = { attribute: string; oldValue: unknown; newValue: unknown; kind?: string };

function objectRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function journeyChanges(event: CitizenEvent, transitions: Transition[]): JourneyChange[] {
  const payload = objectRecord(event.payload);
  const raw = objectRecord(payload?.changes);
  const fallback = transitions.reduce<Record<string, { old?: unknown; new?: unknown; kind?: string }>>((all, item) => {
    Object.entries(item.changed_attributes ?? {}).forEach(([key, value]) => { all[key] = value; });
    return all;
  }, {});
  const source = { ...fallback, ...(raw ?? {}) };
  return Object.entries(source).map(([attribute, rawValue]) => {
    const change = objectRecord(rawValue);
    const backup = fallback[attribute];
    if (change && ("new" in change || "old" in change)) {
      return {
        attribute,
        oldValue: change.old !== undefined ? change.old : backup?.old ?? null,
        newValue: change.new !== undefined ? change.new : backup?.new,
        kind: typeof change.kind === "string" ? change.kind : backup?.kind,
      };
    }
    return { attribute, oldValue: backup?.old ?? null, newValue: rawValue, kind: backup?.kind };
  });
}

function shortOutcome(value: string | null): string {
  if (value === "ELIGIBLE") return "Meets conditions";
  if (value === "NOT_ELIGIBLE") return "Does not meet conditions";
  if (value === "UNKNOWN") return "Needs more information";
  return "Not assessed before";
}

function transitionSummary(type: string): string {
  const summaries: Record<string, string> = {
    NEWLY_ELIGIBLE: "After this update, the available reviewed conditions are now met.",
    NO_LONGER_ELIGIBLE: "After this update, one or more conditions that were previously met are no longer met.",
    REMAINED_ELIGIBLE: "The result stayed the same. The available reviewed conditions are still met.",
    REMAINED_NOT_ELIGIBLE: "The result stayed the same. One or more conditions are still not met.",
    REMAINED_UNKNOWN: "The available information is still not enough to confirm the result.",
    RESOLVED_TO_ELIGIBLE: "The new information made it possible to confirm that the recorded conditions are met.",
    RESOLVED_TO_NOT_ELIGIBLE: "The new information made it possible to confirm that one or more recorded conditions are not met.",
    BECAME_UNKNOWN: "After this update, there is not enough information to confirm the result.",
    OTHER_STATUS_CHANGE: "The assessment result changed after this profile update.",
  };
  return summaries[type] ?? "The scheme assessment was reviewed after this profile update.";
}

function JourneyTransitionCard({ item }: { item: Transition }) {
  const changed = item.from_result !== item.to_result;
  const tone = item.transition_type === "NEWLY_ELIGIBLE" || item.transition_type === "RESOLVED_TO_ELIGIBLE"
    ? "green"
    : item.transition_type === "NO_LONGER_ELIGIBLE" || item.transition_type === "RESOLVED_TO_NOT_ELIGIBLE"
      ? "red"
      : item.to_result === "UNKNOWN" ? "amber" : "neutral";
  return (
    <div className="rounded-xl border border-border bg-background p-3 sm:p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <Link className="font-semibold text-primary underline decoration-primary/30 underline-offset-2 hover:decoration-primary" to={`/schemes/${encodeURIComponent(item.scheme_code)}`}>
            {item.scheme_name}
          </Link>
          <p className="mt-1 text-xs text-muted-foreground">{transitionLabel(item.transition_type)}</p>
        </div>
        <Badge tone={tone}>{changed ? "Result changed" : item.to_result === "UNKNOWN" ? "Still needs information" : "No change"}</Badge>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span className="rounded-lg border border-border bg-muted/60 px-3 py-2 text-sm font-medium">{shortOutcome(item.from_result)}</span>
        <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
        <span className="rounded-lg border border-border bg-muted/60 px-3 py-2 text-sm font-semibold">{shortOutcome(item.to_result)}</span>
      </div>
      <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{transitionSummary(item.transition_type)}</p>
      <Link className="mt-2 inline-flex text-sm font-medium text-primary underline underline-offset-2" to={`/schemes/${encodeURIComponent(item.scheme_code)}`}>
        View scheme information <ArrowRight className="ml-1 h-3.5 w-3.5" aria-hidden />
      </Link>
    </div>
  );
}

export function TransitionHistoryPage() {
  const citizens = useRelevantCitizen();
  const [selected, setSelected] = useState("");
  const id = selected || citizens.data?.[0]?.id || "";
  const states = useQuery({ queryKey: ["journey-states", id], queryFn: () => api.citizenStates(id), enabled: !!id });
  const events = useQuery({ queryKey: ["journey-events", id], queryFn: () => api.citizenEvents(id), enabled: !!id });
  const transitions = useQuery({ queryKey: ["journey-transitions", id], queryFn: () => api.citizenTransitions(id), enabled: !!id });

  if (citizens.isPending) return <LoadingState label="Loading your journey…" />;
  if (citizens.isError) return <ErrorState error={citizens.error} onRetry={() => citizens.refetch()} />;
  if (!id) return <EmptyState title="No profile is available" hint="A profile journey appears after you create your starting profile." />;
  const loading = states.isPending || events.isPending || transitions.isPending;
  const error = states.error ?? events.error ?? transitions.error;
  if (error) return <ErrorState error={error} onRetry={() => { void states.refetch(); void events.refetch(); void transitions.refetch(); }} />;
  if (loading) return <LoadingState label="Putting your profile history together…" />;

  const orderedEvents = [...(events.data ?? [])].sort((a, b) => new Date(a.effective_at).getTime() - new Date(b.effective_at).getTime()
    || new Date(a.recorded_at).getTime() - new Date(b.recorded_at).getTime());
  const allTransitions = transitions.data ?? [];
  const transitionsByEvent = new Map<string, typeof allTransitions>();
  allTransitions.forEach((item) => {
    if (!item.trigger_event_id) return;
    const list = transitionsByEvent.get(item.trigger_event_id) ?? [];
    list.push(item);
    transitionsByEvent.set(item.trigger_event_id, list);
  });
  const statesByEvent = new Map<string, CitizenState>();
  (states.data ?? []).forEach((state) => { if (state.source_event_id) statesByEvent.set(state.source_event_id, state); });
  const changedCount = allTransitions.filter((item) => item.from_result !== item.to_result).length;
  const updateCount = orderedEvents.filter((event) => event.event_type.toLowerCase() !== "initial_state").length;
  const unlinkedTransitions = allTransitions.filter((item) => !item.trigger_event_id);

  return (
    <div className="flex flex-col gap-6">
      <PageHeading
        eyebrow="Your activity"
        title="My eligibility journey"
        description="Follow your story over time: what you first shared, what changed later, and how the available scheme assessments responded."
        action={citizens.data.length > 1 ? <div className="w-full sm:w-72"><CitizenSelect citizens={citizens.data} value={id} onChange={setSelected} /></div> : undefined}
      />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: "Saved profile versions", value: states.data?.length ?? 0, hint: "Your recorded starting point and updates" },
          { label: "Updates recorded", value: updateCount, hint: "Confirmed changes to your circumstances" },
          { label: "Scheme comparisons", value: allTransitions.length, hint: "Before-and-after results for affected schemes" },
          { label: "Results that changed", value: changedCount, hint: "Assessments with a different outcome" },
        ].map((stat) => <Card key={stat.label}><CardContent className="pt-4"><p className="text-sm text-muted-foreground">{stat.label}</p><p className="mt-1 text-2xl font-semibold tabular-nums">{fmtNumber(stat.value)}</p><p className="mt-1 text-xs text-muted-foreground">{stat.hint}</p></CardContent></Card>)}
      </div>

      <section aria-labelledby="journey-timeline-title">
        <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 id="journey-timeline-title" className="text-lg font-semibold">Your timeline</h2>
            <p className="mt-1 text-sm text-muted-foreground">Start with your first saved profile, then follow each confirmed update forward. Every update is connected to the scheme results it affected.</p>
          </div>
          <Badge tone="blue">{orderedEvents.length} {orderedEvents.length === 1 ? "record" : "records"}</Badge>
        </div>

        {orderedEvents.length === 0 ? <EmptyState title="Your journey has not started yet" hint="Your starting profile will appear here after registration." /> : (
          <ol className="relative ml-3 space-y-5 border-l-2 border-border pl-6 sm:ml-4 sm:pl-8">
            {orderedEvents.map((event) => {
              const isInitial = event.event_type.toLowerCase() === "initial_state";
              const state = statesByEvent.get(event.id);
              const related = [...(transitionsByEvent.get(event.id) ?? [])].sort((a, b) => {
                const rank = (t: typeof a) => t.transition_type === "NEWLY_ELIGIBLE" || t.transition_type === "RESOLVED_TO_ELIGIBLE" ? 0 : t.transition_type === "NO_LONGER_ELIGIBLE" || t.transition_type === "RESOLVED_TO_NOT_ELIGIBLE" ? 1 : t.to_result === "UNKNOWN" ? 3 : 2;
                return rank(a) - rank(b) || a.scheme_name.localeCompare(b.scheme_name);
              });
              const changes = journeyChanges(event, related);
              const newlyMeets = related.filter((item) => item.transition_type === "NEWLY_ELIGIBLE" || item.transition_type === "RESOLVED_TO_ELIGIBLE").length;
              const noLongerMeets = related.filter((item) => item.transition_type === "NO_LONGER_ELIGIBLE" || item.transition_type === "RESOLVED_TO_NOT_ELIGIBLE").length;
              const unknown = related.filter((item) => item.from_result === "UNKNOWN" || item.to_result === "UNKNOWN").length;
              return (
                <li key={event.id} className="relative">
                  <span className={`absolute -left-[35px] top-5 flex h-7 w-7 items-center justify-center rounded-full border-2 border-background shadow-sm sm:-left-[43px] ${isInitial ? "bg-primary text-primary-foreground" : "bg-emerald-100 text-emerald-800"}`}>
                    {isInitial ? <ShieldCheck className="h-4 w-4" aria-hidden /> : <Activity className="h-4 w-4" aria-hidden />}
                  </span>
                  <Card className="overflow-hidden">
                    <CardHeader className="pb-3">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <p className="text-xs font-semibold uppercase tracking-wide text-primary">{isInitial ? "Your starting point" : "You updated your circumstances"}</p>
                          <CardTitle className="mt-1 text-base">{isInitial ? "Your first profile was saved" : changes.length ? `You updated ${changes.map((change) => citizenLabel(change.attribute).toLowerCase()).join(", ")}` : eventLabel(event.event_type)}</CardTitle>
                          <p className="mt-1 text-xs text-muted-foreground">Applies from {fmtDate(event.effective_at)} <span className="mx-1">·</span> recorded {fmtDate(event.recorded_at)}</p>
                        </div>
                        {state && <Badge tone="blue">Profile version {state.version}</Badge>}
                      </div>
                      {isInitial && <p className="text-sm text-muted-foreground">This is the first saved picture of your circumstances. It is the reference point used to understand future changes.</p>}
                    </CardHeader>

                    {!isInitial && changes.length > 0 && (
                      <CardContent className="border-t border-border pt-4">
                        <h3 className="mb-3 text-sm font-semibold">What changed</h3>
                        <div className="grid gap-2 sm:grid-cols-2">
                          {changes.map((change) => (
                            <div key={change.attribute} className="rounded-xl bg-muted/60 p-3">
                              <p className="text-xs font-medium text-muted-foreground">{citizenLabel(change.attribute)}</p>
                              <div className="mt-2 flex flex-wrap items-center gap-2">
                                <span className="rounded-md border border-border bg-card px-2.5 py-1.5 text-sm">{change.oldValue === null || change.oldValue === undefined ? "Not recorded" : citizenValue(change.attribute, change.oldValue)}</span>
                                <ArrowRight className="h-3.5 w-3.5 text-primary" aria-hidden />
                                <span className="rounded-md border border-emerald-300 bg-emerald-50 px-2.5 py-1.5 text-sm font-semibold text-emerald-900">{change.newValue === null || change.newValue === undefined ? "Not recorded" : citizenValue(change.attribute, change.newValue)}</span>
                              </div>
                            </div>
                          ))}
                        </div>
                      </CardContent>
                    )}

                    {isInitial ? (
                      <CardContent className="border-t border-border pt-3"><p className="text-sm text-muted-foreground">Your first set of scheme assessments was created from this profile. Future updates will be compared with this starting point.</p></CardContent>
                    ) : (
                      <CardContent className="border-t border-border pt-4">
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                          <h3 className="text-sm font-semibold">How the scheme assessments responded</h3>
                          <div className="flex flex-wrap gap-1.5">
                            {newlyMeets > 0 && <Badge tone="green">{newlyMeets} now meet conditions</Badge>}
                            {noLongerMeets > 0 && <Badge tone="red">{noLongerMeets} no longer meet</Badge>}
                            {unknown > 0 && <Badge tone="amber">{unknown} need more information</Badge>}
                            {related.length > 0 && <Badge>{related.length} assessed</Badge>}
                          </div>
                        </div>
                        {related.length === 0 ? (
                          <div className="rounded-xl border border-dashed border-border bg-muted/30 p-4 text-sm text-muted-foreground">
                            No scheme outcome is linked to this update. A scheme may need a reviewed rule or an approved link to the information that changed before it can be assessed.
                          </div>
                        ) : (
                          <div className="grid gap-3 lg:grid-cols-2">
                            {related.map((item) => <JourneyTransitionCard key={item.id} item={item} />)}
                          </div>
                        )}
                        {related.length > 0 && <p className="mt-3 text-xs text-muted-foreground">Only schemes with an available approved dependency and structured rule can produce a confirmed assessment. Other schemes remain unassessed or uncertain.</p>}
                      </CardContent>
                    )}
                  </Card>
                </li>
              );
            })}
          </ol>
        )}
      </section>

      {unlinkedTransitions.length > 0 && (
        <Card><CardHeader><CardTitle>Other recorded assessments</CardTitle><p className="text-sm text-muted-foreground">These results do not have a linked profile event in the available history.</p></CardHeader><CardContent className="grid gap-3 lg:grid-cols-2">{unlinkedTransitions.map((item) => <JourneyTransitionCard key={item.id} item={item} />)}</CardContent></Card>
      )}
      <p className="text-xs leading-relaxed text-muted-foreground">This history is based on the details recorded in this prototype. It is informational, not an official government eligibility decision. Earlier profile versions remain available and are not overwritten by later updates.</p>
    </div>
  );
}

export function AdminOverviewPage() {
 const stats=useQuery({queryKey:["admin-stats"],queryFn:()=>api.schemeStats()});
 if(stats.isPending)return <LoadingState/>;if(stats.isError)return <ErrorState error={stats.error} onRetry={()=>stats.refetch()}/>;
 const s=stats.data; const reviewed=(s.by_review_status.verified??0)+(s.by_review_status.approved??0);
 return <div className="flex flex-col gap-5"><PageHeading eyebrow="Administration" title="Review workspace" description="Manage catalogue review and source verification using the server-enforced review endpoints."/><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[{label:"Catalogue records",value:s.total},{label:"Pending review",value:s.by_review_status.pending_review??0},{label:"Verified / approved",value:reviewed},{label:"Structured rules",value:s.structured_rule_count}].map(x=><Card key={x.label}><CardContent className="pt-4"><p className="text-sm text-muted-foreground">{x.label}</p><p className="mt-1 text-2xl font-semibold">{typeof x.value === "number" ? fmtNumber(x.value) : x.value}</p></CardContent></Card>)}</div><Card><CardHeader><CardTitle>Review standards</CardTitle></CardHeader><CardContent className="space-y-3 text-sm"><p className="flex gap-2"><ShieldCheck className="h-4 w-4 text-primary"/> Approval is enforced by the backend and requires a verified source.</p><p className="flex gap-2"><AlertTriangle className="h-4 w-4 text-amber-700"/> Catalogue records are not automatically proof of current eligibility conditions.</p><Link className="inline-flex items-center gap-1 font-medium text-primary underline" to="/admin/catalogue">Open catalogue review <ArrowRight className="h-4 w-4"/></Link></CardContent></Card></div>;
}

export function AdminCataloguePage() {
 const qc=useQueryClient(); const [q,setQ]=useState(""); const [status,setStatus]=useState<ReviewStatus|"">("pending_review"); const [selected,setSelected]=useState<SchemeSummary|null>(null); const [note,setNote]=useState(""); const [sourceNotes,setSourceNotes]=useState<Record<string,string>>({}); const [message,setMessage]=useState("");
 const list=useQuery({queryKey:["admin-catalogue",q,status],queryFn:()=>api.schemes({q,review_status:status,page:1,page_size:50})});
 const detail=useQuery({queryKey:["admin-scheme",selected?.scheme_code],queryFn:()=>api.scheme(selected!.scheme_code),enabled:!!selected});
 const update=useMutation({mutationFn:({code,status,note}:{code:string;status:ReviewStatus;note:string})=>api.updateSchemeReview(code,status,note),onSuccess:()=>{setMessage("Review status saved by the backend.");qc.invalidateQueries({queryKey:["admin-catalogue"]});qc.invalidateQueries({queryKey:["admin-scheme"]});},onError:e=>setMessage(e instanceof ApiError?e.message:"Could not update review status")});
 const sourceUpdate=useMutation({mutationFn:({id,status,passage}:{id:string;status:ReviewStatus;passage:string})=>api.updateSource(id,status,passage),onSuccess:()=>{setMessage("Source review saved by the backend.");qc.invalidateQueries({queryKey:["admin-scheme"]});},onError:e=>setMessage(e instanceof ApiError?e.message:"Could not update source")});
 const ruleUpdate=useMutation({mutationFn:({code,version,status}:{code:string;version:number;status:ReviewStatus})=>api.updateRuleReview(code,version,status),onSuccess:()=>{setMessage("Rule and matching dependency review saved atomically.");qc.invalidateQueries({queryKey:["admin-scheme"]});qc.invalidateQueries({queryKey:["admin-catalogue"]});},onError:e=>setMessage(e instanceof ApiError?e.message:"Could not update rule")});
 return <div className="flex flex-col gap-5"><PageHeading eyebrow="Administration" title="Catalogue & source review" description="Inspect actual catalogue records, record review notes, and submit source-status changes. The API enforces role and approval constraints."/><div className="grid gap-3 md:grid-cols-[1fr_220px]"><div className="flex flex-col gap-1"><Label htmlFor="admin-search">Search catalogue</Label><Input id="admin-search" value={q} onChange={e=>setQ(e.target.value)} placeholder="Scheme name or code"/></div><div className="flex flex-col gap-1"><Label htmlFor="admin-status">Review status</Label><Select id="admin-status" value={status} onChange={e=>setStatus(e.target.value as ReviewStatus|"")}><option value="">All statuses</option>{Object.entries(STATUS_LABEL).map(([k,v])=><option key={k} value={k}>{v}</option>)}</Select></div></div>
 {list.isPending?<LoadingState/>:list.isError?<ErrorState error={list.error} onRetry={()=>list.refetch()}/>:<div className="grid gap-4 xl:grid-cols-[minmax(280px,0.85fr)_minmax(0,1.15fr)]"><Card><CardHeader><CardTitle>{list.data.total} matching records</CardTitle></CardHeader><ul className="divide-y divide-border">{list.data.items.map(s=><li key={s.scheme_code}><button onClick={()=>{setSelected(s);setNote("");setMessage("")}} className={`w-full p-3 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-primary ${selected?.scheme_code===s.scheme_code?"bg-muted":""}`}><span className="block text-sm font-medium">{s.name}</span><span className="mt-1 flex flex-wrap items-center gap-1.5"><ReviewStatusBadge status={s.review_status}/><OriginBadge origin={s.data_origin}/><span className="text-xs text-muted-foreground">{s.scheme_code}</span></span></button></li>)}</ul>{list.data.total>list.data.items.length&&<p className="p-3 text-xs text-muted-foreground">Showing first {list.data.items.length} records. Refine search to locate another scheme.</p>}</Card>
 <Card><CardHeader><CardTitle>{selected?selected.name:"Select a scheme to review"}</CardTitle></CardHeader><CardContent>{!selected?<EmptyState title="No scheme selected" hint="Choose a record from the list to inspect its sources and review status."/>:detail.isPending?<LoadingState/>:detail.isError?<ErrorState error={detail.error} onRetry={()=>detail.refetch()}/>:null}</CardContent></Card></div>}
 {selected&&detail.data&&<Card><CardHeader><CardTitle>Review detail · {detail.data.scheme_code}</CardTitle></CardHeader><CardContent className="space-y-5"><div className="flex flex-wrap items-center gap-2"><ReviewStatusBadge status={detail.data.review_status}/><OriginBadge origin={detail.data.data_origin}/><span className="text-xs text-muted-foreground">{detail.data.government_level} · {detail.data.category}</span></div><div className="flex flex-col gap-1"><Label htmlFor="review-note">Review note</Label><textarea id="review-note" value={note} onChange={e=>setNote(e.target.value)} maxLength={2000} className="min-h-20 rounded-md border border-border bg-background p-2 text-sm" placeholder={detail.data.review_note??"Record source checks, conflicts, or review rationale"}/></div><div className="flex flex-wrap gap-2">{(["pending_review","verified","conflicting","candidate","approved"] as ReviewStatus[]).map(v=><Button key={v} size="sm" variant={detail.data.review_status===v?"default":"outline"} disabled={update.isPending} onClick={()=>update.mutate({code:detail.data!.scheme_code,status:v,note})}>{v==="pending_review"?"Pending review":STATUS_LABEL[v]??v}</Button>)}</div><div><h3 className="font-semibold">Sources ({detail.data.sources.length})</h3>{detail.data.sources.length===0?<p className="mt-2 text-sm text-muted-foreground">No source records are attached. This scheme must not be approved without a verified source.</p>:<ul className="mt-2 divide-y divide-border">{detail.data.sources.map(src=><li key={src.id} className="space-y-2 py-3"><div className="flex flex-wrap items-start justify-between gap-2"><a className="break-all text-sm text-primary underline" href={src.url} target="_blank" rel="noreferrer">{src.url}</a><ReviewStatusBadge status={src.verification_status as ReviewStatus}/></div><p className="text-xs text-muted-foreground">{src.source_type} · {src.retrieved_at?`retrieved ${fmtDate(src.retrieved_at)}`:"retrieval date unavailable"}</p><Label htmlFor={`passage-${src.id}`}>Supporting passage</Label><textarea id={`passage-${src.id}`} value={sourceNotes[src.id]??src.supporting_passage??""} onChange={e=>setSourceNotes(p=>({...p,[src.id]:e.target.value}))} maxLength={20000} className="min-h-16 w-full rounded-md border border-border bg-background p-2 text-sm" placeholder="Paste the relevant passage from the source for review"/><div className="flex flex-wrap gap-2">{(["pending_review","verified","conflicting","approved"] as ReviewStatus[]).map(v=><Button key={v} size="sm" variant="outline" disabled={sourceUpdate.isPending} onClick={()=>sourceUpdate.mutate({id:src.id,status:v,passage:sourceNotes[src.id]??src.supporting_passage??""})}>{STATUS_LABEL[v]??v}</Button>)}</div></li>)}</ul>}</div><div><h3 className="font-semibold">Stored eligibility rules</h3>{detail.data.rules.length===0?<p className="mt-1 text-sm text-muted-foreground">No structured rule is stored. Eligibility must remain UNKNOWN.</p>:<div className="mt-2 space-y-3">{detail.data.rules.map(rule=><div key={`${rule.rule_id}-${rule.version}`} className="rounded-md border border-border p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2"><strong>Version {rule.version}</strong><ReviewStatusBadge status={rule.status}/></div><div className="flex flex-wrap gap-2">{(["candidate","pending_review","verified","conflicting","approved"] as ReviewStatus[]).map(v=><Button key={v} size="sm" variant={rule.status===v?"default":"outline"} disabled={ruleUpdate.isPending} onClick={()=>ruleUpdate.mutate({code:detail.data!.scheme_code,version:rule.version,status:v})}>{v=== "pending_review"?"Pending":STATUS_LABEL[v]??v}</Button>)}</div></div><p className="mt-2 text-xs text-muted-foreground">{rule.root.operator} · {rule.root.children.length} top-level condition(s)</p><ul className="mt-2 list-disc space-y-1 pl-5 text-xs">{rule.root.children.map((child,i)=>child.type==="condition"?<li key={child.id}><code>{child.attribute} {child.operator} {JSON.stringify(child.value)}</code> · {child.status} · {child.source?.verification_status??"no source"}</li>:<li key={child.id}>{child.operator} group ({child.children.length} items)</li>)}</ul></div>)}</div>}<p className="mt-2 text-xs text-muted-foreground">Approval requires an admin, a verified scheme, verified source passages for every condition, and explicit matching rule-input dependencies. Approving a rule updates its conditions and matching dependency edges together.</p></div>{message&&<p role="status" className="rounded-md bg-muted p-3 text-sm">{message}</p>}</CardContent></Card>}
 </div>;
}

export function DependencyExplorerPage() {
 const status=useQuery({queryKey:["agent-status"],queryFn:api.agentStatus}); const [attribute,setAttribute]=useState(""); const deps=useQuery({queryKey:["dependencies",attribute],queryFn:()=>api.attributeDependencies(attribute),enabled:!!attribute});
 const options=status.data?.attributes??[];
 return <div className="flex flex-col gap-5"><PageHeading eyebrow="Dependency analysis" title="Dependency explorer" description="Trace a citizen attribute to explicit stored dependencies and the schemes they reference. Selection is based on backend records, never inferred by the interface."/><div className="max-w-xl flex flex-col gap-1"><Label htmlFor="dependency-attribute">Citizen attribute</Label><Select id="dependency-attribute" value={attribute} onChange={e=>setAttribute(e.target.value)}><option value="">Choose an attribute…</option>{options.map(a=><option key={a.name} value={a.name}>{a.label}</option>)}</Select></div>{status.isPending?<LoadingState/>:status.isError?<ErrorState error={status.error} onRetry={()=>status.refetch()}/>:!attribute?<EmptyState title="Choose an attribute" hint="The available attributes are loaded from the backend schema."/>:deps.isPending?<LoadingState/>:deps.isError?<ErrorState error={deps.error} onRetry={()=>deps.refetch()}/>:<><div className={`rounded-md border p-3 text-sm ${deps.data.exhaustive?"border-emerald-300 bg-emerald-50 text-emerald-950":"border-amber-300 bg-amber-50 text-amber-950"}`} role="status"><strong>{deps.data.exhaustive?"Coverage marked exhaustive":"Dependency coverage is incomplete"}</strong><p className="mt-1">Attribute: {deps.data.label}{deps.data.unit?` (${deps.data.unit})`:""}. Use the coverage statement with care; it describes stored dependency metadata, not government-rule validity.</p></div><div className="grid gap-3 lg:grid-cols-[1fr_auto_1fr_auto_1fr]"><div className="rounded-lg border border-border bg-card p-4"><p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">1 · Citizen attribute</p><p className="mt-2 font-semibold">{deps.data.label}</p><p className="text-xs text-muted-foreground">{attribute}</p></div><div className="flex items-center justify-center text-muted-foreground"><ArrowRight aria-label="leads to"/></div><div className="rounded-lg border border-border bg-card p-4"><p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">2 · Stored dependency</p><p className="mt-2 font-semibold">{deps.data.dependencies.length} record(s)</p><p className="text-xs text-muted-foreground">Explicit dependency metadata</p></div><div className="flex items-center justify-center text-muted-foreground"><ArrowRight aria-label="leads to"/></div><div className="rounded-lg border border-border bg-card p-4"><p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">3 · Linked schemes</p><p className="mt-2 font-semibold">{new Set(deps.data.dependencies.map(d=>d.scheme_code)).size} scheme(s)</p><p className="text-xs text-muted-foreground">Deduplicated for display</p></div></div><Card><CardHeader><CardTitle>Accessible dependency list</CardTitle></CardHeader><CardContent>{deps.data.dependencies.length===0?<EmptyState title="No dependency records found" hint="No scheme is selected from this attribute without an approved dependency record."/>:<ul className="divide-y divide-border">{deps.data.dependencies.map(d=><li key={d.dependency_id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"><div><Link className="font-medium text-primary underline" to={`/schemes/${encodeURIComponent(d.scheme_code)}`}>{d.scheme_name}</Link><p className="text-xs text-muted-foreground">{d.scheme_code} · {d.dependency_type}</p></div><Badge tone={d.status==="approved"?"green":d.status==="conflicting"?"red":"amber"}>{d.status}</Badge></li>)}</ul>}</CardContent></Card></>}</div>;
}

export function ResearchOverviewPage() {
 const stats=useQuery({queryKey:["research-stats"],queryFn:()=>api.schemeStats("myscheme_import")}); const citizens=useQuery({queryKey:["research-citizens"],queryFn:api.citizens}); const coverage=useQuery({queryKey:["dependency-coverage"],queryFn:api.dependencyCoverage});
 if(stats.isPending)return <LoadingState/>;if(stats.isError)return <ErrorState error={stats.error} onRetry={()=>stats.refetch()}/>;
 const s=stats.data;return <div className="flex flex-col gap-5"><PageHeading eyebrow="Research workspace" title="Research overview" description="Inspect current dataset and dependency metadata. Metrics are shown only when returned by the backend; no experimental results are fabricated."/><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[{label:"Catalogue candidates",value:s.total},{label:"Structured rules",value:s.structured_rule_count},{label:"Synthetic profiles",value:citizens.data?.filter(c=>c.is_synthetic).length??"—"},{label:"Approved schemes",value:s.by_review_status.approved??0}].map(x=><Card key={x.label}><CardContent className="pt-4"><p className="text-sm text-muted-foreground">{x.label}</p><p className="mt-1 text-2xl font-semibold">{typeof x.value === "number" ? fmtNumber(x.value) : x.value}</p></CardContent></Card>)}</div><Card><CardHeader><CardTitle>Evidence and evaluation readiness</CardTitle></CardHeader><CardContent className="space-y-3 text-sm"><p className="flex gap-2"><Activity className="h-4 w-4 text-primary"/> Catalogue counts above are live API data, not research performance metrics.</p><p className="flex gap-2"><Clock3 className="h-4 w-4 text-muted-foreground"/> {coverage.isPending?"Loading dependency coverage…":coverage.isError?"Dependency coverage endpoint unavailable.":`Dependency coverage summary loaded: ${JSON.stringify(coverage.data)}`}</p><p className="flex gap-2"><AlertTriangle className="h-4 w-4 text-amber-700"/> Persisted metrics are available in the Research Metrics workspace after an experiment is run.</p></CardContent></Card><div className="grid gap-3 sm:grid-cols-2"><Link to="/research/experiments" className="rounded-lg border border-border bg-card p-4 hover:bg-muted"><h3 className="font-semibold">Experiments</h3><p className="mt-1 text-sm text-muted-foreground">Run reproducible synthetic baseline comparisons.</p></Link><Link to="/research/metrics" className="rounded-lg border border-border bg-card p-4 hover:bg-muted"><h3 className="font-semibold">Measured metrics</h3><p className="mt-1 text-sm text-muted-foreground">Inspect persisted precision, recall, F1 and evaluation counts.</p></Link><Link to="/research/traces" className="rounded-lg border border-border bg-card p-4 hover:bg-muted"><h3 className="font-semibold">Agent execution traces</h3><p className="mt-1 text-sm text-muted-foreground">Inspect workflow runs recorded for a synthetic profile.</p></Link></div></div>;
}
export function ResearchExperimentsPage(){
 const qc=useQueryClient(); const [seed,setSeed]=useState("42"); const [profiles,setProfiles]=useState("3"); const [schemes,setSchemes]=useState("50"); const [events,setEvents]=useState("3"); const [coverage,setCoverage]=useState("1"); const [runs,setRuns]=useState("1");
 const experiments=useQuery({queryKey:["research-experiments"],queryFn:api.researchExperiments});
 const mutation=useMutation({mutationFn:api.runResearchExperiment,onSuccess:()=>qc.invalidateQueries({queryKey:["research-experiments"]})});
 const submit=(e:React.FormEvent)=>{e.preventDefault();mutation.mutate({seed:Number(seed),profiles:Number(profiles),schemes:Number(schemes),events_per_profile:Number(events),dependency_coverage:Number(coverage),runs:Number(runs)});};
 return <div className="flex flex-col gap-5"><PageHeading eyebrow="Research workspace" title="Experiments & baseline comparison" description="Run a reproducible synthetic comparison of static eligibility, full catalogue reevaluation, and approved-dependency-aware temporal reevaluation. These generated records are not real government scheme results."/>
 <Card><CardHeader><CardTitle>Experiment configuration</CardTitle></CardHeader><CardContent><form className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" onSubmit={submit}>
 {[{label:"Random seed",value:seed,set:setSeed,min:0,max:2147483647},{label:"Synthetic profiles",value:profiles,set:setProfiles,min:1,max:100},{label:"Schemes",value:schemes,set:setSchemes,min:1,max:100},{label:"Events per profile",value:events,set:setEvents,min:1,max:20},{label:"Runs",value:runs,set:setRuns,min:1,max:3}].map(x=><div key={x.label} className="flex flex-col gap-1"><Label>{x.label}</Label><Input type="number" min={x.min} max={x.max} value={x.value} onChange={e=>x.set(e.target.value)} required/></div>)}
 <div className="flex flex-col gap-1"><Label>Dependency coverage</Label><Select value={coverage} onChange={e=>setCoverage(e.target.value)}><option value="1">100% (complete control)</option><option value="0.75">75%</option><option value="0.5">50% (incomplete control)</option><option value="0.25">25%</option><option value="0">0% (stress test)</option></Select></div>
 <div className="sm:col-span-2 lg:col-span-3"><Button type="submit" disabled={mutation.isPending}>{mutation.isPending?"Running synthetic experiment…":"Run experiment and persist metrics"}</Button></div>
 </form>{mutation.isError&&<p role="alert" className="mt-3 text-sm text-destructive">{mutation.error.message}</p>}{mutation.isSuccess&&<p role="status" className="mt-3 rounded-md bg-muted p-3 text-sm">Saved experiment {mutation.data.experiment_id}. Metrics were calculated from this run and persisted in the database.</p>}</CardContent></Card>
 <Card><CardHeader><CardTitle>Persisted experiment runs</CardTitle></CardHeader><CardContent>{experiments.isPending?<LoadingState/>:experiments.isError?<ErrorState error={experiments.error} onRetry={()=>experiments.refetch()}/>:experiments.data.length===0?<EmptyState title="No experiment records yet" hint="Run a synthetic experiment above to create reproducible result records."/>:<ul className="divide-y divide-border">{experiments.data.map(x=><li key={x.experiment_id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"><div><p className="font-semibold">{x.name}</p><p className="text-xs text-muted-foreground">{x.config?.counts?.profiles??"—"} profiles · {x.config?.counts?.schemes??"—"} schemes · seed {x.config?.parameters?.seed??"—"} · {fmtDate(x.created_at)}</p></div><Link className="text-sm font-medium text-primary underline" to={`/research/metrics?experiment=${encodeURIComponent(x.experiment_id)}`}>View measured metrics</Link></li>)}</ul>}</CardContent></Card></div>;
}
export function ResearchMetricsPage(){
 const [selected,setSelected]=useState(""); const experiments=useQuery({queryKey:["research-experiments"],queryFn:api.researchExperiments});
 const queryId=new URLSearchParams(window.location.search).get("experiment")||""; const id=selected||queryId||experiments.data?.[0]?.experiment_id||"";
 const detail=useQuery({queryKey:["research-experiment",id],queryFn:()=>api.researchExperiment(id),enabled:!!id});
 const metric=(name:string)=>detail.data?.metrics.find(m=>m.metric_name===name)?.metric_value;
 if(experiments.isPending)return <LoadingState/>; if(experiments.isError)return <ErrorState error={experiments.error} onRetry={()=>experiments.refetch()}/>;
 return <div className="flex flex-col gap-5"><PageHeading eyebrow="Research workspace" title="Measured research metrics" description="Values below come from persisted synthetic experiment records. Evaluation reduction must be interpreted together with dependency coverage and affected-scheme recall." action={experiments.data.length>0?<div className="w-full sm:w-96"><Label htmlFor="experiment-select">Experiment</Label><Select id="experiment-select" value={id} onChange={e=>setSelected(e.target.value)}>{experiments.data.map(x=><option key={x.experiment_id} value={x.experiment_id}>{x.name}</option>)}</Select></div>:undefined}/>
 {!id?<EmptyState title="No metrics available" hint="Run an experiment on the Experiments page first."/>:detail.isPending?<LoadingState/>:detail.isError?<ErrorState error={detail.error} onRetry={()=>detail.refetch()}/>:<><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[{label:"Evaluation reduction",value:metric("evaluation_reduction_percent"),suffix:"%"},{label:"Affected-scheme recall",value:metric("affected_scheme_precision_recall_f1.recall"),suffix:""},{label:"Transition F1",value:metric("transition_precision_recall_f1.f1"),suffix:""},{label:"Event interpretation accuracy",value:metric("event_interpretation_accuracy"),suffix:""},{label:"Full scheme-state evaluations",value:metric("full_scheme_evaluations"),suffix:""},{label:"Proposed scheme-state evaluations",value:metric("proposed_scheme_evaluations"),suffix:""},{label:"Unnecessary scheme-state evaluations",value:metric("unnecessary_scheme_state_evaluations"),suffix:""},{label:"Mean full reevaluation",value:metric("mean_full_reevaluation_ms"),suffix:" ms"},{label:"Mean proposed reevaluation",value:metric("mean_proposed_reevaluation_ms"),suffix:" ms"}].map(x=><Card key={x.label}><CardContent className="pt-4"><p className="text-sm text-muted-foreground">{x.label}</p><p className="mt-1 text-2xl font-semibold">{x.value===undefined?"—":`${Number(x.value).toFixed(x.suffix==="%"?2:3)}${x.suffix}`}</p></CardContent></Card>)}</div>
 <Card><CardHeader><CardTitle>Coverage and interpretation</CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p>Experiment: <strong>{detail.data.name}</strong></p><p>Dataset: synthetic only · seed {detail.data.config?.parameters?.seed} · {detail.data.config?.counts?.profiles} profiles · {detail.data.config?.counts?.events_processed} events · {detail.data.config?.counts?.schemes} schemes · rule version(s): {(detail.data.config?.counts?.approved_rule_versions??[]).join(", ")||"none"}</p><p>Affected-scheme precision: {metric("affected_scheme_precision_recall_f1.precision")?.toFixed(3)??"—"}; recall: {metric("affected_scheme_precision_recall_f1.recall")?.toFixed(3)??"—"}; F1: {metric("affected_scheme_precision_recall_f1.f1")?.toFixed(3)??"—"}.</p><p>Transition precision: {metric("transition_precision_recall_f1.precision")?.toFixed(3)??"—"}; recall: {metric("transition_precision_recall_f1.recall")?.toFixed(3)??"—"}; F1: {metric("transition_precision_recall_f1.f1")?.toFixed(3)??"—"}.</p><p>Events with incomplete dependencies: {detail.data.config?.counts?.incomplete_dependency_events??"—"}. If this count is non-zero or recall is below 1, evaluation reduction is not evidence of safe optimization.</p><p className="text-muted-foreground">Interpretation accuracy uses a deterministic template parser; timings are machine-dependent. All results are synthetic and advisory, not official eligibility decisions.</p></CardContent></Card></>}
 </div>;
}
export function ResearchExportsPage(){
 const [kind,setKind]=useState("catalogue"); const [message,setMessage]=useState("");
 const exportData=async()=>{setMessage("");try{if(kind==="catalogue"){const page=await api.schemes({page:1,page_size:100});const rows=[["scheme_code","name","government_level","state","category","applicability","data_origin","review_status"],...page.items.map(s=>[s.scheme_code,s.name,s.government_level,s.state??"",s.category,s.applicability,s.data_origin,s.review_status])];const csv=rows.map(r=>r.map(v=>`"${String(v).replaceAll('"','""')}"`).join(",")).join("\r\n");const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download="scheme-catalogue-first-page.csv";a.click();URL.revokeObjectURL(url);setMessage(`Exported ${page.items.length} catalogue records from the live API${page.total>page.items.length?`; ${page.total-page.items.length} more records were not included`:""}.`);}else{const experiments=await api.researchExperiments();if(!experiments.length){setMessage("No persisted experiment results are available yet. Run an experiment first.");return;}const detail=await api.researchExperiment(experiments[0].experiment_id);const rows=[["metric_name","metric_value","is_synthetic_data"],...detail.metrics.map(m=>[m.metric_name,m.metric_value,String(m.is_synthetic_data)])];const csv=rows.map(r=>r.map(v=>`"${String(v).replaceAll('"','""')}"`).join(",")).join("\r\n");const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download=`${detail.name}-metrics.csv`;a.click();URL.revokeObjectURL(url);setMessage(`Exported ${detail.metrics.length} persisted metrics from ${detail.name}.`);}}catch(e){setMessage(e instanceof Error?e.message:"Export failed");}};
 return <div className="flex flex-col gap-5"><PageHeading eyebrow="Research workspace" title="Exports" description="Download live catalogue data or measured metrics from the latest persisted synthetic experiment."/><Card><CardContent className="flex flex-col gap-3 pt-4"><Label htmlFor="export-kind">Dataset</Label><Select id="export-kind" value={kind} onChange={e=>setKind(e.target.value)}><option value="catalogue">Scheme catalogue (first 100 records)</option><option value="experiments">Experiment metrics (latest run)</option></Select><Button className="w-fit" onClick={exportData}><Download className="mr-2 h-4 w-4"/>Prepare export</Button>{message&&<p role="status" className="rounded-md bg-muted p-3 text-sm">{message}</p>}</CardContent></Card></div>;
}

export function ResearchTracesPage(){const citizens=useRelevantCitizen();const [selected,setSelected]=useState("");const id=selected||citizens.data?.[0]?.id||"";const runs=useQuery({queryKey:["agent-runs",id],queryFn:()=>api.agentRuns(id),enabled:!!id});if(citizens.isPending)return <LoadingState/>;if(citizens.isError)return <ErrorState error={citizens.error} onRetry={()=>citizens.refetch()}/>;return <div className="flex flex-col gap-5"><PageHeading eyebrow="Research workspace" title="Agent execution traces" description="Inspect persisted run status and workflow outcomes. This page does not expose private chain-of-thought." action={citizens.data.length>1?<div className="w-full sm:w-72"><CitizenSelect citizens={citizens.data} value={id} onChange={setSelected}/></div>:undefined}/>{!id?<EmptyState title="No profile available"/>:runs.isPending?<LoadingState/>:runs.isError?<ErrorState error={runs.error} onRetry={()=>runs.refetch()}/>:runs.data.length===0?<EmptyState title="No agent runs recorded" hint="Submit a change through Report a Change to create a workflow run."/>:<Card><ul className="divide-y divide-border">{runs.data.map((r:any)=><li key={r.run_id} className="p-4"><div className="flex flex-wrap items-center justify-between gap-2"><p className="font-semibold">Run {r.run_id}</p><Badge tone={r.status==="completed"?"green":r.status.includes("error")?"red":"amber"}>{r.status}</Badge></div><p className="mt-1 text-xs text-muted-foreground">Mode: {r.mode??"—"} · Duration: {r.duration_ms??"—"} ms</p>{Boolean(r.proposal?.summary?.length)&&<ul className="mt-3 list-disc pl-5 text-sm">{r.proposal.summary.map((p:any,i:number)=><li key={i}>{p.label}: {p.old_display} → {p.new_display}</li>)}</ul>}{r.errors?.length>0&&<p className="mt-2 text-sm text-destructive">{r.errors.map((e:any)=>e.message).join("; ")}</p>}</li>)}</ul></Card>}</div>;}

export function CitizenOverviewPage() {
  const citizens = useRelevantCitizen();
  const id = citizens.data?.[0]?.id ?? "";
  const states = useQuery({ queryKey: ["citizen-overview-states", id], queryFn: () => api.citizenStates(id), enabled: !!id });
  const transitions = useQuery({ queryKey: ["citizen-overview-transitions", id], queryFn: () => api.citizenTransitions(id), enabled: !!id });
  const evaluations = useQuery({ queryKey: ["citizen-overview-evaluations", id], queryFn: () => api.citizenEvaluations(id), enabled: !!id });

  if (citizens.isPending) return <LoadingState label="Loading your overview…" />;
  if (citizens.isError) return <ErrorState error={citizens.error} onRetry={() => citizens.refetch()} />;
  const citizen = citizens.data[0];
  if (!citizen) return (
    <div className="flex flex-col gap-5">
      <PageHeading eyebrow="Citizen workspace" title="Welcome" description="Your profile and eligibility history will appear here." />
      <EmptyState title="No profile is linked to this account" hint="Register a citizen account to create a self-reported profile. Do not enter government identity numbers." />
    </div>
  );

  const latest = states.data?.[states.data.length - 1];
  const currentEvaluations = latest
    ? (evaluations.data ?? []).filter((evaluation) => evaluation.state_id === latest.id)
    : [];
  const resultTone = (result: string) => result === "ELIGIBLE" ? "green" : result === "NOT_ELIGIBLE" ? "red" : "amber";

  return (
    <div className="flex flex-col gap-5">
      <PageHeading
        eyebrow="Your welfare workspace"
        title={`Welcome, ${citizen.display_name}`}
        description="Your starting profile is the first point in your history. Explore the scheme information that can be checked today, then update your details whenever your circumstances change."
      />
      <section aria-labelledby="how-this-works-title" className="rounded-2xl border border-border bg-card p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.14em] text-primary">A simple guide</p>
            <h2 id="how-this-works-title" className="mt-1 text-lg font-semibold">Your journey, from first profile to future changes</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">We start with the details you choose to share. Later, when life changes, we compare a new profile with your earlier one and explain whether reviewed scheme conditions are affected.</p>
          </div>
          <Badge tone={citizen.is_synthetic ? "purple" : "blue"}>{citizen.is_synthetic ? "Synthetic demo profile" : "Your profile"}</Badge>
        </div>
        <div className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {[
            { icon: ClipboardCheck, title: "1. Start with your profile", text: "The details you share at registration form your first saved profile. You can skip questions you do not know or prefer not to answer." },
            { icon: SearchCheck, title: "2. See what can be checked", text: "We compare your recorded details only with scheme conditions that have been reviewed. Missing details stay unknown, not assumed." },
            { icon: BookOpen, title: "3. Explore scheme information", text: "Read about benefits, conditions and sources. A catalogue entry is not treated as an approved eligibility rule." },
            { icon: History, title: "4. Update when life changes", text: "Report a change later. We preserve your earlier profile and explain what changed in the next assessment." },
          ].map((step) => {
            const Icon = step.icon;
            return <div key={step.title} className="flex gap-3 rounded-xl bg-muted/65 p-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-card text-primary shadow-sm"><Icon className="h-4 w-4" aria-hidden /></span>
              <div><h3 className="text-sm font-semibold">{step.title}</h3><p className="mt-1 text-xs leading-relaxed text-muted-foreground">{step.text}</p></div>
            </div>;
          })}
        </div>
        <p className="mt-4 border-t border-border pt-3 text-xs text-muted-foreground">Your details are self-reported and are not independently verified here. Results are informational, depend on reviewed scheme information, and are not official government decisions.</p>
      </section>

      <section className="flex flex-col gap-2 rounded-xl border border-border bg-card p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-primary">Your starting point</p>
          <h2 className="mt-1 font-semibold">{latest ? "Your first profile is saved" : "Your starting profile is being prepared"}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{latest ? `Profile version ${latest.version} is the reference point for future comparisons. Earlier versions are kept when you confirm a change.` : "Once your first profile is recorded, it becomes the baseline for scheme assessments and future comparisons."}</p>
        </div>
        <Badge tone={latest ? "green" : "amber"}>{latest ? `Version ${latest.version}` : "No saved profile yet"}</Badge>
      </section>

      <div className="grid gap-3 sm:grid-cols-3">
        {[
          { label: "Profile versions", value: states.data?.length ?? (states.isError ? "Unavailable" : "—"), hint: "Your saved circumstances over time" },
          { label: "Eligibility outcome changes", value: transitions.data ? transitions.data.filter((item) => item.from_result !== item.to_result).length : (transitions.isError ? "Unavailable" : "—"), hint: "Results that changed between versions" },
          { label: "Scheme assessments", value: evaluations.data?.length ?? (evaluations.isError ? "Unavailable" : "—"), hint: "Checks across your saved profile versions" },
        ].map((item) => (
          <Card key={item.label}><CardContent className="pt-4">
            <p className="text-sm text-muted-foreground">{item.label}</p>
            <p className="mt-1 text-2xl font-semibold">{typeof item.value === "number" ? fmtNumber(item.value) : item.value}</p>
            <p className="mt-1 text-xs text-muted-foreground">{item.hint}</p>
          </CardContent></Card>
        ))}
      </div>

      <section className="flex flex-col gap-3 rounded-xl border border-border bg-muted/35 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="font-semibold">Have your circumstances changed?</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">Use the guided update only when something has changed since your starting profile. We will show you a review before saving a new version.</p>
        </div>
        <Button asChild variant="outline" className="shrink-0">
          <Link to={`/citizens/${citizen.id}/report`}>Update my circumstances</Link>
        </Button>
      </section>

      <Card>
        <CardHeader>
          <CardTitle>What the available schemes say</CardTitle>
          <p className="text-sm text-muted-foreground">These are assessments for schemes with structured rules. Candidate or incomplete rules remain uncertain; catalogue entries without usable rules are not treated as rejections.</p>
        </CardHeader>
        <CardContent>
          {evaluations.isPending ? <LoadingState /> : evaluations.isError ? <ErrorState error={evaluations.error} onRetry={() => evaluations.refetch()} />
            : !latest || currentEvaluations.length === 0 ? <EmptyState title="No scheme assessments available yet" hint="Some catalogue records still need reviewed conditions before they can be assessed. No result does not mean that you have been rejected." />
              : <ul className="grid gap-3 md:grid-cols-2">
                {currentEvaluations.map((evaluation: Evaluation) => (
                  <li key={evaluation.id} className="rounded-xl border border-border p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <Link className="font-medium text-primary underline" to={`/schemes/${encodeURIComponent(evaluation.scheme_code)}`}>{evaluation.scheme_name}</Link>
                      <Badge tone={resultTone(evaluation.result)}>{outcomeLabel(evaluation.result)}</Badge>
                    </div>
                    <p className="mt-2 text-xs text-muted-foreground">
                      {evaluation.authoritative ? "Based on reviewed scheme conditions" : "Not yet confirmed against reviewed scheme conditions"}
                    </p>
                    {evaluation.reasons.map((reason) => (
                      <div key={reason.condition_id} className="mt-2 text-sm">
                        <span className="font-medium">{reason.description || citizenLabel(reason.attribute)}</span>
                        <span className="ml-2 text-xs text-muted-foreground">{reason.outcome === "PASSED" ? "Meets this condition" : reason.outcome === "FAILED" ? "Does not meet this condition" : "More information is needed"}
                          {reason.actual !== null && reason.actual !== undefined ? ` · Recorded detail: ${citizenValue(reason.attribute, reason.actual)}` : ""}
                        </span>
                        {conditionLogicContext(reason.group_context, reason.outcome) && <p className="mt-1 text-xs text-teal-800">{conditionLogicContext(reason.group_context, reason.outcome)}</p>}
                        {(reason.source?.url?.startsWith("https://") || reason.source?.url?.startsWith("http://")) && (
                          <a className="ml-2 text-xs text-primary underline" href={reason.source.url} target="_blank" rel="noreferrer">
                            View supporting source
                          </a>
                        )}
                      </div>
                    ))}
                    {!evaluation.authoritative && <p className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-950">This assessment is informational and has not been confirmed against reviewed scheme conditions. It is not an official eligibility decision.</p>}
                  </li>
                ))}
              </ul>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Recent eligibility changes</CardTitle></CardHeader>
        <CardContent>
          {transitions.isPending ? <LoadingState /> : transitions.isError ? <ErrorState error={transitions.error} onRetry={() => transitions.refetch()} />
            : !transitions.data.length ? <EmptyState title="No eligibility changes identified yet" hint="When a confirmed change affects reviewed scheme conditions, the result will appear here." />
              : <ul className="divide-y divide-border">{transitions.data.slice(0, 4).map((transition) => (
                <li key={transition.id} className="py-3">
                  <div className="flex items-start justify-between gap-2"><p className="font-medium">{transition.scheme_name}</p><Badge tone={resultTone(transition.to_result)}>{outcomeLabel(transition.to_result)}</Badge></div>
                  <p className="mt-1 text-xs text-muted-foreground">{transitionLabel(transition.transition_type)} · {fmtDate(transition.detected_at)}</p>
                  {transition.explanation && <p className="mt-2 text-sm text-muted-foreground">{transition.explanation}</p>}
                </li>
              ))}</ul>}
          <Link className="mt-3 inline-block text-sm font-medium text-primary underline" to="/transitions">View your journey</Link>
        </CardContent>
      </Card>
    </div>
  );
}
