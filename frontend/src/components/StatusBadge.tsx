import { Badge } from "@/components/ui/badge";
import type { DataOrigin, ReviewStatus } from "@/types/api";
import { STATUS_LABEL } from "@/utils/format";

const TONE = { candidate: "amber", pending_review: "blue", verified: "green", conflicting: "red", approved: "green" } as const;

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  return <Badge tone={TONE[status]}>{STATUS_LABEL[status] ?? status}</Badge>;
}

export function OriginBadge({ origin }: { origin: DataOrigin }) {
  if (origin !== "synthetic_fixture") return null;
  return <Badge tone="neutral">SYNTHETIC DEMO</Badge>;
}
