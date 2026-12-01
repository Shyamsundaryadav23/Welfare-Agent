import { describe, expect, it } from "vitest";
import { citizenLabel, citizenValue, conditionLogicContext, eventLabel, outcomeLabel, transitionLabel } from "@/utils/citizen-display";

describe("citizen-facing language", () => {
  it("uses readable labels instead of internal attribute keys", () => {
    expect(citizenLabel("annual_household_income")).toBe("Annual household income");
    expect(citizenLabel("is_student")).toBe("Student status");
  });

  it("formats common citizen values in plain language", () => {
    expect(citizenValue("is_student", true)).toBe("Yes");
    expect(citizenValue("owns_agricultural_land", false)).toBe("No");
    expect(citizenValue("annual_household_income", 240000)).toContain("₹2,40,000");
    expect(citizenValue("receiving_schemes", [])).toBe("None recorded");
    expect(citizenValue("family_composition", { adults: 2, children: 1 })).toBe('{"adults":2,"children":1}');
  });

  it("uses understandable outcome and event descriptions", () => {
    expect(outcomeLabel("UNKNOWN")).toBe("More information needed");
    expect(outcomeLabel("NOT_ELIGIBLE")).toBe("One or more conditions not met");
    expect(transitionLabel("NEWLY_ELIGIBLE")).toBe("Newly meets the conditions");
    expect(eventLabel("income_change")).toBe("Income changed");
    expect(eventLabel("initial_state")).toBe("Starting profile saved");
  });

  it("explains how a condition participates in AND, OR and NOT groups", () => {
    expect(conditionLogicContext(["AND", "NOT (no agricultural land)"], "FAILED"))
      .toContain("not meeting it satisfies");
    expect(conditionLogicContext(["AND", "OR (either pathway)"], "FAILED"))
      .toContain("Another alternative may still satisfy");
    expect(conditionLogicContext(["AND"], "FAILED")).toBeNull();
  });
});
