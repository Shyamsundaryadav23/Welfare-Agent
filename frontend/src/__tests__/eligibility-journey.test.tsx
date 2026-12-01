import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "@/app/App";
import { TransitionHistoryPage } from "@/pages/WorkspacePages";
import { api } from "@/services/api";

vi.mock("@/app/auth", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { id: "user1", email: "citizen@example.com", role: "CITIZEN", is_active: true } } }),
}));

afterEach(() => vi.restoreAllMocks());

describe("citizen eligibility journey", () => {
  it("groups scheme outcomes under the confirmed profile event in chronological order", async () => {
    vi.spyOn(api, "citizens").mockResolvedValue([
      { id: "citizen1", synthetic_ref: "CIT-123", display_name: "Rahul Sharma", is_synthetic: true },
    ]);
    vi.spyOn(api, "citizenStates").mockResolvedValue([
      { id: "state1", version: 1, source_event_id: "event1", attributes: { annual_household_income: 320000 }, valid_from: "2026-11-02T10:00:00Z", recorded_at: "2026-11-02T10:00:00Z" },
      { id: "state2", version: 2, source_event_id: "event2", attributes: { annual_household_income: 240000 }, valid_from: "2026-11-02T11:00:00Z", recorded_at: "2026-11-02T11:05:00Z" },
    ]);
    vi.spyOn(api, "citizenEvents").mockResolvedValue([
      { id: "event1", event_type: "initial_state", payload: { attributes: { annual_household_income: 320000 } }, effective_at: "2026-11-02T10:00:00Z", recorded_at: "2026-11-02T10:00:00Z" },
      { id: "event2", event_type: "income_change", payload: { changes: { annual_household_income: { old: 320000, new: 240000 } } }, effective_at: "2026-11-02T11:00:00Z", recorded_at: "2026-11-02T11:05:00Z" },
    ]);
    vi.spyOn(api, "citizenTransitions").mockResolvedValue([
      { id: "tr1", scheme_code: "SYN-STUDENT", scheme_name: "Demo Student Stipend", transition_type: "NEWLY_ELIGIBLE", from_result: "NOT_ELIGIBLE", to_result: "ELIGIBLE", from_rule_version: 1, to_rule_version: 1, changed_attributes: { annual_household_income: { old: 320000, new: 240000, kind: "changed" } }, trigger_event_id: "event2", explanation: "Internal technical explanation", detected_at: "2026-11-02T11:05:00Z" },
      { id: "tr2", scheme_code: "SYN-UNKNOWN", scheme_name: "Demo Unverified Scheme", transition_type: "REMAINED_UNKNOWN", from_result: "UNKNOWN", to_result: "UNKNOWN", from_rule_version: 1, to_rule_version: 1, changed_attributes: { annual_household_income: { old: 320000, new: 240000, kind: "changed" } }, trigger_event_id: "event2", explanation: "Internal technical explanation", detected_at: "2026-11-02T11:05:00Z" },
    ]);

    render(<QueryClientProvider client={makeQueryClient()}><MemoryRouter><TransitionHistoryPage /></MemoryRouter></QueryClientProvider>);

    expect(await screen.findByRole("heading", { name: "My eligibility journey" })).toBeInTheDocument();
    expect(screen.getByText("Your first profile was saved")).toBeInTheDocument();
    expect(screen.getByText("You updated annual household income")).toBeInTheDocument();
    expect(screen.getByText("₹3,20,000 per year")).toBeInTheDocument();
    expect(screen.getByText("₹2,40,000 per year")).toBeInTheDocument();
    expect(screen.getByText("Demo Student Stipend")).toBeInTheDocument();
    expect(screen.getByText("Does not meet conditions")).toBeInTheDocument();
    expect(screen.getByText("Meets conditions")).toBeInTheDocument();
    expect(screen.getByText("Needs more information")).toBeInTheDocument();
    expect(screen.queryByText("Internal technical explanation")).not.toBeInTheDocument();
  });
});
