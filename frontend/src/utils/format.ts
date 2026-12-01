export const STATUS_LABEL: Record<string, string> = {
  candidate: "Candidate (unverified)", pending_review: "Pending review", verified: "Verified",
  conflicting: "Conflicting", approved: "Approved",
};
export const fmtDate = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
export const fmtNumber = (n: number) => n.toLocaleString();
