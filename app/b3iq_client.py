from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from app.config import Settings

DEFAULT_ACTION_MAJOR = "1"
NON_ROUTE_404_CODES = frozenset({
    "action_not_found",
    "pack_not_found",
    "resource_not_found",
    "not_found",
})


class B3IQError(Exception):
    """Structured error raised when a B3IQ gateway call fails."""

    def __init__(
        self,
        *,
        status: int,
        code: str,
        detail: str,
        endpoint: str,
        pack_error: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"{code} ({status}) on {endpoint}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
        self.endpoint = endpoint
        self.pack_error = pack_error

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "endpoint": self.endpoint,
        }
        if self.pack_error:
            out["pack_error"] = self.pack_error
        return out


@dataclass
class ActionCallResult:
    ref: str
    resolved_ref: str
    output: Any
    duration_ms: float
    endpoint: str = "/v1/actions/call"


@dataclass
class ChatResult:
    content: str
    model: str
    duration_ms: float
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecResult:
    stdout: str
    stderr: str
    exit_code: int
    duration_ms: float
    timed_out: bool = False


def normalize_action_ref(ref: str) -> str:
    cleaned = ref.strip()
    return cleaned if "@" in cleaned else f"{cleaned}@{DEFAULT_ACTION_MAJOR}"


def _extract_error(response: httpx.Response) -> tuple[str, str, dict[str, Any] | None]:
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return f"http_{response.status_code}", (text[:320] or response.reason_phrase), None

    if isinstance(payload, dict):
        pack_err = payload.get("pack_error") if isinstance(payload.get("pack_error"), dict) else None
        err = payload.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("type") or f"http_{response.status_code}")
            detail = str(err.get("message") or err.get("detail") or response.reason_phrase)
            if pack_err is None and isinstance(err.get("pack_error"), dict):
                pack_err = err["pack_error"]
            return code, detail, pack_err
        code = str(payload.get("code") or f"http_{response.status_code}")
        detail = str(
            payload.get("detail")
            or payload.get("message")
            or (err if isinstance(err, str) else "")
            or response.reason_phrase
        )
        return code, detail, pack_err
    return f"http_{response.status_code}", str(payload)[:320], None


def decode_data_uri(uri: str) -> tuple[bytes, str] | None:
    if not uri.startswith("data:") or "," not in uri:
        return None
    header, b64_part = uri.split(",", 1)
    if ";base64" not in header:
        return None
    mime = header[5:].split(";", 1)[0] or "image/png"
    try:
        return base64.b64decode(b64_part), mime
    except Exception:
        return None


class B3IQClient:
    """Async HTTP client covering all 5 unified B3IQ primitives over 127.0.0.1:7700."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.base_url = settings.b3iq_api_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            transport=transport,
            timeout=httpx.Timeout(settings.request_timeout_s, connect=10.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _headers(
        self,
        *,
        content_type: str | None = "application/json",
        for_infer: bool = False,
        accept: str = "application/json",
    ) -> dict[str, str]:
        headers: dict[str, str] = {}
        if accept:
            headers["Accept"] = accept
        if content_type:
            headers["Content-Type"] = content_type
        if self.settings.has_explicit_api_key:
            headers["Authorization"] = f"Bearer {self.settings.b3iq_api_key}"
        elif for_infer:
            headers["Authorization"] = "Bearer in-sandbox"
        return headers

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        raw_body: bytes | None = None,
        content_type: str | None = "application/json",
        for_infer: bool = False,
        timeout_s: float | None = None,
    ) -> Any:
        headers = self._headers(content_type=content_type, for_infer=for_infer)
        effective_timeout = timeout_s or self.settings.request_timeout_s
        try:
            response = await self._client.request(
                method,
                path,
                json=json_body if raw_body is None else None,
                content=raw_body,
                headers=headers,
                timeout=effective_timeout,
            )
        except httpx.TimeoutException as exc:
            raise B3IQError(
                status=504,
                code="upstream_timeout",
                detail=f"B3IQ request timed out after {effective_timeout:.0f}s",
                endpoint=path,
            ) from exc
        except httpx.HTTPError as exc:
            raise B3IQError(
                status=502,
                code="upstream_unreachable",
                detail=f"Could not reach B3IQ gateway at {self.base_url}: {exc}",
                endpoint=path,
            ) from exc

        if response.status_code >= 400:
            code, detail, pack_err = _extract_error(response)
            raise B3IQError(
                status=response.status_code,
                code=code,
                detail=detail,
                endpoint=path,
                pack_error=pack_err,
            )

        if response.status_code == 204 or not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {"raw": response.text}

    # ── 1. Managed Headless Browsers (Vision Scrape) ─────────────────────────

    async def vision_scrape(
        self,
        url: str,
        *,
        only_main_content: bool = True,
        timeout_s: float = 40.0,
    ) -> dict[str, Any]:
        data = await self._request_json(
            "POST",
            "/v1/vision/scrape",
            json_body={
                "url": url,
                "formats": ["markdown"],
                "only_main_content": only_main_content,
            },
            timeout_s=timeout_s,
        )
        return data if isinstance(data, dict) else {}

    # ── 2. Keyless Action Packs (HN + Wikipedia) ─────────────────────────────

    async def call_action(
        self,
        ref: str,
        input_payload: dict[str, Any] | None = None,
        *,
        timeout_s: float = 35.0,
    ) -> ActionCallResult:
        started = time.perf_counter()
        versioned_ref = normalize_action_ref(ref)
        endpoint = "/v1/actions/call"
        try:
            data = await self._request_json(
                "POST",
                endpoint,
                json_body={"ref": versioned_ref, "input": input_payload or {}},
                timeout_s=timeout_s,
            )
        except B3IQError as exc:
            if exc.status == 404 and exc.code not in NON_ROUTE_404_CODES and not exc.pack_error:
                endpoint = "/v1/actions/invoke"
                data = await self._request_json(
                    "POST",
                    endpoint,
                    json_body={"ref": ref, "input": input_payload or {}},
                    timeout_s=timeout_s,
                )
            else:
                raise

        duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
        if isinstance(data, dict) and "output" in data:
            output = data["output"]
            resolved_ref = str(data.get("ref") or versioned_ref)
        else:
            output = data
            resolved_ref = versioned_ref

        return ActionCallResult(
            ref=ref,
            resolved_ref=resolved_ref,
            output=output,
            duration_ms=duration_ms,
            endpoint=endpoint,
        )

    # ── 3. Zero-Key Inference (b3os/default) ─────────────────────────────────

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1600,
        timeout_s: float = 75.0,
    ) -> ChatResult:
        started = time.perf_counter()
        chosen_model = model or self.settings.b3iq_model
        data = await self._request_json(
            "POST",
            "/v1/infer/chat/completions",
            json_body={
                "model": chosen_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            },
            for_infer=True,
            timeout_s=timeout_s,
        )
        duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
        content = ""
        usage: dict[str, Any] = {}
        returned_model = chosen_model
        if isinstance(data, dict):
            choices = data.get("choices") or []
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or choices[0].get("text") or "")
            if isinstance(data.get("usage"), dict):
                usage = data["usage"]
            if data.get("model"):
                returned_model = str(data["model"])
        return ChatResult(
            content=content.strip(),
            model=returned_model,
            duration_ms=duration_ms,
            usage=usage,
        )

    # ── 4. Firecracker Python Sandbox (egress: deny) ─────────────────────────

    async def create_quant_sandbox(
        self,
        *,
        vcpu: int = 1,
        memory_mib: int = 512,
        metadata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        tags: dict[str, str] = {
            "b3os.item": "sandbox/quant",
            "b3os.app": "dealroom-swarm",
        }
        if self.settings.sandbox_id:
            tags["head"] = self.settings.sandbox_id
        if metadata:
            tags.update(metadata)
        data = await self._request_json(
            "POST",
            "/v1/sandboxes",
            json_body={
                "template": "code-interpreter",
                "vcpu": vcpu,
                "memory_mib": memory_mib,
                "timeout_s": self.settings.sandbox_timeout_s,
                "on_idle": "stop",
                "egress": {"mode": "deny"},
                "metadata": tags,
            },
            timeout_s=45.0,
        )
        return data if isinstance(data, dict) else {}

    async def write_sandbox_file(self, sandbox_id: str, path: str, content: str | bytes) -> None:
        qs = urlencode({"path": path, "mkdir": "1"})
        raw = content.encode("utf-8") if isinstance(content, str) else content
        await self._request_json(
            "PUT",
            f"/v1/sandboxes/{quote(sandbox_id, safe='')}/files?{qs}",
            raw_body=raw,
            content_type="application/octet-stream",
            timeout_s=30.0,
        )

    async def exec_sandbox(
        self,
        sandbox_id: str,
        cmd: list[str] | str,
        *,
        cwd: str = "/workspace",
        timeout_ms: int = 25_000,
    ) -> ExecResult:
        started = time.perf_counter()
        clamped_ms = max(1000, min(60_000, timeout_ms))
        data = await self._request_json(
            "POST",
            f"/v1/sandboxes/{quote(sandbox_id, safe='')}/exec",
            json_body={
                "cmd": cmd,
                "cwd": cwd,
                "timeout_ms": clamped_ms,
            },
            timeout_s=(clamped_ms / 1000.0) + 15.0,
        )
        duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
        if not isinstance(data, dict):
            data = {}
        return ExecResult(
            stdout=str(data.get("stdout") or ""),
            stderr=str(data.get("stderr") or ""),
            exit_code=int(data.get("exit_code", 0) or 0),
            duration_ms=float(data.get("duration_ms") or duration_ms),
            timed_out=bool(data.get("timed_out", False)),
        )

    async def delete_sandbox(self, sandbox_id: str) -> None:
        await self._request_json(
            "DELETE",
            f"/v1/sandboxes/{quote(sandbox_id, safe='')}",
            timeout_s=15.0,
        )

    # ── 5. B3IQ Render (Live URL Screenshots & HTML IC Briefing Card) ────────

    async def render_url_screenshot(
        self,
        url: str,
        *,
        width: int = 1280,
        height: int = 800,
        dpr: int = 1,
        fmt: str = "png",
        wait_until: str = "networkidle",
        wait_for_ms: int = 1800,
        metadata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "url": url,
            "viewport": {"width": width, "height": height},
            "dpr": dpr,
            "format": fmt,
            "wait_until": wait_until,
            "wait_for_ms": wait_for_ms,
            "overlays": "remove",
        }
        if metadata:
            payload["metadata"] = metadata
        data = await self._request_json(
            "POST",
            "/v1/render/screenshots",
            json_body=payload,
            timeout_s=60.0,
        )
        return data if isinstance(data, dict) else {}

    async def render_html_screenshot(
        self,
        html_doc: str,
        *,
        width: int = 1200,
        height: int = 675,
        dpr: int = 2,
        fmt: str = "png",
        theme: str = "light",
        metadata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "html": html_doc,
            "viewport": {"width": width, "height": height},
            "dpr": dpr,
            "format": fmt,
            "theme": theme,
        }
        if metadata:
            payload["metadata"] = metadata
        data = await self._request_json(
            "POST",
            "/v1/render/screenshots",
            json_body=payload,
            timeout_s=60.0,
        )
        return data if isinstance(data, dict) else {}

    async def fetch_render_artifact_bytes(
        self,
        artifact_id: str,
        filename: str = "capture.png",
    ) -> tuple[bytes, str] | None:
        """Fetch raw Render PNG bytes through the local B3IQ gateway (works under egress: deny)."""
        if not artifact_id:
            return None
        headers = self._headers(content_type=None, accept="image/*,*/*")
        try:
            resp = await self._client.get(
                f"/v1/render/artifacts/{quote(artifact_id, safe='')}/content/{quote(filename, safe='')}",
                headers=headers,
                timeout=35.0,
            )
            if resp.status_code == 200 and resp.content:
                ct = resp.headers.get("content-type", "image/png").split(";")[0].strip()
                return resp.content, ct
        except httpx.HTTPError:
            return None
        return None

    async def get_render_artifact_url(self, artifact_id: str) -> str | None:
        if not artifact_id:
            return None
        try:
            data = await self._request_json(
                "GET",
                f"/v1/render/artifacts/{quote(artifact_id, safe='')}",
                timeout_s=15.0,
            )
            url = str(data.get("url") or "").strip() if isinstance(data, dict) else ""
            return url if url.startswith(("https://", "http://")) else None
        except B3IQError:
            return None
