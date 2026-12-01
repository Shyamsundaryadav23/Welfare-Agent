"""Shared enumerations. Values are stored as strings (not native PG enums) for easy migration."""
from enum import Enum


class Role(str, Enum):
    CITIZEN = "CITIZEN"
    ADMIN = "ADMIN"
    RESEARCHER = "RESEARCHER"


class ReviewStatus(str, Enum):
    CANDIDATE = "candidate"
    PENDING_REVIEW = "pending_review"
    VERIFIED = "verified"
    CONFLICTING = "conflicting"
    APPROVED = "approved"


class GovernmentLevel(str, Enum):
    CENTRAL = "central"
    STATE = "state"


class SourceType(str, Enum):
    MYSCHEME_PORTAL = "myscheme_portal"
    CENTRAL_OFFICIAL = "central_official"
    STATE_OFFICIAL = "state_official"
    OTHER = "other"


class DataOrigin(str, Enum):
    MYSCHEME_IMPORT = "myscheme_import"
    SYNTHETIC_FIXTURE = "synthetic_fixture"
    MANUAL = "manual"


class EligibilityResult(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    UNKNOWN = "UNKNOWN"


class GroupOperator(str, Enum):
    AND = "AND"
    OR = "OR"
    NOT = "NOT"


class ValueType(str, Enum):
    """Type of a condition's *expected* value."""
    NUMBER = "number"
    STRING = "string"
    BOOLEAN = "boolean"
    NUMBER_LIST = "number_list"
    STRING_LIST = "string_list"
    NUMBER_RANGE = "number_range"   # [low, high], inclusive


class TransitionType(str, Enum):
    NEWLY_ELIGIBLE = "NEWLY_ELIGIBLE"
    NO_LONGER_ELIGIBLE = "NO_LONGER_ELIGIBLE"
    REMAINED_ELIGIBLE = "REMAINED_ELIGIBLE"
    REMAINED_NOT_ELIGIBLE = "REMAINED_NOT_ELIGIBLE"
    RESOLVED_TO_ELIGIBLE = "RESOLVED_TO_ELIGIBLE"
    RESOLVED_TO_NOT_ELIGIBLE = "RESOLVED_TO_NOT_ELIGIBLE"
    BECAME_UNKNOWN = "BECAME_UNKNOWN"
    REMAINED_UNKNOWN = "REMAINED_UNKNOWN"
    OTHER_STATUS_CHANGE = "OTHER_STATUS_CHANGE"


class ProposalStatus(str, Enum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class Operator(str, Enum):
    EQ = "eq"
    NE = "ne"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    NOT_IN = "not_in"
    BETWEEN = "between"
    CONTAINS = "contains"


class DependencyType(str, Enum):
    RULE_INPUT = "rule_input"          # scheme's rule reads a citizen attribute
    EXCLUSION = "exclusion"            # holding another scheme/attribute excludes eligibility
    PREREQUISITE = "prerequisite"      # another scheme's eligibility is required first


class AgentRunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    INTERPRETATION_UNAVAILABLE = "interpretation_unavailable"
    INVALID = "invalid"
    REJECTED = "rejected"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExplanationGenerator(str, Enum):
    TEMPLATE = "template"
    LLM = "llm"
