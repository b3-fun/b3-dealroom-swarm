from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from app.b3iq_client import B3IQClient, B3IQError, decode_data_uri
from app.briefing_card import build_ic_briefing_card_html
from app.config import Settings
from app.db import DealroomStore
from app.models import normalize_target_url
from app.parsers import (
    compute_hn_momentum,
    extract_site_signals,
    merge_ic_debate_results,
    parse_hn_stories,
    parse_wikipedia_context,
)
from app.presets import DEMO_FIXTURES, generate_demo_png
from app.quant_sim import (
    build_sandbox_script,
    build_sim_inputs,
    parse_sandbox_quant_stdout,
    run_local_monte_carlo,
)

AGENT_SPECS: list[dict[str, str]] = [
    {"id": "browser_fleet", "step": "1", "label": "Browser Fleet", "primitive": "Chrome"},
    {"id": "signal_scout", "step": "2", "label": "HN & Market Scout", "primitive": "Packs"},
    {"id": "quant_sandbox", "step": "3", "label": "Quant Sandbox", "primitive": "Firecracker"},
    {"id": "ic_debate", "step": "4", "label": "Bull/Bear IC", "primitive": "Inference"},
    {"id": "briefing_card", "step": "5", "label": "Briefing Card", "primitive": "Render"},
]


def _initial_agents_state() -> list[dict[str, Any]]:
    return [
        {
            **spec,
            "status": "pending",
            "duration_ms": None,
            "detail": "Queued",
        }
        for spec in AGENT_SPECS
    ]


def _sse_frame(event_name: str, payload: dict[str, Any], event_id: int | None = None) -> str:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_name}")
    lines.append(f"data: {json.dumps(payload, separators=(',', ':'))}")
    return "\n".join(lines) + "\n\n"


def _extract_primary_artifact(resp: dict[str, Any]) -> tuple[str, str, str]:
    """Return (artifact_id, direct_url, content_type) from a /v1/render/screenshots response."""
    result_obj = resp.get("result") if isinstance(resp.get("result"), dict) else {}
    artifacts = resp.get("artifacts")
    if not isinstance(artifacts, list):
        artifacts = result_obj.get("artifacts") if isinstance(result_obj.get("artifacts"), list) else []
    primary = artifacts[0] if artifacts and isinstance(artifacts[0], dict) else {}
    art_id = str(primary.get("id") or resp.get("artifact_id") or "").strip()
    direct_url = str(primary.get("url") or resp.get("url") or "").strip()
    content_type = str(primary.get("content_type") or "image/png").strip()
    return art_id, direct_url, content_type


class DealroomPipeline:
    """5-agent parallel VC diligence swarm with live SSE event streaming."""

    def __init__(self, settings: Settings, store: DealroomStore, client: B3IQClient) -> None:
        self.settings = settings
        self.store = store
        self.client = client
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any] | None]]] = defaultdict(set)

    def start_memo(
        self,
        *,
        memo_id: str,
        url: str,
        stage: str,
        overrides: dict[str, float | None] | None = None,
    ) -> dict[str, Any]:
        norm_url, domain, display_name = normalize_target_url(url)
        initial_payload = {
            "agents": _initial_agents_state(),
            "media": {},
            "site": {"company_name": display_name, "domain": domain, "url": norm_url},
            "hn": {"stories": [], "points_total": 0, "comments_total": 0, "momentum_score": 0, "momentum_label": "pending"},
            "wiki": None,
            "quant": {},
            "ic": {},
            "warnings": [],
            "demo_mode": self.settings.demo_mode,
        }
        record = self.store.create_memo(
            memo_id=memo_id,
            url=norm_url,
            domain=domain,
            company_name=display_name,
            stage=stage,
            initial_payload=initial_payload,
        )
        task = asyncio.create_task(
            self._run_swarm(
                memo_id=memo_id,
                url=norm_url,
                domain=domain,
                display_name=display_name,
                stage=stage,
                overrides=overrides or {},
                payload=initial_payload,
            ),
            name=f"dealroom-{memo_id}",
        )
        self._tasks[memo_id] = task
        task.add_done_callback(lambda _t, mid=memo_id: self._tasks.pop(mid, None))
        return record

    async def cancel_all(self) -> None:
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _emit(
        self,
        memo_id: str,
        *,
        event_type: str,
        agent_id: str,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ev = self.store.append_event(
            memo_id,
            event_type=event_type,
            agent_id=agent_id,
            message=message,
            data=data,
        )
        for q in list(self._subscribers.get(memo_id, ())):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:
                pass
        return ev

    def _close_subscribers(self, memo_id: str) -> None:
        for q in list(self._subscribers.get(memo_id, ())):
            try:
                q.put_nowait(None)
            except asyncio.QueueFull:
                pass

    async def stream_events(self, memo_id: str) -> AsyncIterator[str]:
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=256)
        self._subscribers[memo_id].add(queue)
        last_seq = 0
        try:
            for ev in self.store.list_events(memo_id, after_seq=0):
                last_seq = max(last_seq, ev["seq"])
                yield _sse_frame(ev["event_type"], ev, event_id=ev["seq"])

            current = self.store.get_memo(memo_id)
            if current and current["status"] in {"completed", "failed"}:
                return

            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    current = self.store.get_memo(memo_id)
                    if current and current["status"] in {"completed", "failed"}:
                        break
                    continue

                if ev is None:
                    for tail in self.store.list_events(memo_id, after_seq=last_seq):
                        last_seq = max(last_seq, tail["seq"])
                        yield _sse_frame(tail["event_type"], tail, event_id=tail["seq"])
                    break

                if ev["seq"] <= last_seq:
                    continue
                last_seq = ev["seq"]
                yield _sse_frame(ev["event_type"], ev, event_id=ev["seq"])
                if ev["event_type"] in {"memo_completed", "memo_failed"}:
                    break
        finally:
            self._subscribers[memo_id].discard(queue)

    def _set_agent(
        self,
        memo_id: str,
        payload: dict[str, Any],
        agent_id: str,
        *,
        status: str,
        detail: str,
        duration_ms: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        updated_agent: dict[str, Any] = {}
        for agent in payload["agents"]:
            if agent["id"] == agent_id:
                agent["status"] = status
                agent["detail"] = detail
                if duration_ms is not None:
                    agent["duration_ms"] = round(duration_ms, 1)
                if extra:
                    agent.update(extra)
                updated_agent = dict(agent)
                break
        self._emit(
            memo_id,
            event_type="agent_update",
            agent_id=agent_id,
            message=detail,
            data={"agent": updated_agent},
        )
        return updated_agent

    async def _cache_screenshot(
        self,
        memo_id: str,
        kind: str,
        resp: dict[str, Any],
        *,
        width: int,
        height: int,
    ) -> dict[str, Any]:
        art_id, direct_url, content_type = _extract_primary_artifact(resp)
        cached = False
        filename = f"{kind}.png"
        if direct_url.startswith("data:"):
            decoded = decode_data_uri(direct_url)
            if decoded:
                self.store.save_artifact_bytes(memo_id, filename, decoded[0])
                cached = True
                content_type = decoded[1]
        elif art_id:
            fetched = await self.client.fetch_render_artifact_bytes(art_id, "capture.png")
            if fetched:
                self.store.save_artifact_bytes(memo_id, filename, fetched[0])
                cached = True
                content_type = fetched[1]

        return {
            "kind": kind,
            "url": f"./api/memos/{memo_id}/media/{kind}",
            "download_url": f"./api/memos/{memo_id}/media/{kind}?download=1",
            "artifact_id": art_id or None,
            "direct_url": direct_url if (direct_url and not direct_url.startswith("data:")) else None,
            "cached": cached,
            "content_type": content_type,
            "width": width,
            "height": height,
        }

    async def _run_swarm(
        self,
        *,
        memo_id: str,
        url: str,
        domain: str,
        display_name: str,
        stage: str,
        overrides: dict[str, float | None],
        payload: dict[str, Any],
    ) -> None:
        swarm_t0 = time.perf_counter()
        self.store.update_memo(memo_id, status="running", payload=payload)
        self._emit(
            memo_id,
            event_type="swarm_started",
            agent_id="orchestrator",
            message=f"Launching 5-agent parallel diligence swarm for {domain} ({stage})…",
            data={"domain": domain, "stage": stage, "url": url},
        )

        try:
            # ── Wave 1: Parallel Fan-Out across Browser Fleet, Signal Scout, and Quant Sandbox ──
            site_res, scout_res, quant_res = await asyncio.gather(
                self._agent_browser_fleet(memo_id, url, domain, display_name, payload),
                self._agent_signal_scout(memo_id, domain, display_name, payload),
                self._agent_quant_sandbox(memo_id, domain, stage, overrides, payload),
            )

            company_name = site_res.get("company_name") or display_name
            payload["site"] = site_res
            payload["hn"] = scout_res["hn"]
            payload["wiki"] = scout_res["wiki"]
            payload["quant"] = quant_res
            self.store.update_memo(
                memo_id,
                company_name=company_name,
                p50_arr_m=quant_res.get("year3_p50_m"),
                payload=payload,
            )

            # ── Wave 2: Parallel Bull vs. Bear IC Debate via b3os/default ──
            ic_res = await self._agent_ic_debate(
                memo_id=memo_id,
                stage=stage,
                site=site_res,
                hn=scout_res["hn"],
                wiki=scout_res["wiki"],
                quant=quant_res,
                payload=payload,
            )
            payload["ic"] = ic_res
            self.store.update_memo(
                memo_id,
                company_name=company_name,
                verdict=ic_res["verdict"],
                conviction_score=ic_res["conviction_score"],
                executive_summary=ic_res["executive_summary"],
                payload=payload,
            )

            # ── Wave 3: Executive IC Briefing Card PNG via B3IQ Render ──
            prelim_latency_ms = round((time.perf_counter() - swarm_t0) * 1000.0, 1)
            card_media = await self._agent_briefing_card(
                memo_id=memo_id,
                company_name=company_name,
                domain=domain,
                stage=stage,
                latency_ms=prelim_latency_ms,
                payload=payload,
            )
            if card_media:
                payload["media"]["briefing_card"] = card_media

            total_ms = round((time.perf_counter() - swarm_t0) * 1000.0, 1)
            payload["swarm_latency_ms"] = total_ms
            self.store.update_memo(
                memo_id,
                company_name=company_name,
                status="completed",
                verdict=ic_res["verdict"],
                conviction_score=ic_res["conviction_score"],
                p50_arr_m=quant_res.get("year3_p50_m"),
                swarm_latency_ms=total_ms,
                executive_summary=ic_res["executive_summary"],
                payload=payload,
                completed=True,
            )
            completed_memo = self.store.get_memo(memo_id) or {}
            self._emit(
                memo_id,
                event_type="memo_completed",
                agent_id="orchestrator",
                message=f"Swarm finished in {total_ms / 1000.0:.1f}s — {ic_res['verdict']} ({ic_res['conviction_score']:.0f}/100).",
                data={"memo": completed_memo},
            )
        except asyncio.CancelledError:
            self.store.update_memo(
                memo_id,
                status="failed",
                error={"code": "cancelled", "detail": "Diligence run was cancelled."},
            )
            raise
        except Exception as exc:
            err = {"code": "swarm_error", "detail": str(exc)[:400]}
            self.store.update_memo(memo_id, status="failed", error=err, payload=payload)
            self._emit(
                memo_id,
                event_type="memo_failed",
                agent_id="orchestrator",
                message=f"Swarm failed: {err['detail']}",
                data={"error": err},
            )
        finally:
            self._close_subscribers(memo_id)

    # ── Agent 1: Browser Fleet (Vision Scrape + Desktop & Mobile Screenshots) ──

    async def _agent_browser_fleet(
        self,
        memo_id: str,
        url: str,
        domain: str,
        display_name: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._set_agent(memo_id, payload, "browser_fleet", status="running", detail=f"Scraping {domain} + desktop/mobile captures…")

        if self.settings.demo_mode:
            await asyncio.sleep(0.18)
            fx = DEMO_FIXTURES.get(domain) or {
                "title": f"{display_name} — Product Platform",
                "description": f"{display_name} builds modern cloud software for engineering and product teams.",
                "markdown": f"# {display_name}\n\nModern developer and enterprise workflow software at {domain}.\n\n## Pricing\nFree tier, Team $20/seat, Enterprise SSO & SOC 2.",
            }
            site = extract_site_signals(
                markdown=fx["markdown"],
                url=url,
                domain=domain,
                fallback_name=display_name,
                metadata={"title": fx["title"], "description": fx["description"]},
            )
            for kind, w, h in (("desktop", 1280, 800), ("mobile", 390, 844)):
                png = generate_demo_png(width=w, height=h, kind=kind, domain=domain)
                self.store.save_artifact_bytes(memo_id, f"{kind}.png", png)
                payload["media"][kind] = {
                    "kind": kind,
                    "url": f"./api/memos/{memo_id}/media/{kind}",
                    "download_url": f"./api/memos/{memo_id}/media/{kind}?download=1",
                    "artifact_id": f"demo_{kind}_{memo_id}",
                    "direct_url": None,
                    "cached": True,
                    "content_type": "image/png",
                    "width": w,
                    "height": h,
                }
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._emit(memo_id, event_type="media_ready", agent_id="browser_fleet", message="Desktop & mobile captures cached.", data={"media": payload["media"], "site": site})
            self._set_agent(memo_id, payload, "browser_fleet", status="done", detail=f"Scraped + 2 captures", duration_ms=ms)
            return site

        async def _do_scrape() -> tuple[dict[str, Any] | None, str | None]:
            try:
                return await self.client.vision_scrape(url, only_main_content=True), None
            except B3IQError as exc:
                return None, f"vision/scrape: {exc.detail}"

        async def _do_shot(kind: str, w: int, h: int) -> tuple[str, dict[str, Any] | None, str | None]:
            try:
                resp = await self.client.render_url_screenshot(
                    url,
                    width=w,
                    height=h,
                    dpr=1,
                    fmt="png",
                    wait_until="networkidle",
                    wait_for_ms=1800,
                    metadata={"memo_id": memo_id, "kind": kind, "domain": domain},
                )
                return kind, resp, None
            except B3IQError as exc:
                return kind, None, f"render/{kind}: {exc.detail}"

        (scrape_resp, scrape_err), desktop_tup, mobile_tup = await asyncio.gather(
            _do_scrape(),
            _do_shot("desktop", 1280, 800),
            _do_shot("mobile", 390, 844),
        )

        if scrape_err:
            payload["warnings"].append({"agent": "browser_fleet", "detail": scrape_err})

        md = ""
        meta: dict[str, Any] = {}
        if isinstance(scrape_resp, dict):
            data_obj = scrape_resp.get("data") if isinstance(scrape_resp.get("data"), dict) else scrape_resp
            md = str(data_obj.get("markdown") or scrape_resp.get("markdown") or "")
            raw_meta = data_obj.get("metadata") or scrape_resp.get("metadata")
            if isinstance(raw_meta, dict):
                meta = raw_meta

        site = extract_site_signals(
            markdown=md,
            url=url,
            domain=domain,
            fallback_name=display_name,
            metadata=meta,
        )

        shots_ok = 0
        for kind, resp, err in (desktop_tup, mobile_tup):
            if err:
                payload["warnings"].append({"agent": "browser_fleet", "detail": err})
                continue
            if resp:
                w, h = (1280, 800) if kind == "desktop" else (390, 844)
                media_item = await self._cache_screenshot(memo_id, kind, resp, width=w, height=h)
                if media_item.get("cached") or media_item.get("direct_url") or media_item.get("artifact_id"):
                    payload["media"][kind] = media_item
                    shots_ok += 1

        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        self._emit(
            memo_id,
            event_type="media_ready",
            agent_id="browser_fleet",
            message=f"Captured {shots_ok}/2 viewports & {site['markdown_chars']:,} chars.",
            data={"media": payload["media"], "site": site},
        )
        self._set_agent(
            memo_id,
            payload,
            "browser_fleet",
            status="done" if (md or shots_ok > 0) else "warn",
            detail=f"{shots_ok}/2 captures · {site['markdown_chars']:,} chars",
            duration_ms=ms,
        )
        return site

    # ── Agent 2: HN & Market Scout (Keyless Action Packs) ────────────────────

    async def _agent_signal_scout(
        self,
        memo_id: str,
        domain: str,
        display_name: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._set_agent(memo_id, payload, "signal_scout", status="running", detail=f"Querying HN & Wikipedia packs…")

        if self.settings.demo_mode:
            await asyncio.sleep(0.14)
            fx = DEMO_FIXTURES.get(domain)
            stories = list(fx["hn_stories"]) if fx else [
                {
                    "title": f"Show HN: {display_name} ({domain}) — workflow automation",
                    "url": f"https://{domain}",
                    "hn_url": "https://news.ycombinator.com/item?id=41000001",
                    "points": 214,
                    "comments": 72,
                    "author": "founder",
                    "created_at": "2026-01-08",
                }
            ]
            wiki = fx.get("wiki") if fx else None
            pts = sum(s["points"] for s in stories)
            cmts = sum(s["comments"] for s in stories)
            m_score, m_label = compute_hn_momentum(pts, cmts, len(stories))
            hn_obj = {
                "stories": stories,
                "points_total": pts,
                "comments_total": cmts,
                "momentum_score": m_score,
                "momentum_label": m_label,
            }
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._set_agent(memo_id, payload, "signal_scout", status="done", detail=f"{len(stories)} HN · {pts:,} pts", duration_ms=ms)
            return {"hn": hn_obj, "wiki": wiki}

        async def _fetch_hn() -> list[dict[str, Any]]:
            stories: list[dict[str, Any]] = []
            try:
                res = await self.client.call_action(
                    "io.b3os/hacker-news/search@1",
                    {"query": domain, "hits_per_page": 8, "type": "story"},
                )
                stories = parse_hn_stories(res.output, limit=6)
            except B3IQError as exc:
                payload["warnings"].append({"agent": "signal_scout", "detail": f"hacker-news: {exc.detail}"})

            if len(stories) < 3 and display_name.lower() != domain.lower():
                try:
                    res2 = await self.client.call_action(
                        "io.b3os/hacker-news/search@1",
                        {"query": display_name, "hits_per_page": 8, "type": "story"},
                    )
                    more = parse_hn_stories(res2.output, limit=6)
                    seen = {s["title"].lower() for s in stories}
                    for s in more:
                        if s["title"].lower() not in seen:
                            stories.append(s)
                            seen.add(s["title"].lower())
                    stories.sort(key=lambda x: (x["points"], x["comments"]), reverse=True)
                    stories = stories[:6]
                except B3IQError:
                    pass
            return stories

        async def _fetch_wiki() -> dict[str, Any] | None:
            try:
                s_res = await self.client.call_action(
                    "io.b3os/wikipedia/search@1",
                    {"query": f"{display_name} software", "limit": 3},
                )
                results = (s_res.output or {}).get("results") if isinstance(s_res.output, dict) else []
                chosen_title = None
                brand_l = display_name.lower()
                if isinstance(results, list):
                    for item in results:
                        if not isinstance(item, dict):
                            continue
                        t = str(item.get("title") or "")
                        if brand_l in t.lower() or domain.split(".")[0].lower() in t.lower():
                            chosen_title = t
                            break
                if chosen_title:
                    sum_res = await self.client.call_action(
                        "io.b3os/wikipedia/get-summary@1",
                        {"title": chosen_title},
                    )
                    return parse_wikipedia_context(s_res.output, sum_res.output)
            except B3IQError as exc:
                payload["warnings"].append({"agent": "signal_scout", "detail": f"wikipedia: {exc.detail}"})
            return None

        stories, wiki = await asyncio.gather(_fetch_hn(), _fetch_wiki())
        pts = sum(s["points"] for s in stories)
        cmts = sum(s["comments"] for s in stories)
        m_score, m_label = compute_hn_momentum(pts, cmts, len(stories))
        hn_obj = {
            "stories": stories,
            "points_total": pts,
            "comments_total": cmts,
            "momentum_score": m_score,
            "momentum_label": m_label,
        }
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        self._set_agent(
            memo_id,
            payload,
            "signal_scout",
            status="done",
            detail=f"{len(stories)} HN · {pts:,} pts" + (" · Wiki" if wiki else ""),
            duration_ms=ms,
        )
        return {"hn": hn_obj, "wiki": wiki}

    # ── Agent 3: Firecracker Quant Sandbox (egress: deny Monte Carlo) ────────

    async def _agent_quant_sandbox(
        self,
        memo_id: str,
        domain: str,
        stage: str,
        overrides: dict[str, float | None],
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._set_agent(
            memo_id,
            payload,
            "quant_sandbox",
            status="running",
            detail="Booting egress:deny Firecracker microVM (2,000 paths)…",
        )
        sim_inputs = build_sim_inputs(
            domain=domain,
            stage=stage,
            starting_arr_m=overrides.get("starting_arr_m"),
            annual_growth_pct=overrides.get("annual_growth_pct"),
            nrr_pct=overrides.get("nrr_pct"),
            monthly_burn_m=overrides.get("monthly_burn_m"),
            paths=2000,
        )
        script_src = build_sandbox_script()

        if self.settings.demo_mode:
            await asyncio.sleep(0.22)
            result, stdout, _ = run_local_monte_carlo(sim_inputs)
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            result["audit"] = {
                "execution_mode": "demo_deterministic",
                "sandbox_id": f"sbx_demo_{memo_id[-6:]}",
                "egress": "deny",
                "verified_in_firecracker": False,
                "stdout": stdout,
                "script": script_src,
                "duration_ms": ms,
            }
            self._emit(memo_id, event_type="quant_ready", agent_id="quant_sandbox", message=f"2,000 paths → P50 ${result['year3_p50_m']:.1f}M", data={"quant": result})
            self._set_agent(memo_id, payload, "quant_sandbox", status="done", detail=f"P50 ${result['year3_p50_m']:.1f}M · 2k paths", duration_ms=ms)
            return result

        sandbox_id: str | None = None
        fallback_reason: str | None = None
        result: dict[str, Any] | None = None
        stdout_text = ""
        stderr_text = ""

        try:
            sbx = await self.client.create_quant_sandbox(
                vcpu=1,
                memory_mib=512,
                metadata={"memo_id": memo_id, "domain": domain},
            )
            sandbox_id = str(sbx.get("id") or sbx.get("sandbox_id") or "").strip() or None
            if not sandbox_id:
                raise B3IQError(status=502, code="missing_sandbox_id", detail="Sandbox creation returned no id", endpoint="/v1/sandboxes")

            await asyncio.gather(
                self.client.write_sandbox_file(sandbox_id, "/workspace/monte_carlo.py", script_src),
                self.client.write_sandbox_file(sandbox_id, "/workspace/inputs.json", json.dumps(sim_inputs)),
            )
            exec_res = await self.client.exec_sandbox(
                sandbox_id,
                ["python3", "/workspace/monte_carlo.py", "/workspace/inputs.json"],
                cwd="/workspace",
                timeout_ms=25_000,
            )
            stdout_text = exec_res.stdout
            stderr_text = exec_res.stderr
            parsed = parse_sandbox_quant_stdout(exec_res.stdout)
            if exec_res.exit_code == 0 and parsed is not None:
                result = parsed
            else:
                fallback_reason = f"exec exit={exec_res.exit_code}: {exec_res.stderr[:180]}"
        except B3IQError as exc:
            fallback_reason = f"{exc.code}: {exc.detail}"
        except Exception as exc:
            fallback_reason = str(exc)[:200]
        finally:
            if sandbox_id:
                try:
                    await self.client.delete_sandbox(sandbox_id)
                except Exception:
                    pass

        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if result is not None:
            clean_stdout = stdout_text.split("<!--QUANT_JSON_START-->", 1)[0].strip()
            result["audit"] = {
                "execution_mode": "firecracker_sandbox",
                "sandbox_id": sandbox_id,
                "egress": "deny",
                "verified_in_firecracker": True,
                "stdout": clean_stdout,
                "stderr": stderr_text.strip(),
                "script": script_src,
                "duration_ms": ms,
            }
            detail_msg = f"P50 ${result['year3_p50_m']:.1f}M · Firecracker"
        else:
            result, local_stdout, _ = run_local_monte_carlo(sim_inputs)
            if fallback_reason:
                payload["warnings"].append({"agent": "quant_sandbox", "detail": f"Sandbox fallback used ({fallback_reason})"})
            result["audit"] = {
                "execution_mode": "deterministic_fallback",
                "sandbox_id": sandbox_id,
                "egress": "deny",
                "verified_in_firecracker": False,
                "fallback_reason": fallback_reason,
                "stdout": local_stdout,
                "stderr": stderr_text.strip(),
                "script": script_src,
                "duration_ms": ms,
            }
            detail_msg = f"P50 ${result['year3_p50_m']:.1f}M · fallback"

        self._emit(memo_id, event_type="quant_ready", agent_id="quant_sandbox", message=detail_msg, data={"quant": result})
        self._set_agent(memo_id, payload, "quant_sandbox", status="done", detail=detail_msg, duration_ms=ms)
        return result

    # ── Agent 4: Parallel Bull vs. Bear IC Debate (b3os/default) ─────────────

    async def _agent_ic_debate(
        self,
        *,
        memo_id: str,
        stage: str,
        site: dict[str, Any],
        hn: dict[str, Any],
        wiki: dict[str, Any] | None,
        quant: dict[str, Any],
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._set_agent(memo_id, payload, "ic_debate", status="running", detail="Running parallel Bull vs. Bear IC agents…")

        stories = hn.get("stories") or []
        hn_score = float(hn.get("momentum_score") or 40.0)

        if self.settings.demo_mode:
            await asyncio.sleep(0.20)
            ic = merge_ic_debate_results(
                bull_raw=None,
                bear_raw=None,
                site=site,
                hn_stories=stories,
                hn_momentum_score=hn_score,
                quant=quant,
                stage=stage,
                wiki=wiki,
            )
            ic["model"] = f"{self.settings.b3iq_model} (demo)"
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._set_agent(memo_id, payload, "ic_debate", status="done", detail=f"{ic['verdict']} · {ic['conviction_score']:.0f}/100", duration_ms=ms)
            return ic

        hn_brief = "\n".join(
            f"- {s['title']} ({s['points']} pts, {s['comments']} comments)"
            for s in stories[:5]
        ) or "No high-signal HN threads returned."

        wiki_brief = f"{wiki['title']}: {wiki['extract']}" if isinstance(wiki, dict) and wiki.get("extract") else "None"

        evidence_packet = (
            f"Company: {site['company_name']} ({site['domain']})\n"
            f"Stage: {stage}\n"
            f"Live Headline: {site['headline']}\n"
            f"Pricing Signals: {', '.join(site.get('pricing_signals') or [])} | Detected Prices: {', '.join(site.get('detected_prices') or []) or 'None'}\n"
            f"Product Signals: {', '.join(site.get('product_signals') or [])}\n"
            f"Site Excerpt:\n{str(site.get('excerpt') or '')[:2200]}\n\n"
            f"Hacker News ({hn.get('points_total', 0)} pts across {len(stories)} stories):\n{hn_brief}\n\n"
            f"Wikipedia: {wiki_brief}\n\n"
            f"Firecracker 2,000-Path Monte Carlo ARR:\n"
            f"- Starting ARR: ${quant.get('assumptions', {}).get('starting_arr_m')}M\n"
            f"- 3Y P10 / P50 / P90 ARR: ${quant.get('year3_p10_m')}M / ${quant.get('year3_p50_m')}M / ${quant.get('year3_p90_m')}M\n"
            f"- Median Burn Multiple: {quant.get('implied_burn_multiple')}x | Modeled NRR: {quant.get('median_nrr_pct')}%\n"
        )

        bull_messages = [
            {
                "role": "system",
                "content": (
                    "You are a Sequoia/Benchmark general partner writing the Bull Thesis for an IC memo. "
                    "Be razor-sharp, concrete, and cite exact facts from the site capture, HN threads, and Monte Carlo numbers. "
                    "No hype adjectives or filler. Return ONLY valid JSON matching:\n"
                    '{"executive_summary":"1-2 tight sentences","bull_points":[{"claim":"<=120 chars","evidence":"<=180 chars citing concrete fact/number"}],"scores":{"market":0-100,"product_moat":0-100,"distribution":0-100,"community_signal":0-100,"unit_economics":0-100}}'
                ),
            },
            {"role": "user", "content": f"Write exactly 3 sharp bull_points and score all 5 axes.\n\n{evidence_packet}"},
        ]

        bear_messages = [
            {
                "role": "system",
                "content": (
                    "You are a skeptical IC partner writing the Bear Kill Risks for a VC diligence memo. "
                    "Surface real commercial, moat, incumbent-bundling, pricing, or downside-tail risks grounded strictly in the provided facts. "
                    "No generic boilerplate. Return ONLY valid JSON matching:\n"
                    '{"bear_points":[{"claim":"<=120 chars","evidence":"<=180 chars citing concrete risk/number"}],"scores":{"market":0-100,"product_moat":0-100,"distribution":0-100,"community_signal":0-100,"unit_economics":0-100}}'
                ),
            },
            {"role": "user", "content": f"Write exactly 3 sharp bear_points and conservatively score all 5 axes.\n\n{evidence_packet}"},
        ]

        async def _call_chat(msgs: list[dict[str, str]], label: str) -> tuple[str | None, str | None]:
            try:
                res = await self.client.chat_completion(msgs, temperature=0.2, max_tokens=1100)
                return res.content, res.model
            except B3IQError as exc:
                payload["warnings"].append({"agent": "ic_debate", "detail": f"{label}: {exc.detail}"})
                return None, None

        (bull_raw, bull_model), (bear_raw, bear_model) = await asyncio.gather(
            _call_chat(bull_messages, "bull_agent"),
            _call_chat(bear_messages, "bear_agent"),
        )

        ic = merge_ic_debate_results(
            bull_raw=bull_raw,
            bear_raw=bear_raw,
            site=site,
            hn_stories=stories,
            hn_momentum_score=hn_score,
            quant=quant,
            stage=stage,
            wiki=wiki,
        )
        ic["model"] = bull_model or bear_model or f"{self.settings.b3iq_model} (fallback)"
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        self._set_agent(
            memo_id,
            payload,
            "ic_debate",
            status="done",
            detail=f"{ic['verdict']} · {ic['conviction_score']:.0f}/100",
            duration_ms=ms,
        )
        return ic

    # ── Agent 5: IC Briefing Card Director (B3IQ Render) ─────────────────────

    async def _agent_briefing_card(
        self,
        *,
        memo_id: str,
        company_name: str,
        domain: str,
        stage: str,
        latency_ms: float,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        t0 = time.perf_counter()
        self._set_agent(memo_id, payload, "briefing_card", status="running", detail="Rendering 1200×675 IC Briefing Card PNG…")

        memo_snapshot = {
            "id": memo_id,
            "company_name": company_name,
            "domain": domain,
            "stage": stage,
            "swarm_latency_ms": latency_ms,
            "payload": payload,
        }
        card_html = build_ic_briefing_card_html(memo_snapshot)

        if self.settings.demo_mode:
            await asyncio.sleep(0.14)
            png = generate_demo_png(width=1200, height=675, kind="briefing_card", domain=domain)
            self.store.save_artifact_bytes(memo_id, "briefing_card.png", png)
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._set_agent(memo_id, payload, "briefing_card", status="done", detail="IC Card PNG ready", duration_ms=ms)
            return {
                "kind": "briefing_card",
                "url": f"./api/memos/{memo_id}/media/briefing_card",
                "download_url": f"./api/memos/{memo_id}/media/briefing_card?download=1",
                "artifact_id": f"demo_card_{memo_id}",
                "direct_url": None,
                "cached": True,
                "content_type": "image/png",
                "width": 1200,
                "height": 675,
            }

        try:
            shot = await self.client.render_html_screenshot(
                card_html,
                width=1200,
                height=675,
                dpr=2,
                fmt="png",
                theme="light",
                metadata={"memo_id": memo_id, "kind": "briefing_card", "domain": domain},
            )
            card_media = await self._cache_screenshot(memo_id, "briefing_card", shot, width=1200, height=675)
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._set_agent(memo_id, payload, "briefing_card", status="done", detail="2× PNG rendered", duration_ms=ms)
            return card_media
        except B3IQError as exc:
            payload["warnings"].append({"agent": "briefing_card", "detail": f"render/briefing_card: {exc.detail}"})
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._set_agent(memo_id, payload, "briefing_card", status="warn", detail="Card render skipped", duration_ms=ms)
            return None
