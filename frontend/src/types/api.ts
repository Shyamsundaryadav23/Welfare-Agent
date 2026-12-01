// Mirrors backend Pydantic schemas (backend/app/schemas). Keep in sync.
export type Role = "CITIZEN" | "ADMIN" | "RESEARCHER";
export type ReviewStatus = "candidate" | "pending_review" | "verified" | "conflicting" | "approved";
export type GovernmentLevel = "central" | "state";
export type DataOrigin = "myscheme_import" | "synthetic_fixture" | "manual";
export type SourceType = "myscheme_portal" | "central_official" | "state_official" | "other";

export interface User { id: string; email: string; role: Role; is_active: boolean }
export interface TokenResponse { access_token: string; token_type: string; expires_in: number }
export interface Health { status: string; database?: string; environment?: string; demo_mode?: boolean }

export interface Page<T> { items: T[]; total: number; page: number; page_size: number }

export interface SchemeSummary {
  scheme_code: string; name: string; government_level: GovernmentLevel; state: string | null;
  category: string; categories: string[]; applicability: string; tags: string[];
  data_origin: DataOrigin; review_status: ReviewStatus;
}
export interface Source {
  id: string; url: string; source_type: SourceType; verification_status: ReviewStatus;
  supporting_passage: string | null; retrieved_at: string | null;
}
export interface RuleSource { source_id: string | null; url: string | null; verification_status: string | null; has_supporting_passage: boolean }
export interface RuleConditionNode {
  type: "condition"; id: string; attribute: string; operator: string; value: unknown; value_type: string;
  unit: string | null; status: ReviewStatus; source: RuleSource | null; description: string | null;
}
export interface RuleGroupNode { type: "group"; id: string; operator: "AND" | "OR" | "NOT"; label: string | null; children: RuleNode[] }
export type RuleNode = RuleGroupNode | RuleConditionNode;
export interface Rule {
  rule_id: string; version: number; status: ReviewStatus; effective_from: string | null; effective_to: string | null; root: RuleGroupNode;
}
export interface SchemeDetail extends SchemeSummary {
  details: string | null; benefits: string | null; eligibility_text: string | null;
  application_process: string | null; documents_text: string | null; review_note: string | null;
  reviewed_at: string | null; sources: Source[]; rules: Rule[];
}
export interface SchemeStats {
  total: number; by_review_status: Record<string, number>; by_level: Record<string, number>;
  by_data_origin: Record<string, number>; by_category: Record<string, number>; structured_rule_count: number;
}

export interface Citizen { id: string; synthetic_ref: string; display_name: string; is_synthetic: boolean }
export interface CitizenState { id: string; version: number; attributes: Record<string, unknown>; valid_from: string; recorded_at: string; source_event_id?: string | null }
export interface CitizenEvent { id: string; event_type: string; payload: Record<string, unknown>; effective_at: string; recorded_at: string }
export interface EvaluationReason {
  condition_id: string; attribute: string; outcome: "PASSED" | "FAILED" | "UNKNOWN"; reason_code: string;
  actual: unknown; expected: unknown; description: string | null; source: RuleSource | null; group_context?: string[];
}
export interface Evaluation {
  id: string; scheme_id: string; scheme_code: string; scheme_name: string; state_id: string;
  rule_version: number | null; rule_status: ReviewStatus | null; authoritative: boolean; result: string;
  reasons: EvaluationReason[]; reason_codes: Array<{ code: string; attribute?: string }>;
  detail: { sources?: RuleSource[]; [key: string]: unknown } | null; as_of: string | null; evaluated_at: string;
}

export interface SchemeQuery {
  q?: string; level?: GovernmentLevel | ""; category?: string; review_status?: ReviewStatus | "";
  data_origin?: DataOrigin | ""; selected_cohort_50?: boolean; page?: number; page_size?: number;
}

export interface Transition {
  id: string; scheme_code: string; scheme_name: string; transition_type: string; from_result: string | null; to_result: string;
  from_rule_version: number | null; to_rule_version: number | null; changed_attributes?: Record<string, { old?: unknown; new?: unknown; kind?: string }> | null;
  trigger_event_id?: string | null; explanation: string | null; detected_at: string;
}

// ---- Stage 3: agent workflow + RAG
export interface DependencyRecord { dependency_id: string; scheme_code: string; scheme_name: string; dependency_type: string; attribute: string | null; status: string }
export interface AttributeDependencies { attribute: string; label: string; unit: string | null; dependencies: DependencyRecord[]; exhaustive: boolean; coverage: Record<string, unknown> }
export interface AttributeInfo { name: string; label: string; type: "number" | "string" | "boolean" | "array"; unit: string | null; enum: string[] | null }
export interface AgentStatus {
  attributes: AttributeInfo[]; event_types: string[];
  natural_language: { enabled: boolean; usable: boolean; model: string | null; detail: string };
  structured_submission: { available: boolean }; pgvector: boolean; indexed_chunks: number;
  embedding: { backend: string; model?: string; lexical?: boolean; available: boolean };
}
export interface Clarification { code: string; question: string; attribute: string | null }
export interface ProposalItem { attribute: string; label: string; old_display: string; new_display: string; old_source: string; evidence: string | null }
export interface RunTransition { scheme_code: string; transition_type: string; from: string | null; to: string }
export interface AgentRun {
  run_id: string; citizen_id: string; status: string; mode: string | null; confirmation_required: boolean;
  proposal: { summary: ProposalItem[]; warnings: string[]; event_type?: string; effective_at?: string } | null;
  clarifications: Clarification[]; llm: { used: boolean; model: string | null; status: string } | null;
  warnings: { code: string; message: string }[]; errors: { code: string; message: string }[];
  validation: { status: string; issues: { code: string; message: string }[] } | null; fallback?: string | null; duration_ms: number | null;
  result?: { states: { previous_version: number; current_version: number } | null; transitions: RunTransition[]; coverage: { exhaustive: boolean } | null };
}
export interface StructuredEventPayload { event_type?: string; changes: Record<string, { new: unknown }>; note?: string }
export interface AgentSubmit { citizen_id: string; text?: string; structured?: StructuredEventPayload; effective_at?: string; confirm?: boolean }
export type AgentMeSubmit = Omit<AgentSubmit, "citizen_id">;
export interface Citation {
  n: number; scheme_code: string; scheme_name: string; source_url: string | null; verification_status: string | null;
  field: string; snippet: string; collected_at: string | null; page_start: number | null; score: number;
}
export interface RagAnswer {
  answerable: boolean; answer: string; mode: string; citations: Citation[]; caveats: string[]; reason_code: string | null; notes: string[];
}
export interface EligibilityQuestion {
  attribute: string; label: string; type: AttributeInfo["type"]; unit: string | null; enum: string[] | null; question: string;
}
export interface EligibilityCondition {
  attribute: string; operator: string; expected: unknown; actual: unknown; outcome: "PASSED" | "FAILED" | "UNKNOWN";
  reason_code: string; status: string; description: string | null; source: RuleSource | null; group_context?: string[];
}
export interface EligibilityChatResult {
  scheme_code: string; scheme_name: string; data_origin: DataOrigin; review_status: ReviewStatus;
  status: "ELIGIBLE" | "NOT_ELIGIBLE" | "UNKNOWN"; authoritative: boolean; rule_status: ReviewStatus | null;
  rule_version: number | null; conditions: EligibilityCondition[]; reason_codes: { code: string; attribute?: string }[];
  sources: { source_id: string | null; url: string | null; verification_status: string | null; has_supporting_passage: boolean }[];
}
export interface EligibilityChatResponse {
  citizen_name: string; is_synthetic_citizen: boolean; state_version: number; temporary_answers_used: boolean;
  results: EligibilityChatResult[]; questions: EligibilityQuestion[]; caveats: string[];
  coverage: { available_with_rules: number; evaluated: number; not_evaluated_without_rules: number; truncated: boolean };
  note: string;
}

// ---- LLM-backed citizen chat (POST /api/chat/messages) -------------------------------------------------------------
export type ChatLanguage = "en" | "hi";
export type ChatVerification = "verified" | "unverified" | "none";
export interface ChatCitation {
  n: number; scheme_code: string; scheme_name: string; source_url: string | null; verification_status: string | null;
  field: string; snippet: string; page_start?: number | null; page_end?: number | null; document_title?: string;
}
export interface ChatError { code: string; layer: "provider" | "retrieval" | string; retryable: boolean; message: string }
export interface ChatReply {
  conversation_id: string | null; message_id: string | null; history_enabled: boolean; language: ChatLanguage;
  intent: string; status: string; text: string; citations: ChatCitation[]; caveats: string[];
  eligibility: EligibilityChatResponse | null; questions: EligibilityQuestion[]; run: AgentRun | null; suggestions: string[];
  error: ChatError | null; degraded: { code: string; message: string; retryable?: boolean } | null;
  verification: ChatVerification; disclaimer: string | null; fallback: string | null;
  meta?: Record<string, unknown>;
  llm: { used: boolean; model: string | null; calls?: number; latency_ms: number | null; prompt_tokens: number | null; completion_tokens: number | null };
}
export interface ChatStatus {
  llm: { provider: string; model: string | null; configured: boolean; reachable: boolean; model_present: boolean; usable: boolean; detail: string };
  config_issues: { code: string; severity: string; message: string }[];
  history_enabled: boolean;
}
