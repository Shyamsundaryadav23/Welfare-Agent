import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ErrorState, LoadingState } from "@/components/StateViews";
import { RunPanel } from "@/components/RunPanel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/services/api";
import type { AgentRun, AgentSubmit, AttributeInfo } from "@/types/api";
import { dateInputToEffectiveAt } from "@/utils/effective-date";

function parseValue(a: AttributeInfo, raw: string): unknown {
  if (a.type === "number") return raw.trim() === "" ? NaN : Number(raw);
  if (a.type === "boolean") return raw === "true";
  if (a.type === "array") return raw.split(",").map((x) => x.trim()).filter(Boolean);
  return raw;
}

export function ReportChangePage() {
  const { id = "" } = useParams();
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["agent-status"], queryFn: api.agentStatus, retry: false });
  const [tab, setTab] = useState<"nl" | "form">("form");
  const [text, setText] = useState("");
  const [date, setDate] = useState("");
  const [attr, setAttr] = useState("");
  const [value, setValue] = useState("");
  const [run, setRun] = useState<AgentRun | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const apply = { onSuccess: (r: AgentRun) => {
    setRun(r); setLocalError(null);
    if (r.status === "succeeded") {
      for (const key of [
        ["citizen-overview-states", id], ["citizen-overview-transitions", id], ["citizen-overview-evaluations", id],
        ["citizen", id], ["timeline-states", id], ["timeline-events", id], ["transition-history", id],
      ]) queryClient.invalidateQueries({ queryKey: key });
    }
  }, onError: (e: unknown) => {
    if (e instanceof ApiError && e.status >= 400 && e.status < 500) setLocalError(e.message);
    else setLocalError("We could not process this change. Please try again.");
  } };
  const submit = useMutation({ mutationFn: (b: AgentSubmit) => api.agentSubmit(b), ...apply });
  const clarify = useMutation({ mutationFn: (b: { text?: string; effective_at?: string; ignore_unsupported?: boolean }) => api.agentClarify(run!.run_id, b), ...apply });
  const confirm = useMutation({ mutationFn: () => api.agentConfirm(run!.run_id), ...apply });
  const reject = useMutation({ mutationFn: () => api.agentReject(run!.run_id), ...apply });
  const busy = submit.isPending || clarify.isPending || confirm.isPending || reject.isPending;

  if (status.isPending) return <LoadingState />;
  if (status.isError) return <ErrorState error={status.error} onRetry={() => status.refetch()} />;
  const s = status.data;
  const nlOk = s.natural_language.usable;
  const info = s.attributes.find((a) => a.name === attr);

  const submitForm = () => {
    if (!info) return setLocalError("Choose what changed.");
    const v = parseValue(info, value);
    if (typeof v === "number" && Number.isNaN(v)) return setLocalError(`Enter a number for ${info.label}.`);
    if (info.type !== "boolean" && (v === "" || (Array.isArray(v) && v.length === 0))) return setLocalError("Enter the new value.");
    setLocalError(null);
    submit.mutate({
      citizen_id: id, structured: { changes: { [info.name]: { new: v } } },
      ...(date ? { effective_at: dateInputToEffectiveAt(date) } : {}),
    });
  };

  return (
    <div className="flex max-w-2xl flex-col gap-4">
      <Link to="/" className="text-sm text-primary underline">← Back to overview</Link>
      <h1 className="text-xl font-semibold">Report a change</h1>
      <div role="note" className="rounded-xl border border-border bg-muted/70 p-4 text-sm">
        Tell us what changed. We will check the details and show you a preview before anything is saved. Your earlier profile details will remain in your history.
      </div>

      <div role="tablist" aria-label="How would you like to report the change?" className="flex flex-wrap gap-2">
        <Button role="tab" aria-selected={tab === "form"} variant={tab === "form" ? "default" : "outline"} onClick={() => setTab("form")}>Use the guided form</Button>
        {nlOk && <Button role="tab" aria-selected={tab === "nl"} variant={tab === "nl" ? "default" : "outline"} onClick={() => setTab("nl")}>Describe in your own words</Button>}
      </div>
      {!nlOk && <p role="note" className="rounded-lg border border-border bg-muted/50 p-3 text-xs text-muted-foreground">The guided form is available now. Writing a change in your own words will appear when the optional language assistant is enabled for this installation.</p>}

      {tab === "nl" && nlOk ? (
        <Card><CardHeader><CardTitle>Describe what changed</CardTitle><p className="text-sm text-muted-foreground">Include the new value and, when you know it, the date the change took effect.</p></CardHeader><CardContent className="flex flex-col gap-3">
          <Label htmlFor="nl-text">What changed?</Label>
          <textarea id="nl-text" className="min-h-24 rounded-md border border-border bg-card p-2 text-sm" maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="For example: My annual household income decreased to ₹2.4 lakh from 2 November 2026." />
          <Button disabled={busy || !text.trim()} onClick={() => submit.mutate({ citizen_id: id, text })}>Review my change</Button>
        </CardContent></Card>
      ) : (
        <Card><CardHeader><CardTitle>What would you like to update?</CardTitle><p className="text-sm text-muted-foreground">Choose the detail that changed and enter its new value.</p></CardHeader><CardContent className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5"><Label htmlFor="attr">What changed</Label>
            <Select id="attr" value={attr} onChange={(e) => { setAttr(e.target.value); setValue(""); }}>
              <option value="">Select…</option>{s.attributes.map((a) => <option key={a.name} value={a.name}>{a.label}{a.unit ? ` (${a.unit})` : ""}</option>)}
            </Select></div>
          {info && <div className="flex flex-col gap-1.5"><Label htmlFor="val">What is the new value?</Label>
            {info.enum ? <Select id="val" value={value} onChange={(e) => setValue(e.target.value)}><option value="">Select…</option>{info.enum.map((x) => <option key={x}>{x}</option>)}</Select>
              : info.type === "boolean" ? <Select id="val" value={value} onChange={(e) => setValue(e.target.value)}><option value="">Select…</option><option value="true">Yes</option><option value="false">No</option></Select>
              : <Input id="val" type={info.type === "number" ? "number" : "text"} value={value} onChange={(e) => setValue(e.target.value)} placeholder={info.type === "array" ? "comma-separated" : ""} />}</div>}
          <div className="flex flex-col gap-1.5"><Label htmlFor="date">When did this change take effect? (optional)</Label><Input id="date" type="date" value={date} onChange={(e) => setDate(e.target.value)} /></div><p className="-mt-2 text-xs text-muted-foreground">Leave blank to use the time you report this change. Selecting today records the current time in your local timezone.</p>
          <Button disabled={busy} onClick={submitForm}>Review my change</Button>
        </CardContent></Card>
      )}
      {localError && !run && <p role="alert" className="text-sm text-destructive">{localError}</p>}
      {run && <RunPanel run={run} busy={busy} error={localError} onConfirm={() => confirm.mutate()} onReject={() => reject.mutate()} onClarify={(b) => clarify.mutate(b)} />}
    </div>
  );
}
