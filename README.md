# Dealroom Swarm

Autonomous VC diligence on B3IQ. Enter any startup URL (`linear.app`, `supabase.com`, `hono.dev`, `modal.com`, `resend.com`) and five parallel agents produce live desktop and mobile captures, Hacker News momentum, a 2,000-path Firecracker Python Monte Carlo ARR fan chart, a Bull vs. Bear investment committee debate, and a downloadable IC Briefing Card PNG in ~15 seconds. Zero external API keys. One `b3iq.yaml`.

<a href="https://b3iq.org/deploy?repo=https://github.com/b3-fun/b3-dealroom-swarm">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/deploy-on-b3iq-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/deploy-on-b3iq-light.svg">
    <img alt="Deploy on B3IQ" src="./assets/deploy-on-b3iq-dark.svg" height="38">
  </picture>
</a>

<br/>

![Dealroom Swarm live on B3IQ](./assets/preview.png)

![Dealroom Swarm live 5-agent walkthrough](./assets/demo.gif)

---

## Five B3IQ Primitives in Parallel

| Agent | B3IQ Primitive | Output | External Keys |
| :--- | :--- | :--- | :--- |
| **1. Browser Fleet** | Managed Headless Browsers + Render | Scrapes live positioning and pricing while capturing `1280×800` desktop and `390×844` mobile PNGs | None |
| **2. HN & Market Scout** | `io.b3os/hacker-news` + `io.b3os/wikipedia` | Pulls live Hacker News stories, points, comments, and Wikipedia entity context | None |
| **3. Quant Sandbox** | `code-interpreter` Firecracker VM (`egress: deny`) | Runs 2,000 correlated ARR, NRR, and burn-multiple paths and emits an inline SVG fan chart | None |
| **4. Bull/Bear IC** | Zero-Key Inference (`b3os/default`) | Runs parallel Bull and Bear thesis calls grounded in scraped facts, HN threads, and Monte Carlo percentiles | None |
| **5. Briefing Card** | B3IQ Render + `2 GiB` SQLite Volume | Renders a 2× `1200×675` executive IC tear-sheet PNG and persists memo history to `/data` | None |

## B3IQ vs. DIY Stack

![B3IQ vs. DIY Stack — Dealroom Swarm](./assets/stack-comparison.svg)

| Stack | Vendors | External Keys | Solo (100/mo) | Team (1,000/mo · 4 devs) | Scale (10,000/mo · 5 devs) |
| :--- | :---: | :---: | ---: | ---: | ---: |
| **B3IQ Platform** (`512 MiB` service · `b3iq.yaml`) | **1** | **0** | `$6.39` | **`$13.05`** | **`$79.66`** |
| **Vercel** + Turso + Browserless + OpenRouter | 4 | 3 | `$0.21` | `$136.10` | `$290.00` |
| **Railway** + E2B + Browserless + OpenRouter | 4 | 3 | `$5.21` | `$197.29` | `$332.95` |

<sub>Token pricing held equal across all stacks (Qwen 3.5 9B FP8 parity, Dec 2026 list prices). Solo tier reflects Vercel/E2B/Browserless hobby free credits. Full methodology, raw telemetry, and reproducible scripts in [b3-fun/b3-platform-benchmarks](https://github.com/b3-fun/b3-platform-benchmarks).</sub>

---

## Quickstart

```bash
# Deploy directly from GitHub on B3IQ (zero secrets required)
npx b3iq deploy https://github.com/b3-fun/b3-dealroom-swarm

# Or run locally with tests
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/pytest -q
DEMO_MODE=1 .venv/bin/uvicorn app.main:app --port 8000
```

## API & CI Evals

- `GET /healthz`: SQLite volume and runtime health check.
- `GET /api/presets`: Portfolio quick chips and stage calibration baselines (`Seed`, `Series A`, `Growth`).
- `POST /api/memos`: Launch a 5-agent diligence swarm (`202 Accepted`).
- `GET /api/memos/{id}/stream`: Live Server-Sent Events stream for agent timings, media, quant SVG, and completion.
- `GET /api/memos/{id}/media/{desktop|mobile|briefing_card}`: Cached PNG artifacts (`?download=1` for attachment).
- `GET /api/memos/{id}/export.md` & `export.json`: Downloadable IC memo exports.
- `POST /api/eval`: Deterministic evaluator backing `b3iq.yaml`'s `diligence-quality` suite (`evals/cases.jsonl`).

Apache-2.0 · Built with [B3IQ](https://b3iq.org)
