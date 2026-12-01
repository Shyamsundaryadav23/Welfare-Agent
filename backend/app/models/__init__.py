"""Import all models so Base.metadata is complete (needed by Alembic)."""
from app.models.agent import AgentRun
from app.models.citizen import Citizen, CitizenEvent, CitizenState, EventProposal
from app.models.conversation import Conversation, ConversationMessage
from app.models.evaluation import EligibilityEvaluation, EligibilityTransition, Explanation
from app.models.research import ExperimentConfig, ExperimentResult
from app.models.rules import EligibilityRule, RuleCondition, RuleGroup, SchemeDependency
from app.models.scheme import DocumentChunk, Scheme, SchemeSource, SourceDocument
from app.models.user import User

__all__ = [
    "AgentRun", "Citizen", "CitizenEvent", "CitizenState", "Conversation", "ConversationMessage", "DocumentChunk", "EligibilityEvaluation",
    "EligibilityRule", "EventProposal", "RuleGroup", "EligibilityTransition", "ExperimentConfig", "ExperimentResult", "Explanation",
    "RuleCondition", "Scheme", "SchemeDependency", "SchemeSource", "SourceDocument", "User",
]
