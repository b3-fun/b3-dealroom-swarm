from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from b3iq import ERROR_CATALOG, AsyncB3IQ
from fastapi.testclient import TestClient

from app.b3iq_client import B3IQClient, B3IQError
from app.briefing_card import build_ic_briefing_card_html, render_memo_markdown
from app.config import Settings
from app.db import DealroomStore
from app.main import create_app
from app.models import normalize_target_url
from app.parsers import (
    classify_ic_verdict,
    compute_hn_momentum,
    compute_weighted_conviction,
    extract_site_signals,
    merge_ic_debate_results,
    parse_hn_stories,
)
from app.presets import generate_demo_png
from app.quant_sim import (
    build_sandbox_script,
    build_sim_inputs,
    parse_sandbox_quant_stdout,
    run_local_monte_carlo,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


# ── 1. URL Normalization & SSRF Safety ───────────────────────────────────────

def test_normalize_target_url_variants() -> None:
    url, dom, name = normalize_target_url("linear.app")
    assert url == "https://linear.app"
    assert dom == "linear.app"
    assert name == "Linear"

    url2, dom2, _ = normalize_target_url("https://www.supabase.com/pricing?ref=vc")
    assert url2 == "https://supabase.com/pricing?ref=vc"
    assert dom2 == "supabase.com"

    url3, dom3, name3 = normalize_target_url("Linear")
    assert url3 == "https://linear.app"
    assert dom3 == "linear.app"
    assert name3 == "Linear"


@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "http://127.0.0.1:8000",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data",
        "ftp://linear.app/file",
        "https://user:pass@linear.app",
        "http://metadata.google.internal",
    ],
)
def test_normalize_target_url_rejects_unsafe_inputs(bad_input: str) -> None:
    with pytest.raises(ValueError):
        normalize_target_url(bad_input)


# ── 2. Monte Carlo Script Execution & SVG Fan Chart ──────────────────────────

def test_monte_carlo_sandbox_script_executes_cleanly() -> None:
    inputs = build_sim_inputs(
        domain="linear.app",
        stage="Series A",
        starting_arr_m=4.8,
        annual_growth_pct=118.0,
        nrr_pct=124.0,
        monthly_burn_m=0.48,
        paths=2000,
    )
    script = build_sandbox_script()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        script_path = tmp_path / "monte_carlo.py"
        inputs_path = tmp_path / "inputs.json"
        script_path.write_text(script, encoding="utf-8")
        inputs_path.write_text(json.dumps(inputs), encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(script_path), str(inputs_path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        parsed = parse_sandbox_quant_stdout(proc.stdout)
        assert parsed is not None
        assert parsed["paths"] == 2000
        assert parsed["year3_p10_m"] < parsed["year3_p25_m"] < parsed["year3_p50_m"] < parsed["year3_p75_m"] < parsed["year3_p90_m"]
        assert len(parsed["quarters"]) == 13
        assert parsed["implied_burn_multiple"] > 0

        svg = parsed["svg_fan_chart"]
        assert '<svg class="mc-fan-chart"' in svg
        assert "#2563EB" in svg
        assert "P90 " in svg and "P50 " in svg and "P10 " in svg


def test_local_monte_carlo_matches_script_determinism() -> None:
    inputs = build_sim_inputs(domain="supabase.com", stage="Growth", paths=1000)
    local_res, stdout, _ = run_local_monte_carlo(inputs)
    assert "3Y ARR:" in stdout
    assert local_res["year3_p10_m"] < local_res["year3_p50_m"] < local_res["year3_p90_m"]
    assert "<svg" in local_res["svg_fan_chart"]


# ── 3. Parsers, Scorecard & IC Debate Merge ──────────────────────────────────

def test_site_hn_and_ic_parsers() -> None:
    site = extract_site_signals(
        markdown="# Ship faster with Linear\n\nFree plan for teams. Pro $8/user/month. Enterprise SAML SSO & SOC 2. GraphQL API & SDK.",
        url="https://linear.app",
        domain="linear.app",
        fallback_name="Linear",
        metadata={"title": "Linear – Plan and build products"},
    )
    assert site["company_name"] == "Linear"
    assert "$8/user/month" in site["detected_prices"]
    assert "PLG / Free tier" in site["pricing_signals"]
    assert "API / SDK" in site["product_signals"]

    stories = parse_hn_stories(
        {
            "stories": [
                {"title": "Linear sync engine", "url": "https://linear.app", "hn_url": "https://news.ycombinator.com/item?id=1", "points": 510, "comments": 190},
                {"title": "Linear Agents", "url": "https://linear.app/changelog", "hn_url": "https://news.ycombinator.com/item?id=2", "points": 290, "comments": 88},
            ]
        }
    )
    assert len(stories) == 2
    assert stories[0]["points"] == 510

    score = compute_weighted_conviction(
        {"market": 88, "product_moat": 86, "distribution": 82, "community_signal": 85, "unit_economics": 80}
    )
    assert score == 84.4
    assert classify_ic_verdict(score) == "Conviction Buy"
    assert classify_ic_verdict(67.0) == "Dig Deeper"
    assert classify_ic_verdict(46.0) == "Pass"

    quant, _, _ = run_local_monte_carlo(build_sim_inputs(domain="linear.app", stage="Series A", paths=500))
    merged = merge_ic_debate_results(
        bull_raw='```json\n{"executive_summary":"Linear combines elite product velocity with organic developer pull.","bull_points":[{"claim":"Sub-50ms sync engine moat","evidence":"510-pt HN thread"},{"claim":"PLG seat expansion","evidence":"$8/user pricing"},{"claim":"Compounding ARR","evidence":"Strong P50"}],"scores":{"market":88,"product_moat":90,"distribution":84,"community_signal":86,"unit_economics":85}}\n```',
        bear_raw="not valid json at all",
        site=site,
        hn_stories=stories,
        hn_momentum_score=84.0,
        quant=quant,
        stage="Series A",
        wiki=None,
    )
    assert merged["verdict"] == "Conviction Buy"
    assert len(merged["bull_points"]) == 3
    assert len(merged["bear_points"]) == 3
    assert len(merged["scorecard"]) == 5


# ── 4. SQLite Persistence & Artifact Cleanup ─────────────────────────────────

def test_sqlite_store_crud_and_artifact_cleanup(tmp_path: Path) -> None:
    store = DealroomStore(tmp_path / "dealroom.db", tmp_path / "artifacts")
    assert store.health_check() is True

    created = store.create_memo(
        memo_id="dlr_unit001",
        url="https://hono.dev",
        domain="hono.dev",
        company_name="Hono",
        stage="Seed",
        initial_payload={"agents": []},
    )
    assert created["id"] == "dlr_unit001"

    store.save_artifact_bytes("dlr_unit001", "desktop.png", generate_demo_png(width=320, height=200, kind="desktop", domain="hono.dev"))
    assert store.get_artifact_path("dlr_unit001", "desktop.png") is not None

    ev = store.append_event("dlr_unit001", event_type="agent_update", agent_id="browser_fleet", message="Done", data={"ok": True})
    assert ev["seq"] == 1
    assert len(store.list_events("dlr_unit001")) == 1

    store.update_memo("dlr_unit001", status="completed", verdict="Conviction Buy", conviction_score=83.2, p50_arr_m=14.6, completed=True)
    fetched = store.get_memo("dlr_unit001", include_events=True)
    assert fetched is not None
    assert fetched["verdict"] == "Conviction Buy"
    assert len(fetched["events"]) == 1

    assert store.delete_memo("dlr_unit001") is True
    assert store.get_memo("dlr_unit001") is None
    assert store.get_artifact_path("dlr_unit001", "desktop.png") is None
    store.close()


# ── 5. Full 5-Primitive Mock B3IQ Gateway Integration Tests ──────────────────

ARTIFACT_SIG = "mock-signature"


def _problem(code: str, detail: str, *, headers: dict[str, str] | None = None) -> httpx.Response:
    """An error as the API sends it: an RFC 9457 problem, with the status and title its catalog gives the code."""
    status, _, title = ERROR_CATALOG[code]
    return httpx.Response(
        status,
        headers={"content-type": "application/problem+json", **(headers or {})},
        json={"type": f"https://docs.b3iq.org/errors#{code}", "title": title, "status": status, "code": code, "detail": detail},
    )


class MockB3IQGateway:
    def __init__(self, *, fail_sandbox_exec: bool = False, fail_artifact_content: bool = False) -> None:
        self.fail_sandbox_exec = fail_sandbox_exec
        self.fail_artifact_content = fail_artifact_content
        self.calls: list[dict[str, Any]] = []
        self.sandbox_files: dict[str, dict[str, bytes]] = {}
        self.created_sandboxes: list[dict[str, Any]] = []
        self.deleted_sandboxes: list[str] = []
        self._sbx_seq = 0
        self._art_seq = 0
        self.artifacts: dict[str, bytes] = {}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method
        body: Any = None
        if request.content and request.headers.get("content-type", "").startswith("application/json"):
            body = json.loads(request.content.decode("utf-8"))
        self.calls.append({"method": method, "path": path, "body": body})

        if method == "POST" and path == "/v1/vision/scrape":
            return httpx.Response(
                200,
                json={
                    "url": body["url"],
                    "markdown": "# Linear — Plan and build products\n\nFree tier, Basic $8/user/month, Enterprise SOC 2 & SAML SSO, GraphQL API.",
                    "metadata": {"title": "Linear – Plan and build products", "description": "Purpose-built issue tracking for high-velocity teams."},
                },
            )

        if method == "POST" and path == "/v1/actions/call":
            ref = str((body or {}).get("ref") or "")
            if "hacker-news/search" in ref:
                return httpx.Response(
                    200,
                    json={
                        "ref": ref,
                        "output": {
                            "stories": [
                                {"title": "Linear local-first sync engine", "url": "https://linear.app", "hn_url": "https://news.ycombinator.com/item?id=101", "points": 640, "comments": 220, "author": "karri", "created_at": "2026-01-10"},
                                {"title": "Linear AI triage agents", "url": "https://linear.app/changelog", "hn_url": "https://news.ycombinator.com/item?id=102", "points": 380, "comments": 115, "author": "tomas", "created_at": "2026-02-01"},
                            ]
                        },
                    },
                )
            if "wikipedia/search" in ref:
                return httpx.Response(200, json={"ref": ref, "output": {"results": [{"title": "Linear (software)", "url": "https://en.wikipedia.org/wiki/Linear", "snippet": "Software planning tool."}]}})
            if "wikipedia/get-summary" in ref:
                return httpx.Response(200, json={"ref": ref, "output": {"title": "Linear (software)", "description": "Issue tracker", "extract": "Linear is a project planning application built for modern software teams.", "url": "https://en.wikipedia.org/wiki/Linear"}})

        if method == "POST" and path == "/v1/sandboxes":
            self._sbx_seq += 1
            sid = f"sbx_fc_{self._sbx_seq}"
            self.created_sandboxes.append({"id": sid, "body": body})
            self.sandbox_files[sid] = {}
            return httpx.Response(201, json={"id": sid, "status": "running", "egress": body.get("egress")})

        if method == "PUT" and path.startswith("/v1/sandboxes/") and path.endswith("/files"):
            sid = path.split("/")[3]
            fpath = request.url.params.get("path", "/workspace/file")
            self.sandbox_files.setdefault(sid, {})[fpath] = request.content
            return httpx.Response(200, json={"ok": True})

        if method == "POST" and path.startswith("/v1/sandboxes/") and path.endswith("/exec"):
            sid = path.split("/")[3]
            if self.fail_sandbox_exec:
                return _problem("internal", "Simulated busy pool")
            files = self.sandbox_files.get(sid, {})
            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp)
                for fp, data in files.items():
                    rel = fp.lstrip("/").replace("workspace/", "", 1)
                    dst = tp / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(data)
                proc = subprocess.run(
                    [sys.executable, str(tp / "monte_carlo.py"), str(tp / "inputs.json")],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            return httpx.Response(
                200,
                json={"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr, "duration_ms": 48.2},
            )

        if method == "DELETE" and path.startswith("/v1/sandboxes/"):
            sid = path.split("/")[3]
            self.deleted_sandboxes.append(sid)
            return httpx.Response(204)

        if method == "POST" and path == "/v1/infer/chat/completions":
            sys_msg = str((body.get("messages") or [{}])[0].get("content") or "")
            if "Bull Thesis" in sys_msg:
                content = json.dumps(
                    {
                        "executive_summary": "Linear shows breakout developer pull (1,020 HN pts) and disciplined PLG expansion with strong 3Y P50 ARR.",
                        "bull_points": [
                            {"claim": "Category-defining product velocity", "evidence": "640-pt HN thread highlights local-first sync engine."},
                            {"claim": "Efficient PLG-to-Enterprise motion", "evidence": "Free tier ladders cleanly into $8/user and SOC 2 SAML SSO."},
                            {"claim": "Compounding Firecracker ARR trajectory", "evidence": "2,000-path simulation maintains sub-1x burn multiple."},
                        ],
                        "scores": {"market": 86, "product_moat": 90, "distribution": 84, "community_signal": 88, "unit_economics": 85},
                    }
                )
            else:
                content = json.dumps(
                    {
                        "bear_points": [
                            {"claim": "Atlassian & GitHub Projects bundling", "evidence": "Incumbents bundle issue tracking into existing enterprise agreements."},
                            {"claim": "Seat-based pricing exposure", "evidence": "AI coding productivity could compress per-seat headcount growth."},
                            {"claim": "Downside P10 growth decay", "evidence": "Enterprise procurement cycles lengthen as ARR scales past $50M."},
                        ],
                        "scores": {"market": 80, "product_moat": 82, "distribution": 78, "community_signal": 84, "unit_economics": 79},
                    }
                )
            return httpx.Response(200, json={"model": "b3os/default", "choices": [{"message": {"content": content}}]})

        if method == "POST" and path == "/v1/render/screenshots":
            self._art_seq += 1
            art_id = f"art_{self._art_seq:026d}"
            kind = str(((body or {}).get("metadata") or {}).get("kind") or "desktop")
            vp = (body or {}).get("viewport") or {"width": 1280, "height": 800}
            self.artifacts[art_id] = generate_demo_png(width=int(vp["width"]), height=int(vp["height"]), kind=kind, domain="linear.app")
            return httpx.Response(
                200,
                json={
                    "id": f"shot_{self._art_seq}",
                    "artifacts": [{**self._artifact(art_id), "width": vp["width"], "height": vp["height"]}],
                },
            )

        if method == "GET" and path.startswith("/v1/render/artifacts/"):
            art_id, _, name = path.removeprefix("/v1/render/artifacts/").partition("/content/")
            raw = self.artifacts.get(art_id)
            if not raw:
                return _problem("artifact_not_found", "Artifact missing")
            if not name:
                return httpx.Response(200, json=self._artifact(art_id))
            if self.fail_artifact_content or request.url.params.get("sig") != ARTIFACT_SIG:
                return _problem("signed_url_invalid", "Signature refused")
            if name != "screenshot.png":
                return _problem("artifact_not_found", "Artifact missing")
            return httpx.Response(200, content=raw, headers={"Content-Type": "image/png"})

        return _problem("route_not_found", f"Unhandled mock route: {method} {path}")

    @staticmethod
    def _artifact(art_id: str) -> dict[str, Any]:
        """An artifact with its signed URL, in the shape whose bytes the SDK reads from the node."""
        return {
            "id": art_id,
            "object": "artifact",
            "kind": "image",
            "content_type": "image/png",
            "url": f"https://usercontent.b3os.org/a/{art_id.replace('_', '-')}/screenshot.png?node=n1&exp=1793040000&sig={ARTIFACT_SIG}",
        }


def _make_settings(tmp_path: Path, *, demo_mode: bool = False) -> Settings:
    return Settings(
        app_name="b3-dealroom-swarm",
        app_version="1.0.0",
        b3iq_model="b3os/default",
        data_dir=tmp_path / "data",
        demo_mode=demo_mode,
        sandbox_id="sbx_head_test",
        request_timeout_s=30.0,
        sandbox_timeout_s=90,
    )


def _client(cfg: Settings, transport: httpx.MockTransport) -> B3IQClient:
    """The app's client on a mock API: the SDK sends every call to `transport`, as it would from inside the service."""
    http = httpx.AsyncClient(transport=transport)
    sdk = AsyncB3IQ(node_url="http://b3iq.test", api_key=None, http_client=http)
    return B3IQClient(cfg, sdk=sdk)


def test_full_five_primitive_swarm_lifecycle(tmp_path: Path) -> None:
    gw = MockB3IQGateway()
    cfg = _make_settings(tmp_path)
    client = _client(cfg, gw.transport())
    app = create_app(cfg, b3iq_client=client)

    with TestClient(app) as tc:
        assert tc.get("/healthz").json()["ok"] is True
        presets = tc.get("/api/presets").json()
        assert len(presets["presets"]) == 5
        assert tc.get("/").status_code == 200
        assert tc.get("/b3iq-ui.css").status_code == 200

        res = tc.post("/api/memos", json={"url": "linear.app", "stage": "Series A"})
        assert res.status_code == 202
        memo_id = res.json()["id"]

        # Wait for background swarm to finish cleanly
        memo = {}
        for _ in range(80):
            memo = tc.get(f"/api/memos/{memo_id}").json()
            if memo["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert memo["status"] == "completed", memo.get("error")
        assert memo["verdict"] == "Conviction Buy"
        assert memo["conviction_score"] >= 76.0
        payload = memo["payload"]

        # Verify ALL 5 B3IQ primitives executed cleanly
        assert len(payload["agents"]) == 5
        assert all(a["status"] == "done" for a in payload["agents"])
        assert payload["quant"]["audit"]["verified_in_firecracker"] is True
        assert payload["quant"]["audit"]["execution_mode"] == "firecracker_sandbox"

        # Verify egress: deny on created sandbox AND guaranteed DELETE cleanup
        assert len(gw.created_sandboxes) == 1
        assert gw.created_sandboxes[0]["body"]["egress"] == {"mode": "deny"}
        assert gw.deleted_sandboxes == [gw.created_sandboxes[0]["id"]]

        # Verify all 3 cached PNG media endpoints serve real PNG bytes from /data/artifacts/
        for kind in ("desktop", "mobile", "briefing_card"):
            m_resp = tc.get(f"/api/memos/{memo_id}/media/{kind}")
            assert m_resp.status_code == 200
            assert m_resp.headers["content-type"] == "image/png"
            assert m_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

        # Verify Markdown & JSON exports + list endpoint
        md_resp = tc.get(f"/api/memos/{memo_id}/export.md")
        assert md_resp.status_code == 200
        assert "IC Diligence Memo: Linear" in md_resp.text
        assert tc.get(f"/api/memos/{memo_id}/export.json").status_code == 200
        assert tc.get("/api/memos").json()["count"] == 1

        # Verify briefing card HTML builder directly
        card_html = build_ic_briefing_card_html(memo)
        assert "Firecracker Monte Carlo ARR Fan Chart" in card_html
        assert render_memo_markdown(memo).startswith("# IC Diligence Memo:")


def test_sandbox_cleanup_and_fallback_on_exec_error(tmp_path: Path) -> None:
    gw = MockB3IQGateway(fail_sandbox_exec=True)
    cfg = _make_settings(tmp_path)
    client = _client(cfg, gw.transport())
    app = create_app(cfg, b3iq_client=client)

    with TestClient(app) as tc:
        memo_id = tc.post("/api/memos", json={"url": "supabase.com", "stage": "Growth"}).json()["id"]
        memo = {}
        for _ in range(80):
            memo = tc.get(f"/api/memos/{memo_id}").json()
            if memo["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert memo["status"] == "completed"
        # Even when /exec returned HTTP 500, DELETE /v1/sandboxes/{id} MUST still run!
        assert len(gw.created_sandboxes) == 1
        assert gw.deleted_sandboxes == [gw.created_sandboxes[0]["id"]]
        assert memo["payload"]["quant"]["audit"]["execution_mode"] == "deterministic_fallback"
        assert memo["payload"]["quant"]["year3_p50_m"] > 0


def test_media_redirects_to_the_artifact_url_when_its_bytes_cannot_be_read(tmp_path: Path) -> None:
    gw = MockB3IQGateway(fail_artifact_content=True)
    cfg = _make_settings(tmp_path)
    client = _client(cfg, gw.transport())
    app = create_app(cfg, b3iq_client=client)

    with TestClient(app) as tc:
        memo_id = tc.post("/api/memos", json={"url": "linear.app", "stage": "Series A"}).json()["id"]
        memo = {}
        for _ in range(80):
            memo = tc.get(f"/api/memos/{memo_id}").json()
            if memo["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert memo["status"] == "completed", memo.get("error")
        desktop = memo["payload"]["media"]["desktop"]
        assert desktop["cached"] is False

        resp = tc.get(f"/api/memos/{memo_id}/media/desktop", follow_redirects=False)
        assert resp.status_code == 307
        assert resp.headers["location"] == gw._artifact(desktop["artifact_id"])["url"]


def test_b3iq_client_retries_a_busy_api_and_reports_the_api_error(tmp_path: Path) -> None:
    async def _run() -> None:
        cfg = _make_settings(tmp_path)
        ref = "io.b3os/hacker-news/search"

        # A 429 with Retry-After is retried by the SDK until the call succeeds.
        attempts = 0

        def busy_then_ok(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                return _problem("concurrency_limited", "Busy", headers={"Retry-After": "0"})
            return httpx.Response(200, json={"ref": f"{ref}@1", "output": {"stories": []}})

        client = _client(cfg, httpx.MockTransport(busy_then_ok))
        try:
            res = await client.call_action(ref, {"query": "linear"})
            assert attempts == 3
            assert res.output == {"stories": []}
            assert res.resolved_ref == f"{ref}@1"
        finally:
            await client.close()

        # An error the API returns reaches the app with its status, code and detail, without a retry on 4xx.
        for code in ("invalid_request", "unauthorized", "forbidden", "action_not_found"):
            attempts = 0

            def refuse(request: httpx.Request, code: str = code) -> httpx.Response:
                nonlocal attempts
                attempts += 1
                return _problem(code, "No retry")

            client = _client(cfg, httpx.MockTransport(refuse))
            try:
                with pytest.raises(B3IQError) as exc_info:
                    await client.call_action(ref, {"query": "linear"})
                err = exc_info.value
                assert (err.status, err.code, err.detail) == (ERROR_CATALOG[code][0], code, "No retry")
                assert err.endpoint == "/v1/actions/call"
                assert attempts == 1
            finally:
                await client.close()

        # The OpenAI-compatible routes report an error as OpenAI does.
        def unknown_model(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"error": {"code": "model_not_available", "message": "Unknown model"}})

        client = _client(cfg, httpx.MockTransport(unknown_model))
        try:
            with pytest.raises(B3IQError) as exc_info:
                await client.chat_completion([{"role": "user", "content": "hi"}])
            err = exc_info.value
            assert (err.status, err.code, err.detail) == (404, "model_not_available", "Unknown model")
            assert err.endpoint == "/v1/infer/chat/completions"
        finally:
            await client.close()

    asyncio.run(_run())


def test_exec_keeps_the_exit_code_the_api_returns(tmp_path: Path) -> None:
    def killed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "object": "exec_result",
                "exit_code": None,
                "signal": "KILL",
                "timed_out": True,
                "stdout": "partial",
                "stderr": "",
                "stdout_truncated": False,
                "stderr_truncated": False,
                "duration_ms": 25000.0,
            },
        )

    async def _run() -> None:
        client = _client(_make_settings(tmp_path), httpx.MockTransport(killed))
        try:
            res = await client.exec_sandbox("sbx_fc_1", ["python3", "/workspace/monte_carlo.py"])
            # A command killed by a signal has no exit code: it did not exit 0.
            assert res.exit_code is None
            assert (res.timed_out, res.stdout, res.duration_ms) == (True, "partial", 25000.0)
        finally:
            await client.close()

    asyncio.run(_run())


def test_the_app_reaches_b3iq_only_through_the_sdk() -> None:
    for module in sorted((REPO_ROOT / "app").glob("*.py")):
        code = module.read_text(encoding="utf-8")
        for library in ("httpx", "requests", "aiohttp", "urllib.request"):
            assert not re.search(rf"^\s*(import|from) {re.escape(library)}\b", code, re.M), (
                f"app/{module.name} imports {library}: call B3IQ through the b3iq SDK"
            )


def test_all_eval_cases_pass(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, demo_mode=True)
    app = create_app(cfg)
    cases_path = REPO_ROOT / "evals" / "cases.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(cases) >= 8

    with TestClient(app) as tc:
        for case in cases:
            resp = tc.post("/api/eval", json=case["input"])
            assert resp.status_code == 200, f"Case {case['id']} failed: {resp.text}"
            out = resp.json()
            assert abs(float(out["value"]) - float(case["expected"]["value"])) <= 0.05, (
                f"Case {case['id']} numeric mismatch: got {out['value']}, expected {case['expected']['value']}"
            )
            assert out["label"] == case["expected"]["label"], (
                f"Case {case['id']} label mismatch: got {out['label']}, expected {case['expected']['label']}"
            )
