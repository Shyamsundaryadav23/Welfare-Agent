import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { citizenLabel, citizenValue, conditionLogicContext, outcomeLabel } from "@/utils/citizen-display";
import type { EligibilityChatResponse } from "@/types/api";

function resultTone(status: string): "green" | "red" | "amber" {
  if (status === "ELIGIBLE") return "green";
  if (status === "NOT_ELIGIBLE") return "red";
  return "amber";
}

function conditionOutcome(outcome: string) {
  if (outcome === "PASSED") return "Meets this condition";
  if (outcome === "FAILED") return "Does not meet this condition";
  return "Not enough information";
}

function sourceStatus(status: string | null | undefined) {
  if (!status || status === "candidate" || status === "pending_review") return "Awaiting review";
  if (status === "verified" || status === "approved") return "Reviewed";
  if (status === "conflicting") return "Conflicting information";
  return status.replaceAll("_", " ");
}

export function EligibilityResults({ response }: { response: EligibilityChatResponse }) {
  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      <p className="text-sm">
        Initial assessments for <strong>{response.citizen_name}</strong>.
        {response.is_synthetic_citizen && <span className="ml-2"><Badge tone="purple">Synthetic demo profile</Badge></span>}
      </p>
      {response.temporary_answers_used && (
        <p role="status" className="rounded-md border border-blue-300 bg-blue-50 p-3 text-sm text-blue-950">
          Your follow-up answers were used for this check only. They were not saved to your profile.
        </p>
      )}
      {response.results.length === 0 ? (
        <p className="rounded-lg bg-muted/70 p-3 text-sm text-muted-foreground">There is not enough reviewed scheme information to make an assessment yet. No result does not mean you are ineligible.</p>
      ) : response.results.map((scheme) => (
        <Card key={scheme.scheme_code}>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <CardTitle>{scheme.scheme_name}</CardTitle>
              <Badge tone={resultTone(scheme.status)}>{outcomeLabel(scheme.status)}</Badge>
            </div>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {!scheme.authoritative && <p className="rounded-md bg-amber-50 p-2 text-sm text-amber-950">This scheme information has not been reviewed sufficiently to support a confirmed assessment.</p>}
            {scheme.conditions.map((condition, index) => (
              <div key={`${condition.attribute}-${index}`} className="rounded-lg bg-muted/60 p-3 text-sm">
                <p className="font-medium">{condition.description || citizenLabel(condition.attribute)}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {conditionOutcome(condition.outcome)}
                  {condition.actual !== null && condition.actual !== undefined ? ` · Your recorded detail: ${citizenValue(condition.attribute, condition.actual)}` : ""}
                  {condition.reason_code === "MISSING_VALUE" ? " · This detail has not been provided" : ""}
                </p>
                {conditionLogicContext(condition.group_context, condition.outcome) && <p className="mt-1 text-xs text-teal-800">{conditionLogicContext(condition.group_context, condition.outcome)}</p>}
              </div>
            ))}
            {scheme.sources.some((source) => Boolean(source.url)) && (
              <div className="mt-1 border-t border-border pt-2">
                <p className="mb-1 text-xs font-medium text-muted-foreground">Supporting information</p>
                {scheme.sources.filter((source) => source.url).map((source, index) => (
                  <a key={source.source_id ?? source.url ?? index} className="inline-flex items-center gap-1 text-xs text-primary underline" href={source.url!} target="_blank" rel="noreferrer">
                    {sourceStatus(source.verification_status)} <ExternalLink className="h-3 w-3" aria-hidden />
                  </a>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      ))}
      {response.caveats.map((caveat, index) => <p key={index} role="note" className="rounded-md bg-amber-50 p-2 text-xs text-amber-950">{caveat}</p>)}
      <p className="text-xs text-muted-foreground">These results are informational and are not an official government eligibility decision.</p>
    </div>
  );
}
