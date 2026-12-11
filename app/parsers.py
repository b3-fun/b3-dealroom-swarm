from __future__ import annotations

import html
import json
import math
import re
from typing import Any

from app.models import normalize_target_url
from app.quant_sim import build_sim_inputs, run_monte_carlo_core

_TAG_RE = re.compile(r"<[^>]+>")
_PRICE_RE = re.compile(
    r"\$\s?\d+(?:,\d{3})*(?:\.\d{1,2})?(?:\s?/\s?(?:month|mo|user|seat|year|yr|gb|req|m)\b){0,2}",
    re.I,
)

SCORECARD_WEIGHTS: dict[str, float] = {
    "market": 0.22,
    "product_moat": 0.25,
    "distribution": 0.20,
    "community_signal": 0.15,
    "unit_economics": 0.18,
}

SCORECARD_LABELS: dict[str, str] = {
    "market": "Market",
    "product_moat": "Product Moat",
    "distribution": "Distribution",
    "community_signal": "Community Signal",
    "unit_economics": "Unit Economics",
}


def clean_ws(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    return clean_ws(html.unescape(_TAG_RE.sub(" ", str(text))))


def extract_json_object(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    candidates: list[str] = []
    if fence:
        candidates.append(fence.group(1))
    candidates.append(stripped)
    first = stripped.find("{")
    last = stripped.rfind("}")
    if first != -1 and last > first:
        candidates.append(stripped[first : last + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def extract_site_signals(
    *,
    markdown: str,
    url: str,
    domain: str,
    fallback_name: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract clean positioning, title, pricing signals, and product capabilities from scraped markdown."""
    meta = metadata or {}
    md = (markdown or "").strip()
    raw_title = clean_ws(str(meta.get("title") or ""))

    # Extract headings & lead sentence from markdown
    headings: list[str] = []
    paragraphs: list[str] = []
    for line in md.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            h = clean_ws(re.sub(r"^#+\s*", "", s))
            h = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", h)
            if 3 <= len(h) <= 130:
                headings.append(h)
        elif not s.startswith(("![", "[!", "|", "---", "```", "*", "-", ">")):
            p = clean_ws(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s))
            p = p.replace("**", "").replace("__", "").replace("`", "")
            if 28 <= len(p) <= 320 and "cookie" not in p.lower():
                paragraphs.append(p)

    # Clean company display name
    company_name = fallback_name
    if raw_title:
        split_name = re.split(r"\s+[\|–—·:-]\s+", raw_title)[0].strip()
        if 2 <= len(split_name) <= 36 and not split_name.lower().startswith("http"):
            company_name = split_name

    headline = (
        headings[0]
        if headings
        else (clean_ws(str(meta.get("description") or "")) or raw_title or f"{company_name} product overview")
    )
    headline = headline[:140]

    description = clean_ws(str(meta.get("description") or ""))
    if not description and paragraphs:
        description = paragraphs[0]
    description = description[:240]

    lower_md = f"{raw_title} {description} {md}".lower()

    # Pricing & monetization signals
    prices_found: list[str] = []
    seen_p: set[str] = set()
    for match in _PRICE_RE.findall(md[:12000]):
        norm = clean_ws(match)
        if norm not in seen_p:
            seen_p.add(norm)
            prices_found.append(norm)
        if len(prices_found) >= 4:
            break

    pricing_signals: list[str] = []
    if any(k in lower_md for k in ("free tier", "free plan", "start for free", "free forever", "open source", "mit license")):
        pricing_signals.append("PLG / Free tier")
    if any(k in lower_md for k in ("usage-based", "pay as you go", "per gb", "per request", "per second", "compute")):
        pricing_signals.append("Usage-based")
    if any(k in lower_md for k in ("per user", "per seat", "team plan", "pro plan", "pricing")):
        pricing_signals.append("Seat / SaaS tiers")
    if any(k in lower_md for k in ("enterprise", "book a demo", "contact sales", "custom pricing", "sla")):
        pricing_signals.append("Enterprise sales")

    # Developer / product capability badges
    capability_checks = [
        ("Open Source", ("open source", "open-source", "github.com", "apache", "mit license")),
        ("API / SDK", (" api", "sdk", "typescript", "python", "graphql", "rest api")),
        ("AI / Agents", ("ai ", "agent", "llm", "gpu", "inference", "copilot", "model")),
        ("SOC 2 / Enterprise", ("soc 2", "soc2", "hipaa", "sso", "saml", "gdpr", "audit log")),
        ("Edge / Cloud", ("edge", "serverless", "postgres", "kubernetes", "cloudflare", "global")),
        ("Self-Serve Docs", ("documentation", "docs", "quickstart", "cli", "npm install")),
    ]
    product_signals = [
        label for label, keywords in capability_checks if any(kw in lower_md for kw in keywords)
    ][:5]

    return {
        "company_name": company_name,
        "domain": domain,
        "url": url,
        "title": raw_title or company_name,
        "headline": headline,
        "description": description,
        "pricing_signals": pricing_signals[:3] or ["Self-serve SaaS"],
        "detected_prices": prices_found,
        "product_signals": product_signals or ["Web product"],
        "headings": headings[:6],
        "markdown_chars": len(md),
        "excerpt": md[:4500],
    }


def parse_hn_stories(output: Any, *, limit: int = 6) -> list[dict[str, Any]]:
    if not isinstance(output, dict):
        return []
    raw_list = output.get("stories") or output.get("hits") or output.get("results") or []
    if not isinstance(raw_list, list):
        return []
    stories: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        title = clean_ws(str(item.get("title") or ""))
        hn_url = clean_ws(str(item.get("hn_url") or ""))
        url = clean_ws(str(item.get("url") or hn_url))
        if not title or not url:
            continue
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        points = int(item.get("points") or 0)
        comments = int(item.get("comments") or item.get("num_comments") or 0)
        stories.append(
            {
                "title": title,
                "url": url,
                "hn_url": hn_url or url,
                "points": points,
                "comments": comments,
                "author": clean_ws(str(item.get("author") or "")) or None,
                "created_at": str(item.get("created_at") or "")[:10] or None,
            }
        )
    stories.sort(key=lambda s: (s["points"], s["comments"]), reverse=True)
    return stories[:limit]


def compute_hn_momentum(points_total: int, comments_total: int, story_count: int) -> tuple[float, str]:
    """Deterministic 0-100 community momentum score from live Hacker News signals."""
    if story_count <= 0 and points_total <= 0:
        return 32.0, "nascent"
    pts_score = min(58.0, math.log10(max(1, points_total) + 1) * 18.4)
    cmt_score = min(24.0, math.log10(max(1, comments_total) + 1) * 8.6)
    cnt_score = min(18.0, story_count * 1.15)
    raw = round(min(99.0, max(25.0, pts_score + cmt_score + cnt_score)), 1)
    if raw >= 78.0:
        label = "breakout"
    elif raw >= 55.0:
        label = "active"
    else:
        label = "nascent"
    return raw, label


def parse_wikipedia_context(search_output: Any, summary_output: Any = None) -> dict[str, Any] | None:
    if isinstance(summary_output, dict) and summary_output.get("extract"):
        return {
            "title": clean_ws(str(summary_output.get("title") or "")),
            "description": clean_ws(str(summary_output.get("description") or "")),
            "extract": clean_ws(str(summary_output.get("extract") or ""))[:420],
            "url": clean_ws(str(summary_output.get("url") or "")),
        }
    if isinstance(search_output, dict):
        results = search_output.get("results") or []
        if isinstance(results, list) and results and isinstance(results[0], dict):
            top = results[0]
            return {
                "title": clean_ws(str(top.get("title") or "")),
                "description": "",
                "extract": strip_html(str(top.get("snippet") or ""))[:320],
                "url": clean_ws(str(top.get("url") or "")),
            }
    return None


def compute_weighted_conviction(scores: dict[str, float]) -> float:
    total = 0.0
    for key, weight in SCORECARD_WEIGHTS.items():
        val = max(0.0, min(100.0, float(scores.get(key, 65.0))))
        total += val * weight
    return round(total, 1)


def classify_ic_verdict(conviction_score: float) -> str:
    if conviction_score >= 76.0:
        return "Conviction Buy"
    if conviction_score >= 58.0:
        return "Dig Deeper"
    return "Pass"


def _normalize_points(raw_points: Any, *, fallback: list[dict[str, str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if isinstance(raw_points, list):
        for item in raw_points:
            if isinstance(item, dict):
                claim = clean_ws(str(item.get("claim") or item.get("title") or item.get("point") or ""))
                evidence = clean_ws(str(item.get("evidence") or item.get("detail") or item.get("citation") or ""))
                if claim:
                    out.append({"claim": claim[:150], "evidence": evidence[:210] or "Grounded in live site & community capture."})
            elif isinstance(item, str) and clean_ws(item):
                out.append({"claim": clean_ws(item)[:150], "evidence": "Grounded in live diligence capture."})
            if len(out) >= 3:
                break
    return out if len(out) >= 3 else (out + fallback)[:3]


def build_fallback_ic_debate(
    *,
    site: dict[str, Any],
    hn_stories: list[dict[str, Any]],
    hn_momentum_score: float,
    quant: dict[str, Any],
    stage: str,
    wiki: dict[str, Any] | None,
) -> dict[str, Any]:
    """Deterministic, evidence-grounded Bull vs. Bear & 5-axis scorecard fallback."""
    name = site["company_name"]
    domain = site["domain"]
    p50 = quant["year3_p50_m"]
    p10 = quant["year3_p10_m"]
    p90 = quant["year3_p90_m"]
    bm = quant["implied_burn_multiple"]
    nrr = quant["median_nrr_pct"]
    pts = sum(s["points"] for s in hn_stories)
    top_hn = hn_stories[0]["title"] if hn_stories else f"Developer discussion around {domain}"

    has_plg = any("PLG" in s or "Free" in s for s in site.get("pricing_signals") or [])
    has_ent = any("Enterprise" in s for s in site.get("pricing_signals") or [])
    has_oss = "Open Source" in (site.get("product_signals") or [])

    scores = {
        "market": round(min(94.0, max(56.0, 74.0 + (8.0 if "AI / Agents" in site["product_signals"] or "Edge / Cloud" in site["product_signals"] else 2.0))), 1),
        "product_moat": round(min(95.0, max(54.0, 72.0 + len(site["product_signals"]) * 3.5)), 1),
        "distribution": round(min(94.0, max(52.0, 68.0 + (10.0 if has_plg else 0.0) + (7.0 if has_ent else 0.0) + (6.0 if has_oss else 0.0))), 1),
        "community_signal": round(min(96.0, max(35.0, hn_momentum_score)), 1),
        "unit_economics": round(min(93.0, max(50.0, 86.0 - max(0.0, bm - 0.8) * 11.0 + (nrr - 115.0) * 0.3)), 1),
    }
    conviction = compute_weighted_conviction(scores)
    verdict = classify_ic_verdict(conviction)

    bull_points = [
        {
            "claim": f"Sharp category positioning backed by live product proof on {domain}.",
            "evidence": f'Site leads with "{site["headline"][:95]}" and surfaces {", ".join(site["product_signals"][:3])}.',
        },
        {
            "claim": f"Organic developer pull lowers CAC ({len(hn_stories)} HN threads, {pts:,} pts).",
            "evidence": f'Top thread "{top_hn[:88]}" drives bottom-up adoption without paid enterprise outbound.',
        },
        {
            "claim": f"Asymmetric 3-year compounding to ${p50:.1f}M P50 ARR (${p90:.1f}M P90).",
            "evidence": f"Firecracker 2,000-path model yields {bm:.2f}x median burn multiple and {nrr:.0f}% modeled NRR at {stage}.",
        },
    ]
    bear_points = [
        {
            "claim": "Incumbent bundling can compress standalone expansion multiples.",
            "evidence": f"Hyperscalers and suite incumbents can copy core workflows unless {name} deepens workflow lock-in.",
        },
        {
            "claim": f"Downside tail lands at ${p10:.1f}M P10 ARR if growth decays faster than modeled.",
            "evidence": f"Monte Carlo downside assumes NRR slippage and rising enterprise sales cycles beyond {stage} baselines.",
        },
        {
            "claim": "Pricing power vs. free/open-source cannibalization needs cohort diligence.",
            "evidence": f"Detected pricing posture ({', '.join(site['pricing_signals'][:2])}) requires validating paid conversion and gross margin durability.",
        },
    ]

    wiki_clause = f" Recognized in Wikipedia ({wiki['title']})." if wiki and wiki.get("title") else ""
    summary = (
        f"{name} ({stage}) scores {conviction:.0f}/100 ({verdict}): live site capture shows "
        f"{', '.join(site['product_signals'][:3])}, HN pulls {pts:,} points across {len(hn_stories)} threads, "
        f"and the 2,000-path Firecracker model projects ${p50:.1f}M P50 ARR in 3 years ({bm:.2f}x burn multiple).{wiki_clause}"
    )

    return {
        "verdict": verdict,
        "conviction_score": conviction,
        "executive_summary": summary,
        "scorecard": [
            {"key": k, "label": SCORECARD_LABELS[k], "score": round(scores[k], 1)}
            for k in SCORECARD_WEIGHTS
        ],
        "bull_points": bull_points,
        "bear_points": bear_points,
    }


def merge_ic_debate_results(
    *,
    bull_raw: str | None,
    bear_raw: str | None,
    site: dict[str, Any],
    hn_stories: list[dict[str, Any]],
    hn_momentum_score: float,
    quant: dict[str, Any],
    stage: str,
    wiki: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge parallel Bull Advocate and Bear Skeptic LLM outputs with strict schema normalization."""
    fallback = build_fallback_ic_debate(
        site=site,
        hn_stories=hn_stories,
        hn_momentum_score=hn_momentum_score,
        quant=quant,
        stage=stage,
        wiki=wiki,
    )
    bull_obj = extract_json_object(bull_raw) or {}
    bear_obj = extract_json_object(bear_raw) or {}

    bull_points = _normalize_points(bull_obj.get("bull_points") or bull_obj.get("points"), fallback=fallback["bull_points"])
    bear_points = _normalize_points(bear_obj.get("bear_points") or bear_obj.get("points"), fallback=fallback["bear_points"])

    # Blend Bull & Bear axis scores (if provided by LLM) with deterministic anchors
    fallback_map = {row["key"]: row["score"] for row in fallback["scorecard"]}
    bull_scores = bull_obj.get("scores") if isinstance(bull_obj.get("scores"), dict) else {}
    bear_scores = bear_obj.get("scores") if isinstance(bear_obj.get("scores"), dict) else {}

    merged_scores: dict[str, float] = {}
    for key in SCORECARD_WEIGHTS:
        vals: list[float] = []
        for src in (bull_scores, bear_scores):
            raw_v = src.get(key)
            if isinstance(raw_v, (int, float)) and 0 <= float(raw_v) <= 100:
                vals.append(float(raw_v))
        if vals:
            avg_llm = sum(vals) / len(vals)
            # Keep community_signal anchored 40% to actual HN momentum so LLM never hallucinates traction
            if key == "community_signal":
                merged_scores[key] = round(avg_llm * 0.6 + fallback_map[key] * 0.4, 1)
            else:
                merged_scores[key] = round(avg_llm, 1)
        else:
            merged_scores[key] = fallback_map[key]

    conviction = compute_weighted_conviction(merged_scores)
    verdict = classify_ic_verdict(conviction)

    exec_summary = clean_ws(
        str(bull_obj.get("executive_summary") or bear_obj.get("executive_summary") or "")
    )
    if len(exec_summary) < 40:
        exec_summary = fallback["executive_summary"]

    return {
        "verdict": verdict,
        "conviction_score": conviction,
        "executive_summary": exec_summary[:340],
        "scorecard": [
            {"key": k, "label": SCORECARD_LABELS[k], "score": round(merged_scores[k], 1)}
            for k in SCORECARD_WEIGHTS
        ],
        "bull_points": bull_points,
        "bear_points": bear_points,
    }


def evaluate_eval_case(payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministic evaluator for b3iq.yaml `diligence-quality` CI evals."""
    task = str(payload.get("task") or "").strip().lower()
    if task == "ic_verdict":
        scores = payload.get("scores") or {}
        if not isinstance(scores, dict):
            raise ValueError("scores must be an object")
        val = compute_weighted_conviction(scores)
        return {"value": val, "label": classify_ic_verdict(val)}

    if task == "burn_multiple":
        burn = float(payload["net_burn_annual_m"])
        net_new = float(payload["net_new_arr_m"])
        if net_new <= 0:
            raise ValueError("net_new_arr_m must be positive")
        bm = round(burn / net_new, 2)
        if bm <= 1.2:
            label = "efficient"
        elif bm <= 2.0:
            label = "balanced"
        else:
            label = "heavy_burn"
        return {"value": bm, "label": label}

    if task == "normalize_url":
        norm, domain, _ = normalize_target_url(str(payload.get("raw") or ""))
        return {"value": 1.0, "label": norm, "domain": domain}

    if task == "hn_momentum":
        pts = int(payload.get("points_total") or 0)
        cmts = int(payload.get("comments_total") or 0)
        cnt = int(payload.get("story_count") or 0)
        val, label = compute_hn_momentum(pts, cmts, cnt)
        return {"value": val, "label": label}

    if task == "monte_carlo_check":
        sim_inputs = build_sim_inputs(
            domain=str(payload.get("domain") or "linear.app"),
            stage=str(payload.get("stage") or "Series A"),
            starting_arr_m=payload.get("starting_arr_m"),
            annual_growth_pct=payload.get("annual_growth_pct"),
            nrr_pct=payload.get("nrr_pct"),
            monthly_burn_m=payload.get("monthly_burn_m"),
            paths=2000,
        )
        res = run_monte_carlo_core(sim_inputs)
        monotonic = res["year3_p10_m"] < res["year3_p50_m"] < res["year3_p90_m"] and "<svg" in res["svg_fan_chart"]
        return {
            "value": 1.0 if monotonic else 0.0,
            "label": "monotonic_percentiles" if monotonic else "invalid_distribution",
            "year3_p50_m": res["year3_p50_m"],
        }

    raise ValueError(f"Unsupported eval task: {task}")
