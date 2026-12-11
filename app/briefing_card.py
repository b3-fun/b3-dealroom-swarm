from __future__ import annotations

from html import escape
from typing import Any


def _fmt_m(val: Any) -> str:
    if val is None:
        return "—"
    v = float(val)
    if v >= 1000.0:
        return f"${v / 1000.0:.2f}B"
    if v >= 100.0:
        return f"${v:.0f}M"
    return f"${v:.1f}M"


def build_ic_briefing_card_html(memo: dict[str, Any]) -> str:
    """Build a crisp self-contained 1200x675 IC Briefing Card HTML for B3IQ Render PNG export."""
    payload = memo.get("payload") or {}
    site = payload.get("site") or {}
    quant = payload.get("quant") or {}
    ic = payload.get("ic") or {}
    hn = payload.get("hn") or {}

    company = str(memo.get("company_name") or site.get("company_name") or memo.get("domain") or "Target")
    domain = str(memo.get("domain") or site.get("domain") or "")
    stage = str(memo.get("stage") or "Series A")
    verdict = str(ic.get("verdict") or memo.get("verdict") or "Dig Deeper")
    score = float(ic.get("conviction_score") or memo.get("conviction_score") or 0.0)
    summary = str(ic.get("executive_summary") or memo.get("executive_summary") or "")[:240]
    svg_chart = str(quant.get("svg_fan_chart") or "")
    latency_s = round(float(memo.get("swarm_latency_ms") or 0.0) / 1000.0, 1)

    verdict_palette = {
        "Conviction Buy": ("#006f31", "rgba(137, 242, 182, 0.30)", "#6ceca3"),
        "Dig Deeper": ("#805400", "rgba(255, 222, 128, 0.34)", "#ffd666"),
        "Pass": ("#bd1530", "rgba(255, 177, 186, 0.30)", "#ff9aa6"),
    }
    v_fg, v_bg, v_line = verdict_palette.get(verdict, ("#0c3eff", "#e8f3ff", "#86baff"))

    bulls = (ic.get("bull_points") or [])[:2]
    bears = (ic.get("bear_points") or [])[:2]
    scorecard = (ic.get("scorecard") or [])[:5]

    bull_html = "".join(
        f'<li style="margin:0 0 8px 0;font:500 12.5px/1.4 ui-sans-serif,-apple-system,sans-serif;color:#27272a;">'
        f'<strong style="color:#006f31;">+ </strong>{escape(str(p.get("claim") or ""))}</li>'
        for p in bulls
    )
    bear_html = "".join(
        f'<li style="margin:0 0 8px 0;font:500 12.5px/1.4 ui-sans-serif,-apple-system,sans-serif;color:#27272a;">'
        f'<strong style="color:#bd1530;">− </strong>{escape(str(p.get("claim") or ""))}</li>'
        for p in bears
    )

    bars_html = "".join(
        f'<div style="display:grid;grid-template-columns:116px 1fr 34px;align-items:center;gap:8px;margin-bottom:6px;">'
        f'<span style="font:500 11.5px/1.2 ui-sans-serif,-apple-system,sans-serif;color:#52525b;">{escape(str(row.get("label") or ""))}</span>'
        f'<div style="height:7px;background:#ececee;border-radius:99px;overflow:hidden;">'
        f'<div style="height:100%;width:{min(100, max(4, float(row.get("score") or 0))):.0f}%;background:#2563EB;border-radius:99px;"></div></div>'
        f'<span style="font:600 11.5px/1.2 ui-monospace,Menlo,monospace;color:#27272a;text-align:right;">{float(row.get("score") or 0):.0f}</span>'
        f'</div>'
        for row in scorecard
    )

    hn_pts = int(hn.get("points_total") or 0)
    hn_cnt = len(hn.get("stories") or [])

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    width: 1200px;
    height: 675px;
    background: #f4f4f5;
    color: #27272a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", ui-sans-serif, sans-serif;
    padding: 24px 28px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  svg.mc-fan-chart {{ width: 100%; height: auto; display: block; }}
</style>
</head>
<body>
  <div style="display:flex;justify-content:space-between;align-items:center;padding-bottom:14px;border-bottom:1px solid #e4e4e7;">
    <div style="display:flex;align-items:center;gap:12px;">
      <div style="width:32px;height:32px;border-radius:8px;background:#0c3eff;color:#fff;display:flex;align-items:center;justify-content:center;font:800 14px/1 ui-sans-serif,sans-serif;">B3</div>
      <div>
        <div style="display:flex;align-items:center;gap:10px;">
          <span style="font:700 22px/1.15 -apple-system,sans-serif;letter-spacing:-0.025em;color:#202023;">{escape(company)}</span>
          <span style="font:500 12px/1 ui-monospace,Menlo,monospace;color:#71717a;background:#e4e4e7;padding:4px 8px;border-radius:5px;">{escape(domain)}</span>
          <span style="font:600 12px/1 -apple-system,sans-serif;color:#3f3f46;background:#ffffff;border:1px solid #d4d4d8;padding:4px 8px;border-radius:5px;">{escape(stage)}</span>
        </div>
        <div style="font:500 12.5px/1.35 -apple-system,sans-serif;color:#71717a;margin-top:4px;">{escape(summary[:140])}</div>
      </div>
    </div>
    <div style="text-align:right;">
      <div style="display:inline-flex;align-items:center;gap:8px;background:{v_bg};color:{v_fg};border:1px solid {v_line};padding:6px 12px;border-radius:7px;font:700 13px/1 -apple-system,sans-serif;">
        <span>{escape(verdict)}</span>
        <span style="font-family:ui-monospace,Menlo,monospace;">{score:.0f}/100</span>
      </div>
      <div style="font:500 11px/1.4 ui-monospace,Menlo,monospace;color:#71717a;margin-top:5px;">
        DEALROOM SWARM · 5 B3IQ PRIMITIVES · {latency_s:.1f}s
      </div>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:#e4e4e7;border-radius:10px;overflow:hidden;border:1px solid #e4e4e7;margin:12px 0;">
    <div style="background:#fff;padding:12px 16px;">
      <div style="font:500 11px/1.2 -apple-system,sans-serif;color:#71717a;">IC Conviction</div>
      <div style="font:700 22px/1.25 ui-monospace,Menlo,monospace;color:#202023;margin-top:4px;">{score:.0f} / 100</div>
      <div style="font:500 11.5px/1.2 -apple-system,sans-serif;color:{v_fg};margin-top:2px;">{escape(verdict)}</div>
    </div>
    <div style="background:#fff;padding:12px 16px;">
      <div style="font:500 11px/1.2 -apple-system,sans-serif;color:#71717a;">3Y P50 ARR</div>
      <div style="font:700 22px/1.25 ui-monospace,Menlo,monospace;color:#202023;margin-top:4px;">{escape(_fmt_m(quant.get("year3_p50_m")))}</div>
      <div style="font:500 11.5px/1.2 ui-monospace,Menlo,monospace;color:#71717a;margin-top:2px;">P10 {escape(_fmt_m(quant.get("year3_p10_m")))} – P90 {escape(_fmt_m(quant.get("year3_p90_m")))}</div>
    </div>
    <div style="background:#fff;padding:12px 16px;">
      <div style="font:500 11px/1.2 -apple-system,sans-serif;color:#71717a;">Community Signal</div>
      <div style="font:700 22px/1.25 ui-monospace,Menlo,monospace;color:#202023;margin-top:4px;">{hn_pts:,} pts</div>
      <div style="font:500 11.5px/1.2 -apple-system,sans-serif;color:#71717a;margin-top:2px;">{hn_cnt} live HN threads</div>
    </div>
    <div style="background:#fff;padding:12px 16px;">
      <div style="font:500 11px/1.2 -apple-system,sans-serif;color:#71717a;">Capital Efficiency</div>
      <div style="font:700 22px/1.25 ui-monospace,Menlo,monospace;color:#202023;margin-top:4px;">{float(quant.get("implied_burn_multiple") or 0):.2f}x</div>
      <div style="font:500 11.5px/1.2 ui-monospace,Menlo,monospace;color:#71717a;margin-top:2px;">NRR {float(quant.get("median_nrr_pct") or 0):.0f}% · Exit {escape(_fmt_m(quant.get("implied_exit_p50_m")))}</div>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:1.18fr 1fr;gap:14px;flex:1;min-height:0;">
    <div style="background:#fff;border:1px solid #e4e4e7;border-radius:10px;padding:12px 14px;display:flex;flex-direction:column;justify-content:space-between;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
        <span style="font:700 13px/1.2 -apple-system,sans-serif;color:#202023;">Firecracker Monte Carlo ARR Fan Chart</span>
        <span style="font:500 11px/1 ui-monospace,Menlo,monospace;color:#71717a;">egress: deny · 2,000 paths</span>
      </div>
      <div style="flex:1;display:flex;align-items:center;">{svg_chart}</div>
    </div>

    <div style="background:#fff;border:1px solid #e4e4e7;border-radius:10px;padding:14px 16px;display:flex;flex-direction:column;justify-content:space-between;">
      <div>
        <div style="font:700 11.5px/1.2 -apple-system,sans-serif;color:#006f31;margin-bottom:5px;">BULL THESIS</div>
        <ul style="list-style:none;margin:0 0 10px 0;padding:0;">{bull_html}</ul>
        <div style="font:700 11.5px/1.2 -apple-system,sans-serif;color:#bd1530;margin-bottom:5px;">BEAR KILL RISKS</div>
        <ul style="list-style:none;margin:0 0 10px 0;padding:0;">{bear_html}</ul>
      </div>
      <div style="border-top:1px solid #ececee;padding-top:9px;">
        <div style="font:700 11.5px/1.2 -apple-system,sans-serif;color:#52525b;margin-bottom:7px;">5-AXIS VC SCORECARD</div>
        {bars_html}
      </div>
    </div>
  </div>

  <div style="display:flex;justify-content:space-between;align-items:center;padding-top:10px;font:500 11px/1 ui-monospace,Menlo,monospace;color:#71717a;">
    <span>b3-dealroom-swarm · Zero External API Keys · One b3iq.yaml</span>
    <span>Browsers + Keyless Packs + Firecracker Sandbox + Zero-Key Inference + Render</span>
  </div>
</body>
</html>
"""


def render_memo_markdown(memo: dict[str, Any]) -> str:
    payload = memo.get("payload") or {}
    site = payload.get("site") or {}
    quant = payload.get("quant") or {}
    ic = payload.get("ic") or {}
    hn = payload.get("hn") or {}
    wiki = payload.get("wiki")
    agents = payload.get("agents") or []

    lines: list[str] = [
        f"# IC Diligence Memo: {memo.get('company_name')} ({memo.get('domain')})",
        "",
        f"- **Stage:** {memo.get('stage')}",
        f"- **IC Verdict:** {ic.get('verdict') or memo.get('verdict')} ({ic.get('conviction_score') or memo.get('conviction_score')}/100)",
        f"- **Target URL:** {memo.get('url')}",
        f"- **Swarm Latency:** {round(float(memo.get('swarm_latency_ms') or 0) / 1000.0, 2)}s across 5 B3IQ agents (0 API keys)",
        "",
        "## Executive Summary",
        "",
        str(ic.get("executive_summary") or memo.get("executive_summary") or ""),
        "",
        "## Firecracker 2,000-Path Monte Carlo ARR Projection",
        "",
        f"- **3Y P10 ARR:** {_fmt_m(quant.get('year3_p10_m'))}",
        f"- **3Y P50 ARR:** {_fmt_m(quant.get('year3_p50_m'))}",
        f"- **3Y P90 ARR:** {_fmt_m(quant.get('year3_p90_m'))}",
        f"- **Implied Exit (P50):** {_fmt_m(quant.get('implied_exit_p50_m'))}",
        f"- **Median Burn Multiple:** {quant.get('implied_burn_multiple')}x | **Modeled NRR:** {quant.get('median_nrr_pct')}%",
        "",
        "## Bull Thesis",
        "",
    ]
    for p in ic.get("bull_points") or []:
        lines.append(f"- **{p.get('claim')}** — {p.get('evidence')}")

    lines.extend(["", "## Bear Kill Risks", ""])
    for p in ic.get("bear_points") or []:
        lines.append(f"- **{p.get('claim')}** — {p.get('evidence')}")

    lines.extend(["", "## 5-Axis VC Scorecard", "", "| Axis | Score |", "| :--- | ---: |"])
    for row in ic.get("scorecard") or []:
        lines.append(f"| {row.get('label')} | {row.get('score')} / 100 |")

    lines.extend(["", "## Live Site & Product Signals", ""])
    lines.append(f"- **Headline:** {site.get('headline')}")
    lines.append(f"- **Pricing Signals:** {', '.join(site.get('pricing_signals') or [])}")
    lines.append(f"- **Capabilities:** {', '.join(site.get('product_signals') or [])}")

    stories = hn.get("stories") or []
    lines.extend(["", f"## Community Signals (Hacker News · {hn.get('points_total', 0)} pts)", ""])
    for s in stories[:6]:
        lines.append(f"- [{s.get('title')}]({s.get('hn_url') or s.get('url')}) ({s.get('points', 0)} pts, {s.get('comments', 0)} comments)")

    if isinstance(wiki, dict) and wiki.get("extract"):
        lines.extend(["", f"## Wikipedia Context ({wiki.get('title')})", "", str(wiki.get("extract"))])

    if agents:
        lines.extend(["", "## B3IQ 5-Agent Swarm Telemetry", "", "| Agent | B3IQ Primitive | Status | Duration |", "| :--- | :--- | :--- | ---: |"])
        for a in agents:
            dur = f"{float(a.get('duration_ms') or 0):.0f} ms"
            lines.append(f"| {a.get('label')} | {a.get('primitive')} | {a.get('status')} | {dur} |")

    lines.append("")
    return "\n".join(lines)
