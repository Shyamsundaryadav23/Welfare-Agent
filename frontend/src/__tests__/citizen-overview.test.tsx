import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "@/app/App";
import { CitizenOverviewPage } from "@/pages/WorkspacePages";
import { api } from "@/services/api";

vi.mock("@/app/auth", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { id: "user1", email: "citizen@example.com", role: "CITIZEN", is_active: true } } }),
}));

afterEach(() => vi.restoreAllMocks());

describe("citizen overview", () => {
  it("shows the citizen journey and reviewed assessments without exposing profile attributes", async () => {
    vi.spyOn(api, "citizens").mockResolvedValue([
      { id: "citizen1", synthetic_ref: "CIT-123", display_name: "A Citizen", is_synthetic: false },
    ]);
    vi.spyOn(api, "citizenStates").mockResolvedValue([{
      id: "state1", version: 1, attributes: { age: 31 }, valid_from: "2026-01-01T00:00:00Z", recorded_at: "2026-01-01T00:00:00Z",
    }]);
    vi.spyOn(api, "citizenTransitions").mockResolvedValue([]);
    vi.spyOn(api, "citizenEvaluations").mockResolvedValue([{
      id: "evaluation1", scheme_id: "scheme1", scheme_code: "SYN-INCOME-SUPPORT", scheme_name: "Demo Income Support",
      state_id: "state1", rule_version: 1, rule_status: "approved", authoritative: false, result: "UNKNOWN",
      reasons: [{
        condition_id: "condition1", attribute: "annual_household_income", outcome: "UNKNOWN", reason_code: "MISSING_VALUE",
        actual: null, expected: 300000, description: "Income condition", source: null,
      }],
      reason_codes: [{ code: "MISSING_VALUE", attribute: "annual_household_income" }],
      detail: { sources: [] }, as_of: "2026-01-01T00:00:00Z", evaluated_at: "2026-01-01T00:00:00Z",
    }]);

    render(<QueryClientProvider client={makeQueryClient()}><MemoryRouter><CitizenOverviewPage /></MemoryRouter></QueryClientProvider>);

    expect(await screen.findByText("Your journey, from first profile to future changes")).toBeInTheDocument();
    expect(screen.getByText(/Start with your profile/)).toBeInTheDocument();
    expect(screen.getByText("Your first profile is saved")).toBeInTheDocument();
    expect(screen.getByText("Demo Income Support")).toBeInTheDocument();
    expect(screen.getByText("More information needed")).toBeInTheDocument();
    expect(screen.getByText(/not an official eligibility decision/i)).toBeInTheDocument();
    // Personal attribute values are kept on the profile page, not duplicated on the overview.
    expect(screen.queryByText("Annual household income")).not.toBeInTheDocument();
  });
});
