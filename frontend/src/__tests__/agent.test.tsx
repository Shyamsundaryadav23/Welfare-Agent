import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "@/app/App";
import { AskScheme } from "@/components/AskScheme";
import { RunPanel } from "@/components/RunPanel";
import { ReportChangePage } from "@/pages/ReportChangePage";
import { api } from "@/services/api";
import { dateInputToEffectiveAt } from "@/utils/effective-date";
import type { AgentRun, AgentStatus } from "@/types/api";

afterEach(() => vi.restoreAllMocks());

const baseRun: AgentRun = {
  run_id: "r1", citizen_id: "c1", status: "awaiting_confirmation", mode: "natural_language", confirmation_required: true,
  proposal: { summary: [{ attribute: "annual_household_income", label: "annual household income", old_display: "₹3,50,000", new_display: "₹2,00,000", old_source: "recorded state", evidence: "decreased from ₹3.5 lakh to ₹2 lakh" }], warnings: [], effective_at: "2025-03-12T00:00:00+00:00" },
  clarifications: [], llm: { used: true, model: "llama3.1:8b", status: "ok" }, warnings: [], errors: [], validation: null, duration_ms: 5,
};
const handlers = () => ({ onConfirm: vi.fn(), onReject: vi.fn(), onClarify: vi.fn() });

describe("RunPanel", () => {
  it("shows the proposal with previous values from the record and requires an explicit confirmation", async () => {
    const h = handlers();
    render(<MemoryRouter><RunPanel run={baseRun} busy={false} {...h} /></MemoryRouter>);
    expect(screen.getByText(/₹3,50,000/)).toBeInTheDocument();
    expect(screen.getByText(/previous value: recorded state/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing has been recorded yet/)).toBeInTheDocument();
    expect(h.onConfirm).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /confirm and record/i }));
    expect(h.onConfirm).toHaveBeenCalledTimes(1);
  });

  it("asks the clarification question and sends the answer", async () => {
    const h = handlers();
    const run = { ...baseRun, status: "awaiting_clarification", confirmation_required: false,
      clarifications: [{ code: "MISSING_EFFECTIVE_DATE", question: "When did this change take effect?", attribute: null }] };
    render(<MemoryRouter><RunPanel run={run} busy={false} {...h} /></MemoryRouter>);
    expect(screen.getByText("When did this change take effect?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm and record/i })).not.toBeInTheDocument();   // cannot confirm while unclear
    const send = screen.getByRole("button", { name: /send answer/i });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Effective date"), "2025-03-12");
    await userEvent.click(send);
    expect(h.onClarify).toHaveBeenCalledWith({ effective_at: dateInputToEffectiveAt("2025-03-12") });
  });

  it("explains a model outage and points to the structured form", () => {
    const run = { ...baseRun, status: "interpretation_unavailable", confirmation_required: false, proposal: null, llm: { used: false, model: null, status: "unavailable" },
      fallback: "submit the change as a structured event (no language model needed)", errors: [{ code: "MODEL_UNAVAILABLE", message: "x" }] };
    render(<MemoryRouter><RunPanel run={run} busy={false} {...handlers()} /></MemoryRouter>);
    expect(screen.getByRole("status")).toHaveTextContent("structured event");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();                                    // an outage is not an error banner
  });

  it("shows results, transitions and the non-exhaustive disclosure", () => {
    const run = { ...baseRun, status: "succeeded", confirmation_required: false, result: { states: { previous_version: 1, current_version: 2 },
      transitions: [{ scheme_code: "SYN-INCOME-SUPPORT", transition_type: "NEWLY_ELIGIBLE", from: "NOT_ELIGIBLE", to: "ELIGIBLE" }], coverage: { exhaustive: false } } };
    render(<MemoryRouter><RunPanel run={run} busy={false} {...handlers()} /></MemoryRouter>);
    expect(screen.getByText("NEWLY_ELIGIBLE")).toBeInTheDocument();
    expect(screen.getByText(/state version 2/)).toBeInTheDocument();
    expect(screen.getByText(/not exhaustive/)).toBeInTheDocument();
  });
});

const status = (usable: boolean): AgentStatus => ({
  attributes: [{ name: "annual_household_income", label: "annual household income", type: "number", unit: "INR/year", enum: null }],
  event_types: ["income_change"], natural_language: { enabled: usable, usable, model: usable ? "m" : null, detail: usable ? "ready" : "Language model integration is disabled" },
  structured_submission: { available: true }, pgvector: true, indexed_chunks: 0, embedding: { backend: "hashing", available: true },
});

function renderPage() {
  return render(<QueryClientProvider client={makeQueryClient()}><MemoryRouter initialEntries={["/citizens/c1/report"]}>
    <Routes><Route path="/citizens/:id/report" element={<ReportChangePage />} /></Routes></MemoryRouter></QueryClientProvider>);
}

describe("ReportChangePage", () => {
  it("works without a model: the natural-language tab is disabled and the structured form submits to the same endpoint", async () => {
    vi.spyOn(api, "agentStatus").mockResolvedValue(status(false));
    const submit = vi.spyOn(api, "agentSubmit").mockResolvedValue({ ...baseRun, mode: "structured", llm: { used: false, model: null, status: "not_used" } });
    renderPage();
    await userEvent.click(await screen.findByRole("tab", { name: /describe in words/i }));
    expect(screen.getByText(/not available/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Interpret" })).toBeDisabled();
    await userEvent.click(screen.getByRole("tab", { name: /structured form/i }));
    await userEvent.selectOptions(screen.getByLabelText("What changed"), "annual_household_income");
    await userEvent.type(screen.getByLabelText("New value"), "200000");
    await userEvent.type(screen.getByLabelText("Effective date"), "2025-03-12");
    await userEvent.click(screen.getByRole("button", { name: "Validate" }));
    expect(submit).toHaveBeenCalledWith({ citizen_id: "c1", structured: { changes: { annual_household_income: { new: 200000 } } }, effective_at: dateInputToEffectiveAt("2025-03-12") });
    expect(await screen.findByText(/Nothing has been recorded yet/)).toBeInTheDocument();
  });

  it("validates the form locally before calling the server", async () => {
    vi.spyOn(api, "agentStatus").mockResolvedValue(status(true));
    const submit = vi.spyOn(api, "agentSubmit");
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Validate" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose what changed");
    expect(submit).not.toHaveBeenCalled();
  });
});

const renderAsk = () => render(<QueryClientProvider client={makeQueryClient()}><AskScheme schemeCode="X" /></QueryClientProvider>);

describe("AskScheme", () => {
  it("shows an explicit uncertainty answer without citations", async () => {
    vi.spyOn(api, "ragAsk").mockResolvedValue({ answerable: false, answer: "The indexed documents do not contain enough evidence to answer this question. No answer is given rather than guessing.",
      mode: "none", citations: [], caveats: ["Retrieved evidence does not change any approved rule or eligibility result."], reason_code: "NO_EVIDENCE", notes: [] });
    renderAsk();
    await userEvent.type(screen.getByLabelText("Your question"), "Who is the president?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText(/do not contain enough evidence/)).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("labels unverified evidence in citations", async () => {
    vi.spyOn(api, "ragAsk").mockResolvedValue({ answerable: true, answer: "Passages…", mode: "extractive", reason_code: null, notes: [],
      caveats: ["Some or all of this evidence comes from unverified catalogue text."],
      citations: [{ n: 1, scheme_code: "X", scheme_name: "Scheme X", source_url: "https://www.myscheme.gov.in/schemes/x", verification_status: "candidate", field: "eligibility_text", snippet: "s", collected_at: null, page_start: null, score: 0.4 }] });
    renderAsk();
    await userEvent.type(screen.getByLabelText("Your question"), "income limit");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText("candidate")).toBeInTheDocument();
    expect(screen.getByText(/unverified catalogue text/)).toBeInTheDocument();
    expect(screen.getByText("https://www.myscheme.gov.in/schemes/x")).toBeInTheDocument();
  });
});
