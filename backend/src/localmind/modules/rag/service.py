"""RAG orchestration for one chat turn: retrieval, context, generation, citations, storage.

`prepare` does everything that can be rejected with an HTTP error (unknown conversation,
duplicate message, oversized question) and stores the user message; `stream` then yields
events while it retrieves, generates and validates, and always leaves the assistant message
in a final state (complete, stopped or failed), even when the client disconnects.

Retrieval and generation stay independent: retrieval is the Phase 4 `RetrievalService`,
generation the chat provider. Retrieved text reaches the model only as delimited, sanitized
data (context.py) under trusted instructions (prompt.py).
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from typing import Any

from localmind.core.errors import AppError, provider_error_to_app_error
from localmind.db import Database
from localmind.modules.assistant.models import (
    Assistant,
    AssistantConfiguration,
    BusinessProfile,
    KnowledgeSettings,
)
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.chat.prompt import (
    PromptBuilder,
    PromptSection,
    estimate_tokens,
    prompt_language,
)
from localmind.modules.chat.service import ChatService
from localmind.modules.conversations.models import ChatMessageRecord, MessageStatus
from localmind.modules.conversations.repository import ConversationRepository
from localmind.modules.knowledge.retrieval import RetrievalResult, RetrievalService
from localmind.modules.rag.budget import plan_budget
from localmind.modules.rag.citations import (
    ValidationStatus,
    citation_records,
    is_unsupported,
    process_citations,
    strip_citations,
    validate,
)
from localmind.modules.rag.context import Source, select_sources, serialize_context
from localmind.modules.rag.prompt import (
    insufficient_knowledge_message,
    knowledge_section,
    user_turn,
)
from localmind.modules.rag.query import retrieval_query
from localmind.providers.base import (
    ChatMessage,
    ChatResult,
    ChatStream,
    ProviderError,
    ProviderResponseError,
)

logger = logging.getLogger(__name__)

# Retrieval candidates fetched for evidence selection, relative to the sources wanted.
CANDIDATE_FACTOR = 2
MIN_CANDIDATES = 10
# Answers regenerated once in strict mode when they cite nothing.
MAX_VALIDATION_RETRIES = 1


@dataclass(frozen=True, slots=True)
class RAGEvent:
    """One server-sent event: `name` and its JSON `data`."""

    name: str
    data: dict[str, Any]


@dataclass
class PreparedTurn:
    conversation_id: str
    user_message: ChatMessageRecord
    reply_id: str
    model: str
    profile: BusinessProfile
    assistant: AssistantConfiguration
    knowledge: KnowledgeSettings
    history: list[ChatMessage]
    previous_questions: list[str]
    # Collections the assistant may retrieve from; None means every enabled document.
    collection_ids: tuple[str, ...] | None = None
    assistant_id: int | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)


class RAGService:
    def __init__(
        self,
        db: Database,
        chat: ChatService,
        builder: PromptBuilder,
        retrieval: RetrievalService,
        *,
        context_window: int,
        max_response_tokens: int,
    ) -> None:
        self.db = db
        self.chat = chat
        self.builder = builder
        self.retrieval = retrieval
        self.context_window = context_window
        self.max_response_tokens = max_response_tokens

    async def prepare(
        self,
        *,
        conversation_id: str | None,
        client_message_id: str,
        message: str,
        model: str | None,
        assistant_id: int | None = None,
    ) -> PreparedTurn:
        return await asyncio.to_thread(
            self._prepare, conversation_id, client_message_id, message, model, assistant_id
        )

    def _prepare(
        self,
        conversation_id: str | None,
        client_message_id: str,
        message: str,
        model: str | None,
        assistant_id: int | None,
    ) -> PreparedTurn:
        conversations = ConversationRepository(self.db)
        config = ConfigRepository(self.db)
        existing = None
        if conversation_id is not None:
            existing = conversations.get(conversation_id)
            if existing is None:
                raise AppError(
                    "conversation_not_found", "The conversation does not exist.", status_code=404
                )
        selected = _select_assistant(config, existing.assistant_id if existing else assistant_id)
        if selected is None:
            raise AppError("assistant_not_found", "The assistant does not exist.", status_code=404)
        profile = config.get_business_profile()
        assistant, knowledge = selected.configuration, selected.knowledge
        system = self.builder.system_prompt(
            profile,
            assistant,
            _sections(knowledge, profile, has_sources=True),
        )
        # Rejects a question that cannot fit even without knowledge or history.
        plan_budget(
            context_window=self.context_window,
            max_response_tokens=self.max_response_tokens,
            system_prompt=system,
            question=message,
        )
        if conversation_id is None:
            conversation_id = conversations.create(message, selected.id).id
        user, created = conversations.add_user_message(conversation_id, message, client_message_id)
        if not created:
            reply = conversations.latest_reply(user.id)
            if reply is not None and reply.status in ("complete", "streaming"):
                raise AppError(
                    "duplicate_message",
                    "This message has already been sent and answered.",
                    status_code=409,
                )
        history, previous_questions = _history(conversations.messages(conversation_id), user.id)
        resolved = self.chat.resolve_model(model)
        reply_id = conversations.start_reply(
            conversation_id, user.id, model=resolved, knowledge_mode=knowledge.mode
        )
        return PreparedTurn(
            conversation_id=conversation_id,
            user_message=user,
            reply_id=reply_id,
            model=resolved,
            profile=profile,
            assistant=assistant,
            knowledge=knowledge,
            history=history,
            previous_questions=previous_questions,
            collection_ids=selected.collection_ids,
            assistant_id=selected.id,
        )

    async def stream(self, turn: PreparedTurn) -> AsyncGenerator[RAGEvent, None]:
        started = time.monotonic()
        content = ""
        state: dict[str, Any] = {"status": "failed", "retrieval_status": None}
        finished = False
        try:
            yield RAGEvent(
                "start",
                {
                    "conversation_id": turn.conversation_id,
                    "user_message_id": turn.user_message.id,
                    "message_id": turn.reply_id,
                    "model": turn.model,
                    "knowledge_mode": turn.knowledge.mode,
                    "assistant_id": turn.assistant_id,
                },
            )
            sources: list[Source] = []
            retrieval_status = "skipped"
            if turn.knowledge.mode != "general":
                yield RAGEvent("retrieval", {"status": "started"})
                retrieval_status, sources, event = await self._retrieve(turn)
                yield event
            state["retrieval_status"] = retrieval_status
            if sources:
                yield RAGEvent("sources", {"sources": [_source_data(s) for s in sources]})

            language = prompt_language(turn.profile.preferred_language)
            strict = turn.knowledge.strict_citations and turn.knowledge.mode == "knowledge_only"
            if strict and not sources:
                # Nothing to ground an answer on; do not ask the model.
                content = insufficient_knowledge_message(language)
                yield RAGEvent("token", {"content": content})
                state.update(status="complete", validation="replaced", finish_reason="stop")
            else:
                attempt = 0
                while True:
                    content = ""
                    result: ChatResult | None = None
                    generation_started = time.monotonic()
                    generation = self._generate(turn, sources, retry=attempt > 0)
                    try:
                        async for item in generation:
                            if isinstance(item, ChatResult):
                                result = item
                                continue
                            if item.thinking:
                                yield RAGEvent("thinking", {"content": item.thinking})
                            if item.content:
                                if not content:
                                    turn.diagnostics.setdefault("first_token_ms", _ms(started))
                                content += item.content
                                yield RAGEvent("token", {"content": item.content})
                    finally:
                        # Stops the model when the client disconnects mid-answer.
                        await generation.aclose()
                    if result is None:
                        raise ProviderResponseError("The model stream ended without a result")
                    turn.diagnostics["generation_ms"] = _ms(generation_started)
                    turn.diagnostics["prompt_tokens"] = result.prompt_tokens
                    turn.diagnostics["output_tokens"] = result.completion_tokens
                    citations = process_citations(content, sources)
                    status = validate(
                        citations.text,
                        citations,
                        mode=turn.knowledge.mode,
                        has_sources=bool(sources),
                    )
                    turn.diagnostics["invalid_citations"] = citations.invalid
                    if (
                        strict
                        and is_unsupported(status, turn.knowledge.mode)
                        and attempt < MAX_VALIDATION_RETRIES
                    ):
                        attempt += 1
                        yield RAGEvent("retry", {"reason": "no_citations"})
                        continue
                    break
                content = citations.text
                state.update(
                    status="complete",
                    validation=status,
                    finish_reason=result.finish_reason,
                    cited=citations.cited,
                )
                if strict and is_unsupported(status, turn.knowledge.mode):
                    content = insufficient_knowledge_message(language)
                    state.update(validation="replaced", cited=[])
                turn.diagnostics["retries"] = attempt
            records = citation_records(sources, state.get("cited", []))
            turn.diagnostics["total_ms"] = _ms(started)
            finished = True
            await asyncio.to_thread(self._finish, turn, content, "complete", state, records)
            validation: ValidationStatus = state["validation"]
            yield RAGEvent(
                "done",
                {
                    "message_id": turn.reply_id,
                    "content": content,
                    "finish_reason": state["finish_reason"],
                    "retrieval_status": retrieval_status,
                    "validation_status": validation,
                    "unsupported": is_unsupported(validation, turn.knowledge.mode),
                    "citations": [_citation_data(c) for c in records],
                    "diagnostics": turn.diagnostics,
                },
            )
        except ProviderError as exc:
            err = provider_error_to_app_error(exc)
            logger.warning("Chat reply %s failed: %s", turn.reply_id, type(exc).__name__)
            state.update(status="failed", error_code=err.code)
            finished = True
            await asyncio.to_thread(self._finish, turn, content, "failed", state, [])
            yield RAGEvent(
                "error", {"code": err.code, "message": err.message, "retryable": err.retryable}
            )
        except AppError as exc:
            state.update(status="failed", error_code=exc.code)
            finished = True
            await asyncio.to_thread(self._finish, turn, content, "failed", state, [])
            yield RAGEvent(
                "error", {"code": exc.code, "message": exc.message, "retryable": exc.retryable}
            )
        finally:
            if not finished:
                # Client disconnected or the app is stopping: keep what was generated. This
                # runs during cancellation, so it does not await.
                self._finish(turn, content, "stopped", state, [])

    async def _retrieve(self, turn: PreparedTurn) -> tuple[str, list[Source], RAGEvent]:
        knowledge = turn.knowledge
        query = retrieval_query(turn.user_message.content, turn.previous_questions)
        limit = self.retrieval.config.max_query_chars
        started = time.monotonic()
        try:
            result: RetrievalResult = await self.retrieval.search(
                query.semantic[:limit],
                top_k=max(MIN_CANDIDATES, knowledge.top_k * CANDIDATE_FACTOR),
                mode=knowledge.retrieval_mode,
                keyword_query=query.keyword[:limit],
                collection_ids=turn.collection_ids,
            )
        except AppError as exc:
            status = "unavailable" if exc.code == "semantic_search_unavailable" else "failed"
            logger.warning("Retrieval for reply %s: %s", turn.reply_id, exc.code)
            turn.diagnostics.update(retrieval_ms=_ms(started), retrieval_error=exc.code)
            return status, [], RAGEvent("retrieval", {"status": status, "code": exc.code})
        except Exception:
            logger.exception("Retrieval for reply %s failed", turn.reply_id)
            turn.diagnostics["retrieval_ms"] = _ms(started)
            return (
                "failed",
                [],
                RAGEvent("retrieval", {"status": "failed", "code": "retrieval_failed"}),
            )

        system = self.builder.system_prompt(
            turn.profile, turn.assistant, _sections(knowledge, turn.profile, has_sources=True)
        )
        budget = plan_budget(
            context_window=self.context_window,
            max_response_tokens=self.max_response_tokens,
            system_prompt=system,
            question=turn.user_message.content,
            configured_knowledge_tokens=knowledge.knowledge_budget_tokens,
        )
        context_started = time.monotonic()
        sources = select_sources(
            result.results,
            top_k=knowledge.top_k,
            budget_tokens=budget.knowledge_tokens,
            min_similarity=knowledge.min_similarity,
        )
        fallback = result.requested_mode != result.effective_mode
        status = "completed" if sources else "empty"
        if sources and fallback:
            status = "fallback"
        turn.diagnostics.update(
            retrieval_ms=round(result.duration_ms, 1),
            context_ms=_ms(context_started),
            retrieved_count=len(result.results),
            selected_count=len(sources),
            knowledge_budget_tokens=budget.knowledge_tokens,
            effective_retrieval_mode=result.effective_mode,
            query_enriched=query.enriched,
            retrieval_warnings=list(result.warnings),
        )
        return (
            status,
            sources,
            RAGEvent(
                "retrieval",
                {
                    "status": status,
                    "effective_mode": result.effective_mode,
                    "found": len(result.results),
                    "used": len(sources),
                    "warnings": list(result.warnings),
                },
            ),
        )

    def _generate(
        self, turn: PreparedTurn, sources: Sequence[Source], *, retry: bool
    ) -> ChatStream:
        language = prompt_language(turn.profile.preferred_language)
        sections = _sections(turn.knowledge, turn.profile, has_sources=bool(sources))
        context = serialize_context(sources) if sources else None
        question = turn.user_message.content
        if retry:
            question += "\n\n" + _CITE_REMINDER[language]
        message = ChatMessage("user", user_turn(question, context, language))
        prompt = self.builder.build(turn.history, message, turn.profile, turn.assistant, sections)
        turn.diagnostics["context_tokens_estimate"] = sum(
            estimate_tokens(m.content) for m in prompt
        )
        return self.chat.stream(prompt, turn.model)

    def _finish(
        self,
        turn: PreparedTurn,
        content: str,
        status: MessageStatus,
        state: dict[str, Any],
        records: list[Any],
    ) -> None:
        try:
            ConversationRepository(self.db).finish_reply(
                turn.reply_id,
                content=content,
                status=status,
                retrieval_status=state.get("retrieval_status"),
                validation_status=state.get("validation"),
                finish_reason=state.get("finish_reason"),
                error_code=state.get("error_code"),
                diagnostics=turn.diagnostics,
                citations=records,
            )
        except Exception:
            logger.exception("Could not save chat reply %s", turn.reply_id)


_CITE_REMINDER = {
    "en": "(Answer again using only the excerpts above and cite them like [S1]. If they do not "
    "answer the question, say that the knowledge base does not cover it.)",
    "ru": "(Ответь ещё раз, используя только фрагменты выше, и ставь ссылки вида [S1]. Если в "
    "них нет ответа, скажи, что в базе знаний этого нет.)",
}


def _sections(
    knowledge: KnowledgeSettings, profile: BusinessProfile, *, has_sources: bool
) -> list[PromptSection]:
    section = knowledge_section(
        knowledge.mode, prompt_language(profile.preferred_language), has_sources=has_sources
    )
    return [section] if section else []


def _history(
    messages: Sequence[ChatMessageRecord], current_id: str
) -> tuple[list[ChatMessage], list[str]]:
    """Earlier turns for the prompt (without citation markers) and earlier user questions.
    Failed and interrupted replies are left out; stopped ones keep their partial text."""
    history: list[ChatMessage] = []
    questions: list[str] = []
    for m in messages:
        if m.id == current_id:
            break
        if m.role == "user":
            history.append(ChatMessage("user", m.content))
            questions.append(m.content)
        elif m.status in ("complete", "stopped") and m.content.strip():
            history.append(ChatMessage("assistant", strip_citations(m.content)))
    return history, questions


def _source_data(s: Source) -> dict[str, Any]:
    return {
        "source_id": s.source_id,
        "number": s.number,
        "document_id": s.chunk.document_id,
        "document_name": s.chunk.document_name,
        "page_start": s.chunk.page_start,
        "page_end": s.chunk.page_end,
        "section_title": s.chunk.section_title,
        "section_path": list(s.chunk.section_path),
    }


def _citation_data(c: Any) -> dict[str, Any]:
    return {
        "source_id": c.source_id,
        "number": c.position,
        "cited": c.cited,
        "availability": c.availability,
        "document_id": c.document_id,
        "chunk_id": c.chunk_id,
        "document_name": c.document_name,
        "page_start": c.page_start,
        "page_end": c.page_end,
        "section_title": c.section_title,
        "section_path": list(c.section_path),
        "excerpt": c.excerpt,
    }


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 1)


def _select_assistant(config: ConfigRepository, assistant_id: int | None) -> Assistant | None:
    """The requested assistant (None if it does not exist), or the default one. A
    conversation whose assistant was deleted has no assistant id and continues with the
    default."""
    if assistant_id is None:
        # Stored on first use, so the conversation can refer to it.
        return config.ensure_default_assistant()
    return config.get_assistant_by_id(assistant_id)
