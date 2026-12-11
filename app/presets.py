from __future__ import annotations

import struct
import zlib
from typing import Any

QUICK_PRESETS: list[dict[str, Any]] = [
    {
        "domain": "linear.app",
        "url": "https://linear.app",
        "name": "Linear",
        "stage": "Growth",
        "tagline": "Issue tracking & product planning built for high-velocity engineering teams.",
        "defaults": {"starting_arr_m": 22.0, "annual_growth_pct": 82.0, "nrr_pct": 131.0, "monthly_burn_m": 0.65},
    },
    {
        "domain": "supabase.com",
        "url": "https://supabase.com",
        "name": "Supabase",
        "stage": "Growth",
        "tagline": "Open-source Postgres developer platform with Auth, Storage, Edge Functions, and Vector.",
        "defaults": {"starting_arr_m": 28.0, "annual_growth_pct": 95.0, "nrr_pct": 134.0, "monthly_burn_m": 1.4},
    },
    {
        "domain": "hono.dev",
        "url": "https://hono.dev",
        "name": "Hono",
        "stage": "Seed",
        "tagline": "Ultrafast Web Standards framework running on Cloudflare Workers, Deno, Bun, and Node.",
        "defaults": {"starting_arr_m": 1.1, "annual_growth_pct": 175.0, "nrr_pct": 120.0, "monthly_burn_m": 0.18},
    },
    {
        "domain": "modal.com",
        "url": "https://modal.com",
        "name": "Modal",
        "stage": "Series A",
        "tagline": "Sub-second serverless cloud for AI inference, fine-tuning, and Python sandboxes.",
        "defaults": {"starting_arr_m": 9.5, "annual_growth_pct": 148.0, "nrr_pct": 138.0, "monthly_burn_m": 0.85},
    },
    {
        "domain": "resend.com",
        "url": "https://resend.com",
        "name": "Resend",
        "stage": "Series A",
        "tagline": "Developer-first email API and React Email toolkit built for transactional reliability.",
        "defaults": {"starting_arr_m": 5.4, "annual_growth_pct": 132.0, "nrr_pct": 126.0, "monthly_burn_m": 0.42},
    },
]

DEMO_FIXTURES: dict[str, dict[str, Any]] = {
    "linear.app": {
        "title": "Linear – Plan and build products",
        "description": "Linear is a purpose-built tool for modern product development. Streamline issues, projects, and product roadmaps.",
        "markdown": (
            "# Linear is a purpose-built tool for planning and building products\n\n"
            "Meet the system for modern software development. Streamline issues, sprints, and product roadmaps "
            "with sub-50ms interactions, keyboard-first workflows, and real-time sync.\n\n"
            "## Pricing\nFree plan for small teams. Basic $8/user/month. Business $14/user/month. "
            "Enterprise with SAML SSO, SOC 2 Type II, audit log, and custom SLA.\n\n"
            "## Developer Ecosystem\nGraphQL API, TypeScript SDK, GitHub and GitLab sync, Linear Asks, and AI triage agents."
        ),
        "hn_stories": [
            {"title": "Linear's local-first sync engine and sub-50ms UI architecture", "url": "https://linear.app/method", "hn_url": "https://news.ycombinator.com/item?id=40129011", "points": 612, "comments": 248, "author": "karri", "created_at": "2025-09-14"},
            {"title": "Why high-velocity startups switch from Jira to Linear", "url": "https://linear.app/switch", "hn_url": "https://news.ycombinator.com/item?id=39841205", "points": 438, "comments": 219, "author": "devlead", "created_at": "2025-07-02"},
            {"title": "Linear Agents: automating issue triage and PR context", "url": "https://linear.app/changelog", "hn_url": "https://news.ycombinator.com/item?id=41209874", "points": 329, "comments": 114, "author": "tomas", "created_at": "2026-01-21"},
            {"title": "Show HN: Building real-time GraphQL integrations on Linear API", "url": "https://linear.app/developers", "hn_url": "https://news.ycombinator.com/item?id=40883210", "points": 184, "comments": 56, "author": "jchen", "created_at": "2025-11-11"},
        ],
        "wiki": {
            "title": "Linear (software)",
            "description": "Issue tracking and project management platform",
            "extract": "Linear is a cloud-based software project management and issue tracking application founded in 2019 in San Francisco, widely adopted by venture-backed technology companies for rapid product delivery.",
            "url": "https://en.wikipedia.org/wiki/Issue_tracking_system",
        },
    },
    "supabase.com": {
        "title": "Supabase | The Postgres Development Platform",
        "description": "Build in a weekend, scale to millions. Open-source Postgres database, Authentication, instant APIs, Edge Functions, and Vector embeddings.",
        "markdown": (
            "# Build in a weekend. Scale to millions.\n\n"
            "Supabase is the open-source Postgres development platform. Start your project with a Postgres database, "
            "Authentication, instant APIs, Edge Functions, Realtime subscriptions, Storage, and pgvector.\n\n"
            "## Pricing\nFree tier forever. Pro $25/month with usage-based compute. Team $599/month with SOC 2, HIPAA, and SSO. Enterprise custom SLA."
        ),
        "hn_stories": [
            {"title": "Supabase Postgres scaling to millions of databases on open source", "url": "https://supabase.com/blog", "hn_url": "https://news.ycombinator.com/item?id=41102344", "points": 785, "comments": 312, "author": "kiwicopple", "created_at": "2025-12-03"},
            {"title": "Postgres Language Server and Branching GA in Supabase", "url": "https://supabase.com/launch-week", "hn_url": "https://news.ycombinator.com/item?id=40914521", "points": 412, "comments": 141, "author": "antwilson", "created_at": "2025-10-18"},
            {"title": "Running pgvector and AI agents directly on Supabase", "url": "https://supabase.com/modules/vector", "hn_url": "https://news.ycombinator.com/item?id=40529810", "points": 296, "comments": 97, "author": "pgdev", "created_at": "2025-08-09"},
        ],
        "wiki": {
            "title": "Supabase",
            "description": "Open-source backend-as-a-service built on PostgreSQL",
            "extract": "Supabase is an open-source backend-as-a-service platform built on PostgreSQL, providing real-time APIs, authentication, object storage, and edge functions.",
            "url": "https://en.wikipedia.org/wiki/PostgreSQL",
        },
    },
    "hono.dev": {
        "title": "Hono – Web framework built on Web Standards",
        "description": "Fast, lightweight, built on Web Standards. Support for any JavaScript runtime including Cloudflare Workers, Fastly, Deno, Bun, and Node.js.",
        "markdown": (
            "# Hono — Fast, lightweight, built on Web Standards\n\n"
            "Ultrafast router with zero dependencies, TypeScript RPC client, OpenAPI support, and middleware ecosystem "
            "running across Cloudflare Workers, Deno, Bun, AWS Lambda, and Node.js.\n\n"
            "## Open Source\nMIT License, npm install hono, full CLI and documentation for edge APIs."
        ),
        "hn_stories": [
            {"title": "Hono: ultrafast Web Standards framework for Cloudflare Workers, Bun, and Node", "url": "https://hono.dev", "hn_url": "https://news.ycombinator.com/item?id=40418762", "points": 542, "comments": 183, "author": "yusukebe", "created_at": "2025-08-22"},
            {"title": "Why we migrated our TypeScript microservices from Express to Hono RPC", "url": "https://hono.dev/docs", "hn_url": "https://news.ycombinator.com/item?id=41019388", "points": 318, "comments": 129, "author": "edgeeng", "created_at": "2025-11-29"},
        ],
        "wiki": None,
    },
    "modal.com": {
        "title": "Modal: High-performance AI infrastructure",
        "description": "Run generative AI models, large-scale batch jobs, job queues, and sandboxed code execution in Python with sub-second cold starts.",
        "markdown": (
            "# High-performance AI infrastructure in Python\n\n"
            "Launch GPU containers and isolated sandboxes in under a second with zero YAML. "
            "Usage-based per-second billing for H100/B200 inference, fine-tuning, and agent sandboxes.\n\n"
            "## Pricing\nFree tier with $30/month compute credits. Team $250/month. Enterprise SOC 2 Type II and dedicated clusters."
        ),
        "hn_stories": [
            {"title": "How Modal achieves sub-second container cold starts for Python AI workloads", "url": "https://modal.com/blog", "hn_url": "https://news.ycombinator.com/item?id=40774129", "points": 694, "comments": 215, "author": "erikbern", "created_at": "2025-10-05"},
            {"title": "Sandboxing LLM-generated code at scale on Modal", "url": "https://modal.com/docs/guide/sandbox", "hn_url": "https://news.ycombinator.com/item?id=41312044", "points": 344, "comments": 136, "author": "mlinfra", "created_at": "2026-01-12"},
        ],
        "wiki": None,
    },
    "resend.com": {
        "title": "Resend · Email for developers",
        "description": "The best way to reach humans instead of spam folders. Deliver transactional and marketing emails at scale with React Email.",
        "markdown": (
            "# Email for developers\n\n"
            "Build, test, and send transactional emails at scale using clean REST APIs, TypeScript/Python SDKs, "
            "and open-source React Email components.\n\n"
            "## Pricing\nFree tier 3,000 emails/month. Pro $20/month. Scale $90/month. Enterprise dedicated IPs and SOC 2."
        ),
        "hn_stories": [
            {"title": "Show HN: Resend + React Email — modern developer email infrastructure", "url": "https://resend.com", "hn_url": "https://news.ycombinator.com/item?id=40319877", "points": 488, "comments": 192, "author": "zenorocha", "created_at": "2025-07-19"},
            {"title": "Scaling email deliverability and webhooks for 100k+ developer apps", "url": "https://resend.com/blog", "hn_url": "https://news.ycombinator.com/item?id=41189021", "points": 226, "comments": 78, "author": "bu", "created_at": "2025-12-19"},
        ],
        "wiki": None,
    },
}


def generate_demo_png(*, width: int, height: int, kind: str, domain: str) -> bytes:
    """Generate a crisp, lightweight valid PNG preview frame in pure Python stdlib (DEMO_MODE only)."""
    # Scale down canvas moderately so generation is instant (<15ms) while keeping exact aspect ratio
    scale = 2 if width >= 900 else 1
    w = max(160, width // scale)
    h = max(160, height // scale)

    # Distinct clean palettes for desktop, mobile, and IC briefing card
    if kind == "mobile":
        bg = (244, 244, 245)
        card = (255, 255, 255)
        chrome = (250, 250, 250)
        accent = (12, 62, 255)
        ink = (39, 39, 42)
        muted = (212, 212, 216)
    elif kind == "briefing_card":
        bg = (244, 244, 245)
        card = (255, 255, 255)
        chrome = (12, 62, 255)
        accent = (37, 99, 235)
        ink = (32, 32, 35)
        muted = (228, 228, 231)
    else:
        bg = (250, 250, 250)
        card = (255, 255, 255)
        chrome = (244, 244, 245)
        accent = (12, 62, 255)
        ink = (39, 39, 42)
        muted = (228, 228, 231)

    # Build RGB buffer
    buf = bytearray(w * h * 3)

    def fill_rect(x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int]) -> None:
        rx0, ry0 = max(0, x0), max(0, y0)
        rx1, ry1 = min(w, x1), min(h, y1)
        if rx0 >= rx1 or ry0 >= ry1:
            return
        row = bytes(col) * (rx1 - rx0)
        for y in range(ry0, ry1):
            start = (y * w + rx0) * 3
            buf[start : start + len(row)] = row

    fill_rect(0, 0, w, h, bg)
    # Top chrome bar
    bar_h = max(24, h // 13)
    fill_rect(0, 0, w, bar_h, chrome)
    fill_rect(0, bar_h, w, bar_h + 1, muted)

    if kind == "briefing_card":
        # Briefing card header band + 4 KPI blocks + 2 columns
        fill_rect(18, bar_h + 14, w - 18, bar_h + 62, card)
        for i in range(4):
            bw = (w - 36 - 18) // 4
            bx = 18 + i * (bw + 6)
            fill_rect(bx, bar_h + 16, bx + bw, bar_h + 60, card)
            fill_rect(bx + 10, bar_h + 24, bx + 48, bar_h + 30, muted)
            fill_rect(bx + 10, bar_h + 36, bx + 78, bar_h + 48, accent if i == 0 else ink)
        # Left chart panel + right debate panel
        mid = int(w * 0.56)
        fill_rect(18, bar_h + 74, mid - 6, h - 22, card)
        fill_rect(mid + 6, bar_h + 74, w - 18, h - 22, card)
        # Fan curve silhouette inside left chart panel
        chart_l, chart_r = 34, mid - 24
        chart_b = h - 42
        for step in range(chart_r - chart_l):
            t = step / max(1, chart_r - chart_l)
            y_hi = int(chart_b - (30 + 135 * (t ** 1.35)))
            y_lo = int(chart_b - (22 + 52 * (t ** 1.15)))
            y_mid = int((y_hi + y_lo) * 0.52)
            fill_rect(chart_l + step, y_hi, chart_l + step + 1, y_lo, (219, 234, 254))
            fill_rect(chart_l + step, y_mid - 1, chart_l + step + 1, y_mid + 2, accent)
        # Bull/Bear bars in right panel
        for idx in range(5):
            by = bar_h + 96 + idx * 34
            fill_rect(mid + 22, by, w - 36, by + 10, (220, 252, 231) if idx < 2 else (255, 228, 230) if idx < 4 else muted)
            fill_rect(mid + 22, by + 14, mid + 22 + int((w - mid - 58) * (0.85 - idx * 0.08)), by + 20, muted)
    elif kind == "mobile":
        # Mobile browser hero mockup
        fill_rect(14, bar_h + 16, w - 14, bar_h + 44, accent)
        fill_rect(14, bar_h + 58, w - 14, bar_h + 190, card)
        fill_rect(28, bar_h + 76, w - 58, bar_h + 94, ink)
        fill_rect(28, bar_h + 104, w - 38, bar_h + 114, muted)
        fill_rect(28, bar_h + 122, w - 82, bar_h + 132, muted)
        fill_rect(28, bar_h + 148, 128, bar_h + 174, accent)
        for i in range(3):
            cy = bar_h + 208 + i * 110
            fill_rect(14, cy, w - 14, cy + 94, card)
            fill_rect(28, cy + 18, 140, cy + 30, ink)
            fill_rect(28, cy + 40, w - 34, cy + 50, muted)
            fill_rect(28, cy + 58, w - 70, cy + 68, muted)
    else:
        # Desktop SaaS landing page mockup
        # Traffic lights & URL bar
        fill_rect(16, 10, 24, 18, (228, 228, 231))
        fill_rect(30, 10, 38, 18, (228, 228, 231))
        fill_rect(44, 10, 52, 18, (228, 228, 231))
        fill_rect(w // 4, 6, (w * 3) // 4, bar_h - 6, card)
        # Hero section
        fill_rect(32, bar_h + 26, w - 32, bar_h + 176, card)
        fill_rect(54, bar_h + 48, int(w * 0.56), bar_h + 72, ink)
        fill_rect(54, bar_h + 84, int(w * 0.48), bar_h + 96, muted)
        fill_rect(54, bar_h + 104, int(w * 0.42), bar_h + 116, muted)
        fill_rect(54, bar_h + 130, 162, bar_h + 156, accent)
        fill_rect(176, bar_h + 130, 272, bar_h + 156, muted)
        # Right hero product visual block
        fill_rect(int(w * 0.62), bar_h + 44, w - 54, bar_h + 160, (232, 243, 255))
        fill_rect(int(w * 0.65), bar_h + 62, w - 74, bar_h + 80, accent)
        # 3 feature cards below hero
        card_w = (w - 64 - 24) // 3
        for i in range(3):
            cx = 32 + i * (card_w + 12)
            fill_rect(cx, bar_h + 194, cx + card_w, h - 26, card)
            fill_rect(cx + 16, bar_h + 212, cx + 44, bar_h + 236, (232, 243, 255))
            fill_rect(cx + 16, bar_h + 248, cx + card_w - 28, bar_h + 260, ink)
            fill_rect(cx + 16, bar_h + 270, cx + card_w - 42, bar_h + 280, muted)

    # Encode raw RGB scanlines into PNG
    raw_rows = bytearray()
    stride = w * 3
    for y in range(h):
        raw_rows.append(0)  # Filter type 0 (None)
        raw_rows.extend(buf[y * stride : (y + 1) * stride])

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
