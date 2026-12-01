import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RuleTree } from "@/components/RuleTree";
import type { RuleGroupNode } from "@/types/api";

const c = (id: string, attribute: string, operator: string, value: unknown, status = "approved", unit: string | null = null) =>
  ({ type: "condition", id, attribute, operator, value, value_type: "number", unit, status, source: null, description: null }) as RuleGroupNode["children"][number];

describe("RuleTree", () => {
  it("renders the stored AND / OR / NOT structure explicitly", () => {
    const root: RuleGroupNode = {
      type: "group", id: "g0", operator: "AND", label: null, children: [
        c("1", "age", "between", [18, 40], "approved", "years"),
        { type: "group", id: "g1", operator: "OR", label: "either pathway", children: [c("2", "is_student", "eq", true), c("3", "employment_status", "eq", "unemployed")] },
        { type: "group", id: "g2", operator: "NOT", label: null, children: [c("4", "owns_agricultural_land", "eq", true, "candidate")] },
      ],
    };
    render(<ul><RuleTree node={root} /></ul>);
    expect(screen.getByText("ALL of the following must hold")).toBeInTheDocument();
    expect(screen.getByText("AT LEAST ONE of the following must hold")).toBeInTheDocument();
    expect(screen.getByText(/NONE of the following may hold/)).toBeInTheDocument();
    expect(screen.getByText("age between 18, 40 years")).toBeInTheDocument();
    expect(screen.getByText("candidate")).toBeInTheDocument();      // non-approved conditions are flagged
  });
});
