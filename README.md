<p align="center">
  <img src="./assets/hero-banner.png" alt="Dealroom Swarm on B3IQ" width="880" />
</p>

<p align="center">
  <a href="https://b3iq.org/deploy?repo=https://github.com/b3-fun/b3-dealroom-swarm">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="./assets/deploy-on-b3iq-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="./assets/deploy-on-b3iq-light.svg">
      <img alt="Deploy on B3IQ" src="./assets/deploy-on-b3iq-dark.svg" height="38">
    </picture>
  </a>&nbsp;&nbsp;
  <a href="https://dealroom-swarm.b3iq.app">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="./assets/try-live-demo-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="./assets/try-live-demo-light.svg">
      <img alt="Try Live Demo" src="./assets/try-live-demo-dark.svg" height="38">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://dealroom-swarm.b3iq.app"><b>Live App</b></a> &middot;
  <a href="#live-walkthrough">Demo</a> &middot;
  <a href="#architecture">Architecture</a> &middot;
  <a href="#b3iq-vs-diy-stack">B3IQ vs. DIY</a> &middot;
  <a href="#quickstart">Quickstart</a> &middot;
  <a href="https://b3iq.org/platform/templates">All Templates</a>
</p>

Enter any startup domain (`linear.app`, `supabase.com`, `hono.dev`, `modal.com`, `resend.com`) and five parallel agents build an investment committee memo in ~15 seconds. Combines live desktop/mobile captures, Hacker News traction, a 2,000-path Firecracker Python Monte Carlo ARR fan chart, Bull vs. Bear debate, and an executive PNG briefing card.

<p align="center">
  <img src="./assets/preview.png" alt="Dealroom Swarm live on B3IQ" width="880" />
</p>

## Live Walkthrough

<p align="center">
  <img src="./assets/demo.gif" alt="Dealroom Swarm animated walkthrough on dealroom-swarm.b3iq.app" width="880" />
</p>

<p align="center"><em>Running five parallel diligence agents and a 2,000-path Firecracker Monte Carlo model on dealroom-swarm.b3iq.app.</em></p>

## Architecture

<p align="center">
  <img src="./assets/architecture.png" alt="Dealroom Swarm B3IQ architecture" width="880" />
</p>

<p align="center"><em>Five concurrent B3IQ primitives assemble an executive IC memo and 1200×675 PNG tear sheet from one b3iq.yaml.</em></p>

## B3IQ vs. DIY Stack

<p align="center">
  <img src="./assets/stack-comparison.png" alt="B3IQ vs. DIY Stack — Dealroom Swarm" width="880" />
</p>

<p align="center"><em>Right-sized 512 MiB B3IQ service with Qwen 3.5 9B FP8 token parity (Dec 2026 list prices; solo hobby free tiers differ). Methodology and raw JSON in <a href="https://github.com/b3-fun/b3-platform-benchmarks">b3-fun/b3-platform-benchmarks</a>.</em></p>

<details>
<summary><strong>View full 3-tier cost breakdown (Solo / Team / Scale)</strong></summary>

<br/>

| Stack | Vendors | External Keys | Solo (100/mo) | Team (1,000/mo · 4 devs) | Scale (10,000/mo · 5 devs) |
| :--- | :---: | :---: | ---: | ---: | ---: |
| **B3IQ Platform** (`512 MiB` · `b3iq.yaml`) | **1** | **0** | `$6.39` | **`$13.05`** | `$79.66` |
| **Vercel + Turso + Browserless + OpenRouter** | 4 | 3 | `$0.21` | `$136.10` | `$290.00` |
| **Railway + E2B + Browserless + OpenRouter** | 4 | 3 | `$5.21` | `$197.29` | `$332.95` |

</details>

## Quickstart

```bash
# Deploy directly from GitHub on B3IQ (zero secrets required)
npx b3iq deploy https://github.com/b3-fun/b3-dealroom-swarm

# Local tests & offline demo
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/pytest -q
DEMO_MODE=1 .venv/bin/uvicorn app.main:app --port 8000
```

<details>
<summary><strong>Five agents, API & CI evals</strong></summary>

<br/>

- **5 parallel agents:** Browser Fleet (scrape + `1280×800` / `390×844` PNGs), HN & Wikipedia Scout, Firecracker Quant Sandbox (2,000 ARR/NRR paths + SVG chart), Bull/Bear IC Debate, and `1200×675` Briefing Card Render.
- **Endpoints:** `GET /healthz`, `GET /api/presets`, `POST /api/memos`, `GET /api/memos/{id}/stream` (SSE), `GET /api/memos/{id}/media/{desktop|mobile|briefing_card}`, `GET /api/memos/{id}/export.{md,json}`, `POST /api/eval`.
- **Storage:** `2 GiB` `/data` SQLite volume stores memo history and cached PNG artifacts.
- **CI evals:** `b3iq.yaml` runs `diligence-quality` (`evals/cases.jsonl`) against `POST /api/eval`.

</details>

---

Apache-2.0 · Built on [B3IQ](https://b3iq.org) · [Browse all templates](https://b3iq.org/platform/templates)
