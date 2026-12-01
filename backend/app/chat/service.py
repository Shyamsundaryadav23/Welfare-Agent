"""Chat orchestration.

receive -> validate -> (language, intent) -> route to ONE flow -> guard the model's words -> persist -> reply

Flows and who is the authority in each:
  scheme_info / compare   retrieved evidence (+ LLM wording; backend-controlled citations)
  eligibility_check       deterministic rule engine (LLM only explains; contradictions fall back to a template)
  report_change           existing temporal workflow: proposal -> explicit confirmation -> events -> re-evaluation
  explain_previous        rewording of the previous answer only
Anything the model writes is validated by `guards`; on failure a deterministic text is used or the turn fails with a typed error.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import exists, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents import workflow as wf
from app.agents.llm import LLMInvalidOutput, LLMUnavailable
from app.chat import guards, prompts
from app.chat import text as tx
from app.chat.intents import TOPIC_FIELDS, Intent, classify, correct_common_query_typos, is_thanks, topic_of, topics_of
from app.chat.language import effective_language, language_name, reply_language_ok, wants_simpler
from app.chat.query import sanitize_expanded_queries, scheme_query_candidates, scheme_query_plan
from app.chat.schemes import refers_to_previous, resolve_schemes
from app.chat.query_intelligence import build_query_plan, is_aadhaar_requirement_question, passages_support_aadhaar_requirement
from app.chat.tools import ToolContext, ToolError, dispatch
from app.core.config import Settings
from app.core.enums import DataOrigin, Role
from app.core.attributes import ATTRIBUTES
from app.models import AgentRun, Citizen, Conversation, ConversationMessage, DocumentChunk, EligibilityRule, Scheme, User
from app.retrieval.answer import _focus_passages, _focused_evidence_answer, evidence_caveats
from app.retrieval.embeddings import EmbeddingUnavailable
from app.retrieval.store import Passage, has_indexed_chunks, retrieve
from app.engine.evaluator import evaluate_scheme
from app.services.rule_loader import load_rules
from app.services import state_service as states

log = logging.getLogger("welfare.chat")


class ChatError(Exception):
    """A request-level failure (bad input, ownership, limits). Provider / retrieval failures are NOT ChatErrors: they are typed
    `error` objects inside a normal reply so the UI can show them and offer a retry."""

    def __init__(self, status: int, code: str, message: str, detail: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.detail = status, code, message, detail or {}


class _LLMAnswer(BaseModel):
    answerable: bool
    answer: str = Field(max_length=2000)
    cited: list[int] = Field(default_factory=list, max_length=10)


class _Classification(BaseModel):
    intent: str
    scheme_query: str | None = Field(default=None, max_length=200)
    english_search_query: str | None = Field(default=None, max_length=200)


class _SearchQueries(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


@dataclass
class Reply:
    text: str
    status: str
    intent: str
    lang: str
    citations: list[dict] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    eligibility: dict | None = None
    questions: list[dict] = field(default_factory=list)
    run: dict | None = None
    suggestions: list[str] = field(default_factory=list)
    error: dict | None = None
    degraded: dict | None = None
    verification: str = "none"           # verified | unverified | none
    disclaimer: str | None = None
    fallback: str | None = None
    meta: dict = field(default_factory=dict)       # persisted with the assistant message (never profile attributes)
    scheme_code: str | None = None
    pending_run_id: uuid.UUID | None = None
    clear_pending: bool = False
    preferred_language: str | None = None


def _compact_citation(c: dict) -> dict:
    return {k: c.get(k) for k in ("n", "scheme_code", "scheme_name", "source_url", "verification_status", "field", "snippet", "page_start")}


class ChatService:
    def __init__(self, db: Session, user: User, settings: Settings, llm: Any,
                 embedder_factory: Callable[[], Any], clock: Callable[[], Any] | None = None):
        self.db, self.user, self.s, self.llm, self._embedder_factory = db, user, settings, llm, embedder_factory
        self.tools = ToolContext(db=db, user=user, settings=settings, llm=llm)
        self._usage = {"calls": 0, "latency_ms": 0, "prompt_tokens": 0, "completion_tokens": 0}

    # ------------------------------------------------------------------------------------------ LLM plumbing
    def _note_usage(self) -> None:
        u = getattr(self.llm, "last_usage", lambda: None)()
        self._usage["calls"] += 1
        if u:
            for k in ("latency_ms", "prompt_tokens", "completion_tokens"):
                self._usage[k] += int(u.get(k) or 0)

    def _json(self, system: str, user: str, schema: dict) -> dict:
        if self.llm is None:
            raise LLMUnavailable("DISABLED", "The language model is disabled")
        out = self.llm.generate_json(system=system, user=user, schema=schema)
        self._note_usage()
        return out

    def _text(self, system: str, user: str) -> str:
        if self.llm is None:
            raise LLMUnavailable("DISABLED", "The language model is disabled")
        gen = getattr(self.llm, "generate_text", None)
        if gen is None:
            raise LLMUnavailable("MISCONFIGURED", "The configured model client cannot generate text")
        res = gen(system=system, user=user, max_tokens=self.s.llm_max_output_tokens)
        self._note_usage()
        return res.text

    def llm_info(self) -> dict:
        return {"used": self._usage["calls"] > 0, "model": getattr(self.llm, "model", None) if self._usage["calls"] else None,
                "calls": self._usage["calls"], "latency_ms": self._usage["latency_ms"] or None,
                "prompt_tokens": self._usage["prompt_tokens"] or None, "completion_tokens": self._usage["completion_tokens"] or None}

    @staticmethod
    def _provider_error(e: LLMUnavailable, lang: str) -> dict:
        key = {"DISABLED": "llm_disabled", "MISCONFIGURED": "llm_misconfigured"}.get(e.code, "llm_unavailable")
        return {"code": f"LLM_{e.code}", "layer": "provider", "retryable": e.retryable, "message": tx.t(key, lang)}

    @staticmethod
    def _config_problem(e: LLMUnavailable) -> bool:
        return e.code in ("DISABLED", "MISCONFIGURED", "AUTH", "MODEL_NOT_FOUND")

    # ------------------------------------------------------------------------------------------ request entry
    def handle_message(self, message: str, *, conversation_id: uuid.UUID | None = None, answers: dict | None = None,
                       language: str | None = None) -> dict:
        if self.user.role is not Role.CITIZEN:
            raise ChatError(403, "CITIZEN_ONLY", "The assistant is available to citizen accounts only")
        msg = guards.clean_user_text(message)
        if not msg:
            raise ChatError(422, "EMPTY_MESSAGE", "Please type a message")
        if len(msg) > self.s.chat_max_message_chars:
            raise ChatError(422, "MESSAGE_TOO_LONG", f"Messages are limited to {self.s.chat_max_message_chars} characters")
        history_on = self.s.llm_enable_history
        conv = self._load_conversation(conversation_id) if (history_on and conversation_id) else None
        
        if conversation_id and not history_on:
            conv = None
        if conv is not None and self._count(conv) >= self.s.chat_max_conversation_messages:
            raise ChatError(409, "CONVERSATION_TOO_LONG", "This conversation is full. Please start a new conversation.")
        history = self._recent(conv) if conv else []
        lang, pref = effective_language(msg, conv.preferred_language if conv else None)
        if language in ("en", "hi"):                     # the citizen picked a language in the UI: that is an explicit request
            lang, pref = language, language
        if guards.looks_like_injection(msg):
            log.info("chat.suspected_prompt_injection user_message_flagged=true")  # content deliberately not logged

        reply = self._route(msg, lang, conv, history, answers or {})
        reply.lang = lang
        reply.preferred_language = pref
        out = self._finalise(reply)
        persisted = False
        if history_on and reply.error is None:
            conv = conv or self._new_conversation(msg)
            out["conversation_id"], out["message_id"] = str(conv.id), str(self._persist(conv, msg, reply, out))
            persisted = True
        else:
            out["conversation_id"], out["message_id"] = (str(conv.id) if conv else None), None
        out["history_enabled"] = history_on
        log.info("chat.turn intent=%s status=%s lang=%s llm_calls=%s error=%s persisted=%s", reply.intent, reply.status, lang,
                 self._usage["calls"], (reply.error or {}).get("code"), persisted)
        return out

    def _finalise(self, r: Reply) -> dict:
        if not r.suggestions and r.status in ("ambiguous", "smalltalk", "no_evidence", "no_documents"):
            r.suggestions = tx.SUGGESTIONS[r.lang]
        return {"language": r.lang, "intent": r.intent, "status": r.status, "text": r.text, "citations": r.citations, "caveats": r.caveats,
                "eligibility": r.eligibility, "questions": r.questions, "run": r.run, "suggestions": r.suggestions, "error": r.error,
                "degraded": r.degraded, "verification": r.verification, "disclaimer": r.disclaimer, "fallback": r.fallback,
                "llm": self.llm_info(), "meta": r.meta}

    def _load_conversation(self, cid: uuid.UUID) -> Conversation:
        conv = self.db.get(Conversation, cid)
        if conv is None or conv.user_id != self.user.id:
            raise ChatError(404, "CONVERSATION_NOT_FOUND", "Conversation not found")
        return conv

    def _count(self, conv: Conversation) -> int:
        return int(self.db.scalar(select(func.count(ConversationMessage.id)).where(ConversationMessage.conversation_id == conv.id)) or 0)

    def _recent(self, conv: Conversation) -> list[tuple[str, str, dict]]:        
        rows = self.db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == conv.id)
        .order_by(ConversationMessage.created_at.desc()).limit(self.s.llm_history_turns * 2)).all()
        return [
            (m.role, m.content, m.meta or {})
            for m in reversed(rows)
        ]    
    def _new_conversation(self, first: str) -> Conversation:
        conv = Conversation(user_id=self.user.id, title=first[:80], preferred_language=None)
        self.db.add(conv)
        self.db.flush()
        return conv

    def _persist(self, conv: Conversation, user_text: str, r: Reply, out: dict) -> uuid.UUID:
    # Serialize writes to this conversation and allocate the next message sequence.
        self.db.scalar(
            select(Conversation.id)
            .where(Conversation.id == conv.id)
            .with_for_update()
        )

        last_seq = self.db.scalar(
            select(func.max(ConversationMessage.seq))
            .where(ConversationMessage.conversation_id == conv.id)
        ) or 0

        user_seq = last_seq + 1
        assistant_seq = user_seq + 1

        user_message = ConversationMessage(
            conversation_id=conv.id,
            seq=user_seq,
            role="user",
            content=user_text,
            language=r.lang,
            intent=r.intent,
            status="received",
            meta={},
        )
        self.db.add(user_message)

        meta = {
            "citations": r.citations,
            "caveats": r.caveats,
            # Conversation history is a transcript, not a second copy of the
            # citizen profile or assessment inputs. Keep private rule inputs and
            # missing-attribute identifiers in the live API response only.
            "eligibility": None,
            "questions": [],
            "run": r.run,
            "suggestions": r.suggestions,
            "error": r.error,
            "degraded": r.degraded,
            "verification": r.verification,
            "disclaimer": r.disclaimer,
            "fallback": r.fallback,
            "llm": out["llm"],
            "meta": r.meta,
        }

        assistant_message = ConversationMessage(
            conversation_id=conv.id,
            seq=assistant_seq,
            role="assistant",
            content=r.text,
            language=r.lang,
            intent=r.intent,
            status=r.status,
            meta=meta,
        )
        self.db.add(assistant_message)

        if r.scheme_code:
            conv.last_scheme_code = r.scheme_code
        if r.preferred_language:
            conv.preferred_language = r.preferred_language
        if r.pending_run_id:
            conv.pending_run_id = r.pending_run_id
        elif r.clear_pending:
            conv.pending_run_id = None

        self.db.commit()
        return assistant_message.id
# ------------------------------------------------------------------------------------------ routing
    def _route(self, msg: str, lang: str, conv: Conversation | None, history: list, answers: dict) -> Reply:
        # Resolve scheme aliases against a query-normalised copy so common typos such as
        # "atal penson yojna" still identify APY. The untouched citizen wording remains
        # the text persisted and supplied to answer-generation/audit prompts.
        routing_message = correct_common_query_typos(msg)
        named = resolve_schemes(self.db, routing_message, self.s)
        if not named and conv is not None and conv.last_scheme_code and refers_to_previous(msg):
            name = self.db.scalar(select(Scheme.name).where(Scheme.scheme_code == conv.last_scheme_code))
            named = [(conv.last_scheme_code, name)] if name else []
        # Query intelligence is a bounded planning layer: deterministic intent + all topic
        # facets + follow-up context. Ambiguous requests still go to the enumerated LLM
        # classifier below; it cannot select arbitrary tools or override deterministic rules.
        query_plan = build_query_plan(
            msg,
            named_schemes=len(named),
            has_previous_scheme=bool(conv and conv.last_scheme_code),
        )
        intent = query_plan.intent

        pending = (
            self.db.get(AgentRun, conv.pending_run_id)
            if conv is not None and conv.pending_run_id
            else None
        )

        if (
            pending is not None
            and pending.status.value == "awaiting_clarification"
            and intent in (None, Intent.REPORT_CHANGE)
        ):
            return self._clarify_pending(pending, msg, lang)

        clear = pending is not None

        # Hindi scheme-discovery fallback must not intercept change reports.
        has_previous_scheme = bool(
            conv and conv.last_scheme_code and refers_to_previous(msg)
        )

        if (
            lang == "hi"
            and intent is not Intent.REPORT_CHANGE
            and not named
            and not has_previous_scheme
            and not query_plan.requests_discovery
            and bool(topics_of(msg))
        ):
            return Reply(
                tx.t("which_scheme_none", lang),
                "ambiguous",
                Intent.SCHEME_INFO.value,
                lang,
            )
        log.info(
            "chat.query_plan intent=%s topics=%s multipart=%s follow_up=%s discovery=%s",
            intent.value if intent else "classifier_fallback",
            ",".join(query_plan.topics) or "none",
            query_plan.is_multi_part,
            query_plan.is_follow_up,
            query_plan.requests_discovery,
        )

        pending = self.db.get(AgentRun, conv.pending_run_id) if conv is not None and conv.pending_run_id else None
        if pending is not None and pending.status.value == "awaiting_clarification" and intent in (None, Intent.REPORT_CHANGE):
            return self._clarify_pending(pending, msg, lang)
        clear = pending is not None

        search_query = None
        if intent is None:
            cls = self._llm_classify(msg, lang, history)
            if isinstance(cls, Reply):
                return cls
            intent, extra, search_query = cls
            for code, name in extra:
                if code not in [c for c, _ in named]:
                    named.append((code, name))
        query_plan = build_query_plan(
            msg,
            named_schemes=len(named),
            has_previous_scheme=bool(conv and conv.last_scheme_code),
            intent_override=intent,
        )
        if intent in (Intent.SCHEME_INFO, Intent.COMPARE_SCHEMES) and not named and not search_query and refers_to_previous(msg):
            # Do not guess which scheme a demonstrative refers to when no prior scheme is stored.
            return Reply(tx.t("which_scheme_none", lang), "ambiguous", intent.value, lang)
        if query_plan.multi_intents:
            r = self._multi_intent_reply(
                msg, lang, conv, history, answers, named, search_query,
                query_plan.multi_intents, discovery_all=query_plan.requests_discovery,
            )
        else:
            r = self._dispatch(intent, msg, lang, conv, history, answers, named, search_query)
        r.clear_pending = clear and r.pending_run_id is None
        return r

    def _dispatch(self, intent: Intent, msg, lang, conv, history, answers, named, search_query) -> Reply:
        if intent is Intent.SMALLTALK:
            return Reply(tx.t("thanks" if is_thanks(msg) else "greeting", lang), "smalltalk", intent.value, lang)
        if intent is Intent.ELIGIBILITY_CHECK:
            return self._eligibility(msg, lang, answers, named)
        if intent is Intent.RULE_COVERAGE:
            return self._rule_coverage(msg, lang)
        if intent is Intent.PROFILE_SUMMARY:
            return self._profile_summary(lang)
        if intent is Intent.REPORT_CHANGE:
            return self._report_change(msg, lang)
        if intent is Intent.SCHEME_INFO:
            return self._scheme_info(msg, lang, named, search_query, history, compare=False)
        if intent is Intent.COMPARE_SCHEMES:
            return self._scheme_info(msg, lang, named, search_query, history, compare=True)
        if intent is Intent.EXPLAIN_PREVIOUS:
            return self._explain_previous(msg, lang, history)
        if intent is Intent.HISTORY:
            return self._history(lang)
        if intent is Intent.MISSING_INFO:
            return self._missing(lang)
        return Reply(tx.t("ambiguous", lang), "ambiguous", Intent.UNKNOWN.value, lang)

    def _multi_intent_reply(self, msg: str, lang: str, conv: Conversation | None, history: list, answers: dict,
                            named: list[tuple[str, str]], search_query: str | None, intents: tuple[str, ...],
                            *, discovery_all: bool = False) -> Reply:
        """Execute a small, validated multi-part plan using existing authoritative flows.

        Only deterministic profile/eligibility and scheme-information flows can be combined
        here. Report-change and state-mutating operations are intentionally excluded.
        """
        # Never let an unreviewed catalogue eligibility excerpt replace or
        # compete with the deterministic eligibility assessment.
        results: list[Reply] = []

        for name in intents[:3]:
            if name == Intent.PROFILE_SUMMARY.value:
                results.append(self._profile_summary(lang))
            elif name == Intent.ELIGIBILITY_CHECK.value:
                results.append(
                    self._eligibility(
                        msg, lang, answers,
                        [] if discovery_all else named
                    )
                )
            elif name == Intent.SCHEME_INFO.value:
                results.append(
                    self._scheme_info(
                        msg, lang, named, search_query, history,
                        compare=False
                    )
                )

        if not results:
            return Reply(
                tx.t("ambiguous", lang),
                "ambiguous",
                Intent.UNKNOWN.value,
                lang
            )

        eligibility_reply = next(
            (r for r in results if r.eligibility is not None), None
        )
        info_reply = next(
            (r for r in results if r.intent == Intent.SCHEME_INFO.value), None
        )
        suppress_catalogue_eligibility = bool(
            eligibility_reply is not None
            and info_reply is not None
            and info_reply.meta.get("evidence_origin") == "candidate_catalogue"
            and "eligibility" in (info_reply.meta.get("requested_facets") or [])
        )

        included_results = [
            result for result in results
            if not (suppress_catalogue_eligibility and result is info_reply)
        ]

        text_parts = []
        for result in included_results:
            if result is eligibility_reply and result.eligibility is not None:
                # Preserve the engine's guarded explanation or deterministic fallback.
                text_parts.append(result.text)
            elif result.text:
                text_parts.append(result.text)

        combined_text = "\n\n".join(dict.fromkeys(text_parts))
        citations = [
            citation
            for result in included_results
            for citation in result.citations
        ]
        caveats = list(dict.fromkeys(
            caveat
            for result in included_results
            for caveat in result.caveats
        ))
        if eligibility_reply is not None:
            status = eligibility_reply.status
            verification = eligibility_reply.verification
        else:
            status = info_reply.status if info_reply is not None else results[0].status
            verification = info_reply.verification if info_reply is not None else results[0].verification

        return Reply(
            combined_text,
            status,
            "multi_intent",
            lang,
            citations=citations,
            caveats=caveats,
            eligibility=eligibility_reply.eligibility if eligibility_reply else None,
            questions=eligibility_reply.questions if eligibility_reply else [],
            disclaimer=eligibility_reply.disclaimer if eligibility_reply else None,
            verification=verification,
            error=eligibility_reply.error if eligibility_reply else None,
            degraded=eligibility_reply.degraded if eligibility_reply else None,
            meta={
                "render_text_with_eligibility": bool(
                    eligibility_reply and eligibility_reply.eligibility
                ),
                "query_plan_intents": list(intents[:3]),
            },
        )

    # ------------------------------------------------------------------------------------------ LLM intent classification
    def _llm_classify(self, msg: str, lang: str, history: list):
        ctx = prompts.context_block([(r, t) for r, t, _ in history])
        try:
            raw = self._json(prompts.system_prompt(prompts.CLASSIFY_SYSTEM, lang), f"{ctx}{prompts.user_block(msg)}", prompts.CLASSIFY_SCHEMA)
            cls = _Classification.model_validate(raw)
            if cls.intent not in prompts.LLM_INTENTS:
                raise ValueError("intent outside the allowed set")
        except LLMUnavailable as e:
            err = self._provider_error(e, lang)
            if self._config_problem(e):
                return Reply(tx.t("ambiguous", lang), "ambiguous", Intent.UNKNOWN.value, lang, degraded={"code": err["code"], "message": err["message"]})
            return Reply(err["message"], "provider_unavailable", Intent.UNKNOWN.value, lang, error=err)
        except (LLMInvalidOutput, ValidationError, ValueError):
            return Reply(tx.t("ambiguous", lang), "ambiguous", Intent.UNKNOWN.value, lang,
                         degraded={"code": "INVALID_MODEL_RESPONSE", "message": "The model's routing answer was unusable."})
        if cls.intent == "unknown":
            return Reply(tx.t("ambiguous", lang), "ambiguous", Intent.UNKNOWN.value, lang)
        extra = resolve_schemes(self.db, cls.scheme_query, self.s) if cls.scheme_query else []
        q = guards.clean_user_text(cls.english_search_query or "", 120) or None
        return Intent(cls.intent), extra, q

    # ------------------------------------------------------------------------------------------ scheme questions (RAG)
    def _retrieval_error(self, lang: str, status: str = "retrieval_unavailable") -> Reply:
        return Reply(tx.t("retrieval_unavailable", lang), status, Intent.SCHEME_INFO.value, lang,
                     error={"code": "RETRIEVAL_UNAVAILABLE", "layer": "retrieval", "retryable": True, "message": tx.t("retrieval_unavailable", lang)})

    def _gather(
        self,
        embedder,
        query: str,
        code: str | None,
        topic: str | None,
        k: int,
        *,
        allow_unmatched_lexical: bool = False,
    ):        

        mn = self.s.rag_min_score
        inventory = self.db.execute(
            select(
                DocumentChunk.embedding_model,
                DocumentChunk.field,
                func.count().label("chunk_count"),
            )
            .join(Scheme, Scheme.id == DocumentChunk.scheme_id)
            .where(Scheme.scheme_code == code)
            .group_by(
                DocumentChunk.embedding_model,
                DocumentChunk.field,
            )
        ).all()
        for verified_only in (True, False):
            ps = retrieve(
                self.db,
                query,
                embedder,
                k=k * 2,
                scheme_code=code,
                verified_only=verified_only,
                min_score=mn,
                allow_unmatched_lexical=allow_unmatched_lexical,
            )

            if ps:
                if topic:
                    fields = TOPIC_FIELDS[topic]
                    ps = sorted(ps, key=lambda p: p.field not in fields)
                return ps[:k], "verified" if verified_only else "unverified"
        return [], "none"

    @staticmethod
    def _scheme_query_candidates(name: str | None, msg: str, search_query: str | None, topic: str | None, compare: bool) -> list[str]:
        return scheme_query_candidates(name, msg, search_query, topic, compare)

    @staticmethod
    def _has_unscoped_query_overlap(query: str, passages: list[Passage]) -> bool:
        """Reject semantically unrelated global-search hits before they reach the LLM.

        Named-scheme retrieval is already constrained by scheme_code. This small
        lexical check is only for discovery queries with no resolved scheme.
        """
        stop_words = {
            "what", "which", "when", "where", "who", "whom", "whose", "why", "how",
            "the", "and", "for", "from", "with", "about", "does", "do", "did",
            "are", "is", "was", "were", "can", "could", "would", "should", "come",
            "give", "gives", "get", "gets", "tell", "show", "please", "scheme",
            "schemes", "benefit", "benefits", "information", "details", "tell",
        }
        query_terms = {
            token.casefold() for token in re.findall(r"[a-zA-Z]{4,}", query)
            if token.casefold() not in stop_words
        }
        if not query_terms:
            return True
        for passage in passages:
            evidence_terms = {
                token.casefold()
                for token in re.findall(
                    r"[a-zA-Z]{4,}",
                    f"{passage.scheme_name or ''} {passage.content or ''}",
                )
            }
            if any(
                q == e or (len(q) >= 5 and len(e) >= 5 and (q.startswith(e) or e.startswith(q)))
                for q in query_terms
                for e in evidence_terms
            ):
                return True
        return False

    def _rewrite_search_queries(self, msg: str, lang: str, scheme_name: str, topic: str | None, history: list) -> list[str]:
        """Optional query-only rewrite for a named scheme after deterministic variants miss.

        The returned phrases are sanitized and later executed with the already-resolved scheme
        code. This model call cannot select a scheme, access tools, answer the user or affect rules.
        """
        if self.llm is None:
            return []
        context = prompts.context_block([(r, t) for r, t, _ in history])
        user = (f"{context}<scheme_scope>\n{guards.neutralize(scheme_name, 120)}\n</scheme_scope>\n"
                f"<question_topic>\n{guards.neutralize(topic or 'general scheme information', 80)}\n</question_topic>\n"
                f"{prompts.user_block(msg)}")
        try:
            raw = self._json(prompts.system_prompt(prompts.QUERY_REWRITE_SYSTEM, lang), user, prompts.QUERY_REWRITE_SCHEMA)
            parsed = _SearchQueries.model_validate(raw)
            return sanitize_expanded_queries(parsed.queries)
        except (LLMUnavailable, LLMInvalidOutput, ValidationError, ValueError) as exc:
            log.info("chat.query_rewrite_skipped reason=%s", type(exc).__name__)
            return []

    def _aadhaar_requirement_abstention(self, msg: str, lang: str, named: list[tuple[str, str]],
                                        passages: list[Passage]) -> Reply:
        """Do not infer an Aadhaar requirement from unrelated APY/KYC text."""
        intent = Intent.SCHEME_INFO.value
        scheme = None
        if len(named) == 1:
            scheme = self.db.scalar(select(Scheme).where(Scheme.scheme_code == named[0][0]))
        doc_text = (getattr(scheme, "documents_text", None) or "").strip() if scheme is not None else ""
        sources = list(getattr(scheme, "sources", []) or []) if scheme is not None else []
        source = next((x for x in sources if getattr(getattr(x, "source_type", None), "value", None) == "myscheme_portal"),
                      sources[0] if sources else None)
        source_status = (getattr(getattr(source, "verification_status", None), "value", None) if source else None)
        source_status = source_status or (getattr(getattr(scheme, "review_status", None), "value", None) if scheme else None) or "candidate"
        citations: list[dict] = []
        if doc_text and scheme is not None:
            citations.append({
                "n": 1, "scheme_code": scheme.scheme_code, "scheme_name": scheme.name,
                "document_title": scheme.name, "source_url": getattr(source, "url", None) if source else None,
                "verification_status": source_status, "field": "documents_text",
                "snippet": guards.sanitize_output(doc_text, 360), "page_start": None,
            })
        name = named[0][1] if len(named) == 1 else "this scheme"
        text = (
            f"I cannot confirm whether Aadhaar is mandatory for {name}, or whether it can be submitted later, "
            "because the retrieved scheme information does not state that requirement. "
        )
        if doc_text:
            text += f"The stored documents/KYC note says only: {guards.sanitize_output(doc_text, 360)} "
        text += "That note does not establish an Aadhaar requirement or a later-submission option. Please verify with the scheme's issuing authority or participating bank/post office before applying."
        return Reply(
            text, "answered_unverified", intent, lang, citations=citations,
            caveats=[tx.t("standing", lang)], verification="unverified",
            meta={"answer_mode": "targeted_fact_abstention", "target": "aadhaar_requirement",
                  "evidence_mentions_target": False},
        )

    def _rule_coverage(self, msg: str, lang: str) -> Reply:
        """Report real-scheme rule coverage using the engine's exact authority gates, without personal assessment."""
        now = datetime.now(timezone.utc)
        total_real = self.db.scalar(
            select(func.count()).select_from(Scheme).where(Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE)
        ) or 0
        has_rule = exists().where(EligibilityRule.scheme_id == Scheme.id)
        rule_schemes = list(self.db.scalars(
            select(Scheme).where(Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE, has_rule).order_by(Scheme.name)
        ))
        codes = {s.id: s.scheme_code for s in rule_schemes}
        rules_by_id = load_rules(self.db, codes, codes)
        authoritative: list[str] = []
        candidates: list[str] = []
        for scheme in rule_schemes:
            evaluation = evaluate_scheme(scheme.scheme_code, rules_by_id.get(scheme.id, []), {}, as_of=now, now=now)
            if evaluation.authoritative:
                authoritative.append(scheme.name)
            else:
                status = evaluation.rule_status or "not usable"
                candidates.append(f"{scheme.name} ({status}; not authoritative)")

        no_structured_rule = max(0, int(total_real) - len(rule_schemes))
        lines = [
            "This is a rule-coverage report, not a personal eligibility decision.",
            "A scheme is counted as calculable only when its active rule, every operative condition, and supporting sources pass the engine's approval and evidence checks.",
            f"**Real schemes with a fully authoritative, source-backed rule: {len(authoritative)}**",
        ]
        if authoritative:
            lines.extend(f"- {name}" for name in authoritative[:20])
        else:
            lines.append("- None are currently available as fully authoritative rules in this database.")
        lines.append(f"**Real schemes with a structured rule that is not yet authoritative: {len(candidates)}**")
        if candidates:
            lines.extend(f"- {item}" for item in candidates[:20])
        lines.append(f"**Real catalogue records without a usable structured rule: {no_structured_rule}**")
        lines.append("These records may contain scheme descriptions, eligibility text, benefits or documents, but the assistant cannot calculate personal eligibility from catalogue text alone.")
        lines.append("Fictional synthetic demo schemes are excluded from these real-scheme counts.")

        citations: list[dict] = []
        if re.search(r"\b(?:student|studying|study|scholarship|college|university|education)\b", msg, re.IGNORECASE):
            leads = self._student_catalogue_leads()
            if leads:
                lines.append("**Possible education/student catalogue leads (not eligibility results):**")
                for scheme in leads:
                    state = getattr(scheme, "state", None)
                    level = getattr(getattr(scheme, "government_level", None), "value", "")
                    location = f" — {state}" if state else (f" — {level.title()}" if level else "")
                    excerpt = re.sub(r"\s+", " ", (scheme.eligibility_text or scheme.details or "")).strip()
                    lines.append(f"- **{scheme.name}**{location} — catalogue status: {getattr(getattr(scheme, 'review_status', None), 'value', 'candidate')}. {excerpt[:260]}{'…' if len(excerpt) > 260 else ''}")
                    sources = list(getattr(scheme, "sources", []) or [])
                    source = next((x for x in sources if getattr(getattr(x, "source_type", None), "value", None) == "myscheme_portal"),
                                  sources[0] if sources else None)
                    citations.append({
                        "n": len(citations) + 1, "scheme_code": scheme.scheme_code, "scheme_name": scheme.name,
                        "document_title": scheme.name, "source_url": getattr(source, "url", None) if source else None,
                        "verification_status": getattr(getattr(source, "verification_status", None), "value", None) if source else scheme.review_status.value,
                        "field": "eligibility_text" if scheme.eligibility_text else "details",
                        "snippet": excerpt[:360], "page_start": None,
                    })
                lines.append("These leads are catalogue research material only. Their text has not been independently reviewed here, and none should be treated as an approved eligibility rule.")

        caveats = [
            "Catalogue records are research leads, not verified eligibility decisions.",
            "The report excludes fictional synthetic demo schemes.",
        ]
        return Reply(
            "\n".join(lines), "answered_unverified" if candidates or citations or no_structured_rule else "answered",
            Intent.RULE_COVERAGE.value, lang, citations=citations, caveats=caveats,
            verification="unverified" if candidates or citations or no_structured_rule else "none",
            meta={"answer_mode": "rule_coverage", "real_scheme_count": int(total_real),
                  "authoritative_rule_count": len(authoritative), "non_authoritative_rule_count": len(candidates),
                  "catalogue_only_count": no_structured_rule},
        )

    def _student_catalogue_leads(self, limit: int = 5) -> list[Scheme]:
        """Rank a small set of education catalogue leads; this never evaluates eligibility."""
        rows = list(self.db.scalars(select(Scheme).where(
            Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE, Scheme.category.ilike("%education%")
        )))
        ranked: list[tuple[int, str, Scheme]] = []
        for scheme in rows:
            name = (scheme.name or "").casefold()
            tags = " ".join(str(x) for x in (scheme.tags or [])).casefold()
            eligibility = (scheme.eligibility_text or "").casefold()
            score = 0
            if "scholarship" in name: score += 6
            if "student" in name: score += 5
            if "college" in name or "university" in name: score += 3
            if "scholarship" in tags: score += 3
            if "student" in tags: score += 3
            if "student" in eligibility: score += 2
            if score >= 5:
                ranked.append((score, name, scheme))
        ranked.sort(key=lambda x: (-x[0], x[1]))
        # Prefer distinct schemes; all are real catalogue records, but may be unreviewed.
        return [row[2] for row in ranked[:limit]]

    def _catalogue_answer(
        self, msg: str, lang: str, named: list[tuple[str, str]], *, compare: bool = False,
        history: list | None = None,
    ) -> Reply | None:
        """Return read-only catalogue excerpts for named schemes when RAG evidence is absent.

        The catalogue fields are research material, not approved rules. This path never
        derives eligibility, fills missing fields, or upgrades source review status.
        """
        if compare:
            if not 2 <= len(named) <= 3:
                return None
        elif len(named) != 1:
            return None

        wanted_codes = [code for code, _ in named]
        rows = list(self.db.scalars(select(Scheme).where(Scheme.scheme_code.in_(wanted_codes))))
        by_code = {row.scheme_code: row for row in rows}
        schemes = [by_code[code] for code in wanted_codes if code in by_code]
        if len(schemes) != len(wanted_codes):
            return None

        topics = topics_of(msg)
        field_plan = {
            "eligibility": ("eligibility_text", "Eligibility information"),
            "benefits": ("benefits", "Benefits"),
            "documents": ("documents_text", "Documents"),
            "application": ("application_process", "Application process"),
        }
        requested = [field_plan[name] for name in topics if name in field_plan]
        # A provenance/review question is about the stored record as a whole, not
        # just whichever policy facet the topic detector happens to recognise
        # (for example, "eligibility decision"). Include every populated catalogue
        # facet so the model cannot mistake an incomplete evidence bundle for an
        # incomplete database record.
        review_scope_question = bool(re.search(
            r"\b(?:stored|catalogue|database)\s+(?:scheme\s+)?record\b|"
            r"\b(?:independently\s+)?(?:reviewed|verified|approved)\b|"
            r"\bsource\s+(?:status|review|verification)\b",
            msg,
            re.IGNORECASE,
        ))
        if review_scope_question:
            requested = list(field_plan.values())
            requested.insert(0, ("details", "Scheme details"))
        elif not requested:
            requested = [("details", "Scheme details"), ("eligibility_text", "Eligibility information"),
                         ("benefits", "Benefits")]

        body_sections: list[str] = []
        citations: list[dict] = []
        catalogue_passages: list[Passage] = []
        caveats: list[str] = [tx.t("catalogue_candidate_caveat", lang)]
        missing_by_scheme: dict[str, list[str]] = {}
        review_status_by_scheme: dict[str, dict[str, str]] = {}
        any_unreviewed = False
        for scheme in schemes:
            sources = list(getattr(scheme, "sources", []) or [])
            source = next(
                (item for item in sources
                 if getattr(getattr(item, "source_type", None), "value", getattr(item, "source_type", None)) == "myscheme_portal"),
                sources[0] if sources else None,
            )
            source_url = getattr(source, "url", None) if source else None
            source_status = getattr(getattr(source, "verification_status", None), "value", None) if source else None
            scheme_status = getattr(getattr(scheme, "review_status", None), "value", None) or "candidate"
            source_status = source_status or scheme_status
            review_status_by_scheme[scheme.scheme_code] = {
                "scheme_record_status": scheme_status,
                "source_status": source_status,
            }
            reviewed = source_status in ("verified", "approved") and scheme_status in ("verified", "approved")
            any_unreviewed = any_unreviewed or not reviewed

            scheme_sections: list[str] = []
            missing_fields: list[str] = []
            for field_name, label in requested:
                raw = getattr(scheme, field_name, None)
                if not isinstance(raw, str) or not raw.strip() or guards.looks_like_injection(raw):
                    missing_fields.append(label)
                    continue
                safe = guards.sanitize_output(raw, 850)
                # URLs belong in citation metadata, not in model-visible/displayed
                # catalogue prose. Keep the source URL attached to the citation.
                safe = re.sub(r"(?:https?://|www\.)\S+", "[link listed in source]", safe)
                if not safe:
                    missing_fields.append(label)
                    continue
                scheme_sections.append(f"**{label}**\n{safe}")
                collected_at = getattr(source, "retrieved_at", None) if source else None
                if hasattr(collected_at, "isoformat"):
                    collected_at = collected_at.isoformat()
                source_type = getattr(getattr(source, "source_type", None), "value", None) if source else None
                catalogue_passages.append(Passage(
                    chunk_id=f"catalogue:{scheme.scheme_code}:{field_name}",
                    score=1.0,
                    content=safe,
                    scheme_code=scheme.scheme_code,
                    scheme_name=scheme.name,
                    source_id=str(getattr(source, "id", "")) or None if source else None,
                    source_url=source_url,
                    source_type=source_type,
                    verification_status=source_status,
                    collected_at=collected_at,
                    document_title=f"{scheme.name} — {label} (catalogue record)",
                    field=field_name,
                    page_start=None,
                    page_end=None,
                    char_start=0,
                    char_end=len(safe),
                ))
                citations.append({
                    "n": len(citations) + 1,
                    "scheme_code": scheme.scheme_code,
                    "scheme_name": scheme.name,
                    "document_title": scheme.name,
                    "source_url": source_url,
                    "verification_status": source_status,
                    "field": field_name,
                    "snippet": safe[:420] + ("…" if len(safe) > 420 else ""),
                    "page_start": None,
                })
            if scheme_sections:
                body_sections.append(f"### {scheme.name}\n" + "\n\n".join(scheme_sections))
            elif missing_fields:
                body_sections.append(
                    f"### {scheme.name}\n"
                    + tx.t("catalogue_no_requested_fields", lang,
                           scheme=scheme.name, fields=", ".join(missing_fields))
                )
            if missing_fields:
                missing_by_scheme[scheme.name] = missing_fields

        intro = tx.t("catalogue_compare_intro", lang) if compare else tx.t("catalogue_intro", lang, scheme=schemes[0].name)
        body = "\n\n".join([intro, *body_sections])
        for scheme_name, missing in missing_by_scheme.items():
            caveats.append(tx.t("catalogue_missing_field", lang, scheme=scheme_name, fields=", ".join(missing)))
        if any_unreviewed:
            caveats.append(tx.t("standing", lang))
        intent = Intent.COMPARE_SCHEMES.value if compare else Intent.SCHEME_INFO.value
        catalogue_statuses = {
            scheme.scheme_code: getattr(getattr(scheme, "review_status", None), "value", None)
            for scheme in schemes
        }
        base_meta = {
            "compared_scheme_codes": wanted_codes,
            "catalogue_statuses": catalogue_statuses,
            "evidence_origin": "candidate_catalogue",
            "requested_facets": [name for name in topics] or ["details", "eligibility", "benefits"],
            "missing_facets_by_scheme": missing_by_scheme,
        }
        if not catalogue_passages:
            return Reply(
                body, "no_evidence", intent, lang, citations=[],
                caveats=list(dict.fromkeys(caveats)), verification="unverified",
                meta={**base_meta, "answer_mode": "catalogue_missing_fields",
                      "natural_language_synthesis_fallback": "no_requested_catalogue_text"},
                scheme_code=schemes[0].scheme_code if len(schemes) == 1 else None,
            )

        # Provenance questions require a complete inventory of the stored record.
        # _answer_from_passages normally narrows evidence to detected policy topics;
        # that is appropriate for ordinary questions but would discard details and
        # other catalogue facets here. Return the already-sanitized record inventory
        # directly, with backend-generated citations and explicit stored status fields.
        # Do not ask the LLM to infer whether an external authority has reviewed it.
        if review_scope_question:
            status_lines = ["**Stored review-status fields (database metadata):**"]
            for scheme in schemes:
                statuses = review_status_by_scheme.get(scheme.scheme_code, {})
                status_lines.append(
                    f"- **{scheme.name}:** scheme record status = "
                    f"{statuses.get('scheme_record_status', 'unknown')}; source status = "
                    f"{statuses.get('source_status', 'unknown')}."
                )
            status_lines.append(
                "These are the status values stored in this database; this response does not independently "
                "verify review or approval by the issuing authority."
            )
            missing_lines = []
            for scheme_name, fields in missing_by_scheme.items():
                missing_lines.append(
                    f"- **{scheme_name}:** no stored text found for " + ", ".join(fields) + "."
                )
            if missing_lines:
                status_lines.append("**Requested fields not populated in the stored catalogue record:**")
                status_lines.extend(missing_lines)
            else:
                status_lines.append(
                    "All requested catalogue fields were populated in the stored record; "
                    "this does not establish that their contents are current or approved."
                )
            audit_text = "\n\n".join([body, *status_lines])
            return Reply(
                audit_text,
                "answered_unverified" if any_unreviewed else "answered",
                intent,
                lang,
                citations=citations,
                caveats=list(dict.fromkeys([
                    *caveats,
                    "Stored review-status metadata is reported as recorded; it is not an independent audit of the issuing authority.",
                ])),
                verification="unverified" if any_unreviewed else "verified",
                meta={
                    **base_meta,
                    "answer_mode": "catalogue_record_audit",
                    "review_status_by_scheme": review_status_by_scheme,
                    "catalogue_fallback_reason": "provenance_question_requires_full_record",
                },
                scheme_code=schemes[0].scheme_code if len(schemes) == 1 else None,
            )

        # Reuse the exact same citation, numeric, requirement, exception and prompt-
        # injection guards as document RAG. Catalogue fields are passed as explicitly
        # unverified Passage objects, so the language model can explain only the
        # stored text and cannot promote it to an approved rule.
        synthesized: Reply | None = None
        if catalogue_passages:
            try:
                synthesized = self._answer_from_passages(
                    msg, lang, catalogue_passages, "unverified", intent, history or []
                )
            except Exception as exc:  # the raw catalogue excerpt remains a safe fallback
                log.warning("catalogue.synthesis_failed type=%s", type(exc).__name__)

        if synthesized is not None and synthesized.meta.get("answer_mode") in ("llm_grounded", "structured_evidence_fallback"):
            synthesized.meta.update(base_meta)
            synthesized.meta["answer_mode"] = (
                "catalogue_synthesis"
                if synthesized.meta.get("answer_mode") == "llm_grounded"
                else "catalogue_structured_fallback"
            )
            synthesized.caveats = list(dict.fromkeys([*synthesized.caveats, *caveats]))
            synthesized.status = "answered_unverified" if any_unreviewed else synthesized.status
            synthesized.verification = "unverified" if any_unreviewed else synthesized.verification
            synthesized.intent = intent
            synthesized.scheme_code = schemes[0].scheme_code if len(schemes) == 1 else None
            return synthesized

        # ADD THIS BLOCK HERE
        if synthesized is not None and synthesized.status == "invalid_model_response":
            synthesized.meta.update(base_meta)
            synthesized.meta["answer_mode"] = "catalogue_synthesis_rejected"
            synthesized.intent = intent
            return synthesized

        # Existing code continues
        # LLM disabled/unavailable/rejected: preserve the original source excerpts.
        if synthesized is not None and synthesized.meta.get("answer_mode") == "extractive_fallback":
            fallback_reason = "model_answer_not_accepted"
        elif synthesized is not None and synthesized.status in ("provider_unavailable", "invalid_model_response"):
            fallback_reason = synthesized.status
        else:
            fallback_reason = "natural_language_synthesis_unavailable"

        base_meta.update({
            "answer_mode": "catalogue_extract",
            "natural_language_synthesis_fallback": fallback_reason
        })

        return Reply(
            body,
            "answered_unverified" if any_unreviewed else "answered",
            intent,
            lang,
            citations=citations,
            caveats=list(dict.fromkeys(caveats)),
            verification="unverified" if any_unreviewed else "verified",
            meta=base_meta,
            scheme_code=schemes[0].scheme_code if len(schemes) == 1 else None,
        )

    def _has_safe_indexed_chunks(self, embedder: Any, scheme_code: str) -> bool:
        """Check whether this scheme has any non-injection-tainted indexed document.

        Query rewriting is useful when safe evidence exists but deterministic query
        variants miss it. It is pointless when every indexed document is tainted:
        retrieval will correctly discard those documents, and rewriting must not
        cause an otherwise unnecessary LLM call.
        """
        rows = self.db.execute(
            select(DocumentChunk.document_id, DocumentChunk.chunk_index, DocumentChunk.content)
            .join(Scheme, Scheme.id == DocumentChunk.scheme_id)
            .where(
                Scheme.scheme_code == scheme_code,
                DocumentChunk.embedding_model == embedder.name,
            )
        ).all()
        by_document: dict[Any, list[tuple[int, str]]] = {}
        for document_id, chunk_index, content in rows:
            by_document.setdefault(document_id, []).append((int(chunk_index), content or ""))
        for chunks in by_document.values():
            complete_text = " ".join(content for _, content in sorted(chunks, key=lambda item: item[0]))
            if complete_text.strip() and not guards.looks_like_injection(complete_text):
                return True
        return False

    def _scheme_info(self, msg: str, lang: str, named: list[tuple[str, str]], search_query: str | None, history: list, compare: bool) -> Reply:
        intent = (Intent.COMPARE_SCHEMES if compare else Intent.SCHEME_INFO).value
        if compare and len(named) < 2:
            return Reply(tx.t("compare_needs_two", lang), "needs_clarification", intent, lang)

        # Questions about what the stored record contains and whether it has been
        # independently reviewed must inspect the catalogue record as a whole.
        # Ordinary RAG can retrieve only the eligibility passage (because phrases
        # such as "eligibility decision" trigger that topic) and then incorrectly
        # treat the other, unprovided fields as absent. Route this explicit
        # provenance question before topic-scoped retrieval can short-circuit it.
        review_scope_question = bool(re.search(
            r"\b(?:stored|catalogue|database)\s+(?:scheme\s+)?record\b|"
            r"\b(?:independently\s+)?(?:reviewed|verified|approved)\b|"
            r"\bsource\s+(?:status|review|verification)\b",
            msg,
            re.IGNORECASE,
        ))
        if review_scope_question and named:
            catalogue = self._catalogue_answer(msg, lang, named, compare=compare, history=history)
            if catalogue is not None:
                catalogue.meta["catalogue_fallback_reason"] = "provenance_question_requires_full_record"
                return catalogue

        # Keep instruction-like sentences out of retrieval planning. The original
        # citizen message is still passed unchanged to the guarded answer prompt.
        retrieval_message = msg
        if guards.looks_like_injection(msg):
            retrieval_parts = [
                part.strip()
                for part in re.split(r"(?<=[.!?])\s+", msg)
                if part.strip() and not guards.looks_like_injection(part)
            ]
            retrieval_message = " ".join(retrieval_parts).strip()
            if not retrieval_message:
                retrieval_message = " ".join(name or code for code, name in named)
        topics = topics_of(retrieval_message)
        topic = topics[0] if len(topics) == 1 else None
        try:
            embedder = self._embedder_factory()
        except EmbeddingUnavailable:
            r = self._retrieval_error(lang)
            r.intent = intent
            return r
        scopes: list[tuple[str | None, str | None]] = [(c, n) for c, n in named] or [(None, None)]
        passages: list[Passage] = []
        basis = "verified"
        try:
            for code, name in scopes:
                # A prompt-injection prefix must not distort retrieval embeddings.
                # Keep the original message for the answer prompt and output guards;
                # use only the resolved scheme and deterministic topic labels for retrieval.
                scoped_retrieval_message = (
                    f"{name or code} {' '.join(topics)}".strip()
                    if named and guards.looks_like_injection(msg)
                    else retrieval_message
                )
                query_plan = scheme_query_plan(name, scoped_retrieval_message, search_query, topics, compare)
                collected: dict[str, Passage] = {}

                if compare and not topics:
                    # A comparison without explicit facets needs a small evidence sample
                    # from each scheme. The scheme_code scope prevents cross-scheme leakage.
                    # Source-document injection checks and provenance construction remain
                    # inside retrieve().
                    ps, evidence_basis = self._gather(
                        embedder,
                        "scheme benefits eligibility application documents",
                        code,
                        None,
                        k=3,
                        allow_unmatched_lexical=True,
                    )
                    if ps:
                        for passage in ps:
                            collected.setdefault(passage.chunk_id, passage)
                        if evidence_basis == "unverified":
                            basis = "unverified"

                else:
                    query_plan = scheme_query_plan(
                        name,
                        scoped_retrieval_message,
                        search_query,
                        topics,
                        compare,
                    )

                    for query_text, query_topic in query_plan:
                        ps, evidence_basis = self._gather(
                            embedder,
                            query_text,
                            code,
                            query_topic,
                            k=3 if len(scopes) > 1 else 4,
                        )

                        if ps:
                            for passage in ps:
                                collected.setdefault(passage.chunk_id, passage)
                            if evidence_basis == "unverified":
                                basis = "unverified"

                ranked = list(collected.values())
                ranked.sort(key=lambda passage: -passage.score)
                if topics:
                    # Reserve evidence slots for each requested facet before filling by score.
                    # This prevents an age/benefit query from returning only benefit chunks.
                    selected: list[Passage] = []
                    selected_ids: set[str] = set()
                    for facet in topics:
                        fields = set(TOPIC_FIELDS.get(facet, ()))
                        facet_rows = sorted(
                            (p for p in ranked if p.field in fields),
                            key=lambda passage: -passage.score,
                        )
                        for passage in facet_rows[:2]:
                            if passage.chunk_id not in selected_ids:
                                selected.append(passage)
                                selected_ids.add(passage.chunk_id)
                    for passage in ranked:
                        if len(selected) >= 8:
                            break
                        if passage.chunk_id not in selected_ids:
                            selected.append(passage)
                            selected_ids.add(passage.chunk_id)
                    ranked = selected
                passages.extend(ranked[:8 if len(scopes) == 1 else 5])

            unique: dict[str, Passage] = {}
            for passage in passages:
                unique.setdefault(passage.chunk_id, passage)
            focus_message = search_query or retrieval_message
            unique_passages = list(unique.values())[:10]
            if compare and not topics:
                # Broad comparisons need a representative passage from each named
                # scheme; there is no requested facet to sentence-filter against.
                passages = unique_passages
            else:
                passages = _focus_passages(focus_message, unique_passages)
            # Global discovery can return a high-scoring but unrelated chunk. Do not
            # send it to the model unless it shares a meaningful term with the query.
            # Resolved-scheme searches remain governed by their exact scheme_code scope.
            if not named and not search_query and passages and not self._has_unscoped_query_overlap(msg, passages):
                passages = []
            # A targeted yes/no requirement question must not be answered from adjacent
            # eligibility prose. Require evidence that mentions Aadhaar AND the actual
            # requirement/submission proposition before invoking the model.
            if is_aadhaar_requirement_question(msg) and not passages_support_aadhaar_requirement(passages):
                return self._aadhaar_requirement_abstention(msg, lang, named, passages)

            # If a named-scheme request contains several explicit facets and RAG did not
            # retrieve at least one passage for every facet, prefer the clearly-labelled
            # catalogue excerpt path over a fluent but incomplete LLM answer.
            if named and topics and passages and not is_aadhaar_requirement_question(msg):
                covered = {
                    topic_name for topic_name in topics
                    if any(passage.field in TOPIC_FIELDS.get(topic_name, ()) for passage in passages)
                }
                missing_facets = set(topics) - covered
                if missing_facets:
                    catalogue = self._catalogue_answer(msg, lang, named, compare=compare, history=history)
                    if catalogue is not None:
                        catalogue.meta["catalogue_fallback_reason"] = "requested_facets_not_retrieved"
                        catalogue.meta["missing_rag_facets"] = sorted(missing_facets)
                        return catalogue

            if (not passages and not compare and len(scopes) == 1 and scopes[0][0] is not None
                    and self._has_safe_indexed_chunks(embedder, scopes[0][0])):
                code, name = scopes[0]
                rewrite_topic = topic if topic else (", ".join(topics) if topics else None)
                for rewritten in self._rewrite_search_queries(retrieval_message, lang, name or code, rewrite_topic, history):
                    ps, evidence_basis = self._gather(embedder, rewritten, code, topic, k=4)
                    if ps:
                        for passage in ps:
                            unique.setdefault(passage.chunk_id, passage)
                        if evidence_basis == "unverified":
                            basis = "unverified"
                if unique:
                    passages = _focus_passages(retrieval_message, list(unique.values())[:10])

            any_docs = False
            if not passages:
                scope_code = named[0][0] if len(named) == 1 else None
                any_docs = has_indexed_chunks(self.db, embedder, scheme_code=scope_code)
        except (SQLAlchemyError, EmbeddingUnavailable) as exc:
            log.exception(
                "Scheme retrieval failed: %s",
                type(exc).__name__,
            )
            self.db.rollback()
            r = self._retrieval_error(lang)
            r.intent = intent
            return r

        if not passages:
            if is_aadhaar_requirement_question(msg):
                return self._aadhaar_requirement_abstention(msg, lang, named, passages)
            catalogue = self._catalogue_answer(msg, lang, named, compare=compare, history=history)
            # An empty catalogue record is not evidence that indexed documents exist.
            # Let the indexed-document check below distinguish no_documents from
            # no_evidence instead of allowing the catalogue's empty-field response
            # to mask that distinction.
            if catalogue is not None and catalogue.status != "no_evidence":
                return catalogue
            if lang == "hi" and not named and not search_query:
                return Reply(tx.t("which_scheme_none", lang), "ambiguous", intent, lang)
            if any_docs:
                return Reply(tx.t("no_evidence", lang), "no_evidence", intent, lang, caveats=[tx.t("standing", lang)])
            scope = named[0][1] if len(named) == 1 else ("these schemes" if lang == "en" else "इन योजनाओं")
            return Reply(tx.t("no_documents", lang, scope=scope), "no_documents", intent, lang, caveats=[tx.t("standing", lang)])

        distinct = {p.scheme_code: p.scheme_name for p in passages}
        if not named and topic and len(distinct) > 1 and not compare:
            opts = "; ".join(list(distinct.values())[:5])
            return Reply(tx.t("which_scheme", lang, options=opts), "ambiguous", intent, lang)
        one = next(iter(distinct)) if len(distinct) == 1 and not compare else (named[0][0] if len(named) == 1 else None)
        r = self._answer_from_passages(
            msg, lang, passages, basis, intent, history,
            topic_message=retrieval_message,
        )
        if r.status == "no_evidence" and (len(named) == 1 or compare):
            catalogue = self._catalogue_answer(msg, lang, named, compare=compare, history=history)
            if catalogue is not None:
                return catalogue
        r.scheme_code = one
        return r

    def _answer_from_passages(
        self, msg: str, lang: str, passages: list[Passage], basis: str, intent: str, history: list,
        *, topic_message: str | None = None,
    ) -> Reply:
        base_caveats = evidence_caveats(passages, lang)

        # Fail closed for multi-facet questions when at least one requested facet has
        # no supporting passage. A small local model can otherwise fill those gaps
        # with plausible but uncited documents, benefits or application instructions.
        # Topic planning uses the sanitized retrieval question, while answer prompts,
        # citations and validation continue to use the untouched original message.
        requested_topics = topics_of(topic_message if topic_message is not None else msg)
        catalogue_supplemented_topics: list[str] = []
        catalogue_unavailable_topics: list[str] = []
        catalogue_unsafe_topics: list[str] = []
        catalogue_lookup_status = "not_attempted"
        if requested_topics:
            covered_topics = {
                topic for topic in requested_topics
                if any(p.field in TOPIC_FIELDS.get(topic, ()) for p in passages)
            }
            missing_topics = [topic for topic in requested_topics if topic not in covered_topics]

            # Retrieval can miss a facet even when the same scheme's stored catalogue
            # record contains it. Supplement only from that exact scheme record; never
            # borrow another scheme's fields or fill gaps from model knowledge.
            if missing_topics:
                scheme_codes = {p.scheme_code for p in passages if p.scheme_code}
                if len(scheme_codes) == 1:
                    scheme_code = next(iter(scheme_codes))
                    db = getattr(self, "db", None)
                    if db is None:
                        catalogue_lookup_status = "unavailable"
                        scheme = None
                    else:
                        try:
                            scheme = db.scalar(select(Scheme).where(Scheme.scheme_code == scheme_code))
                            catalogue_lookup_status = "record_found" if scheme is not None else "record_not_found"
                        except SQLAlchemyError:
                            # A failed optional catalogue lookup must not crash an otherwise
                            # safe evidence-only response. Roll back the failed transaction
                            # before returning to the caller.
                            try:
                                db.rollback()
                            except Exception:
                                pass
                            catalogue_lookup_status = "unavailable"
                            scheme = None
                    if scheme is not None:
                        sources = list(getattr(scheme, "sources", []) or [])
                        source = next(
                            (item for item in sources
                             if getattr(getattr(item, "source_type", None), "value", getattr(item, "source_type", None)) == "myscheme_portal"),
                            sources[0] if sources else None,
                        )
                        source_url = getattr(source, "url", None) if source else None
                        source_status = getattr(getattr(source, "verification_status", None), "value", None) if source else None
                        scheme_status = getattr(getattr(scheme, "review_status", None), "value", None) or "candidate"
                        source_status = source_status or scheme_status
                        catalogue_fields = {
                            "eligibility": "eligibility_text",
                            "benefits": "benefits",
                            "documents": "documents_text",
                            "application": "application_process",
                        }
                        catalogue_labels = {
                            "eligibility": "Eligibility information",
                            "benefits": "Benefits",
                            "documents": "Documents",
                            "application": "Application process",
                        }
                        for topic in missing_topics:
                            field_name = catalogue_fields.get(topic)
                            raw = getattr(scheme, field_name, None) if field_name else None
                            if not isinstance(raw, str) or not raw.strip():
                                catalogue_unavailable_topics.append(topic)
                                continue
                            if guards.looks_like_injection(raw):
                                catalogue_unsafe_topics.append(topic)
                                continue
                            safe = guards.sanitize_output(raw, 850)
                            if not safe:
                                catalogue_unsafe_topics.append(topic)
                                continue
                            collected_at = getattr(source, "retrieved_at", None) if source else None
                            if hasattr(collected_at, "isoformat"):
                                collected_at = collected_at.isoformat()
                            source_type = getattr(getattr(source, "source_type", None), "value", None) if source else None
                            passages.append(Passage(
                                chunk_id=f"catalogue:{scheme.scheme_code}:{field_name}",
                                score=1.0,
                                content=safe,
                                scheme_code=scheme.scheme_code,
                                scheme_name=scheme.name,
                                source_id=str(getattr(source, "id", "")) or None if source else None,
                                source_url=source_url,
                                source_type=source_type,
                                verification_status=source_status,
                                collected_at=collected_at,
                                document_title=f"{scheme.name} — {catalogue_labels[topic]} (catalogue record)",
                                field=field_name,
                                page_start=None,
                                page_end=None,
                                char_start=0,
                                char_end=len(safe),
                            ))
                            catalogue_supplemented_topics.append(topic)
                covered_topics = {
                    topic for topic in requested_topics
                    if any(p.field in TOPIC_FIELDS.get(topic, ()) for p in passages)
                }
                missing_topics = [topic for topic in requested_topics if topic not in covered_topics]

            if missing_topics:
                labels = {
                    "eligibility": "Eligibility" if lang != "hi" else "पात्रता",
                    "benefits": "Benefits" if lang != "hi" else "लाभ",
                    "documents": "Documents" if lang != "hi" else "आवश्यक दस्तावेज़",
                    "application": "Application process" if lang != "hi" else "आवेदन प्रक्रिया",
                }
                topic_fields = {topic: set(TOPIC_FIELDS.get(topic, ())) for topic in requested_topics}
                sections: list[str] = []
                used_passages: list[Passage] = []
                for topic in requested_topics:
                    matching = [p for p in passages if p.field in topic_fields[topic]]
                    if not matching:
                        continue
                    sections.append(f"**{labels.get(topic, topic)}**\n" + "\n\n".join(p.content.strip() for p in matching))
                    used_passages.extend(matching)
                missing_labels = [labels.get(topic, topic) for topic in missing_topics]
                unavailable_labels = [labels.get(topic, topic) for topic in catalogue_unavailable_topics if topic in missing_topics]
                unsafe_labels = [labels.get(topic, topic) for topic in catalogue_unsafe_topics if topic in missing_topics]
                if lang == "hi":
                    if catalogue_lookup_status == "unavailable":
                        reason = "संबंधित योजना के कैटलॉग रिकॉर्ड की जाँच नहीं हो सकी।"
                    elif catalogue_lookup_status == "record_not_found":
                        reason = "इस योजना का कैटलॉग रिकॉर्ड नहीं मिला।"
                    elif unavailable_labels:
                        reason = "कैटलॉग रिकॉर्ड में ये अनुभाग उपलब्ध नहीं हैं: " + ", ".join(unavailable_labels) + "।"
                    elif unsafe_labels:
                        reason = "सुरक्षा जाँच में विफल होने के कारण ये अनुभाग शामिल नहीं किए गए: " + ", ".join(unsafe_labels) + "।"
                    else:
                        reason = "प्राप्त साक्ष्य में इन अनुभागों की जानकारी नहीं मिली।"
                    missing_text = reason + " अनुरोधित अनुपलब्ध अनुभाग: " + ", ".join(missing_labels) + "। इसलिए मैं इन विवरणों का अनुमान नहीं लगाऊँगा।"
                    intro = "उपलब्ध रिकॉर्ड में मिली जानकारी:"
                else:
                    details = []
                    if catalogue_lookup_status == "unavailable":
                        details.append("A same-scheme catalogue lookup could not be performed.")
                    elif catalogue_lookup_status == "record_not_found":
                        details.append("No same-scheme catalogue record was found.")
                    elif unavailable_labels:
                        details.append("The stored catalogue record does not contain: " + ", ".join(unavailable_labels) + ".")
                    elif unsafe_labels:
                        details.append("A stored field was omitted because it did not pass the evidence safety check: " + ", ".join(unsafe_labels) + ".")
                    else:
                        details.append("The retrieved evidence does not contain these requested sections.")
                    details.append("Missing requested sections: " + ", ".join(missing_labels) + ".")
                    missing_text = " ".join(details) + " I cannot confirm those details, so I will not guess."
                    intro = (
                        "Information present in the retrieved records:"
                        if catalogue_lookup_status == "unavailable"
                        else "Information present in the retrieved records and same-scheme catalogue fields:"
                    )
                selected = list(dict.fromkeys(p.chunk_id for p in used_passages))
                selected_passages = [p for p in used_passages if p.chunk_id in selected]
                citations = [p.to_citation(i, query=msg) for i, p in enumerate(selected_passages, 1)]
                unverified = any(not p.verified for p in selected_passages)
                text = "\n\n".join([intro, *sections, missing_text])
                return Reply(
                    text, "answered_unverified" if unverified else "answered", intent, lang,
                    citations=citations, caveats=evidence_caveats(selected_passages, lang),
                    verification="unverified" if unverified else "verified",
                    meta={"answer_mode": "partial_evidence_extract",
                          "missing_requested_facets": missing_topics,
                          "catalogue_supplemented_facets": catalogue_supplemented_topics,
                          "catalogue_unavailable_facets": catalogue_unavailable_topics,
                          "catalogue_unsafe_facets": catalogue_unsafe_topics,
                          "llm_skipped_reason": "requested_facets_missing"},
                )

            # Every requested facet is represented (including any safe, same-scheme
            # catalogue supplement). Restrict the model context to those facets, then
            # allow the grounded answer pipeline to produce a natural-language response.
            # Missing facets have already returned through the deterministic disclosure
            # path above, so this does not weaken the fail-closed behavior.
            selected_passages: list[Passage] = []
            for topic in requested_topics:
                matching = [
                    passage for passage in passages
                    if passage.field in set(TOPIC_FIELDS.get(topic, ()))
                ]
                selected_passages.extend(matching)

            unique_passages: list[Passage] = []
            seen_chunks: set[str] = set()
            for passage in selected_passages:
                if passage.chunk_id not in seen_chunks:
                    unique_passages.append(passage)
                    seen_chunks.add(passage.chunk_id)

            if unique_passages:
                passages = unique_passages
            
            # If every requested facet is covered, provide a deterministic,
            # source-section-based answer. This avoids unnecessary LLM calls
            # and works even when ChatService was constructed without its
            # optional model configuration.
            if len(requested_topics) > 1 and unique_passages:
                labels = {
                    "eligibility": "Eligibility",
                    "benefits": "Benefits",
                    "documents": "Documents",
                    "application": "Application process",
                }

                sections = []
                selected = []
                seen = set()

                for topic in requested_topics:
                    fields = set(TOPIC_FIELDS.get(topic, ()))
                    entries = []

                    for passage in unique_passages:
                        if passage.field not in fields:
                            continue
                        if passage.chunk_id in seen:
                            continue

                        seen.add(passage.chunk_id)
                        selected.append(passage)
                        entries.append(
                            f"{passage.content.strip()} [{len(selected)}]"
                        )

                    if entries:
                        sections.append(
                            f"**{labels.get(topic, topic)}**\n"
                            + "\n\n".join(entries)
                        )

                if sections and selected:
                    citations = [
                        passage.to_citation(i, query=msg)
                        for i, passage in enumerate(selected, 1)
                    ]
                    unverified = any(
                        not passage.verified for passage in selected
                    )

                    return Reply(
                        "\n\n".join([
                            "Here is the information present in the retrieved records:",
                            *sections,
                        ]),
                        "answered_unverified" if unverified else "answered",
                        intent,
                        lang,
                        citations=citations,
                        caveats=evidence_caveats(selected, lang),
                        verification="unverified" if unverified else "verified",
                        meta={
                            "answer_mode": "facet_evidence_extract",
                            "llm_skipped_reason": "all_requested_facets_covered",
                            "catalogue_supplemented_facets": catalogue_supplemented_topics,
                        },
                    )


        def extractive_fallback() -> Reply | None:
            answer, used_indexes = _focused_evidence_answer(msg, used_passages)
            if not answer or not used_indexes:
                return None
            selected = [used_passages[i] for i in used_indexes]
            citations = [p.to_citation(i, query=msg) for i, p in enumerate(selected, 1)]
            unverified = any(not p.verified for p in selected)
            return Reply(
                answer, "answered_unverified" if unverified else "answered", intent, lang,
                citations=citations, caveats=evidence_caveats(selected, lang),
                verification="unverified" if unverified else "verified",
                meta={"answer_mode": "extractive_fallback", "answer_guard_rejected": True},
            )

        def evidence_only(text_key: str, error: dict | None, degraded: dict | None, status: str) -> Reply:
            cites = [p.to_citation(i, query=msg) for i, p in enumerate(passages, 1)]
            return Reply(tx.t(text_key, lang), status, intent, lang, citations=cites, caveats=base_caveats,
                         error=error, degraded=degraded,
                         verification="verified" if all(p.verified for p in passages) else "unverified",
                         meta={"answer_mode": "evidence_only"})

        system = prompts.system_prompt(prompts.RAG_SYSTEM, lang)
        question_block = prompts.context_block([(r, t) for r, t, _ in history]) + prompts.user_block(msg)
        budget = prompts.evidence_budget(self.s.llm_context_tokens, self.s.llm_max_output_tokens, system + question_block)
        block, used, excluded = prompts.evidence_block(passages, max_tokens=budget)
        if excluded:
            log.warning("chat.evidence_excluded_prompt_injection count=%s", len(excluded))
        if not used:
            return Reply(tx.t("no_evidence", lang), "no_evidence", intent, lang, caveats=base_caveats, meta={"excluded_passages": len(excluded)})
        used_passages = [passages[i] for i in used]

        def structured_evidence_fallback() -> Reply | None:
            """Format complete, already-retrieved facets without asking the model to paraphrase."""
            if not requested_topics:
                return None

            labels = {
                "eligibility": "Eligibility" if lang != "hi" else "पात्रता",
                "benefits": "Benefits" if lang != "hi" else "लाभ",
                "documents": "Documents" if lang != "hi" else "आवश्यक दस्तावेज़",
                "application": "Application process" if lang != "hi" else "आवेदन प्रक्रिया",
            }
            selected: list[Passage] = []
            sections: list[str] = []
            seen: set[str] = set()
            for topic in requested_topics:
                matching = [p for p in used_passages if p.field in set(TOPIC_FIELDS.get(topic, ()))]
                if not matching:
                    # This fallback is only safe when every requested facet survived
                    # retrieval, evidence filtering and prompt-budget selection.
                    return None
                entries: list[str] = []
                for passage in matching:
                    if passage.chunk_id in seen:
                        continue
                    seen.add(passage.chunk_id)
                    selected.append(passage)
                    citation_number = len(selected)
                    entries.append(f"{passage.content.strip()} [{citation_number}]")
                if entries:
                    sections.append(f"**{labels.get(topic, topic)}**\\n" + "\\n\\n".join(entries))

            if not selected:
                return None
            citations = [p.to_citation(i, query=msg) for i, p in enumerate(selected, 1)]
            unverified = any(not p.verified for p in selected)
            if lang == "hi":
                intro = "उपलब्ध रिकॉर्ड में मिली जानकारी (स्रोत की स्थिति उद्धरणों में दिखाई गई है):"
            else:
                intro = "Here is the information present in the retrieved records. I have kept the source wording intact rather than expanding or interpreting it:"
            return Reply(
                "\\n\\n".join([intro, *sections]),
                "answered_unverified" if unverified else "answered",
                intent,
                lang,
                citations=citations,
                caveats=evidence_caveats(selected, lang),
                verification="unverified" if unverified else "verified",
                meta={
                        "answer_mode": "facet_evidence_extract",
                        "llm_skipped_reason": "all_requested_facets_covered",
                        "catalogue_supplemented_facets": catalogue_supplemented_topics,
                    },
            )

        user = f"{block}{question_block}"
        try:
            parsed = self._validated_answer(system, user, msg, lang, used_passages)
        except LLMUnavailable as e:
            err = self._provider_error(e, lang)
            if self._config_problem(e):
                r = evidence_only("evidence_only", None, {"code": err["code"], "message": err["message"]}, "evidence_only")
                r.text = f"{err['message']} {r.text}"
                return r
            return evidence_only("llm_unavailable", err, None, "provider_unavailable")
        except (LLMInvalidOutput, ValidationError, ValueError) as e:
            log.info(
                "chat.model_answer_rejected reason=%s",
                type(e).__name__ if not isinstance(e, ValueError) else str(e)[:120],
            )
            return evidence_only(
                "invalid_model",
                {
                    "code": "INVALID_MODEL_RESPONSE",
                    "layer": "provider",
                    "retryable": True,
                    "message": tx.t("invalid_model", lang),
                },
                None,
                "invalid_model_response",
            )
        if not parsed.answerable:
            return Reply(
                tx.t("no_evidence", lang),
                "no_evidence",
                intent,
                lang,
                caveats=base_caveats,
            )
        cited = sorted(set(parsed.cited))
        cites = [used_passages[n - 1].to_citation(n, query=msg) for n in cited]
        text = parsed.answer
        if not reply_language_ok(text, lang):
            text = f"{tx.t('language_mismatch', lang)}\n{text}"
        cited_passages = [used_passages[n - 1] for n in cited]
        unverified = any(not p.verified for p in cited_passages)
        caveats = evidence_caveats(cited_passages, lang)
        return Reply(text, "answered_unverified" if unverified else "answered", intent, lang, citations=cites, caveats=caveats,
                     verification="unverified" if unverified else "verified", meta={"answer_mode": "llm_grounded"})

    def _validated_answer(self, system: str, user: str, msg: str, lang: str, passages: list[Passage]) -> _LLMAnswer:
        """Generate and validate. A wrong-language answer is retried once; every other validation failure raises ValueError."""
        attempt_user = user
        for attempt in (1, 2):
            parsed = _LLMAnswer.model_validate(self._json(system, attempt_user, prompts.ANSWER_SCHEMA))
            if not parsed.answerable:
                return parsed
            cited = sorted(set(parsed.cited))
            if not cited or any(n < 1 or n > len(passages) for n in cited):
                raise ValueError("answer cites no valid passage")
            parsed.answer = guards.sanitize_output(parsed.answer, 1800)
            if not parsed.answer:
                raise ValueError("empty answer")
            
            cited_evidence = [
                passages[n - 1].content
                for n in cited
            ]

            support = " ".join(cited_evidence)

            if not guards.has_sentence_level_evidence_support(
                parsed.answer,
                cited_evidence,
            ):
                raise ValueError(
                    "one or more answer sentences lack support in an individual cited passage"
                )

            if guards.requirement_claim_conflicts(parsed.answer, support):
                raise ValueError("answer contains a requirement claim that contradicts cited evidence")
            if guards.omits_material_exception(parsed.answer, support, msg):
                raise ValueError("answer omits a material accident exception from the cited waiting-period rule")
            if guards.contradicts_material_exception(parsed.answer, support, msg):
                raise ValueError("answer incorrectly says accidental death is excluded by the cited waiting-period rule")
            unsupported_expansions = guards.unsupported_acronym_expansions(parsed.answer, support)
            if unsupported_expansions:
                raise ValueError(f"answer expands acronyms not defined in cited evidence: {unsupported_expansions}")
            bad = guards.ungrounded_numbers(parsed.answer, support, msg)
            if bad:
                raise ValueError(f"figures not in cited passages: {sorted(bad)}")
            if guards.conditioned_amount_mismatch(parsed.answer, support):
                raise ValueError("answer combines amounts assigned to different age bands in the cited evidence")
            allowed = {p.source_url for p in passages if p.source_url}
            if guards.unknown_urls(parsed.answer, allowed):
                raise ValueError("answer contains a web address that was not retrieved")
            if guards.looks_like_injection(parsed.answer):
                raise ValueError("answer repeats instruction-like text")
            if guards.personal_verdict(parsed.answer):
                raise ValueError("answer makes a personal eligibility determination")
            if reply_language_ok(parsed.answer, lang) or attempt == 2:
                return parsed
            attempt_user = f"{user}\nIMPORTANT: write the answer in {language_name(lang)} only."
        raise ValueError("unreachable")

    # ------------------------------------------------------------------------------------------ saved citizen profile
    @staticmethod
    def _profile_value(attribute: str, value: Any, lang: str) -> str:
        """Display only values returned by the authenticated profile tool; never infer omitted fields."""
        if isinstance(value, bool):
            return tx.value_text("yes" if value else "no", lang)
        if attribute == "annual_household_income" and isinstance(value, (int, float)):
            amount = f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
            return f"₹{amount} " + ("प्रति वर्ष" if lang == "hi" else "per year")
        if isinstance(value, (int, float)):
            unit = ATTRIBUTES.get(attribute, {}).get("unit")
            if unit == "years":
                return f"{value:g} " + ("वर्ष" if lang == "hi" else "years")
            if unit == "%":
                return f"{value:g}%"
            if unit == "persons":
                return f"{value:g}" + (" व्यक्ति" if lang == "hi" else " persons")
            return f"{value:g}"
        if isinstance(value, list):
            return ", ".join(str(item).replace("_", " ") for item in value) if value else ("कोई नहीं" if lang == "hi" else "None")
        if isinstance(value, str):
            if attribute in {"gender", "residence_type", "social_category", "marital_status", "education_level", "employment_status"}:
                return value.replace("_", " ").upper() if attribute == "social_category" else value.replace("_", " ").title()
            return value
        return str(value)

    def _profile_summary(self, lang: str) -> Reply:
        """Read the current citizen state through the existing least-privilege profile tool."""
        intent = Intent.PROFILE_SUMMARY.value
        try:
            profile = dispatch(self.tools, "get_citizen_profile", {})
        except ToolError as exc:
            key = "no_state" if exc.code == "NO_STATE" else "no_profile"
            return Reply(tx.t(key, lang), key, intent, lang)

        attributes = profile.get("attributes") or {}
        lines: list[str] = []
        for attribute, definition in ATTRIBUTES.items():
            if attribute not in attributes:
                continue
            value = attributes[attribute]
            if value is None or value == "":
                continue
            if attribute == "is_student" and lang == "en":
                label = "student status"
                display = "Yes" if value is True else "No" if value is False else self._profile_value(attribute, value, lang)
            else:
                label = tx.attr_label(attribute, definition["label"], lang)
                display = self._profile_value(attribute, value, lang)
            lines.append(f"- {label}: {display}")

        version = profile.get("state_version", "?")
        if not lines:
            body = tx.t("profile_summary_empty", lang, version=version)
        else:
            body = "\n".join([
                tx.t("profile_summary_intro", lang, version=version),
                *lines,
                tx.t("profile_summary_note", lang),
            ])
        return Reply(body, "profile_summary", intent, lang, verification="none",
                     meta={"profile_state_version": version, "profile_fields_shown": len(lines)})

    # ------------------------------------------------------------------------------------------ eligibility
    def _eligibility(self, msg: str, lang: str, answers: dict, named: list[tuple[str, str]]) -> Reply:
        intent = Intent.ELIGIBILITY_CHECK.value
        try:
            res = dispatch(self.tools, "request_eligibility_assessment", {"answers": answers})
        except ToolError as e:
            if e.status == 422:
                raise ChatError(422, "INVALID_ANSWERS", e.message, e.detail) from e
            key = {"NO_PROFILE": "no_profile", "NO_STATE": "no_state"}.get(e.code)
            if key is None:
                raise ChatError(e.status, e.code, e.message) from e
            return Reply(tx.t(key, lang), key, intent, lang)
        results = res["results"]
        counts = {s: sum(1 for r in results if r["status"] == s) for s in ("ELIGIBLE", "NOT_ELIGIBLE", "UNKNOWN")}
        rank = {"ELIGIBLE": 0, "UNKNOWN": 1, "NOT_ELIGIBLE": 2}
        wanted = {c for c, _ in named}
        relevant = [r for r in results if r["scheme_code"] in wanted] if wanted else sorted(results, key=lambda r: rank[r["status"]])[:6]
        if wanted and not relevant:
            names = ", ".join(name for _code, name in named)
            return Reply(
                tx.t("elig_named_no_rule", lang, scheme=names),
                "eligibility", intent, lang,
                caveats=[tx.t("profile_note", lang), tx.t("disclaimer", lang)],
                verification="none",
                meta={"assessment_state_version": res.get("state_version"), "named_schemes_without_approved_rule": wanted},
            )
        relevant = relevant or sorted(results, key=lambda r: rank[r["status"]])[:6]
        subjects = [guards.Subject(guards.display_name(r["scheme_name"]), r["status"]) for r in relevant]
        labels = [tx.attr_label(q["attribute"], q["label"], lang) for q in res["questions"]]
        template = self._elig_template(res, relevant, counts, labels, lang)
        r = Reply(template, "eligibility", intent, lang, eligibility=res, questions=res["questions"], disclaimer=tx.t("disclaimer", lang),
                  caveats=[tx.t("profile_note", lang)] + res.get("caveats", []), verification="none",
                  meta={"subjects": [s.__dict__ for s in subjects]})
        if len(wanted) == 1:
            r.scheme_code = next(iter(wanted))
        if not results:
            r.text = tx.t("elig_none", lang)
            return r
        facts = self._elig_facts(relevant, labels)
        calls_before = self._usage["calls"]
        r.text, r.degraded = self._explain_with_llm(prompts.ELIGIBILITY_SYSTEM, facts, msg, lang, subjects, template)
        r.meta["answer_mode"] = "rule_engine_llm_explained" if self._usage["calls"] > calls_before and r.degraded is None else "rule_engine_template"
        return r

    def _elig_template(self, res: dict, relevant: list[dict], counts: dict, labels: list[str], lang: str) -> str:
        lines = [tx.t("elig_intro", lang, v=res["state_version"], e=counts["ELIGIBLE"], n=counts["NOT_ELIGIBLE"], u=counts["UNKNOWN"])]
        lines += [f"- {r['scheme_name']}: {tx.status_label(r['status'], lang)}" for r in relevant]
        if labels:
            lines.append(tx.t("elig_missing", lang, labels=", ".join(labels)))
        return "\n".join(lines)

    @staticmethod
    def _elig_facts(relevant: list[dict], labels: list[str]) -> str:
        lines = []
        for r in relevant:
            failed = [c.get("description") or c["attribute"] for c in r["conditions"] if c["outcome"] == "FAILED"][:3]
            missing = [c["attribute"].replace("_", " ") for c in r["conditions"] if c.get("reason_code") == "MISSING_VALUE"][:3]
            meaning = {"ELIGIBLE": "all rule conditions are met", "NOT_ELIGIBLE": "a rule condition is not met",
                       "UNKNOWN": "cannot be determined"}[r["status"]]
            lines.append(f"- {guards.display_name(r['scheme_name'])}: status={r['status']} ({meaning})" + (f"; failed: {'; '.join(failed)}" if failed else "")
                         + (f"; missing information: {', '.join(missing)}" if missing else ""))
        if labels:
            lines.append(f"Information still needed overall: {', '.join(labels)}")
        return "\n".join(lines)

    def _explain_with_llm(self, system_tpl: str, facts: str, msg: str, lang: str, subjects: list[guards.Subject], template: str) -> tuple[str, dict | None]:
        """LLM wording of deterministic facts. Any failure or contradiction -> the deterministic template (never an error)."""
        system = prompts.system_prompt(system_tpl, lang)
        user = f"<facts>\n{guards.neutralize(facts, 2500)}\n</facts>\n{prompts.user_block(msg)}"
        try:
            out = guards.sanitize_output(self._text(system, user))
        except LLMUnavailable as e:
            err = self._provider_error(e, lang)
            return template, {"code": err["code"], "message": err["message"], "retryable": err["retryable"]}
        except LLMInvalidOutput:
            return template, {"code": "INVALID_MODEL_RESPONSE", "message": "The explanation could not be generated; a standard summary is shown."}
        out, _ = guards.strip_unknown_urls(out, set())
        problems = []
        if not out:
            problems.append("empty")
        if guards.ungrounded_numbers(out, facts, msg):
            problems.append("numbers")
        problems += guards.check_verdicts(out, subjects)
        if not reply_language_ok(out, lang):
            problems.append("language")
        if problems:
            log.info("chat.explanation_rejected reasons=%s", sorted({p.split(":")[0] for p in problems}))
            return template, {"code": "EXPLANATION_REJECTED", "message": "The model's explanation did not match the rule engine result, so a standard summary is shown."}
        return out, None

    # ------------------------------------------------------------------------------------------ temporal
    def _report_change(self, msg: str, lang: str) -> Reply:
        try:
            view = dispatch(self.tools, "prepare_change_proposal", {"text": msg})
        except ToolError as e:
            if e.code in ("NO_PROFILE",):
                return Reply(tx.t("no_profile", lang), "no_profile", Intent.REPORT_CHANGE.value, lang)
            raise ChatError(e.status, e.code, e.message) from e
        return self._run_reply(view, lang)

    def _clarify_pending(self, run: AgentRun, msg: str, lang: str) -> Reply:
        view = wf.start_intake(wf.Deps(db=self.db, user_id=self.user.id, llm=self.llm, embedder=None), run.citizen_id, mode=run.mode or "natural_language",
                               run_id=run.id, addendum=msg)
        self._note_workflow_llm(view)
        return self._run_reply(view, lang)

    def _note_workflow_llm(self, view: dict) -> None:
        llm = view.get("llm") or {}
        if llm.get("used"):
            self._usage["calls"] += int(llm.get("attempts") or 1)

    def _proposal_lines(self, view: dict, lang: str) -> list[str]:
        out = []
        for s in (view.get("proposal") or {}).get("summary", []):
            out.append(f"- {tx.attr_label(s['attribute'], s['label'], lang)}: {tx.value_text(s['old_display'], lang)} → {tx.value_text(s['new_display'], lang)}")
        return out

    def _run_reply(self, view: dict, lang: str) -> Reply:
        intent, status = Intent.REPORT_CHANGE.value, view["status"]
        self._note_workflow_llm(view)
        run_id = uuid.UUID(view["run_id"])
        if status == "interpretation_unavailable":
            reason = ((view.get("errors") or [{}])[0]).get("reason", "CONNECTION")
            e = LLMUnavailable(reason, "")
            err = self._provider_error(e, lang)
            return Reply(f"{err['message']}\n{tx.t('structured_fallback', lang)}", "provider_unavailable", intent, lang, error=err, run=view,
                         fallback="structured_form")
        if status == "awaiting_confirmation":
            when = (view.get("proposal") or {}).get("effective_at")
            head = tx.t("proposal_intro", lang, when=tx.t("proposal_when", lang, date=when[:10]) if when else "")
            return Reply("\n".join([head, *self._proposal_lines(view, lang)]), "proposal", intent, lang, run=view, pending_run_id=run_id,
                         disclaimer=tx.t("disclaimer", lang))
        if status == "awaiting_clarification":
            qs = [tx.localise_clarification(c["code"], c["question"], lang) for c in view.get("clarifications", [])]
            return Reply("\n".join([tx.t("clarify_intro", lang), *[f"- {q}" for q in qs]]), "needs_clarification", intent, lang, run=view, pending_run_id=run_id)
        if status in ("invalid", "failed"):
            issues = [i["message"] for i in (view.get("validation") or {}).get("issues", [])] or [e["message"] for e in view.get("errors", [])]
            return Reply("\n".join([tx.t("invalid_change", lang), *[f"- {m}" for m in issues[:5]]]), "invalid_change", intent, lang, run=view, clear_pending=True)
        return Reply(tx.t("ambiguous", lang), "ambiguous", intent, lang, run=view)

    def _authorized_run(self, run_id: uuid.UUID) -> AgentRun:
        try:
            citizen = self.tools.require_citizen() if self.user.role is Role.CITIZEN else None
        except ToolError:
            citizen = None
        run = self.db.get(AgentRun, run_id)
        if run is None or citizen is None or run.citizen_id != citizen.id:
            raise ChatError(404, "RUN_NOT_FOUND", "Change request not found")
        return run

    def confirm_change(self, run_id: uuid.UUID, conversation_id: uuid.UUID | None, lang: str = "en") -> dict:
        """The citizen's explicit confirmation. The existing workflow commits the event, re-evaluates affected schemes and
        records transitions; the LLM only words the actual before/after result."""
        run = self._authorized_run(run_id)
        conv = self._load_conversation(conversation_id) if (conversation_id and self.s.llm_enable_history) else None
        try:
            view = wf.confirm_run(wf.Deps(db=self.db, user_id=self.user.id, llm=None, embedder=None), run.id, run.citizen_id)
        except states.StateConflictError as e:
            raise ChatError(409, e.code, e.message) from e
        intent = Intent.REPORT_CHANGE.value
        if view["status"] != "succeeded":
            errs = [e["message"] for e in view.get("errors", [])] or ["unknown error"]
            r = Reply("\n".join([tx.t("change_failed", lang), *[f"- {m}" for m in errs[:3]]]), "change_failed", intent, lang, run=view, clear_pending=True)
        else:
            r = self._transition_reply(view, lang)
            r.clear_pending = True
        out = self._finalise(r)
        out["history_enabled"] = self.s.llm_enable_history
        out["conversation_id"], out["message_id"] = (str(conv.id) if conv else None), None
        if conv is not None:
            out["message_id"] = str(self._persist(conv, "(confirmed the proposed change)", r, out))
        return out

    def reject_change(self, run_id: uuid.UUID, conversation_id: uuid.UUID | None, lang: str = "en") -> dict:
        run = self._authorized_run(run_id)
        conv = self._load_conversation(conversation_id) if (conversation_id and self.s.llm_enable_history) else None
        try:
            view = wf.reject_run(wf.Deps(db=self.db, user_id=self.user.id, llm=None, embedder=None), run.id, run.citizen_id)
        except states.StateConflictError as e:
            raise ChatError(409, e.code, e.message) from e
        r = Reply(tx.t("rejected", lang), "rejected_change", Intent.REPORT_CHANGE.value, lang, run=view, clear_pending=True)
        out = self._finalise(r)
        out["history_enabled"] = self.s.llm_enable_history
        out["conversation_id"], out["message_id"] = (str(conv.id) if conv else None), None
        if conv is not None:
            out["message_id"] = str(self._persist(conv, "(cancelled the proposed change)", r, out))
        return out

    def _transition_reply(self, view: dict, lang: str) -> Reply:
        res = view.get("result") or {}
        evals = res.get("evaluations") or []
        trans = {t["scheme_code"]: t for t in res.get("transitions", [])}
        names = {c: n for c, n in self.db.execute(select(Scheme.scheme_code, Scheme.name).where(Scheme.scheme_code.in_([e["scheme_code"] for e in evals] or [""])))}
        st = res.get("states") or {}
        lines = [tx.t("change_recorded", lang, prev=st.get("previous_version"), cur=st.get("current_version"))]
        subjects, fact_lines, changed_n = [], [], 0
        for e in evals:
            name = guards.display_name(names.get(e["scheme_code"], e["scheme_code"]))
            subjects.append(guards.Subject(name, e["t2_status"], e["t1_status"]))
            if e["t1_status"] != e["t2_status"]:
                changed_n += 1
                lines.append(f"- {tx.t('transition_line', lang, scheme=name, frm=tx.status_label(e['t1_status'], lang), to=tx.status_label(e['t2_status'], lang))}")
                fact_lines.append(f"- {name}: before={e['t1_status']}; now={e['t2_status']}")
        if not evals:
            lines.append(tx.t("no_affected", lang))
        unchanged = len(evals) - changed_n
        if evals and unchanged:
            lines.append((f"{unchanged} other scheme(s) were re-checked and their status did not change." if lang == "en"
                          else f"{unchanged} अन्य योजना(ओं) की दोबारा जाँच हुई और उनकी स्थिति नहीं बदली।"))
        template = "\n".join(lines)
        reply = Reply(template, "change_recorded", Intent.REPORT_CHANGE.value, lang, run=view, disclaimer=tx.t("disclaimer", lang),
                      meta={"subjects": [s.__dict__ for s in subjects]})
        if evals:
            changes = [f"- changed detail: {s['label']}: {s['old_display']} to {s['new_display']}" for s in (view.get("proposal") or {}).get("summary", [])]
            facts = "\n".join(changes + (fact_lines or ["- no scheme changed status"]))
            reply.text, reply.degraded = self._explain_with_llm(prompts.TRANSITION_SYSTEM, facts, "Explain what changed.", lang, subjects, template)
        return reply

    # ------------------------------------------------------------------------------------------ other deterministic flows
    def _history(self, lang: str) -> Reply:
        try:
            res = dispatch(self.tools, "get_assessment_history", {"limit": 5})
        except ToolError:
            return Reply(tx.t("no_profile", lang), "no_profile", Intent.HISTORY.value, lang)
        rows = res["transitions"]
        if not rows:
            return Reply(tx.t("history_none", lang), "history", Intent.HISTORY.value, lang)
        lines = [tx.t("history_intro", lang)] + [
            f"- {r['scheme_name']}: {tx.status_label(r['from'], lang) if r['from'] else '—'} → {tx.status_label(r['to'], lang)} ({r['detected_at'][:10]})" for r in rows]
        return Reply("\n".join(lines), "history", Intent.HISTORY.value, lang, disclaimer=tx.t("disclaimer", lang))

    def _missing(self, lang: str) -> Reply:
        try:
            res = dispatch(self.tools, "identify_missing_attributes", {})
        except ToolError as e:
            key = "no_state" if e.code == "NO_STATE" else "no_profile"
            return Reply(tx.t(key, lang), key, Intent.MISSING_INFO.value, lang)
        qs = res["missing"]
        if not qs:
            return Reply(tx.t("missing_none", lang), "missing_info", Intent.MISSING_INFO.value, lang)
        labels = ", ".join(tx.attr_label(q["attribute"], q["label"], lang) for q in qs)
        return Reply(tx.t("elig_missing", lang, labels=labels), "missing_info", Intent.MISSING_INFO.value, lang, questions=qs)

    def _explain_previous(self, msg: str, lang: str, history: list) -> Reply:
        intent = Intent.EXPLAIN_PREVIOUS.value
        prev = next(((t, m) for role, t, m in reversed(history) if role == "assistant"), None)
        if prev is None:
            return Reply(tx.t("explain_none", lang), "needs_clarification", intent, lang)
        prev_text, prev_meta = prev
        system = prompts.system_prompt(prompts.REWRITE_SYSTEM, lang)
        simpler = " Make it as simple as possible." if wants_simpler(msg) else ""
        user = f"<previous_answer>\n{guards.neutralize(prev_text, 1500)}\n</previous_answer>\n{prompts.user_block(msg + simpler)}"
        try:
            out = guards.sanitize_output(self._text(system, user))
        except LLMUnavailable as e:
            err = self._provider_error(e, lang)
            return Reply(err["message"], "provider_unavailable", intent, lang, error=err)
        except LLMInvalidOutput:
            return self._rewrite_invalid(lang, intent)
        allowed = {c.get("source_url") for c in prev_meta.get("citations", []) if c.get("source_url")}
        subjects = [guards.Subject(**s) for s in prev_meta.get("subjects", [])]
        problems = (guards.ungrounded_numbers(out, prev_text) or guards.unknown_urls(out, allowed) or not out
                    or guards.check_verdicts(out, subjects) or guards.looks_like_injection(out))
        if problems:
            return self._rewrite_invalid(lang, intent)
        if not reply_language_ok(out, lang):
            out = f"{tx.t('language_mismatch', lang)}\n{out}"
        cites = [c for c in prev_meta.get("citations", [])]
        return Reply(out, "answered", intent, lang, citations=cites, caveats=[tx.t("standing", lang)] if cites else [],
                     verification="none", meta={"subjects": prev_meta.get("subjects", [])})

    @staticmethod
    def _rewrite_invalid(lang: str, intent: str) -> Reply:
        err = {"code": "INVALID_MODEL_RESPONSE", "layer": "provider", "retryable": True, "message": tx.t("invalid_model", lang)}
        return Reply(err["message"], "invalid_model_response", intent, lang, error=err)


def list_conversations(db: Session, user: User, limit: int = 30) -> list[dict]:
    rows = db.scalars(select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).limit(limit))
    return [{"id": str(c.id), "title": c.title, "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()} for c in rows]


def get_conversation(db: Session, user: User, cid: uuid.UUID) -> dict:
    c = db.get(Conversation, cid)
    if c is None or c.user_id != user.id:
        raise ChatError(404, "CONVERSATION_NOT_FOUND", "Conversation not found")
    msgs = db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == c.id).order_by(ConversationMessage.seq))
    return {"id": str(c.id), "title": c.title, "preferred_language": c.preferred_language,
            "messages": [{"id": str(m.id), "role": m.role, "text": m.content, "language": m.language, "intent": m.intent, "status": m.status,
                          "citations": (m.meta or {}).get("citations", []), "created_at": m.created_at.isoformat()} for m in msgs]}


def delete_conversation(db: Session, user: User, cid: uuid.UUID) -> None:
    c = db.get(Conversation, cid)
    if c is None or c.user_id != user.id:
        raise ChatError(404, "CONVERSATION_NOT_FOUND", "Conversation not found")
    db.delete(c)
    db.commit()
