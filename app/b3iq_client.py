from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, TypeVar

import b3iq
from b3iq import AsyncB3IQ

from app.config import Settings

DEFAULT_ACTION_MAJOR = "1"

T = TypeVar("T")


class B3IQError(Exception):
    """A failed B3IQ call, or a result the swarm cannot use, in the shape the API and the UI report."""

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
    # None when a signal killed the command, as the API reports it.
    exit_code: int | None
    duration_ms: float
    timed_out: bool = False


def normalize_action_ref(ref: str) -> str:
    cleaned = ref.strip()
    return cleaned if "@" in cleaned else f"{cleaned}@{DEFAULT_ACTION_MAJOR}"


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
    """The five B3IQ products the swarm uses, called through the `b3iq` SDK."""

    def __init__(self, settings: Settings, *, sdk: AsyncB3IQ | None = None) -> None:
        self.settings = settings
        # With no options the SDK finds its own way: inside the deployed service it calls the API with no key
        # (the service's `uses:` grant in b3iq.yaml decides what it may call), and on a developer's machine it
        # uses B3IQ_API_KEY.
        self._b3iq = sdk or AsyncB3IQ(timeout=settings.request_timeout_s)

    async def close(self) -> None:
        await self._b3iq.aclose()

    async def _call(self, endpoint: str, request: Awaitable[T]) -> T:
        """Await one SDK call, reporting a failure as the app's own `B3IQError`."""
        try:
            return await request
        except b3iq.B3IQTimeoutError as exc:
            raise B3IQError(status=504, code="upstream_timeout", detail=exc.detail, endpoint=endpoint) from exc
        except b3iq.B3IQConnectionError as exc:
            raise B3IQError(status=502, code="upstream_unreachable", detail=exc.detail, endpoint=endpoint) from exc
        except b3iq.B3IQError as exc:
            problem = exc.problem if isinstance(exc.problem, dict) else {}
            nested = problem.get("error") if isinstance(problem.get("error"), dict) else {}
            pack_error = problem.get("pack_error") or nested.get("pack_error")
            raise B3IQError(
                status=exc.status or 502,
                code=exc.code,
                detail=exc.detail,
                endpoint=endpoint,
                pack_error=pack_error if isinstance(pack_error, dict) else None,
            ) from exc

    # ── 1. Managed Headless Browsers (Vision Scrape) ─────────────────────────

    async def vision_scrape(
        self,
        url: str,
        *,
        only_main_content: bool = True,
        timeout_s: float = 40.0,
    ) -> dict[str, Any]:
        page = await self._call(
            "/v1/vision/scrape",
            self._b3iq.vision.scrape(
                {"url": url, "formats": ["markdown"], "only_main_content": only_main_content},
                timeout=timeout_s,
            ),
        )
        return dict(page)

    # ── 2. Keyless Action Packs (HN + Wikipedia) ─────────────────────────────

    async def call_action(
        self,
        ref: str,
        input_payload: dict[str, Any] | None = None,
        *,
        timeout_s: float = 35.0,
    ) -> ActionCallResult:
        """Call an action of a B3IQ pack, such as `io.b3os/hacker-news/search`."""
        started = time.perf_counter()
        versioned_ref = normalize_action_ref(ref)
        data = await self._call(
            "/v1/actions/call",
            self._b3iq.actions.call({"ref": versioned_ref, "input": input_payload or {}}, timeout=timeout_s),
        )
        return ActionCallResult(
            ref=ref,
            resolved_ref=str(data.get("ref") or versioned_ref),
            output=data.get("output"),
            duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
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
        data = await self._call(
            "/v1/infer/chat/completions",
            self._b3iq.infer.create_chat_completion(
                {
                    "model": chosen_model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=timeout_s,
            ),
        )
        choices = data.get("choices") or []
        content = (choices[0].get("message") or {}).get("content") if choices else ""
        return ChatResult(
            content=str(content or "").strip(),
            model=str(data.get("model") or chosen_model),
            duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
            usage=dict(data.get("usage") or {}),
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
        sandbox = await self._call(
            "/v1/sandboxes",
            self._b3iq.sandboxes.create_sandbox(
                {
                    "template": "code-interpreter",
                    "vcpu": vcpu,
                    "memory_mib": memory_mib,
                    "timeout_s": self.settings.sandbox_timeout_s,
                    "on_idle": "stop",
                    "egress": {"mode": "deny"},
                    "metadata": tags,
                },
                timeout=45.0,
            ),
        )
        return dict(sandbox)

    async def write_sandbox_file(self, sandbox_id: str, path: str, content: str | bytes) -> None:
        await self._call(
            f"/v1/sandboxes/{sandbox_id}/files",
            self._b3iq.sandboxes.write_file(sandbox_id, content, path=path, mkdir=True, timeout=30.0),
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
        data = await self._call(
            f"/v1/sandboxes/{sandbox_id}/exec",
            self._b3iq.sandboxes.exec(
                sandbox_id,
                {"cmd": cmd, "cwd": cwd, "timeout_ms": clamped_ms},
                timeout=(clamped_ms / 1000.0) + 15.0,
            ),
        )
        duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
        return ExecResult(
            stdout=str(data.get("stdout") or ""),
            stderr=str(data.get("stderr") or ""),
            exit_code=data.get("exit_code"),
            duration_ms=float(data.get("duration_ms") or duration_ms),
            timed_out=bool(data.get("timed_out", False)),
        )

    async def delete_sandbox(self, sandbox_id: str) -> None:
        await self._call(
            f"/v1/sandboxes/{sandbox_id}",
            self._b3iq.sandboxes.delete_sandbox(sandbox_id, timeout=15.0),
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
        shot = await self._call(
            "/v1/render/screenshots",
            self._b3iq.render.create_screenshot(payload, timeout=60.0),
        )
        return dict(shot)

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
        shot = await self._call(
            "/v1/render/screenshots",
            self._b3iq.render.create_screenshot(payload, timeout=60.0),
        )
        return dict(shot)

    async def fetch_render_artifact_bytes(
        self,
        artifact_id: str,
        filename: str = "capture.png",
    ) -> tuple[bytes, str] | None:
        """An artifact's bytes and content type, or None when they cannot be read.

        Inside the deployed service the SDK reads the bytes from the node, which works under `egress: deny`.
        The file's name comes from the artifact's signed URL, so `filename` is not sent.
        """
        if not artifact_id:
            return None
        try:
            artifact = await self._b3iq.render.get_artifact(artifact_id, timeout=15.0)
            content = await self._b3iq.render.fetch_artifact(artifact, timeout=35.0)
        except Exception:
            # No bytes: the caller links to the artifact's URL. This catches more than `b3iq.B3IQError` because
            # the SDK fetches a URL it cannot read from the node over the network, and a failure there is the
            # HTTP library's own error.
            return None
        if not content.data:
            return None
        return content.data, (content.content_type or "image/png").split(";")[0].strip()

    async def get_render_artifact_url(self, artifact_id: str) -> str | None:
        if not artifact_id:
            return None
        try:
            artifact = await self._call(
                f"/v1/render/artifacts/{artifact_id}",
                self._b3iq.render.get_artifact(artifact_id, timeout=15.0),
            )
        except B3IQError:
            return None
        url = str(artifact.get("url") or "").strip()
        return url if url.startswith(("https://", "http://")) else None
