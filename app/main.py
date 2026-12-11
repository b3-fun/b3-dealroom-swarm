from __future__ import annotations

import json
import re
import signal
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)

from app.b3iq_client import B3IQClient
from app.briefing_card import render_memo_markdown
from app.config import APP_NAME, APP_VERSION, Settings
from app.db import DealroomStore
from app.models import STAGE_BASELINES, CreateMemoRequest, EvalRequest
from app.parsers import evaluate_eval_case
from app.pipeline import DealroomPipeline
from app.presets import QUICK_PRESETS

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
NO_CACHE_HEADERS = {"Cache-Control": "private, no-cache"}
VALID_MEDIA_KINDS = frozenset({"desktop", "mobile", "briefing_card"})


def create_app(
    settings: Settings | None = None,
    *,
    b3iq_client: B3IQClient | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        store = DealroomStore(cfg.db_path, cfg.artifacts_dir)
        client = b3iq_client or B3IQClient(cfg)
        pipeline = DealroomPipeline(cfg, store, client)

        application.state.settings = cfg
        application.state.store = store
        application.state.client = client
        application.state.pipeline = pipeline

        prev_handler = signal.getsignal(signal.SIGTERM)

        def _handle_sigterm(signum: int, frame: Any) -> None:
            if callable(prev_handler):
                prev_handler(signum, frame)

        try:
            signal.signal(signal.SIGTERM, _handle_sigterm)
        except ValueError:
            pass

        try:
            yield
        finally:
            await pipeline.cancel_all()
            if b3iq_client is None:
                await client.close()
            store.close()

    app = FastAPI(
        title="Dealroom Swarm — Autonomous VC Diligence on B3IQ",
        version=APP_VERSION,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def add_security_and_cache_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        if "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "private, no-cache"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    @app.get("/healthz")
    async def healthz(request: Request) -> JSONResponse:
        store: DealroomStore = request.app.state.store
        cfg_state: Settings = request.app.state.settings
        db_ok = store.health_check()
        return JSONResponse(
            status_code=200 if db_ok else 503,
            content={
                "ok": db_ok,
                "app": APP_NAME,
                "version": APP_VERSION,
                "db": "ok" if db_ok else "error",
                "demo_mode": cfg_state.demo_mode,
                "model": cfg_state.b3iq_model,
            },
            headers=NO_CACHE_HEADERS,
        )

    @app.get("/api/presets")
    async def get_presets() -> JSONResponse:
        return JSONResponse(
            content={
                "presets": QUICK_PRESETS,
                "stage_baselines": STAGE_BASELINES,
            },
            headers=NO_CACHE_HEADERS,
        )

    @app.post("/api/memos", status_code=202)
    async def create_memo(request: Request, body: CreateMemoRequest) -> JSONResponse:
        pipeline: DealroomPipeline = request.app.state.pipeline
        memo_id = f"dlr_{uuid.uuid4().hex[:12]}"
        overrides = {
            "starting_arr_m": body.starting_arr_m,
            "annual_growth_pct": body.annual_growth_pct,
            "nrr_pct": body.nrr_pct,
            "monthly_burn_m": body.monthly_burn_m,
        }
        record = pipeline.start_memo(
            memo_id=memo_id,
            url=body.url,
            stage=body.stage,
            overrides=overrides,
        )
        return JSONResponse(
            status_code=202,
            content={
                **record,
                "stream_url": f"./api/memos/{memo_id}/stream",
            },
            headers=NO_CACHE_HEADERS,
        )

    @app.get("/api/memos")
    async def list_memos(
        request: Request,
        limit: int = Query(40, ge=1, le=200),
    ) -> JSONResponse:
        store: DealroomStore = request.app.state.store
        items = store.list_memos(limit=limit)
        return JSONResponse(
            content={"memos": items, "count": len(items)},
            headers=NO_CACHE_HEADERS,
        )

    @app.get("/api/memos/{memo_id}")
    async def get_memo(request: Request, memo_id: str) -> JSONResponse:
        store: DealroomStore = request.app.state.store
        item = store.get_memo(memo_id, include_events=True)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Memo '{memo_id}' not found.")
        return JSONResponse(content=item, headers=NO_CACHE_HEADERS)

    @app.delete("/api/memos/{memo_id}")
    async def delete_memo(request: Request, memo_id: str) -> JSONResponse:
        store: DealroomStore = request.app.state.store
        if not store.delete_memo(memo_id):
            raise HTTPException(status_code=404, detail=f"Memo '{memo_id}' not found.")
        return JSONResponse(content={"deleted": True, "id": memo_id}, headers=NO_CACHE_HEADERS)

    @app.get("/api/memos/{memo_id}/stream")
    async def stream_memo(request: Request, memo_id: str) -> StreamingResponse:
        store: DealroomStore = request.app.state.store
        pipeline: DealroomPipeline = request.app.state.pipeline
        if store.get_memo(memo_id) is None:
            raise HTTPException(status_code=404, detail=f"Memo '{memo_id}' not found.")
        return StreamingResponse(
            pipeline.stream_events(memo_id),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "private, no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/memos/{memo_id}/media/{kind}")
    async def get_memo_media(
        request: Request,
        memo_id: str,
        kind: str,
        download: int = Query(0, ge=0, le=1),
    ) -> Response:
        if kind not in VALID_MEDIA_KINDS:
            raise HTTPException(status_code=400, detail=f"Unsupported media kind '{kind}'.")
        store: DealroomStore = request.app.state.store
        client: B3IQClient = request.app.state.client
        item = store.get_memo(memo_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Memo '{memo_id}' not found.")

        safe_domain = re.sub(r"[^a-zA-Z0-9.-]", "-", str(item.get("domain") or memo_id))
        dl_name = f"{safe_domain}-{kind}.png"
        extra_headers: dict[str, str] = {"Cache-Control": "private, no-cache"}
        if download == 1:
            extra_headers["Content-Disposition"] = f'attachment; filename="{dl_name}"'

        cached_path = store.get_artifact_path(memo_id, f"{kind}.png")
        if cached_path is not None:
            return FileResponse(cached_path, media_type="image/png", headers=extra_headers)

        media_map = (item.get("payload") or {}).get("media") or {}
        entry = media_map.get(kind) if isinstance(media_map, dict) else None
        if isinstance(entry, dict):
            art_id = str(entry.get("artifact_id") or "").strip()
            if art_id:
                fetched = await client.fetch_render_artifact_bytes(art_id, "capture.png")
                if fetched:
                    raw_bytes, ct = fetched
                    store.save_artifact_bytes(memo_id, f"{kind}.png", raw_bytes)
                    return Response(content=raw_bytes, media_type=ct, headers=extra_headers)
                refreshed = await client.get_render_artifact_url(art_id)
                if refreshed:
                    return RedirectResponse(url=refreshed, status_code=307, headers=NO_CACHE_HEADERS)
            direct_url = str(entry.get("direct_url") or "").strip()
            if direct_url.startswith(("https://", "http://")):
                return RedirectResponse(url=direct_url, status_code=307, headers=NO_CACHE_HEADERS)

        raise HTTPException(status_code=404, detail=f"Media '{kind}' is not available for memo '{memo_id}'.")

    @app.get("/api/memos/{memo_id}/export.md")
    async def export_memo_markdown(request: Request, memo_id: str) -> PlainTextResponse:
        store: DealroomStore = request.app.state.store
        item = store.get_memo(memo_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Memo '{memo_id}' not found.")
        if item["status"] != "completed":
            raise HTTPException(status_code=409, detail="Memo has not completed yet.")
        md = render_memo_markdown(item)
        safe_dom = re.sub(r"[^a-zA-Z0-9.-]", "-", str(item.get("domain") or memo_id))
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Cache-Control": "private, no-cache",
                "Content-Disposition": f'attachment; filename="{safe_dom}-ic-memo.md"',
            },
        )

    @app.get("/api/memos/{memo_id}/export.json")
    async def export_memo_json(request: Request, memo_id: str) -> Response:
        store: DealroomStore = request.app.state.store
        item = store.get_memo(memo_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Memo '{memo_id}' not found.")
        safe_dom = re.sub(r"[^a-zA-Z0-9.-]", "-", str(item.get("domain") or memo_id))
        return Response(
            content=json.dumps(item, indent=2),
            media_type="application/json; charset=utf-8",
            headers={
                "Cache-Control": "private, no-cache",
                "Content-Disposition": f'attachment; filename="{safe_dom}-ic-memo.json"',
            },
        )

    @app.post("/api/eval")
    async def eval_endpoint(body: EvalRequest) -> JSONResponse:
        try:
            result = evaluate_eval_case(body.model_dump())
        except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid eval input: {exc}") from exc
        return JSONResponse(content=result, headers=NO_CACHE_HEADERS)

    # ── Static Frontend Assets (Relative URLs safe behind B3IQ proxy prefixes) ──

    @app.get("/")
    async def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8", headers=NO_CACHE_HEADERS)

    @app.get("/b3iq-ui.css")
    async def serve_ui_kit() -> FileResponse:
        return FileResponse(STATIC_DIR / "b3iq-ui.css", media_type="text/css; charset=utf-8", headers=NO_CACHE_HEADERS)

    @app.get("/manrope.woff2")
    async def serve_manrope() -> FileResponse:
        return FileResponse(STATIC_DIR / "manrope.woff2", media_type="font/woff2", headers=NO_CACHE_HEADERS)

    @app.get("/geist-mono.woff2")
    async def serve_geist_mono() -> FileResponse:
        return FileResponse(STATIC_DIR / "geist-mono.woff2", media_type="font/woff2", headers=NO_CACHE_HEADERS)

    @app.get("/styles.css")
    async def serve_css() -> FileResponse:
        return FileResponse(STATIC_DIR / "styles.css", media_type="text/css; charset=utf-8", headers=NO_CACHE_HEADERS)

    @app.get("/app.js")
    async def serve_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "app.js", media_type="application/javascript; charset=utf-8", headers=NO_CACHE_HEADERS)

    return app


app = create_app()
