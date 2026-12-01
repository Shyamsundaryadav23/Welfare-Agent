import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, CheckCircle2, Loader2, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api } from "@/services/api";
import type { AgentRun } from "@/types/api";
import { outcomeLabel, transitionLabel } from "@/utils/citizen-display";
import { dateInputToEffectiveAt } from "@/utils/effective-date";

const STATUS_TEXT: Record<string, string> = {
  awaiting_confirmation: "Review your change",
  awaiting_clarification: "One more detail is needed",
  succeeded: "Your update has been saved",
  invalid: "This change needs to be corrected",
  rejected: "No changes were saved",
  failed: "We could not complete this update",
  interpretation_unavailable: "Use the guided form to continue",
};

interface Props {
  run: AgentRun;
  busy: boolean;
  error?: string | null;
  onConfirm: () => void;
  onReject: () => void;
  onClarify: (b: { text?: string; effective_at?: string; ignore_unsupported?: boolean }) => void;
}

export function RunPanel({ run, busy, error, onConfirm, onReject, onClarify }: Props) {
  const [text, setText] = useState("");
  const [date, setDate] = useState("");
  const needsDate = run.clarifications.some((c) => c.code === "MISSING_EFFECTIVE_DATE" || c.code === "AMBIGUOUS_EFFECTIVE_DATE");
  const unsupported = run.clarifications.some((c) => c.code === "UNSUPPORTED_ATTRIBUTE_MENTION");
  const transitionCodes = [...new Set(run.result?.transitions.map((item) => item.scheme_code) ?? [])];
  const schemeNames = useQuery({
    queryKey: ["run-panel-scheme-names", transitionCodes],
    queryFn: async () => Promise.all(transitionCodes.map(async (code) => {
      try {
        const scheme = await api.scheme(code);
        return [code, scheme.name] as const;
      } catch {
        return [code, "Scheme assessment"] as const;
      }
    })),
    enabled: transitionCodes.length > 0,
    staleTime: 5 * 60_000,
  });
  const displayNames = new Map(schemeNames.data ?? []);
  const tone = run.status === "succeeded" ? "green" : ["invalid", "failed"].includes(run.status) ? "red" : "amber";
  const title = STATUS_TEXT[run.status] ?? "Update status";

  return (
    <Card aria-label="Change review result">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {run.status === "succeeded" ? <CheckCircle2 className="h-5 w-5 text-emerald-700" aria-hidden /> : <AlertCircle className="h-5 w-5 text-amber-700" aria-hidden />}
          <span>{title}</span>
          <Badge tone={tone}>{run.status === "succeeded" ? "Saved" : run.confirmation_required ? "Awaiting your review" : run.status === "awaiting_clarification" ? "Needs a detail" : "Review"}</Badge>
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          {run.confirmation_required
            ? "Check the details below. Nothing has changed in your profile yet."
            : run.status === "succeeded"
              ? "Your confirmed change has been added to your profile history."
              : "Review the information below and follow the next step."}
        </p>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 text-sm">
        {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-destructive">{error}</p>}

        {run.status === "interpretation_unavailable" && (
          <p role="status" className="rounded-lg bg-muted p-3">{run.fallback ?? "The written-message option is not available right now. Return to the guided form to enter the change."}</p>
        )}

        {run.proposal && run.proposal.summary.length > 0 && (
          <section aria-labelledby="proposed-change-title">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h3 id="proposed-change-title" className="font-semibold">Change to be saved</h3>
              {run.proposal.effective_at && <span className="text-xs text-muted-foreground">Applies from {run.proposal.effective_at.slice(0, 10)}</span>}
            </div>
            <ul className="flex flex-col gap-2">
              {run.proposal.summary.map((item) => (
                <li key={item.attribute} className="rounded-xl border border-border p-3">
                  <p className="font-medium">{item.label}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-muted-foreground">{item.old_display || "Not recorded"}</span>
                    <span aria-hidden className="text-muted-foreground">→</span>
                    <strong>{item.new_display}</strong>
                  </div>
                  {item.evidence && <p className="mt-2 text-xs text-muted-foreground">From your message: “{item.evidence}”</p>}
                </li>
              ))}
            </ul>
          </section>
        )}

        {run.validation?.issues.length ? (
          <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
            <p className="font-semibold">Please check these details</p>
            <ul className="mt-1 list-disc pl-5">{run.validation.issues.map((issue, index) => <li key={index}>{issue.message}</li>)}</ul>
          </div>
        ) : null}

        {run.clarifications.length > 0 && (
          <div className="flex flex-col gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3" role="group" aria-label="More information needed">
            <div>
              <h3 className="font-semibold text-amber-950">Please clarify</h3>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-amber-950">{run.clarifications.map((item, index) => <li key={index}>{item.question}</li>)}</ul>
            </div>
            {needsDate && <label className="flex flex-col gap-1 text-amber-950">When did this change take effect?<Input type="date" value={date} onChange={(event) => setDate(event.target.value)} /><span className="text-xs">Selecting today records the current time in your local timezone.</span></label>}
            {run.mode === "natural_language" && <label className="flex flex-col gap-1 text-amber-950">Additional details<Input value={text} onChange={(event) => setText(event.target.value)} placeholder="Answer the question above" /></label>}
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy || (!text.trim() && !date)} onClick={() => onClarify({ ...(text.trim() ? { text: text.trim() } : {}), ...(date ? { effective_at: dateInputToEffectiveAt(date) } : {}) })}>Submit details</Button>
              {unsupported && <Button variant="outline" disabled={busy} onClick={() => onClarify({ ignore_unsupported: true })}>Continue without that detail</Button>}
              <Button variant="ghost" disabled={busy} onClick={onReject}>Cancel</Button>
            </div>
          </div>
        )}

        {run.confirmation_required && (
          <div className="flex flex-col gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4">
            <div className="flex items-start gap-2">
              <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-amber-900" aria-hidden />
              <div>
                <p className="font-semibold text-amber-950">You are in control</p>
                <p className="mt-1 text-sm text-amber-950">Nothing has been saved yet. Confirm to add this change to your profile history and review any scheme assessments it may affect.</p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy} onClick={onConfirm}>{busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}Confirm and save change</Button>
              <Button variant="outline" disabled={busy} onClick={onReject}>Cancel</Button>
            </div>
          </div>
        )}

        {run.result && (
          <section aria-labelledby="saved-result-title" className="rounded-xl border border-border p-3">
            <h3 id="saved-result-title" className="font-semibold">What happened next</h3>
            {run.result.states?.current_version != null && (
              <p className="mt-1 text-sm text-muted-foreground">Your profile was saved as version {run.result.states.current_version}.</p>
            )}
            <div className="mt-3">
              <p className="mb-2 font-medium">Scheme assessment changes</p>
              {run.result.transitions.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  {run.result.coverage?.exhaustive
                    ? "No reviewed scheme assessment changed because of this update."
                    : "No confirmed scheme change is available yet. Some scheme information or links may still need review."}
                </p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {run.result.transitions.map((item) => (
                    <li key={item.scheme_code} className="flex flex-col gap-1 rounded-lg bg-muted/70 p-3 sm:flex-row sm:items-center sm:justify-between">
                      <div>
                        <p className="font-medium">{displayNames.get(item.scheme_code) ?? "Scheme assessment"}</p>
                        <p className="text-xs text-muted-foreground">{outcomeLabel(item.from)} → {outcomeLabel(item.to)}</p>
                      </div>
                      <Badge tone={item.transition_type === "NEWLY_ELIGIBLE" ? "green" : item.transition_type === "NO_LONGER_ELIGIBLE" ? "red" : "neutral"}>
                        {transitionLabel(item.transition_type)}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
              {run.result.coverage && !run.result.coverage.exhaustive && (
                <p className="mt-3 text-xs text-amber-900">This may not include every scheme. Some scheme conditions or supporting information have not yet been reviewed.</p>
              )}
            </div>
            {run.status === "succeeded" && <Link className="mt-3 inline-block text-sm font-medium text-primary underline" to={`/citizens/${run.citizen_id}`}>View your updated profile and history</Link>}
          </section>
        )}

        {run.status === "failed" && !error && (
          <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-900">We could not save this change. Your previous profile remains unchanged. Please try again.</p>
        )}
      </CardContent>
    </Card>
  );
}
