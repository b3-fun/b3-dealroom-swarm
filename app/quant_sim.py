from __future__ import annotations

import hashlib
import html
import json
import math
import random
import re
import time
from typing import Any

from app.models import STAGE_BASELINES

_JSON_BLOCK_RE = re.compile(
    r"<!--QUANT_JSON_START-->(.*?)<!--QUANT_JSON_END-->",
    re.DOTALL | re.IGNORECASE,
)


def build_sim_inputs(
    *,
    domain: str,
    stage: str,
    starting_arr_m: float | None = None,
    annual_growth_pct: float | None = None,
    nrr_pct: float | None = None,
    monthly_burn_m: float | None = None,
    paths: int = 2000,
) -> dict[str, Any]:
    base = STAGE_BASELINES.get(stage, STAGE_BASELINES["Series A"])
    seed_bytes = hashlib.sha256(f"{domain.lower()}:{stage}".encode("utf-8")).digest()
    seed = int.from_bytes(seed_bytes[:4], "big")
    return {
        "domain": domain,
        "stage": stage,
        "paths": max(200, min(5000, int(paths))),
        "horizon_quarters": 12,
        "seed": seed,
        "starting_arr_m": round(float(starting_arr_m if starting_arr_m is not None else base["starting_arr_m"]), 2),
        "annual_growth_pct": round(float(annual_growth_pct if annual_growth_pct is not None else base["annual_growth_pct"]), 1),
        "nrr_pct": round(float(nrr_pct if nrr_pct is not None else base["nrr_pct"]), 1),
        "monthly_burn_m": round(float(monthly_burn_m if monthly_burn_m is not None else base["monthly_burn_m"]), 3),
        "gross_margin_pct": round(float(base["gross_margin_pct"]), 1),
        "volatility": round(float(base["volatility"]), 3),
        "exit_multiple": round(float(base["exit_multiple"]), 1),
    }


def _fmt_money_m(val: float) -> str:
    if val >= 1000.0:
        return f"${val / 1000.0:.2f}B"
    if val >= 100.0:
        return f"${val:.0f}M"
    if val >= 10.0:
        return f"${val:.1f}M"
    return f"${val:.2f}M"


def _nice_ceiling(max_val: float) -> tuple[float, list[float]]:
    if max_val <= 0:
        return 10.0, [0.0, 2.5, 5.0, 7.5, 10.0]
    raw_step = max_val / 4.0
    mag = 10 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.0:
        step = 1.0 * mag
    elif norm <= 1.5:
        step = 1.5 * mag
    elif norm <= 2.0:
        step = 2.0 * mag
    elif norm <= 2.5:
        step = 2.5 * mag
    elif norm <= 3.0:
        step = 3.0 * mag
    elif norm <= 4.0:
        step = 4.0 * mag
    elif norm <= 5.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    steps = max(3, int(math.ceil((max_val * 1.04) / step)))
    ceil_val = round(step * steps, 4)
    ticks = [round(step * i, 4) for i in range(steps + 1)]
    return ceil_val, ticks


def build_fan_chart_svg(
    *,
    quarters: list[str],
    series: dict[str, list[float]],
    domain: str,
    stage: str,
    paths: int,
) -> str:
    """Build a crisp, dark-mode-compatible B3IQ cobalt Monte Carlo SVG fan chart with zero label overlap."""
    w = 640
    h = 278
    pad_l = 56
    pad_r = 122
    pad_t = 34
    pad_b = 32
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    p10 = series["p10"]
    p25 = series["p25"]
    p50 = series["p50"]
    p75 = series["p75"]
    p90 = series["p90"]
    n = len(p50)
    max_y = max(max(p90), 1.0)
    y_ceil, y_ticks = _nice_ceiling(max_y * 1.05)

    def sx(idx: int) -> float:
        if n <= 1:
            return float(pad_l)
        return pad_l + (idx / (n - 1)) * plot_w

    def sy(val: float) -> float:
        ratio = max(0.0, min(1.0, val / y_ceil)) if y_ceil > 0 else 0.0
        return pad_t + plot_h * (1.0 - ratio)

    def poly_points(upper: list[float], lower: list[float]) -> str:
        pts_u = [f"{sx(i):.1f},{sy(v):.1f}" for i, v in enumerate(upper)]
        pts_l = [f"{sx(i):.1f},{sy(v):.1f}" for i, v in reversed(list(enumerate(lower)))]
        return " ".join(pts_u + pts_l)

    def line_path(vals: list[float]) -> str:
        return " ".join(
            f"{'M' if i == 0 else 'L'}{sx(i):.1f},{sy(v):.1f}"
            for i, v in enumerate(vals)
        )

    grid_parts: list[str] = []
    for t in y_ticks:
        y = sy(t)
        label = "$0" if t == 0 else _fmt_money_m(t)
        grid_parts.append(
            f'<line class="mc-grid" x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" '
            f'stroke="#e4e4e7" stroke-width="1" />'
        )
        grid_parts.append(
            f'<text class="mc-axis" x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'fill="#71717a" font-size="11" font-weight="500">{html.escape(label)}</text>'
        )

    x_markers = [(0, "Now"), (4, "Y1"), (8, "Y2"), (n - 1, "Y3")]
    x_parts: list[str] = []
    for idx, lbl in x_markers:
        if idx < n:
            x = sx(idx)
            x_parts.append(
                f'<line class="mc-tick" x1="{x:.1f}" y1="{pad_t + plot_h}" x2="{x:.1f}" y2="{pad_t + plot_h + 5}" '
                f'stroke="#d4d4d8" stroke-width="1" />'
            )
            x_parts.append(
                f'<text class="mc-axis" x="{x:.1f}" y="{pad_t + plot_h + 20}" text-anchor="middle" '
                f'fill="#71717a" font-size="11" font-weight="500">{lbl}</text>'
            )

    # Compute non-overlapping end callout labels in the right gutter
    raw_callouts = [
        {"key": "P90", "val": p90[-1], "y_actual": sy(p90[-1]), "color": "#2563EB", "weight": "600"},
        {"key": "P50", "val": p50[-1], "y_actual": sy(p50[-1]), "color": "#0c3eff", "weight": "700"},
        {"key": "P10", "val": p10[-1], "y_actual": sy(p10[-1]), "color": "#71717a", "weight": "600"},
    ]
    min_gap = 22.0
    placed_y = [c["y_actual"] for c in raw_callouts]
    # Top-down push
    for i in range(1, len(placed_y)):
        if placed_y[i] - placed_y[i - 1] < min_gap:
            placed_y[i] = placed_y[i - 1] + min_gap
    # Clamp bottom and push upward if needed
    max_label_y = pad_t + plot_h - 4
    if placed_y[-1] > max_label_y:
        shift = placed_y[-1] - max_label_y
        placed_y = [y - shift for y in placed_y]
        for i in range(len(placed_y) - 2, -1, -1):
            if placed_y[i + 1] - placed_y[i] < min_gap:
                placed_y[i] = placed_y[i + 1] - min_gap
    if placed_y[0] < pad_t + 8:
        placed_y[0] = pad_t + 8
        for i in range(1, len(placed_y)):
            if placed_y[i] - placed_y[i - 1] < min_gap:
                placed_y[i] = placed_y[i - 1] + min_gap

    end_x = sx(n - 1)
    callout_parts: list[str] = []
    for c, ly in zip(raw_callouts, placed_y):
        tag_cls = f"mc-label-{c['key'].lower()}"
        callout_parts.append(
            f'<line class="mc-leader" x1="{end_x + 4:.1f}" y1="{c["y_actual"]:.1f}" '
            f'x2="{end_x + 12:.1f}" y2="{ly:.1f}" stroke="#d4d4d8" stroke-width="1" />'
        )
        callout_parts.append(
            f'<text class="{tag_cls}" x="{end_x + 16:.1f}" y="{ly + 4:.1f}" '
            f'fill="{c["color"]}" font-size="11.5" font-weight="{c["weight"]}">'
            f'{c["key"]} {html.escape(_fmt_money_m(c["val"]))}</text>'
        )

    outer_poly = poly_points(p90, p10)
    inner_poly = poly_points(p75, p25)
    p90_path = line_path(p90)
    p50_path = line_path(p50)
    p10_path = line_path(p10)
    aria = f"{domain} {stage} 3-year ARR Monte Carlo fan chart across {paths:,} paths"

    return (
        f'<svg class="mc-fan-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'role="img" aria-label="{html.escape(aria)}">'
        f'<rect class="mc-bg" x="0" y="0" width="{w}" height="{h}" rx="8" fill="#fafafa" />'
        # Top compact inline legend
        f'<g font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif">'
        f'<rect x="{pad_l}" y="12" width="12" height="3" rx="1.5" fill="#2563EB" />'
        f'<text class="mc-legend" x="{pad_l + 17}" y="17" fill="#3f3f46" font-size="11" font-weight="600">P50 median</text>'
        f'<rect x="{pad_l + 96}" y="10" width="10" height="8" rx="2" fill="#2563EB" fill-opacity="0.24" />'
        f'<text class="mc-legend-muted" x="{pad_l + 111}" y="17" fill="#71717a" font-size="11" font-weight="500">P25–P75</text>'
        f'<rect x="{pad_l + 172}" y="10" width="10" height="8" rx="2" fill="#2563EB" fill-opacity="0.11" />'
        f'<text class="mc-legend-muted" x="{pad_l + 187}" y="17" fill="#71717a" font-size="11" font-weight="500">P10–P90 ({paths:,} paths)</text>'
        + "".join(grid_parts)
        + f'<line class="mc-axis-line" x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" y2="{pad_t + plot_h}" stroke="#d4d4d8" stroke-width="1" />'
        + "".join(x_parts)
        + f'<polygon class="mc-band-outer" points="{outer_poly}" fill="#2563EB" fill-opacity="0.11" />'
        + f'<polygon class="mc-band-inner" points="{inner_poly}" fill="#2563EB" fill-opacity="0.22" />'
        + f'<path class="mc-line-p90" d="{p90_path}" fill="none" stroke="#2563EB" stroke-opacity="0.58" stroke-width="1.35" stroke-dasharray="4 3" />'
        + f'<path class="mc-line-p10" d="{p10_path}" fill="none" stroke="#71717a" stroke-opacity="0.62" stroke-width="1.25" stroke-dasharray="4 3" />'
        + f'<path class="mc-line-p50" d="{p50_path}" fill="none" stroke="#2563EB" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />'
        + f'<circle class="mc-dot-start" cx="{sx(0):.1f}" cy="{sy(p50[0]):.1f}" r="3.2" fill="#ffffff" stroke="#2563EB" stroke-width="2" />'
        + f'<circle class="mc-dot-p90" cx="{end_x:.1f}" cy="{sy(p90[-1]):.1f}" r="3" fill="#2563EB" fill-opacity="0.7" />'
        + f'<circle class="mc-dot-p50" cx="{end_x:.1f}" cy="{sy(p50[-1]):.1f}" r="4.2" fill="#ffffff" stroke="#2563EB" stroke-width="2.4" />'
        + f'<circle class="mc-dot-p10" cx="{end_x:.1f}" cy="{sy(p10[-1]):.1f}" r="3" fill="#71717a" />'
        + "".join(callout_parts)
        + "</g></svg>"
    )


def run_monte_carlo_core(inputs: dict[str, Any]) -> dict[str, Any]:
    """Run correlated 2,000-path log-normal ARR, NRR, and burn-multiple Monte Carlo simulation."""
    domain = str(inputs.get("domain") or "company.com")
    stage = str(inputs.get("stage") or "Series A")
    paths = int(inputs.get("paths") or 2000)
    horizon_q = int(inputs.get("horizon_quarters") or 12)
    seed = int(inputs.get("seed") or 42)
    start_arr = float(inputs.get("starting_arr_m") or 4.8)
    annual_growth_pct = float(inputs.get("annual_growth_pct") or 118.0)
    nrr_pct = float(inputs.get("nrr_pct") or 124.0)
    monthly_burn = float(inputs.get("monthly_burn_m") or 0.48)
    gross_margin_pct = float(inputs.get("gross_margin_pct") or 81.0)
    vol = float(inputs.get("volatility") or 0.26)
    exit_mult = float(inputs.get("exit_multiple") or 12.5)

    rng = random.Random(seed)
    # Quarterly log drift with realistic SaaS growth endurance decay (0.86 annual decay factor)
    base_annual_mult = max(1.05, 1.0 + annual_growth_pct / 100.0)
    nrr_boost = (nrr_pct - 100.0) / 100.0
    dt = 0.25
    q_sigma = vol * math.sqrt(dt)

    trajectories: list[list[float]] = [[] for _ in range(horizon_q + 1)]
    end_nrrs: list[float] = []
    burn_multiples: list[float] = []
    hit_100m = 0

    for _ in range(paths):
        arr = start_arr
        trajectories[0].append(arr)
        # Path-level regime factor (macro / execution correlation)
        regime = rng.gauss(0.0, 0.14)
        nrr_path = max(0.85, min(1.55, (nrr_pct / 100.0) + regime * 0.25 + rng.gauss(0.0, 0.04)))
        end_nrrs.append(nrr_path * 100.0)

        y1_arr = start_arr
        for q in range(1, horizon_q + 1):
            year_idx = (q - 1) / 4.0
            # Realistic endurance decay as scale increases
            endurance = 0.86 ** year_idx
            eff_annual_g = max(0.08, (base_annual_mult - 1.0) * endurance + 0.12 * (nrr_path - 1.0) + regime * 0.35)
            q_mu = math.log(1.0 + eff_annual_g) * dt
            shock = rng.gauss(0.0, q_sigma)
            arr = max(start_arr * 0.35, arr * math.exp(q_mu - 0.5 * q_sigma * q_sigma + shock))
            trajectories[q].append(arr)
            if q == 4:
                y1_arr = arr

        net_new_y1 = max(0.2, y1_arr - start_arr)
        annual_burn = monthly_burn * 12.0 * max(0.75, 1.0 - 0.10 * (gross_margin_pct - 75.0) / 25.0)
        burn_multiples.append(annual_burn / net_new_y1)
        if arr >= 100.0:
            hit_100m += 1

    def percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        k = (len(sorted_vals) - 1) * (pct / 100.0)
        lo = math.floor(k)
        hi = math.ceil(k)
        if lo == hi:
            return sorted_vals[lo]
        return sorted_vals[lo] + (k - lo) * (sorted_vals[hi] - sorted_vals[lo])

    series: dict[str, list[float]] = {"p10": [], "p25": [], "p50": [], "p75": [], "p90": []}
    for q in range(horizon_q + 1):
        vals = sorted(trajectories[q])
        for label, pct in (("p10", 10), ("p25", 25), ("p50", 50), ("p75", 75), ("p90", 90)):
            series[label].append(round(percentile(vals, pct), 2))

    quarters = ["Now"] + [f"Q{q}" for q in range(1, horizon_q + 1)]
    bm_sorted = sorted(burn_multiples)
    nrr_sorted = sorted(end_nrrs)
    y3_p10 = series["p10"][-1]
    y3_p50 = series["p50"][-1]
    y3_p90 = series["p90"][-1]
    y3_cagr = round(((y3_p50 / max(start_arr, 0.1)) ** (1.0 / 3.0) - 1.0) * 100.0, 1)
    median_bm = round(percentile(bm_sorted, 50), 2)
    median_nrr = round(percentile(nrr_sorted, 50), 1)
    prob_100m = round((hit_100m / max(1, paths)) * 100.0, 1)

    svg = build_fan_chart_svg(
        quarters=quarters,
        series=series,
        domain=domain,
        stage=stage,
        paths=paths,
    )

    return {
        "domain": domain,
        "stage": stage,
        "paths": paths,
        "horizon_years": 3,
        "assumptions": {
            "starting_arr_m": start_arr,
            "annual_growth_pct": annual_growth_pct,
            "nrr_pct": nrr_pct,
            "monthly_burn_m": monthly_burn,
            "gross_margin_pct": gross_margin_pct,
            "volatility": vol,
            "exit_multiple": exit_mult,
            "nrr_boost": round(nrr_boost, 3),
        },
        "quarters": quarters,
        "series": series,
        "year3_p10_m": y3_p10,
        "year3_p25_m": series["p25"][-1],
        "year3_p50_m": y3_p50,
        "year3_p75_m": series["p75"][-1],
        "year3_p90_m": y3_p90,
        "implied_exit_p50_m": round(y3_p50 * exit_mult, 1),
        "implied_exit_p90_m": round(y3_p90 * exit_mult, 1),
        "implied_burn_multiple": median_bm,
        "median_nrr_pct": median_nrr,
        "y3_cagr_pct": y3_cagr,
        "prob_100m_arr_pct": prob_100m,
        "svg_fan_chart": svg,
    }


def build_sandbox_script() -> str:
    """Self-contained pure-stdlib Python script uploaded to Firecracker /workspace/monte_carlo.py."""
    return '''import html
import json
import math
import random
import sys


def fmt_money_m(val):
    if val >= 1000.0:
        return f"${val / 1000.0:.2f}B"
    if val >= 100.0:
        return f"${val:.0f}M"
    if val >= 10.0:
        return f"${val:.1f}M"
    return f"${val:.2f}M"


def nice_ceiling(max_val):
    if max_val <= 0:
        return 10.0, [0.0, 2.5, 5.0, 7.5, 10.0]
    raw_step = max_val / 4.0
    mag = 10 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.0:
        step = 1.0 * mag
    elif norm <= 1.5:
        step = 1.5 * mag
    elif norm <= 2.0:
        step = 2.0 * mag
    elif norm <= 2.5:
        step = 2.5 * mag
    elif norm <= 3.0:
        step = 3.0 * mag
    elif norm <= 4.0:
        step = 4.0 * mag
    elif norm <= 5.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    steps = max(3, int(math.ceil((max_val * 1.04) / step)))
    ceil_val = round(step * steps, 4)
    return ceil_val, [round(step * i, 4) for i in range(steps + 1)]


def build_svg(quarters, series, domain, stage, paths):
    w, h = 640, 278
    pad_l, pad_r, pad_t, pad_b = 56, 122, 34, 32
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    p10, p25, p50, p75, p90 = series["p10"], series["p25"], series["p50"], series["p75"], series["p90"]
    n = len(p50)
    y_ceil, y_ticks = nice_ceiling(max(max(p90), 1.0) * 1.05)

    def sx(idx):
        return float(pad_l) if n <= 1 else pad_l + (idx / (n - 1)) * plot_w

    def sy(val):
        ratio = max(0.0, min(1.0, val / y_ceil)) if y_ceil > 0 else 0.0
        return pad_t + plot_h * (1.0 - ratio)

    def poly(upper, lower):
        u = [f"{sx(i):.1f},{sy(v):.1f}" for i, v in enumerate(upper)]
        l = [f"{sx(i):.1f},{sy(v):.1f}" for i, v in reversed(list(enumerate(lower)))]
        return " ".join(u + l)

    def path_d(vals):
        return " ".join(f"{'M' if i == 0 else 'L'}{sx(i):.1f},{sy(v):.1f}" for i, v in enumerate(vals))

    grid_parts = []
    for t in y_ticks:
        y = sy(t)
        lbl = "$0" if t == 0 else fmt_money_m(t)
        grid_parts.append(f'<line class="mc-grid" x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" stroke="#e4e4e7" stroke-width="1" />')
        grid_parts.append(f'<text class="mc-axis" x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#71717a" font-size="11" font-weight="500">{html.escape(lbl)}</text>')

    x_parts = []
    for idx, lbl in ((0, "Now"), (4, "Y1"), (8, "Y2"), (n - 1, "Y3")):
        if idx < n:
            x = sx(idx)
            x_parts.append(f'<line class="mc-tick" x1="{x:.1f}" y1="{pad_t + plot_h}" x2="{x:.1f}" y2="{pad_t + plot_h + 5}" stroke="#d4d4d8" stroke-width="1" />')
            x_parts.append(f'<text class="mc-axis" x="{x:.1f}" y="{pad_t + plot_h + 20}" text-anchor="middle" fill="#71717a" font-size="11" font-weight="500">{lbl}</text>')

    callouts = [
        {"key": "P90", "val": p90[-1], "y": sy(p90[-1]), "color": "#2563EB", "w": "600"},
        {"key": "P50", "val": p50[-1], "y": sy(p50[-1]), "color": "#0c3eff", "w": "700"},
        {"key": "P10", "val": p10[-1], "y": sy(p10[-1]), "color": "#71717a", "w": "600"},
    ]
    min_gap = 22.0
    py = [c["y"] for c in callouts]
    for i in range(1, len(py)):
        if py[i] - py[i - 1] < min_gap:
            py[i] = py[i - 1] + min_gap
    max_ly = pad_t + plot_h - 4
    if py[-1] > max_ly:
        shift = py[-1] - max_ly
        py = [y - shift for y in py]
        for i in range(len(py) - 2, -1, -1):
            if py[i + 1] - py[i] < min_gap:
                py[i] = py[i + 1] - min_gap
    if py[0] < pad_t + 8:
        py[0] = pad_t + 8
        for i in range(1, len(py)):
            if py[i] - py[i - 1] < min_gap:
                py[i] = py[i - 1] + min_gap

    end_x = sx(n - 1)
    c_parts = []
    for c, ly in zip(callouts, py):
        c_parts.append(f'<line class="mc-leader" x1="{end_x + 4:.1f}" y1="{c["y"]:.1f}" x2="{end_x + 12:.1f}" y2="{ly:.1f}" stroke="#d4d4d8" stroke-width="1" />')
        c_parts.append(f'<text class="mc-label-{c["key"].lower()}" x="{end_x + 16:.1f}" y="{ly + 4:.1f}" fill="{c["color"]}" font-size="11.5" font-weight="{c["w"]}">{c["key"]} {html.escape(fmt_money_m(c["val"]))}</text>')

    aria = f"{domain} {stage} 3-year ARR Monte Carlo fan chart across {paths:,} paths"
    return (
        f'<svg class="mc-fan-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(aria)}">'
        f'<rect class="mc-bg" x="0" y="0" width="{w}" height="{h}" rx="8" fill="#fafafa" />'
        f'<g font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif">'
        f'<rect x="{pad_l}" y="12" width="12" height="3" rx="1.5" fill="#2563EB" />'
        f'<text class="mc-legend" x="{pad_l + 17}" y="17" fill="#3f3f46" font-size="11" font-weight="600">P50 median</text>'
        f'<rect x="{pad_l + 96}" y="10" width="10" height="8" rx="2" fill="#2563EB" fill-opacity="0.24" />'
        f'<text class="mc-legend-muted" x="{pad_l + 111}" y="17" fill="#71717a" font-size="11" font-weight="500">P25–P75</text>'
        f'<rect x="{pad_l + 172}" y="10" width="10" height="8" rx="2" fill="#2563EB" fill-opacity="0.11" />'
        f'<text class="mc-legend-muted" x="{pad_l + 187}" y="17" fill="#71717a" font-size="11" font-weight="500">P10–P90 ({paths:,} paths)</text>'
        + "".join(grid_parts)
        + f'<line class="mc-axis-line" x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" y2="{pad_t + plot_h}" stroke="#d4d4d8" stroke-width="1" />'
        + "".join(x_parts)
        + f'<polygon class="mc-band-outer" points="{poly(p90, p10)}" fill="#2563EB" fill-opacity="0.11" />'
        + f'<polygon class="mc-band-inner" points="{poly(p75, p25)}" fill="#2563EB" fill-opacity="0.22" />'
        + f'<path class="mc-line-p90" d="{path_d(p90)}" fill="none" stroke="#2563EB" stroke-opacity="0.58" stroke-width="1.35" stroke-dasharray="4 3" />'
        + f'<path class="mc-line-p10" d="{path_d(p10)}" fill="none" stroke="#71717a" stroke-opacity="0.62" stroke-width="1.25" stroke-dasharray="4 3" />'
        + f'<path class="mc-line-p50" d="{path_d(p50)}" fill="none" stroke="#2563EB" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />'
        + f'<circle class="mc-dot-start" cx="{sx(0):.1f}" cy="{sy(p50[0]):.1f}" r="3.2" fill="#ffffff" stroke="#2563EB" stroke-width="2" />'
        + f'<circle class="mc-dot-p90" cx="{end_x:.1f}" cy="{sy(p90[-1]):.1f}" r="3" fill="#2563EB" fill-opacity="0.7" />'
        + f'<circle class="mc-dot-p50" cx="{end_x:.1f}" cy="{sy(p50[-1]):.1f}" r="4.2" fill="#ffffff" stroke="#2563EB" stroke-width="2.4" />'
        + f'<circle class="mc-dot-p10" cx="{end_x:.1f}" cy="{sy(p10[-1]):.1f}" r="3" fill="#71717a" />'
        + "".join(c_parts)
        + "</g></svg>"
    )


def main():
    with open(sys.argv[1], "r", encoding="utf-8") as fh:
        inp = json.load(fh)
    domain = str(inp.get("domain") or "company.com")
    stage = str(inp.get("stage") or "Series A")
    paths = int(inp.get("paths") or 2000)
    horizon_q = int(inp.get("horizon_quarters") or 12)
    seed = int(inp.get("seed") or 42)
    start_arr = float(inp.get("starting_arr_m") or 4.8)
    annual_growth_pct = float(inp.get("annual_growth_pct") or 118.0)
    nrr_pct = float(inp.get("nrr_pct") or 124.0)
    monthly_burn = float(inp.get("monthly_burn_m") or 0.48)
    gross_margin_pct = float(inp.get("gross_margin_pct") or 81.0)
    vol = float(inp.get("volatility") or 0.26)
    exit_mult = float(inp.get("exit_multiple") or 12.5)

    rng = random.Random(seed)
    base_mult = max(1.05, 1.0 + annual_growth_pct / 100.0)
    dt = 0.25
    q_sigma = vol * math.sqrt(dt)
    traj = [[] for _ in range(horizon_q + 1)]
    end_nrrs = []
    bms = []
    hit_100m = 0

    for _ in range(paths):
        arr = start_arr
        traj[0].append(arr)
        regime = rng.gauss(0.0, 0.14)
        nrr_p = max(0.85, min(1.55, (nrr_pct / 100.0) + regime * 0.25 + rng.gauss(0.0, 0.04)))
        end_nrrs.append(nrr_p * 100.0)
        y1_arr = start_arr
        for q in range(1, horizon_q + 1):
            endurance = 0.86 ** ((q - 1) / 4.0)
            eff_g = max(0.08, (base_mult - 1.0) * endurance + 0.12 * (nrr_p - 1.0) + regime * 0.35)
            q_mu = math.log(1.0 + eff_g) * dt
            shock = rng.gauss(0.0, q_sigma)
            arr = max(start_arr * 0.35, arr * math.exp(q_mu - 0.5 * q_sigma * q_sigma + shock))
            traj[q].append(arr)
            if q == 4:
                y1_arr = arr
        net_new = max(0.2, y1_arr - start_arr)
        ann_burn = monthly_burn * 12.0 * max(0.75, 1.0 - 0.10 * (gross_margin_pct - 75.0) / 25.0)
        bms.append(ann_burn / net_new)
        if arr >= 100.0:
            hit_100m += 1

    def pct_val(arr_sorted, p):
        k = (len(arr_sorted) - 1) * (p / 100.0)
        lo, hi = math.floor(k), math.ceil(k)
        return arr_sorted[lo] if lo == hi else arr_sorted[lo] + (k - lo) * (arr_sorted[hi] - arr_sorted[lo])

    series = {"p10": [], "p25": [], "p50": [], "p75": [], "p90": []}
    for q in range(horizon_q + 1):
        s_vals = sorted(traj[q])
        for lbl, p in (("p10", 10), ("p25", 25), ("p50", 50), ("p75", 75), ("p90", 90)):
            series[lbl].append(round(pct_val(s_vals, p), 2))

    quarters = ["Now"] + [f"Q{q}" for q in range(1, horizon_q + 1)]
    y3_p10, y3_p50, y3_p90 = series["p10"][-1], series["p50"][-1], series["p90"][-1]
    result = {
        "domain": domain,
        "stage": stage,
        "paths": paths,
        "horizon_years": 3,
        "assumptions": {
            "starting_arr_m": start_arr,
            "annual_growth_pct": annual_growth_pct,
            "nrr_pct": nrr_pct,
            "monthly_burn_m": monthly_burn,
            "gross_margin_pct": gross_margin_pct,
            "volatility": vol,
            "exit_multiple": exit_mult,
        },
        "quarters": quarters,
        "series": series,
        "year3_p10_m": y3_p10,
        "year3_p25_m": series["p25"][-1],
        "year3_p50_m": y3_p50,
        "year3_p75_m": series["p75"][-1],
        "year3_p90_m": y3_p90,
        "implied_exit_p50_m": round(y3_p50 * exit_mult, 1),
        "implied_exit_p90_m": round(y3_p90 * exit_mult, 1),
        "implied_burn_multiple": round(pct_val(sorted(bms), 50), 2),
        "median_nrr_pct": round(pct_val(sorted(end_nrrs), 50), 1),
        "y3_cagr_pct": round(((y3_p50 / max(start_arr, 0.1)) ** (1.0 / 3.0) - 1.0) * 100.0, 1),
        "prob_100m_arr_pct": round((hit_100m / max(1, paths)) * 100.0, 1),
        "svg_fan_chart": build_svg(quarters, series, domain, stage, paths),
    }
    print(f"Firecracker Monte Carlo ({paths:,} paths, {stage}) for {domain}")
    print(f"3Y ARR: P10={fmt_money_m(y3_p10)} | P50={fmt_money_m(y3_p50)} | P90={fmt_money_m(y3_p90)}")
    print(f"Implied Exit (P50 @ {exit_mult}x): {fmt_money_m(result['implied_exit_p50_m'])} | Burn Multiple: {result['implied_burn_multiple']}x")
    print("<!--QUANT_JSON_START-->")
    print(json.dumps(result, separators=(",", ":")))
    print("<!--QUANT_JSON_END-->")


if __name__ == "__main__":
    main()
'''


def parse_sandbox_quant_stdout(stdout: str) -> dict[str, Any] | None:
    if not stdout:
        return None
    m = _JSON_BLOCK_RE.search(stdout)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(1).strip())
        if isinstance(parsed, dict) and isinstance(parsed.get("series"), dict) and "year3_p50_m" in parsed:
            return parsed
    except json.JSONDecodeError:
        return None
    return None


def run_local_monte_carlo(inputs: dict[str, Any]) -> tuple[dict[str, Any], str, float]:
    started = time.perf_counter()
    res = run_monte_carlo_core(inputs)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
    stdout = (
        f"Deterministic Monte Carlo ({res['paths']:,} paths, {res['stage']}) for {res['domain']}\n"
        f"3Y ARR: P10={_fmt_money_m(res['year3_p10_m'])} | P50={_fmt_money_m(res['year3_p50_m'])} | P90={_fmt_money_m(res['year3_p90_m'])}\n"
        f"Implied Exit (P50 @ {res['assumptions']['exit_multiple']}x): {_fmt_money_m(res['implied_exit_p50_m'])} | "
        f"Burn Multiple: {res['implied_burn_multiple']}x"
    )
    return res, stdout, elapsed_ms
