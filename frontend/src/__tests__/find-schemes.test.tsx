import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "@/app/App";
import { FindSchemesPage } from "@/pages/FindSchemesPage";
import { ApiError, api } from "@/services/api";
import type { AgentRun, AgentStatus, ChatReply, EligibilityChatResponse } from "@/types/api";
import { dateInputToEffectiveAt } from "@/utils/effective-date";

afterEach(() => vi.restoreAllMocks());

const agentStatus: AgentStatus = {
  attributes: [{ name: "annual_household_income", label: "annual household income", type: "number", unit: "INR/year", enum: null }],
  event_types: ["income_change"], natural_language: { enabled: false, usable: false, model: null, detail: "disabled" },
  structured_submission: { available: true }, pgvector: true, indexed_chunks: 0, embedding: { backend: "hashing", available: true },
};

const eligibility: EligibilityChatResponse = {
  citizen_name: "Synthetic Citizen", is_synthetic_citizen: true, state_version: 1, temporary_answers_used: false,
  results: [{
    scheme_code: "SYN-INCOME-SUPPORT", scheme_name: "Demo Income Support", data_origin: "synthetic_fixture", review_status: "approved",
    status: "UNKNOWN", authoritative: true, rule_status: "approved", rule_version: 1,
    conditions: [{ attribute: "annual_household_income", operator: "lte", expected: 300000, actual: null, outcome: "UNKNOWN", reason_code: "MISSING_VALUE",
      status: "approved", description: "Fictional income condition", source: null }],
    reason_codes: [{ code: "EVIDENCE_INSUFFICIENT" }], sources: [],
  }],
  questions: [{ attribute: "annual_household_income", label: "annual household income", type: "number", unit: "INR/year", enum: null, question: "What is your annual household income?" }],
  caveats: [], coverage: { available_with_rules: 1, evaluated: 1, not_evaluated_without_rules: 0, truncated: false },
  note: "Eligibility results are produced only by the deterministic rule engine.",
};

const pendingRun: AgentRun = {
  run_id: "run1", citizen_id: "citizen1", status: "awaiting_confirmation", mode: "natural_language", confirmation_required: true,
  proposal: { summary: [{ attribute: "annual_household_income", label: "annual household income", old_display: "₹3,50,000", new_display: "₹2,00,000", old_source: "recorded state", evidence: null }], warnings: [] },
  clarifications: [], llm: { used: true, model: "qwen3:1.7b", status: "ok" }, warnings: [], errors: [], validation: null, duration_ms: 1,
};

function reply(over: Partial<ChatReply> = {}): ChatReply {
  return {
    conversation_id: "conv1", message_id: "m1", history_enabled: true, language: "en", intent: "scheme_info", status: "answered",
    text: "You need an Aadhaar card and a bank passbook.", citations: [{ n: 1, scheme_code: "PENSION", scheme_name: "Old Age Pension", source_url: "https://example.org/pension",
      verification_status: "verified", field: "documents_text", snippet: "Applicants must submit an Aadhaar card." }],
    caveats: ["Retrieved documents do not change any approved rule or eligibility result."], eligibility: null, questions: [], run: null, suggestions: [],
    error: null, degraded: null, verification: "verified", disclaimer: null, fallback: null,
    llm: { used: true, model: "qwen3:1.7b", latency_ms: 1200, prompt_tokens: 300, completion_tokens: 40 }, ...over,
  };
}

function renderPage(status = agentStatus) {
  vi.spyOn(api, "agentStatus").mockResolvedValue(status);
  vi.spyOn(api, "myCitizen").mockResolvedValue({ id: "citizen1", synthetic_ref: "SYN-C-0001", display_name: "Synthetic Citizen", is_synthetic: true });
  return render(<QueryClientProvider client={makeQueryClient()}><MemoryRouter><FindSchemesPage /></MemoryRouter></QueryClientProvider>);
}

async function ask(text: string) {
  await userEvent.type(screen.getByLabelText("Message"), text);
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
}

describe("LLM-backed citizen chat", () => {
  it("offers more selected-cohort scheme examples from the empty assistant state", async () => {
    renderPage();
    expect(await screen.findByRole("button", { name: /PM Matru Vandana/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Ujjwala 2.0/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /PM Internship/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /PM Vishwakarma/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /NSAP/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Lakshmir Bhandar/ })).toBeInTheDocument();
    expect(screen.getByText(/50 selected records/i)).toBeInTheDocument();
    expect(screen.getByText(/research material; details may not be independently reviewed/i)).toBeInTheDocument();
  });

  it("shows a loading indicator, then the grounded answer with clickable verified citations", async () => {
    let resolve!: (r: ChatReply) => void;
    const send = vi.spyOn(api, "chatSend").mockReturnValue(new Promise((r) => { resolve = r; }));
    renderPage();
    await ask("What documents are required for Old Age Pension?");

    expect(await screen.findByRole("status")).toHaveTextContent(/thinking/i);
    expect(screen.getByRole("button", { name: "Working…" })).toBeDisabled();
    resolve(reply());

    expect(await screen.findByText("You need an Aadhaar card and a bank passbook.")).toBeInTheDocument();
    expect(screen.queryByText(/thinking/i)).not.toBeInTheDocument();
    expect(screen.getByText("verified source")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /Open source/ });
    expect(link).toHaveAttribute("href", "https://example.org/pension");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText(/Source status: verified/)).toBeInTheDocument();
    expect(send).toHaveBeenCalledWith({ message: "What documents are required for Old Age Pension?", conversation_id: null, answers: undefined, language: undefined }, expect.anything());
  });

  it("renders Hindi replies with lang=hi and switches the page chrome to Hindi", async () => {
    vi.spyOn(api, "chatSend").mockResolvedValue(reply({ language: "hi", text: "आपको आधार कार्ड और बैंक पासबुक चाहिए।" }));
    renderPage();
    await ask("Old Age Pension के लिए दस्तावेज़?");
    const answer = await screen.findByText("आपको आधार कार्ड और बैंक पासबुक चाहिए।");
    expect(answer.closest("[lang]")).toHaveAttribute("lang", "hi");
    expect(screen.getByLabelText("संदेश")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "भेजें" })).toBeInTheDocument();
  });

  it("keeps the conversation id for follow-ups and resets it for a new conversation", async () => {
    const send = vi.spyOn(api, "chatSend").mockResolvedValue(reply());
    renderPage();
    await ask("What documents are required for Old Age Pension?");
    await screen.findByText(/Aadhaar card and a bank passbook/);
    await ask("And for this scheme, what benefits?");
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    expect(send.mock.calls[1][0]).toMatchObject({ conversation_id: "conv1" });

    await userEvent.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.queryByText(/Aadhaar card and a bank passbook/)).not.toBeInTheDocument();
    await ask("What documents are required for Old Age Pension?");
    await waitFor(() => expect(send).toHaveBeenCalledTimes(3));
    expect(send.mock.calls[2][0]).toMatchObject({ conversation_id: null });
  });

  it("sends the chosen reply language explicitly", async () => {
    const send = vi.spyOn(api, "chatSend").mockResolvedValue(reply({ language: "hi", text: "ठीक है।" }));
    renderPage();
    await userEvent.selectOptions(screen.getByLabelText("Reply language"), "hi");
    await userEvent.type(screen.getByLabelText("संदेश"), "hello there");
    await userEvent.click(screen.getByRole("button", { name: "भेजें" }));
    await waitFor(() => expect(send).toHaveBeenCalled());
    expect(send.mock.calls[0][0]).toMatchObject({ language: "hi" });
  });

  it("submits with Enter, inserts a newline with Shift+Enter, and ignores empty messages", async () => {
    const send = vi.spyOn(api, "chatSend").mockResolvedValue(reply());
    renderPage();
    const box = screen.getByLabelText("Message");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.type(box, "line one{Shift>}{Enter}{/Shift}line two");
    expect(send).not.toHaveBeenCalled();
    expect(box).toHaveValue("line one\nline two");
    await userEvent.type(box, "{Enter}");
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect(send.mock.calls[0][0].message).toBe("line one\nline two");
  });

  it("shows provider errors, never a fabricated answer, and retries the same request", async () => {
    const failed = reply({ status: "provider_unavailable", text: "The language model is not responding right now.", citations: [], caveats: [], verification: "none",
      error: { code: "LLM_TIMEOUT", layer: "provider", retryable: true, message: "The language model is not responding right now. Nothing was saved or changed. Please try again in a moment." }, llm: { used: false, model: null, latency_ms: null, prompt_tokens: null, completion_tokens: null } });
    const send = vi.spyOn(api, "chatSend").mockResolvedValueOnce(failed).mockResolvedValueOnce(reply());
    renderPage();
    await ask("What documents are required for Old Age Pension?");

    expect((await screen.findAllByRole("alert"))[0]).toHaveTextContent(/not responding/);
    expect(screen.queryByText(/Aadhaar/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("You need an Aadhaar card and a bank passbook.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.calls[1][0].message).toBe("What documents are required for Old Age Pension?");
    expect(screen.getAllByText("What documents are required for Old Age Pension?")).toHaveLength(1);        // retry does not duplicate the question
  });

  it("explains network failures and offers retry", async () => {
    const send = vi.spyOn(api, "chatSend").mockRejectedValueOnce(new ApiError(0, "Cannot reach the server.", "network")).mockResolvedValueOnce(reply());
    renderPage();
    await ask("hello");
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cannot reach the server/);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("You need an Aadhaar card and a bank passbook.")).toBeInTheDocument();
    expect(send).toHaveBeenCalledTimes(2);
  });

  it("shows a sign-in message for authentication failures and offers no retry", async () => {
    vi.spyOn(api, "chatSend").mockRejectedValue(new ApiError(401, "Not authenticated"));
    renderPage();
    await ask("hello");
    expect(await screen.findByRole("alert")).toHaveTextContent(/not signed in or your session expired/i);
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("surfaces rate limiting from the server with a retry action", async () => {
    vi.spyOn(api, "chatSend").mockRejectedValue(new ApiError(429, "You are sending messages too quickly. Please wait a moment."));
    renderPage();
    await ask("hello");
    expect(await screen.findByRole("alert")).toHaveTextContent(/too quickly/);
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("renders model-generated markup safely: no HTML, no scripts, no model-controlled links", async () => {
    vi.spyOn(api, "chatSend").mockResolvedValue(reply({ citations: [], caveats: [], text:
      "**Bold** and *italic*\n- first item\n- second item\n\n<img src=x onerror=alert(1)> <script>alert(2)</script>\n[click here](javascript:alert(3)) https://evil.example/x" }));
    const { container } = renderPage();
    await ask("test");
    await screen.findByText("Bold");
    expect(screen.getByText("Bold").tagName).toBe("STRONG");
    expect(screen.getByText("italic").tagName).toBe("EM");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector('a[href^="javascript"]')).toBeNull();
    expect(container.querySelector('a[href*="evil.example"]')).toBeNull();
    expect(screen.getByText(/<img src=x onerror=alert\(1\)>/)).toBeInTheDocument();             // shown as inert text
    expect(screen.getByText(/click here/)).toBeInTheDocument();
  });

  it("does not make non-http citation URLs clickable", async () => {
    vi.spyOn(api, "chatSend").mockResolvedValue(reply({ citations: [{ n: 1, scheme_code: "X", scheme_name: "X", source_url: "javascript:alert(1)", verification_status: "candidate", field: "benefits", snippet: "s" }] }));
    const { container } = renderPage();
    await ask("test");
    await screen.findByText(/Source status: candidate/);
    expect(container.querySelector("a[href]")).toBeNull();
  });

  it("shows deterministic eligibility results with UNKNOWN, a degraded note, and sends follow-up answers as temporary answers", async () => {
    const send = vi.spyOn(api, "chatSend")
      .mockResolvedValueOnce(reply({ intent: "eligibility_check", status: "eligibility", text: "- Demo Income Support: cannot be determined", citations: [], caveats: [],
        eligibility, questions: eligibility.questions, disclaimer: "This is an informational assessment. It is not an official government approval or decision.",
        degraded: { code: "LLM_TIMEOUT", message: "The model could not explain this; a standard summary is shown." }, verification: "none" }))
      .mockResolvedValueOnce(reply({ intent: "eligibility_check", status: "eligibility", text: "- Demo Income Support: eligible", citations: [], caveats: [],
        eligibility: { ...eligibility, temporary_answers_used: true, questions: [], results: [{ ...eligibility.results[0], status: "ELIGIBLE" }] }, verification: "none" }));
    renderPage();
    await ask("Which schemes might I be eligible for?");

    expect(await screen.findByText("UNKNOWN")).toBeInTheDocument();
    expect(screen.getByText(/standard summary is shown/)).toBeInTheDocument();
    expect(screen.getByText(/not an official government approval/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("What is your annual household income? (INR/year)"), "240000");
    await userEvent.click(screen.getByRole("button", { name: "Use answers for this check only" }));

    expect(await screen.findByText("ELIGIBLE")).toBeInTheDocument();
    expect(screen.getByText(/saved profile was not changed/i)).toBeInTheDocument();
    expect(send.mock.calls[1][0]).toMatchObject({ message: "Refine my eligibility check using these temporary answers.", answers: { annual_household_income: 240000 }, conversation_id: "conv1" });
  });

  it("shows a change proposal for confirmation and only records it through the confirm endpoint", async () => {
    vi.spyOn(api, "chatSend").mockResolvedValue(reply({ intent: "report_change", status: "proposal", citations: [], caveats: [], run: pendingRun, verification: "none",
      text: "Here is the change I understood. Nothing is saved until you confirm it.\n- annual household income: ₹3,50,000 → ₹2,00,000" }));
    const succeeded: AgentRun = { ...pendingRun, status: "succeeded", confirmation_required: false, result: { states: { previous_version: 1, current_version: 2 },
      transitions: [{ scheme_code: "SYN-INCOME-SUPPORT", transition_type: "NEWLY_ELIGIBLE", from: "NOT_ELIGIBLE", to: "ELIGIBLE" }], coverage: { exhaustive: false } } };
    const confirm = vi.spyOn(api, "chatConfirm").mockResolvedValue(reply({ intent: "report_change", status: "change_recorded", run: succeeded, citations: [], caveats: [], verification: "none",
      text: "Your change was recorded as a new profile version (1 → 2) and the affected schemes were re-checked." }));
    renderPage();
    await ask("I lost my job and my income decreased to 2 lakh");

    expect(await screen.findByText(/nothing is saved until you confirm/i)).toBeInTheDocument();
    expect(confirm).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /confirm and record/i }));
    expect(confirm).toHaveBeenCalledWith("run1", { conversation_id: "conv1", language: "en" });
    expect(await screen.findByText(/recorded as a new profile version/)).toBeInTheDocument();
    expect(screen.getByText("NEWLY_ELIGIBLE")).toBeInTheDocument();
  });

  it("rejecting a proposal calls the reject endpoint and shows the unchanged-profile message", async () => {
    vi.spyOn(api, "chatSend").mockResolvedValue(reply({ intent: "report_change", status: "proposal", run: pendingRun, citations: [], caveats: [], verification: "none", text: "Proposal." }));
    const rejected: AgentRun = { ...pendingRun, status: "rejected", confirmation_required: false };
    const rej = vi.spyOn(api, "chatReject").mockResolvedValue(reply({ intent: "report_change", status: "rejected_change", run: rejected, citations: [], caveats: [], verification: "none", text: "Okay. I did not change anything in your profile." }));
    renderPage();
    await ask("my income decreased");
    await userEvent.click(await screen.findByRole("button", { name: /cancel|reject|discard/i }));
    expect(rej).toHaveBeenCalledWith("run1", { conversation_id: "conv1", language: "en" });
    expect(await screen.findByText(/did not change anything/)).toBeInTheDocument();
  });

  it("offers the validated structured form when the model cannot interpret a change", async () => {
    vi.spyOn(api, "chatSend").mockResolvedValue(reply({ intent: "report_change", status: "provider_unavailable", fallback: "structured_form", citations: [], caveats: [], verification: "none",
      text: "The language model is not enabled on this server.", error: { code: "LLM_DISABLED", layer: "provider", retryable: false, message: "The language model is not enabled on this server, so I cannot do that right now." } }));
    const submit = vi.spyOn(api, "agentSubmitMe").mockResolvedValue({ ...pendingRun, mode: "structured" });
    renderPage();
    await ask("I want to report a change");

    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();                   // not retryable: configuration, not a blip
    await userEvent.selectOptions(await screen.findByLabelText("What changed?"), "annual_household_income");
    await userEvent.type(screen.getByLabelText("Annual household income (INR/year)"), "240000");
    await userEvent.type(screen.getByLabelText("Effective date"), "2026-10-25");
    await userEvent.click(screen.getByRole("button", { name: "Validate change" }));
    expect(await screen.findByText(/nothing has been recorded yet/i)).toBeInTheDocument();
    expect(submit).toHaveBeenCalledWith({ structured: { changes: { annual_household_income: { new: 240000 } } }, effective_at: dateInputToEffectiveAt("2026-10-25") }, expect.anything());
  });

  it("warns when no citizen profile is linked", async () => {
    vi.spyOn(api, "agentStatus").mockResolvedValue(agentStatus);
    vi.spyOn(api, "myCitizen").mockRejectedValue(new ApiError(404, "none"));
    render(<QueryClientProvider client={makeQueryClient()}><MemoryRouter><FindSchemesPage /></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByText(/No citizen profile is linked/)).toBeInTheDocument();
  });

  it("has an accessible conversation log and labelled controls", async () => {
    renderPage();
    const log = screen.getByRole("log", { name: "Conversation" });
    expect(within(log).getByText(/Hi! I can check schemes/)).toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toBeInTheDocument();
    expect(screen.getByLabelText("Reply language")).toBeInTheDocument();
  });
});
