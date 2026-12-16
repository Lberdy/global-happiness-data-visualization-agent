from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .agent import HappinessAgent, LLMClient
from .config import Settings, settings as default_settings
from .data import HappinessData
from .executor import ExecutorService
from .explorer import (
    ChartFilterError,
    ChartFilterRequest,
    build_explorer_payload,
    render_filtered_chart,
)
from .queries import QueryError, QueryService
from .store import Store

logger = logging.getLogger("lindice")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@dataclass
class Services:
    settings: Settings
    data: HappinessData
    queries: QueryService
    executor: ExecutorService
    store: Store
    agent: HappinessAgent


class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=80)
    message: str = Field(min_length=1, max_length=4000)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# SSE comment sent while the agent waits on a slow model call. Proxies such as the
# Next.js rewrite proxy destroy an upstream request after 30 s without any bytes
# (``proxyTimeout`` is an idle timeout), which used to abort slow turns mid-flight.
SSE_HEARTBEAT = ": ping\n\n"


async def _sse_event_stream(
    source: AsyncIterator[dict[str, Any]],
    *,
    heartbeat_seconds: float = 10.0,
) -> AsyncIterator[str]:
    """Forward agent events as SSE, sending heartbeat comments during silent waits.

    The agent runs in a separate producer task so that waiting for the next event
    can time out without cancelling the model call in progress. On client
    disconnect the producer (and therefore the agent generator) is cancelled
    explicitly, and a diagnostic notice is logged with the session, the last
    step and the elapsed time.
    """
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    state: dict[str, Any] = {"session": "-", "stage": "connexion", "events": 0, "done": False}
    started = time.perf_counter()

    async def pump() -> None:
        try:
            async with aclosing(source):
                async for event in source:
                    queue.put_nowait(("event", event))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # forwarded to the HTTP layer below
            queue.put_nowait(("error", exc))
        finally:
            queue.put_nowait(("end", None))

    producer = asyncio.create_task(pump(), name="lindice-sse-pump")
    interval = float(heartbeat_seconds or 0)
    timeout = interval if interval > 0 else None
    try:
        while True:
            try:
                kind, value = await asyncio.wait_for(queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                yield SSE_HEARTBEAT
                continue
            if kind == "end":
                state["done"] = True
                return
            if kind == "error":
                raise value
            event = value
            name = str(event.get("event") or "message")
            data = event.get("data") or {}
            if name == "session":
                state["session"] = str(data.get("session_id") or "-")
            elif name == "status":
                state["stage"] = f"{data.get('stage', '?')} ({data.get('label', '?')})"
            elif name in ("final", "error"):
                state["done"] = True
            state["events"] += 1
            yield _sse(name, data)
    except asyncio.CancelledError:
        logger.info(
            "Flux SSE interrompu : client déconnecté (session=%s, dernière étape=%s, "
            "événements envoyés=%d, écoulé=%.1fs, tour terminé=%s)",
            state["session"],
            state["stage"],
            state["events"],
            time.perf_counter() - started,
            state["done"],
        )
        raise
    except Exception:
        logger.exception("SSE stream failed")
        yield _sse("error", {"message": "Une erreur inattendue est survenue côté serveur. Réessayez."})
        yield _sse("done", {})
    finally:
        if not producer.done():
            producer.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await producer


def create_app(app_settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    cfg = app_settings or default_settings

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cfg.ensure_directories()
        data = HappinessData(cfg.data_path)
        queries = QueryService(data, cfg.datasets_dir)
        executor = ExecutorService(cfg.chart_timeout_seconds)
        store = Store(cfg.db_path)
        agent = HappinessAgent(
            settings=cfg,
            data=data,
            queries=queries,
            executor=executor,
            store=store,
            llm=llm,
        )
        app.state.services = Services(
            settings=cfg, data=data, queries=queries, executor=executor, store=store, agent=agent
        )
        logger.info(
            "Backend prêt : %d lignes, %d pays, modèle configuré=%s",
            len(data.df),
            len(data.countries),
            cfg.model_configured,
        )
        yield

    app = FastAPI(title="L'Indice API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    def services(request: Request) -> Services:
        return request.app.state.services

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        svc = services(request)
        return {
            "status": "ok",
            "model_configured": svc.settings.model_configured,
            "dataset": {"lignes": int(len(svc.data.df)), "pays": len(svc.data.countries)},
        }

    @app.get("/api/overview")
    async def overview(request: Request) -> dict[str, Any]:
        svc = services(request)
        payload = svc.data.overview()
        payload["service"] = {
            "model_configured": svc.settings.model_configured,
            "model": svc.settings.openai_model,
        }
        return payload

    @app.get("/api/explorer/data")
    async def explorer_data(request: Request) -> JSONResponse:
        """Whole dataset in a compact shape, for the interactive explorer page."""
        svc = services(request)
        return JSONResponse(
            content=build_explorer_payload(svc.data),
            headers={"Cache-Control": "public, max-age=300"},
        )

    @app.post("/api/charts/{chart_id}/filter")
    async def filter_chart(
        chart_id: str, payload: ChartFilterRequest, request: Request
    ) -> dict[str, Any]:
        """Re-run a stored chart on a filtered copy of its own dataset."""
        svc = services(request)
        chart = svc.store.get_chart(chart_id)
        if chart is None:
            raise HTTPException(status_code=404, detail="Graphique introuvable.")
        try:
            dataset_path = svc.queries.dataset_path(chart["dataset_id"])
        except QueryError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        try:
            return await asyncio.to_thread(
                render_filtered_chart,
                chart=chart,
                dataset_path=dataset_path,
                payload=payload,
                data=svc.data,
                executor=svc.executor,
            )
        except ChartFilterError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/chat")
    async def chat(payload: ChatRequest, request: Request) -> StreamingResponse:
        svc = services(request)

        stream = _sse_event_stream(
            svc.agent.stream_turn(payload.session_id, payload.message),
            heartbeat_seconds=svc.settings.sse_heartbeat_seconds,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream; charset=utf-8",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: str, request: Request) -> dict[str, Any]:
        session = services(request).store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session introuvable.")
        return session

    @app.get("/api/charts/{chart_id}")
    async def get_chart(chart_id: str, request: Request) -> dict[str, Any]:
        chart = services(request).store.get_chart(chart_id)
        if chart is None:
            raise HTTPException(status_code=404, detail="Graphique introuvable.")
        return chart

    @app.get("/api/datasets/{dataset_id}/csv")
    async def download_dataset(dataset_id: str, request: Request) -> FileResponse:
        svc = services(request)
        try:
            path = svc.queries.dataset_path(dataset_id)
        except QueryError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return FileResponse(
            path,
            media_type="text/csv; charset=utf-8",
            filename=f"bonheur-mondial_{dataset_id}.csv",
        )

    @app.exception_handler(QueryError)
    async def query_error_handler(_: Request, exc: QueryError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    return app


app = create_app()
