# Stage 2: deterministic eligibility and temporal reasoning engine

No LLM is used anywhere in this stage. Everything below is reproducible from a rule version plus an input state.

## 1. Evaluation semantics (`backend/app/engine/`)
| Result | Meaning |
|---|---|
| `ELIGIBLE` | The stored logical structure evaluates TRUE **and** the rule is authoritative (rule and all its conditions `approved`). |
| `NOT_ELIGIBLE` | The structure evaluates FALSE (a mandatory condition is established as failed) **and** the rule is authoritative. |
| `UNKNOWN` | Anything else. |

Kleene three-valued logic: `AND`: any F→F, else any U→U, else T · `OR`: any T→T, else any U→U, else F · `NOT`: U stays U.
`AND(FALSE, UNKNOWN)` is therefore `NOT_ELIGIBLE` (a proven failure is not masked) while `AND(TRUE, UNKNOWN)` is `UNKNOWN`.
Group operators are always read from the stored `rule_groups` rows; nothing is assumed.

**Nothing passes silently.** These all yield `UNKNOWN` for the condition (or the rule) with a structured reason code:
missing value (`MISSING_VALUE`), wrongly-typed citizen value (`INVALID_VALUE`), unsupported operator for the attribute type
(`UNSUPPORTED_OPERATOR`, e.g. `contains` on a non-array, `>` on a string), malformed expected value (`INVALID_OPERAND`),
expected value of the wrong type (`RULE_TYPE_MISMATCH`), unit mismatch (`UNIT_MISMATCH`, no unit conversion is ever done), condition outside its
validity window, empty group / NOT with ≠1 child, no rule (`NO_RULE`), unapproved rule (`RULE_UNAPPROVED`), conflicting rule or condition
(`RULE_CONFLICT`, `CONDITION_CONFLICT`), unapproved condition (`CONDITION_UNAPPROVED`).
For an unapproved rule the logic is still computed and reported as `provisional_status`, but the final `status` is `UNKNOWN`.

Comparison rules: strings compare after `strip()`+`casefold()`; booleans are not numbers; `between` is inclusive; list conditions must be homogeneous and non-empty.

**Rule selection** (`select_rule`): only versions whose `[effective_from, effective_to)` window contains `as_of` are candidates; any applicable `conflicting`
version → `RULE_CONFLICT`; otherwise the highest `approved` version wins (unapproved versions are never preferred); with no approved version the highest
unapproved version is evaluated provisionally. `as_of` for a state is that state's effective date (`valid_from`), so T1 and T2 may use different rule versions.

**Result record** (`EvaluationResult.to_dict()`): `status`, `provisional_status`, `authoritative`, `rule_id`, `rule_version`, `rule_status`, per-condition results
(attribute, operator, expected, actual, unit, outcome, reason_code, status, source), per-group results, `passed/failed/unknown_conditions`, `reason_codes`, `sources`,
`as_of`, `evaluated_at`, `state_version`, `input_hash` (sha256 of engine version + rule structure + only the attributes the rule uses + `as_of`), `engine_version`.

## 2. Temporal state engine (`services/state_service.py`, `engine/state_schema.py`)
`get_current_state`, `get_state_history`, `create_initial_state`, `propose_event`, `validate_event`, `create_new_state` (confirm), `compare_states`.
Lifecycle: **propose** (validated, stored in mutable `event_proposals`) → **confirm** (re-validated against the *current* state) → atomically (SAVEPOINT) write the immutable
`citizen_events` row, the next `citizen_states` version and mark the proposal confirmed. Failure at any point rolls all three back.
Validation rejects: unsupported attributes/event types, wrong types/ranges/enums, `old` values that contradict the recorded state, no-op events, invalid transitions
(age cannot decrease, education cannot move backwards, marital status must follow allowed edges), attributes not allowed for the event type, future-dated events,
events dated before the current state (history is never rewritten), stale proposals (state changed since proposing). Effective time (`valid_from`/`effective_at`) and
recorded time (`recorded_at`) are stored separately; previous state rows are never modified (also enforced by DB triggers).

## 3. Dependency engine (`services/dependency_service.py`)
`get_dependencies`, `get_affected_schemes` (deduplicated union), `explain_scheme_selection`, `get_unaffected_schemes`, `coverage_report`.
Selection uses **approved** `scheme_dependencies` records only. Every result carries a coverage disclosure; `exhaustive` is `true` only if *every* scheme in scope has an approved rule and
approved dependency records for every attribute that rule uses. With the real catalogue loaded this is **never** true today (3,398 of 3,404 schemes have no approved rule), and the API says so.
Scheme→scheme dependencies (`prerequisite`) are stored but not yet propagated.

## 4. Transitions (`engine/transitions.py`)
| T1 → T2 | Type |
|---|---|
| NOT_ELIGIBLE → ELIGIBLE | `NEWLY_ELIGIBLE` |
| ELIGIBLE → NOT_ELIGIBLE | `NO_LONGER_ELIGIBLE` |
| ELIGIBLE → ELIGIBLE / NOT_ELIGIBLE → NOT_ELIGIBLE / UNKNOWN → UNKNOWN | `REMAINED_ELIGIBLE` / `REMAINED_NOT_ELIGIBLE` / `REMAINED_UNKNOWN` |
| UNKNOWN → ELIGIBLE / NOT_ELIGIBLE | `RESOLVED_TO_ELIGIBLE` / `RESOLVED_TO_NOT_ELIGIBLE` (uncertainty resolved; not a proven change in circumstances) |
| ELIGIBLE or NOT_ELIGIBLE → UNKNOWN | `BECAME_UNKNOWN` |
| anything else (e.g. no earlier evaluation) | `OTHER_STATUS_CHANGE` |

Pipeline (`services/temporal_pipeline.py`): load T1 → (confirmed event → T2) → `compare_states` → approved dependencies → affected schemes → evaluate T1 and T2 →
classify → persist evaluations (identical ones are reused via `input_hash`), transitions, template explanations. Each run is recorded in `agent_runs` with timestamped steps.
The confirmed state is committed *before* the pipeline; a pipeline failure is recorded on the run and does not undo the event (`run_transition_pipeline` is idempotent and can be retried).

## 5. Explanations (`engine/explanation.py`)
Template text built only from the structured records (values with Indian digit grouping, e.g. ₹3,20,000; rule version and status; per-condition T1/T2 outcome; source URL and
verification status). An unapproved rule or unresolved condition always produces an explicit "overall eligibility result is uncertain" statement.

## 6. API reference (all endpoints require a Bearer token; unauthorised access to a citizen returns 404)
| Method & path | Purpose |
|---|---|
| `GET /api/citizens/{id}/states` · `/events` | Immutable history (Stage 1). |
| `POST /api/citizens/{id}/events` | Body `{event_type, effective_at, changes:{attr:{new, old?}}, note?, confirm?}`. Validates and stores a **proposal**; `confirm:true` also confirms. `201`; `422 {detail:{message, errors:[{code,message,attribute}]}}`. |
| `GET /api/citizens/{id}/event-proposals?status=` | List proposals. |
| `POST /api/citizens/{id}/event-proposals/{pid}/confirm` · `/reject` | Commit (returns new state, pipeline summary, transitions) or reject. `409 {code: PROPOSAL_NOT_PENDING \| STALE_PROPOSAL}`. |
| `GET /api/citizens/{id}/transitions?scheme_code=&transition_type=` | Persisted transitions with explanations. |
| `POST /api/eligibility/evaluate` | `{citizen_id, scheme_codes?, state_version?, persist?}` → full evaluation records. Read-only unless `persist:true`. |
| `GET /api/dependencies/{attribute}?include_unapproved=` | Approved dependency records + coverage disclosure (unapproved: admin/researcher only). |
| `GET /api/dependency-coverage` | Coverage report (covered / incomplete / unassessable). |
| `GET /api/schemes/{scheme_code}/rules` | Every rule version with its explicit group tree. |

Write permissions mirror read permissions (a citizen for their own record, a researcher for synthetic citizens, an admin for any). In this prototype a citizen's self-reported event
is trusted once they confirm it; verification by an official is out of scope.

## 7. Known limitations
* No UI to propose/confirm events (API only); the citizen page shows transitions read-only.
* Scheme→scheme prerequisites and exclusions by *scheme* are stored but not evaluated or propagated.
* Rules exist only for 7 fictional demo schemes; **no real scheme has a structured rule**, so no real eligibility result is produced.
* Attribute vocabulary, event-type map and transition edges are a modelling contract, not legal definitions.
* `as_of` uses the state's effective date; mid-state rule changes are not re-evaluated until the next event.
