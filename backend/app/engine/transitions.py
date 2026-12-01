"""Explicit transition mapping. Every (from, to) status pair is listed; nothing is inferred.

Note the deliberate distinction: UNKNOWN->ELIGIBLE is RESOLVED_TO_ELIGIBLE (uncertainty resolved), which is NOT the same
claim as NEWLY_ELIGIBLE (a proven change from NOT_ELIGIBLE to ELIGIBLE).
"""
from app.core.enums import TransitionType as T

E, N, U = "ELIGIBLE", "NOT_ELIGIBLE", "UNKNOWN"

TRANSITION_MAP: dict[tuple[str, str], T] = {
    (N, E): T.NEWLY_ELIGIBLE,
    (E, N): T.NO_LONGER_ELIGIBLE,
    (E, E): T.REMAINED_ELIGIBLE,
    (N, N): T.REMAINED_NOT_ELIGIBLE,
    (U, E): T.RESOLVED_TO_ELIGIBLE,
    (U, N): T.RESOLVED_TO_NOT_ELIGIBLE,
    (E, U): T.BECAME_UNKNOWN,
    (N, U): T.BECAME_UNKNOWN,
    (U, U): T.REMAINED_UNKNOWN,
}


def classify_transition(from_status: str | None, to_status: str) -> T:
    """Anything outside the table (e.g. no earlier evaluation, or an unrecognised status) is OTHER_STATUS_CHANGE."""
    return TRANSITION_MAP.get((from_status, to_status), T.OTHER_STATUS_CHANGE)  # type: ignore[arg-type]
