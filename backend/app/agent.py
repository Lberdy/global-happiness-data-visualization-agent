from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, AsyncIterator, Protocol

from openai import AsyncOpenAI

from .config import Settings
from .data import HappinessData
from .executor import ExecutorService
from .prompts import SYSTEM_PROMPT
from .queries import QueryService
from .replies import clean_reply, is_leak
from .store import Store
from .tools import ToolRuntime, build_tools_schema

logger = logging.getLogger("lindice.agent")


FALLBACK_EXPLANATION = "Voici le graphique demandé. Posez une question de suivi pour obtenir une analyse."


class AgentError(Exception):
    """Error with a user-facing French message."""


class LLMClient(Protocol):
    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        ...


def _normalize_assistant(message: Any) -> dict[str, Any]:
    """Convert an SDK message into a plain dict we can append to the next request."""
    content = getattr(message, "content", None)
    normalized: dict[str, Any] = {"role": "assistant", "content": content}
    tool_calls = getattr(message, "tool_calls", None) or []
    if tool_calls:
        normalized_tool_calls = []
        for index, call in enumerate(tool_calls):
            function = getattr(call, "function", None)
            name = getattr(function, "name", None) if function is not None else None
            arguments = getattr(function, "arguments", None) if function is not None else None
            if isinstance(arguments, (dict, list)):
                arguments = json.dumps(arguments, ensure_ascii=False)
            if not isinstance(arguments, str):
                arguments = "{}"
            normalized_tool_calls.append(
                {
                    "id": getattr(call, "id", None) or f"call_{index}_{uuid.uuid4().hex[:8]}",
                    "type": "function",
                    "function": {"name": str(name or ""), "arguments": arguments},
                }
            )
        normalized["tool_calls"] = normalized_tool_calls
        if content is None:
            normalized["content"] = None
    # Some OpenAI-compatible reasoning models return an extra reasoning field
    # that must be echoed back during tool-call loops. Preserve it if present.
    extra = getattr(message, "model_extra", None) or {}
    for key in ("reasoning_content", "reasoning"):
        value = extra.get(key, getattr(message, key, None))
        if value:
            normalized[key] = value
    return normalized


class OpenAICompatibleLLM:
    """Thin adapter around the official OpenAI SDK, usable with any compatible endpoint."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = AsyncOpenAI(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url.rstrip("/"),
            timeout=settings.llm_timeout_seconds,
            max_retries=1,
        )

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.settings.openai_model,
            "messages": messages,
            "tools": tools,
        }
        if self.settings.llm_temperature is not None:
            kwargs["temperature"] = self.settings.llm_temperature
        try:
            response = await self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            # Reasoning models sometimes reject a non-default temperature. Retry once
            # without it so the same configuration works across compatible providers.
            message = str(exc).lower()
            if "temperature" in message and self.settings.llm_temperature is not None:
                kwargs.pop("temperature", None)
                response = await self.client.chat.completions.create(**kwargs)
            else:
                raise
        if not getattr(response, "choices", None):
            raise AgentError("Le modèle n'a renvoyé aucune réponse. Réessayez.")
        return _normalize_assistant(response.choices[0].message)


def _humanize_llm_error(exc: BaseException) -> str:
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__
    text = str(exc)
    lowered = text.lower()
    if isinstance(exc, AgentError):
        return text
    if status in (401, 403) or "authentication" in name.lower() or "invalid_api_key" in lowered or "unauthorized" in lowered:
        return (
            "La clé API du modèle a été refusée. Vérifiez OPENAI_API_KEY et OPENAI_BASE_URL dans backend/.env."
        )
    if status == 404 or "notfound" in name.lower() or "model_not_found" in lowered:
        return (
            "Le modèle ou le point d'accès est introuvable. Vérifiez OPENAI_MODEL et OPENAI_BASE_URL dans backend/.env."
        )
    if status == 429 or "ratelimit" in name.lower():
        return "Le fournisseur du modèle limite temporairement les requêtes (429). Réessayez dans quelques instants."
    if name in {"APITimeoutError", "TimeoutError", "ReadTimeout"} or "timed out" in lowered:
        return "Le modèle n'a pas répondu à temps. Réessayez avec une demande plus simple."
    if name in {"APIConnectionError", "ConnectError", "ConnectionError"} or "connection" in lowered:
        return "Impossible de joindre le point d'accès du modèle. Vérifiez OPENAI_BASE_URL et votre connexion."
    if "tool" in lowered and ("support" in lowered or "not supported" in lowered):
        return (
            "Le modèle configuré ne semble pas prendre en charge les appels d'outils (function calling). "
            "Choisissez un modèle compatible avec les outils."
        )
    short = " ".join(text.split())[:280]
    return f"Le modèle n'a pas pu répondre ({name}) : {short}"


def _status(step_id: str, stage: str, state: str, label: str) -> dict[str, Any]:
    return {"event": "status", "data": {"id": step_id, "stage": stage, "state": state, "label": label}}


def _correction(rendered_chart_id: str | None) -> str:
    if rendered_chart_id:
        return (
            f"[Message automatique] Le graphique n'est pas encore affiché. Appelle maintenant l'outil "
            f"present_answer avec chart_id={rendered_chart_id}, un titre et l'explication en français."
        )
    return (
        "[Message automatique] Ta réponse précédente n'a rien affiché. N'écris jamais de code ni d'appel "
        "d'outil en texte. Si la demande porte sur les données, appelle les outils : get_data, render_chart "
        "puis present_answer. Sinon, réponds en texte français simple."
    )


def _now() -> float:
    import time

    return time.perf_counter()


class HappinessAgent:
    def __init__(
        self,
        *,
        settings: Settings,
        data: HappinessData,
        queries: QueryService,
        executor: ExecutorService,
        store: Store,
        llm: LLMClient | None = None,
    ):
        self.settings = settings
        self.data = data
        self.queries = queries
        self.executor = executor
        self.store = store
        self._llm = llm
        self.tools_schema = build_tools_schema(data)

    @property
    def llm(self) -> LLMClient:
        if self._llm is None:
            if not self.settings.model_configured:
                raise AgentError(
                    "Le modèle n'est pas configuré. Renseignez OPENAI_API_KEY, OPENAI_BASE_URL et OPENAI_MODEL "
                    "dans backend/.env, puis redémarrez le backend."
                )
            self._llm = OpenAICompatibleLLM(self.settings)
        return self._llm

    def _finish_with_chart(
        self,
        session_id: str,
        runtime: ToolRuntime,
        chart_id: str,
        title: str | None,
        explanation: str,
    ) -> list[dict[str, Any]]:
        """Persist the answer and return the events that display the chart."""
        chart = dict(runtime.charts_created[chart_id])
        if title:
            chart["title"] = title
            self.store.update_chart_title(chart_id, title)
        explanation = explanation or FALLBACK_EXPLANATION
        message_id = self.store.add_message(session_id, "assistant", explanation, chart_id=chart_id)
        return [
            _status("think", "think", "done", "Analyse terminée"),
            {"event": "chart", "data": chart},
            {"event": "final", "data": {"message_id": message_id, "content": explanation, "chart_id": chart_id}},
            {"event": "done", "data": {}},
        ]

    async def stream_turn(self, raw_session_id: str | None, user_message: str) -> AsyncIterator[dict[str, Any]]:
        """Yield SSE-ready events for one user turn, including conversation memory."""
        message = (user_message or "").strip()
        if not message:
            yield {"event": "error", "data": {"message": "Écrivez une question pour commencer."}}
            yield {"event": "done", "data": {}}
            return
        if len(message) > 4000:
            yield {"event": "error", "data": {"message": "Votre message est trop long (4 000 caractères maximum)."}}
            yield {"event": "done", "data": {}}
            return

        try:
            session_id = self.store.ensure_session(raw_session_id)
        except ValueError as exc:
            yield {"event": "error", "data": {"message": str(exc)}}
            yield {"event": "done", "data": {}}
            return

        yield {"event": "session", "data": {"session_id": session_id}}
        user_message_id = self.store.add_message(session_id, "user", message)
        tool_counter = 0
        corrections = 0
        finished = False
        # True once the turn reached a final answer (persisted) or a reported error:
        # from then on the user message must stay in the session history.
        settled = False
        think_step = "think"
        try:
            runtime = ToolRuntime(
                data=self.data,
                queries=self.queries,
                executor=self.executor,
                store=self.store,
                session_id=session_id,
            )
            history = self.store.load_history(session_id, limit=self.settings.max_history_messages)
            messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}, *history]
            yield _status(think_step, "think", "running", "Analyse de la demande")

            llm = self.llm
            for _ in range(self.settings.llm_max_steps):
                try:
                    assistant = await llm.complete(messages, self.tools_schema)
                except Exception as exc:
                    raise AgentError(_humanize_llm_error(exc)) from exc

                tool_calls = assistant.get("tool_calls") or []
                if not tool_calls:
                    raw = (assistant.get("content") or "").strip()
                    content = clean_reply(raw)
                    leaked = is_leak(raw)
                    rendered = next(reversed(runtime.charts_created), None)
                    # A plain answer after get_data may be legitimate, so it is questioned only once.
                    limit = 2 if (leaked or rendered or not content) else 1 if runtime.get_data_calls else 0
                    if corrections < limit:
                        corrections += 1
                        logger.info("reply_rejected session=%s leaked=%s rendered=%s", session_id, leaked, bool(rendered))
                        messages.append({"role": "assistant", "content": "(réponse non affichée)"})
                        messages.append({"role": "user", "content": _correction(rendered)})
                        continue
                    if rendered:
                        # The chart exists: show it even if the model never called present_answer.
                        for event in self._finish_with_chart(session_id, runtime, rendered, None, content):
                            settled = True
                            yield event
                        finished = True
                        return
                    if not content:
                        raise AgentError(
                            "Le modèle n'a pas réussi à produire le graphique. Réessayez ou reformulez la demande."
                            if leaked
                            else "Le modèle a renvoyé une réponse vide. Reformulez votre question."
                        )
                    yield _status(think_step, "think", "done", "Réponse prête")
                    message_id = self.store.add_message(session_id, "assistant", content, None)
                    settled = True
                    yield {
                        "event": "final",
                        "data": {"message_id": message_id, "content": content, "chart_id": None},
                    }
                    yield {"event": "done", "data": {}}
                    finished = True
                    return

                # Append the assistant tool-call message before the tool results.
                messages.append(assistant)

                for call in tool_calls:
                    tool_counter += 1
                    call_id = call.get("id") or f"call_{tool_counter}"
                    function = call.get("function") or {}
                    name = str(function.get("name") or "")
                    raw_arguments = function.get("arguments") or "{}"
                    step_id = f"tool-{tool_counter}"
                    started = _now()

                    if name == "get_data":
                        yield _status(step_id, "data", "running", "Consultation des données")
                    elif name == "render_chart":
                        label = "Création du graphique" if runtime.render_attempts == 0 else "Correction du graphique"
                        yield _status(step_id, "chart", "running", label)

                    result = await asyncio.to_thread(runtime.dispatch, name, raw_arguments)

                    if name == "get_data":
                        if result.get("ok"):
                            n = result.get("nb_lignes", 0)
                            label = f"{n} ligne{'s' if n > 1 else ''} sélectionnée{'s' if n > 1 else ''}"
                            yield _status(step_id, "data", "done", label)
                        else:
                            yield _status(step_id, "data", "error", "Données à ajuster")
                    elif name == "render_chart":
                        if result.get("ok"):
                            yield _status(step_id, "chart", "done", "Graphique prêt")
                        else:
                            yield _status(step_id, "chart", "error", "Graphique à corriger")

                    logger.info(
                        "tool=%s session=%s ok=%s duration_ms=%d",
                        name or "?",
                        session_id,
                        bool(result.get("ok")),
                        int((_now() - started) * 1000),
                    )

                    if name == "present_answer" and result.get("ok"):
                        for event in self._finish_with_chart(
                            session_id,
                            runtime,
                            result["chart_id"],
                            result["titre"],
                            clean_reply(result["explication"]),
                        ):
                            settled = True
                            yield event
                        finished = True
                        return

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )

            rendered = next(reversed(runtime.charts_created), None)
            if rendered:
                for event in self._finish_with_chart(session_id, runtime, rendered, None, ""):
                    settled = True
                    yield event
                finished = True
                return
            raise AgentError(
                "L'agent n'a pas pu terminer dans le nombre d'étapes imparti. Reformulez la demande de façon plus directe."
            )
        except AgentError as exc:
            settled = True
            logger.warning("agent_error session=%s message=%s", session_id, exc)
            yield _status(think_step, "think", "error", "La demande n'a pas abouti")
            yield {"event": "error", "data": {"message": str(exc)}}
            yield {"event": "done", "data": {}}
        except (asyncio.CancelledError, GeneratorExit):
            # Client disconnected (reload, "Nouvelle conversation", network drop...)
            # before any final answer: drop the orphaned question so the session
            # history and a later retry do not accumulate unanswered duplicates.
            if not settled:
                try:
                    self.store.delete_message(user_message_id)
                    logger.info(
                        "turn_abandoned session=%s message_id=%s (question retirée de l'historique)",
                        session_id,
                        user_message_id,
                    )
                except Exception:  # pragma: no cover - defensive
                    logger.exception("turn_abandoned_cleanup_failed session=%s", session_id)
            raise
        except Exception as exc:  # pragma: no cover - defensive
            settled = True
            logger.exception("unexpected_agent_error session=%s", session_id)
            if not finished:
                yield {"event": "error", "data": {"message": "Une erreur inattendue est survenue. Réessayez."}}
                yield {"event": "done", "data": {}}
