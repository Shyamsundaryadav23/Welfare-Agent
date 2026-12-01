import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "@/app/auth";
import { EmptyState, ErrorState, LoadingState } from "@/components/StateViews";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/services/api";
import { citizenLabel, citizenValue, conditionLogicContext, eventLabel, outcomeLabel, transitionLabel } from "@/utils/citizen-display";
import { fmtDate } from "@/utils/format";

export function CitizensPage() {
  const q = useQuery({ queryKey: ["citizens"], queryFn: api.citizens });
  if (q.isPending) return <LoadingState label="Loading citizens…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">Citizens</h1>
      <Card>
        {q.data.length === 0 ? <EmptyState title="No citizen profiles available" hint="Seed synthetic citizens with the demo-seed command (see README)." /> : (
          <ul className="divide-y divide-border">
            {q.data.map((c) => (
              <li key={c.id}>
                <Link to={`/citizens/${c.id}`} className="flex items-center gap-2 p-4 hover:bg-muted">
                  <span className="font-medium">{c.display_name}</span>
                  <span className="text-xs text-muted-foreground">{c.synthetic_ref}</span>
                  {c.is_synthetic && <Badge tone="purple">SYNTHETIC</Badge>}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

export function CitizenDetailPage() {
  const { id = "" } = useParams();
  const { state: authState } = useAuth();
  const isCitizen = authState.status === "authenticated" && authState.user.role === "CITIZEN";
  const citizen = useQuery({ queryKey: ["citizen", id], queryFn: () => api.citizen(id), retry: false });
  const states = useQuery({ queryKey: ["citizen", id, "states"], queryFn: () => api.citizenStates(id), enabled: citizen.isSuccess });
  const events = useQuery({ queryKey: ["citizen", id, "events"], queryFn: () => api.citizenEvents(id), enabled: citizen.isSuccess });
  const transitions = useQuery({ queryKey: ["citizen", id, "transitions"], queryFn: () => api.citizenTransitions(id), enabled: citizen.isSuccess });
  const evals = useQuery({ queryKey: ["citizen", id, "evals"], queryFn: () => api.citizenEvaluations(id), enabled: citizen.isSuccess });

  if (citizen.isPending) return <LoadingState />;
  if (citizen.isError) return <div><Link to={isCitizen ? "/" : "/citizens"} className="text-sm underline">← Back</Link><ErrorState error={citizen.error} /></div>;
  const c = citizen.data;

  return (
    <div className="flex flex-col gap-5">
      <Link to={isCitizen ? "/" : "/citizens"} className="w-fit text-sm text-primary underline">← {isCitizen ? "Back to overview" : "Back to citizens"}</Link>
      <div className="flex flex-col gap-3 border-b border-border pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-primary">{isCitizen ? "Your account" : "Citizen record"}</p>
          <h1 className="mt-1 text-2xl font-semibold">{c.display_name}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{isCitizen ? "Review the details currently saved for you, your starting profile and later updates." : `Profile reference ${c.synthetic_ref}`}</p>
        </div>
        <div className="flex items-center gap-2">
          {c.is_synthetic && <Badge tone="purple">Synthetic demo profile</Badge>}
        </div>
      </div>

      {isCitizen && (
        <div role="note" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
          The information below is based on details recorded in this prototype. It is not independently verified and is not an official government record.
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>{isCitizen ? "Your profile history" : "State history"}</CardTitle>
          <p className="text-sm text-muted-foreground">{isCitizen ? "Each confirmed update creates a new profile version. Earlier versions remain available for you to review." : "Versioned profile snapshots and their effective dates."}</p>
        </CardHeader>
        <CardContent>
          {states.isPending ? <LoadingState /> : states.isError ? <ErrorState error={states.error} onRetry={() => states.refetch()} />
            : states.data.length === 0 ? <EmptyState title="No profile history yet" /> : (
              <ol className="flex flex-col gap-3">
                {[...states.data].sort((a, b) => b.version - a.version).map((s, index) => (
                  <li key={s.id} className="rounded-xl border border-border p-4 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-semibold">{isCitizen ? `Profile version ${s.version}` : `Version ${s.version}`}</p>
                      {index === 0 && <Badge tone="green">Most recent</Badge>}
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">Effective from {fmtDate(s.valid_from)} · saved on {fmtDate(s.recorded_at)}</p>
                    <dl className="mt-3 grid gap-2 sm:grid-cols-2">
                      {Object.entries(s.attributes).map(([key, value]) => (
                        <div key={key} className="rounded-lg bg-muted/70 px-3 py-2">
                          <dt className="text-xs text-muted-foreground">{isCitizen ? citizenLabel(key) : key}</dt>
                          <dd className="mt-0.5 break-words font-medium">{isCitizen ? citizenValue(key, value) : JSON.stringify(value)}</dd>
                        </div>
                      ))}
                    </dl>
                  </li>
                ))}
              </ol>
            )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{isCitizen ? "Profile activity" : "Events"}</CardTitle>
          {isCitizen && <p className="text-sm text-muted-foreground">The effective date is when a change applies. The saved date is when it was recorded here.</p>}
        </CardHeader>
        <CardContent>
          {events.isPending ? <LoadingState /> : events.isError ? <ErrorState error={events.error} onRetry={() => events.refetch()} />
            : events.data.length === 0 ? <EmptyState title="No changes reported yet" /> : (
              <ul className="divide-y divide-border text-sm">
                {events.data.map((event) => (
                  <li key={event.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:items-start sm:justify-between">
                    <div>
                      <p className="font-medium">{isCitizen ? eventLabel(event.event_type) : event.event_type}</p>
                      <p className="text-xs text-muted-foreground">{isCitizen && event.event_type === "initial_state" ? "Your first saved profile is the reference point for future comparisons." : Object.keys(event.payload ?? {}).map((key) => isCitizen ? citizenLabel(key) : key).join(", ") || "Change details saved"}</p>
                    </div>
                    <p className="text-xs text-muted-foreground">Applies from {fmtDate(event.effective_at)} · saved on {fmtDate(event.recorded_at)}</p>
                  </li>
                ))}
              </ul>
            )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{isCitizen ? "Eligibility changes" : "Eligibility transitions"}</CardTitle>
          {isCitizen && <p className="text-sm text-muted-foreground">See whether a reported change affected the conditions recorded for a scheme.</p>}
        </CardHeader>
        <CardContent>
          {transitions.isPending ? <LoadingState /> : transitions.isError ? <ErrorState error={transitions.error} onRetry={() => transitions.refetch()} />
            : transitions.data.length === 0 ? <EmptyState title="No eligibility changes identified yet" hint="A result appears when a confirmed change affects a reviewed scheme condition." /> : (
              <ul className="flex flex-col gap-3">
                {transitions.data.map((t) => (
                  <li key={t.id} className="rounded-xl border border-border p-3 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-medium">{t.scheme_name}</p>
                      <Badge tone={t.transition_type === "NEWLY_ELIGIBLE" ? "green" : t.transition_type === "NO_LONGER_ELIGIBLE" ? "red" : t.to_result === "UNKNOWN" ? "amber" : "neutral"}>
                        {isCitizen ? transitionLabel(t.transition_type) : t.transition_type}
                      </Badge>
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {isCitizen ? `${outcomeLabel(t.from_result)} → ${outcomeLabel(t.to_result)}` : `${t.from_result ?? "none"} → ${t.to_result}`}
                    </p>
                    {t.explanation && <p className="mt-2 leading-relaxed text-muted-foreground">{t.explanation}</p>}
                  </li>
                ))}
              </ul>
            )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{isCitizen ? "Scheme assessments" : "Eligibility evaluations"}</CardTitle>
          {isCitizen && <p className="text-sm text-muted-foreground">Only reviewed conditions can support a meaningful assessment. Missing information is not treated as a rejection.</p>}
        </CardHeader>
        <CardContent>
          {evals.isPending ? <LoadingState /> : evals.isError ? <ErrorState error={evals.error} onRetry={() => evals.refetch()} />
            : evals.data.length === 0 ? <EmptyState title="No scheme assessments available yet" hint="No reviewed, usable scheme conditions are currently available for this profile." /> : (
              <ul className="flex flex-col gap-3">
                {evals.data.map((evaluation) => (
                  <li key={evaluation.id} className="rounded-xl border border-border p-3 text-sm">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <Link className="font-medium text-primary underline" to={`/schemes/${encodeURIComponent(evaluation.scheme_code)}`}>{evaluation.scheme_name}</Link>
                      <Badge tone={evaluation.result === "ELIGIBLE" ? "green" : evaluation.result === "NOT_ELIGIBLE" ? "red" : "amber"}>
                        {isCitizen ? outcomeLabel(evaluation.result) : evaluation.result}
                      </Badge>
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {isCitizen
                        ? (evaluation.authoritative ? "Based on reviewed scheme conditions" : "Not confirmed against reviewed scheme conditions")
                        : `Rule ${evaluation.rule_version ?? "—"} · ${evaluation.rule_status ?? "no rule"} · ${evaluation.authoritative ? "authoritative" : "not authoritative"}`}
                    </p>
                    {evaluation.reasons.map((reason) => (
                      <p key={reason.condition_id} className="mt-2">
                        <strong>{reason.description || (isCitizen ? citizenLabel(reason.attribute) : reason.attribute)}</strong>
                        {isCitizen
                          ? <span className="ml-2 text-muted-foreground">{reason.outcome === "PASSED" ? "Meets this condition" : reason.outcome === "FAILED" ? "Does not meet this condition" : "Not enough information"}{reason.actual !== null && reason.actual !== undefined ? ` · Recorded detail: ${citizenValue(reason.attribute, reason.actual)}` : ""}</span>
                          : <span className="ml-2 text-xs text-muted-foreground">{reason.outcome} ({reason.reason_code}) · actual: {JSON.stringify(reason.actual)}</span>}
                        {isCitizen && conditionLogicContext(reason.group_context, reason.outcome) && <span className="mt-1 block text-xs text-teal-800">{conditionLogicContext(reason.group_context, reason.outcome)}</span>}
                      </p>
                    ))}
                    {!evaluation.authoritative && <p className="mt-2 text-xs text-amber-900">{isCitizen ? "This assessment is provisional and is not an official eligibility decision." : "This evaluation is not authoritative."}</p>}
                    {evaluation.detail?.sources?.map((source) => (source.url?.startsWith("https://") || source.url?.startsWith("http://")) && (
                      <a key={source.source_id ?? source.url} className="mt-2 inline-block text-xs text-primary underline" href={source.url} target="_blank" rel="noreferrer">View supporting source</a>
                    ))}
                  </li>
                ))}
              </ul>
            )}
        </CardContent>
      </Card>
    </div>
  );
}
