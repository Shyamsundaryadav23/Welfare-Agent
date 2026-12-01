import { Badge } from "@/components/ui/badge";
import type { RuleConditionNode, RuleGroupNode, RuleNode } from "@/types/api";

const GROUP_TEXT = { AND: "ALL of the following must hold", OR: "AT LEAST ONE of the following must hold", NOT: "NONE of the following may hold (NOT)" } as const;
const OP_TEXT: Record<string, string> = { eq: "=", ne: "≠", lt: "<", lte: "≤", gt: ">", gte: "≥", in: "in", not_in: "not in", between: "between", contains: "contains" };

function conditionText(c: RuleConditionNode) {
  const v = Array.isArray(c.value) ? c.value.join(", ") : String(c.value);
  return `${c.attribute} ${OP_TEXT[c.operator] ?? c.operator} ${v}${c.unit ? ` ${c.unit}` : ""}`;
}

export function RuleTree({ node }: { node: RuleNode }) {
  if (node.type === "condition") {
    return (
      <li className="text-sm">
        <code className="rounded bg-muted px-1">{conditionText(node)}</code>{" "}
        {node.status !== "approved" && <Badge tone="amber">{node.status}</Badge>}
        {node.description && <span className="ml-1 text-xs text-muted-foreground">{node.description}</span>}
      </li>
    );
  }
  const g: RuleGroupNode = node;
  return (
    <li className="text-sm">
      <span className="font-medium">{GROUP_TEXT[g.operator]}</span>
      {g.label && <span className="ml-1 text-xs text-muted-foreground">({g.label})</span>}
      <ul className="ml-4 mt-1 list-disc space-y-1 border-l border-border pl-3">
        {g.children.map((c) => <RuleTree key={c.id} node={c} />)}
      </ul>
    </li>
  );
}
