from __future__ import annotations

import ipaddress
import re
from typing import Any, Literal
from urllib.parse import urlparse, urlunparse

from pydantic import BaseModel, Field, field_validator

StageType = Literal["Seed", "Series A", "Growth"]
VALID_STAGES: tuple[str, ...] = ("Seed", "Series A", "Growth")

_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_BLOCKED_HOSTS = frozenset({
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.aws.internal",
})

# Stage-calibrated SaaS / infra baseline assumptions for Monte Carlo ARR simulation
STAGE_BASELINES: dict[str, dict[str, float]] = {
    "Seed": {
        "starting_arr_m": 1.2,
        "annual_growth_pct": 165.0,
        "nrr_pct": 118.0,
        "monthly_burn_m": 0.22,
        "gross_margin_pct": 78.0,
        "volatility": 0.34,
        "exit_multiple": 14.0,
    },
    "Series A": {
        "starting_arr_m": 4.8,
        "annual_growth_pct": 118.0,
        "nrr_pct": 124.0,
        "monthly_burn_m": 0.48,
        "gross_margin_pct": 81.0,
        "volatility": 0.26,
        "exit_multiple": 12.5,
    },
    "Growth": {
        "starting_arr_m": 18.5,
        "annual_growth_pct": 74.0,
        "nrr_pct": 128.0,
        "monthly_burn_m": 1.15,
        "gross_margin_pct": 83.0,
        "volatility": 0.19,
        "exit_multiple": 10.5,
    },
}

# Known company-name shortcuts so typing "Linear" or "Supabase" works smoothly in live VC demos
COMPANY_ALIASES: dict[str, str] = {
    "linear": "linear.app",
    "supabase": "supabase.com",
    "hono": "hono.dev",
    "modal": "modal.com",
    "resend": "resend.com",
    "vercel": "vercel.com",
    "stripe": "stripe.com",
    "figma": "figma.com",
    "posthog": "posthog.com",
    "cursor": "cursor.com",
    "cloudflare": "cloudflare.com",
    "anthropic": "anthropic.com",
    "openai": "openai.com",
}


def normalize_target_url(raw: str) -> tuple[str, str, str]:
    """Normalize any user-supplied URL, domain, or company shortcut.

    Returns (normalized_url, clean_domain, display_name).
    Raises ValueError on private IPs, non-HTTP schemes, or malformed hosts.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Enter a company URL or domain (for example, linear.app).")
    if len(text) > 512:
        raise ValueError("Target URL is too long.")
    if any(ch in text for ch in ("\n", "\r", "\t")):
        raise ValueError("Target URL must not contain control characters.")

    lower_key = text.lower().strip("/")
    if lower_key in COMPANY_ALIASES:
        text = COMPANY_ALIASES[lower_key]
    elif "://" not in text and "." not in text and " " not in text:
        # Plain company slug like "acme" -> "acme.com"
        slug = re.sub(r"[^a-zA-Z0-9-]", "", text).lower()
        if not slug:
            raise ValueError("Enter a valid domain such as linear.app or supabase.com.")
        text = f"{slug}.com"

    candidate = text if "://" in text else f"https://{text}"
    parsed = urlparse(candidate)

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are supported.")

    if parsed.username or parsed.password:
        raise ValueError("Credentials in target URLs are not allowed.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or "." not in host:
        raise ValueError(f"'{raw}' does not contain a valid public domain.")

    if host in _BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Local or internal hostnames cannot be targeted.")

    # Reject raw IP addresses (private, loopback, link-local, or bare IPs)
    try:
        ipaddress.ip_address(host)
        raise ValueError("Direct IP addresses are not supported; enter a public domain.")
    except ValueError as exc:
        if "Direct IP" in str(exc):
            raise

    labels = host.split(".")
    if any(not _HOST_LABEL_RE.match(lbl) for lbl in labels) or len(labels[-1]) < 2:
        raise ValueError(f"Invalid domain format: '{host}'.")

    clean_domain = host[4:] if host.startswith("www.") else host
    # Upgrade bare http:// to https:// unless port is explicitly specified
    netloc = clean_domain if parsed.port is None else f"{clean_domain}:{parsed.port}"
    path = parsed.path or ""
    if path == "/":
        path = ""
    normalized_url = urlunparse(("https" if scheme == "http" and parsed.port is None else scheme, netloc, path, "", parsed.query, ""))

    root_brand = clean_domain.split(".")[0]
    display_name = root_brand.replace("-", " ").title()
    return normalized_url, clean_domain, display_name


class CreateMemoRequest(BaseModel):
    url: str = Field(..., min_length=2, max_length=512, description="Target company URL or domain")
    stage: StageType = Field(default="Series A", description="Company stage calibration")
    starting_arr_m: float | None = Field(default=None, ge=0.1, le=500.0)
    annual_growth_pct: float | None = Field(default=None, ge=5.0, le=500.0)
    nrr_pct: float | None = Field(default=None, ge=60.0, le=200.0)
    monthly_burn_m: float | None = Field(default=None, ge=0.02, le=50.0)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        normalized, _, _ = normalize_target_url(value)
        return normalized


class EvalRequest(BaseModel):
    task: str
    raw: str | None = None
    scores: dict[str, float] | None = None
    net_burn_annual_m: float | None = None
    net_new_arr_m: float | None = None
    points_total: int | None = None
    comments_total: int | None = None
    story_count: int | None = None
    domain: str | None = None
    stage: str | None = None
    starting_arr_m: float | None = None
    annual_growth_pct: float | None = None
    nrr_pct: float | None = None
    monthly_burn_m: float | None = None

    model_config = {"extra": "allow"}
