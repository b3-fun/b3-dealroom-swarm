/* Dealroom Swarm — Live 5-Agent SSE Client & Boardroom State Controller */
(function () {
  "use strict";

  const state = {
    activeMemo: null,
    activeMedia: "desktop",
    activeDebateView: "split",
    eventSource: null,
    history: [],
    agentTimers: {},
    swarmStartPerf: null,
    liveTimerInterval: null,
  };

  const $ = (id) => document.getElementById(id);

  const els = {
    deskStatus: $("desk-status"),
    deskStatusLabel: $("desk-status-label"),
    historyBtn: $("history-btn"),
    historyCount: $("history-count"),
    historyDialog: $("history-dialog"),
    historyList: $("history-list"),
    exportMenu: $("export-menu"),
    exportCardLink: $("export-card-link"),
    exportMdLink: $("export-md-link"),
    exportJsonLink: $("export-json-link"),
    openAuditBtn: $("open-audit-btn"),
    inspectSandboxBtn: $("inspect-sandbox-btn"),
    auditDialog: $("audit-dialog"),
    auditMetaLine: $("audit-meta-line"),
    auditMetaStrip: $("audit-meta-strip"),
    auditStdout: $("audit-stdout"),
    auditScript: $("audit-script"),
    copyScriptBtn: $("copy-script-btn"),
    themeToggle: $("theme-toggle"),

    form: $("diligence-form"),
    urlInput: $("url-input"),
    stageSelect: $("stage-select"),
    optArr: $("opt-arr"),
    optGrowth: $("opt-growth"),
    optNrr: $("opt-nrr"),
    optBurn: $("opt-burn"),
    resetModelBtn: $("reset-model-btn"),
    modelMenu: $("model-inputs-menu"),
    runBtn: $("run-btn"),
    runBtnLabel: $("run-btn-label"),

    errorBanner: $("error-banner"),
    errorTitle: $("error-title"),
    errorDetail: $("error-detail"),
    dismissError: $("dismiss-error"),

    swarmStrip: $("swarm-strip"),
    emptyState: $("empty-state"),
    memoCanvas: $("memo-canvas"),

    kpiVerdictPill: $("kpi-verdict-pill"),
    kpiConviction: $("kpi-conviction"),
    kpiCompanySub: $("kpi-company-sub"),
    kpiStageTag: $("kpi-stage-tag"),
    kpiP50Arr: $("kpi-p50-arr"),
    kpiArrRange: $("kpi-arr-range"),
    kpiLatency: $("kpi-latency"),
    kpiLatencySub: $("kpi-latency-sub"),

    viewerTitle: $("viewer-title"),
    viewerDomainLink: $("viewer-domain-link"),
    mediaTabs: $("media-tabs"),
    activeMediaDl: $("active-media-dl"),
    mediaStage: $("media-stage"),
    mediaImg: $("media-img"),
    mediaPlaceholder: $("media-placeholder"),
    siteHeadline: $("site-headline"),
    signalTags: $("signal-tags"),

    quantModeLabel: $("quant-mode-label"),
    fanChartStage: $("fan-chart-stage"),
    qP10: $("q-p10"),
    qP50: $("q-p50"),
    qP90: $("q-p90"),
    qBm: $("q-bm"),

    debateTabs: $("debate-tabs"),
    icSummary: $("ic-summary"),
    debateGrid: $("debate-grid"),
    bullList: $("bull-list"),
    bearList: $("bear-list"),
    scorecardModelTag: $("scorecard-model-tag"),
    scorecardBars: $("scorecard-bars"),

    hnSummaryStat: $("hn-summary-stat"),
    hnList: $("hn-list"),
    wikiCallout: $("wiki-callout"),
    wikiLink: $("wiki-link"),
    wikiExtract: $("wiki-extract"),
  };

  function escapeHtml(raw) {
    return String(raw == null ? "" : raw)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtDuration(ms) {
    if (ms == null || Number.isNaN(Number(ms))) return "—";
    const n = Number(ms);
    if (n < 1000) return `${Math.round(n)} ms`;
    return `${(n / 1000).toFixed(1)} s`;
  }

  function fmtMoneyM(val) {
    if (val == null || Number.isNaN(Number(val))) return "—";
    const v = Number(val);
    if (v >= 1000) return `$${(v / 1000).toFixed(2)}B`;
    if (v >= 100) return `$${v.toFixed(0)}M`;
    return `$${v.toFixed(1)}M`;
  }

  function verdictTone(verdict) {
    const v = String(verdict || "").toLowerCase();
    if (v.includes("conviction") || v.includes("buy")) return "success";
    if (v.includes("pass")) return "error";
    if (v.includes("dig") || v.includes("deeper")) return "warning";
    return "brand";
  }

  function setDeskStatus(tone, label) {
    els.deskStatus.dataset.tone = tone;
    els.deskStatusLabel.textContent = label;
  }

  function showError(title, detail) {
    els.errorTitle.textContent = title || "Diligence error";
    els.errorDetail.textContent = detail || "Request failed.";
    els.errorBanner.hidden = false;
  }

  function hideError() {
    els.errorBanner.hidden = true;
  }

  function setRunningUI(isRunning) {
    els.runBtn.disabled = isRunning;
    els.runBtnLabel.textContent = isRunning ? "Running…" : "Run Diligence";
    if (isRunning) {
      setDeskStatus("brand", "Swarm active");
    } else {
      setDeskStatus("live", "Ready");
    }
  }

  function closeMenus() {
    if (els.exportMenu) els.exportMenu.open = false;
    if (els.modelMenu) els.modelMenu.open = false;
  }

  /* ── Theme Toggle ──────────────────────────────────────────────────────── */
  function toggleTheme() {
    const current = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = next;
    try {
      localStorage.setItem("dealroom-color-scheme", next);
    } catch (_) {}
  }

  /* ── Swarm Strip Rendering & Live Timers ───────────────────────────────── */
  function updateSwarmNode(agent) {
    if (!agent || !agent.id) return;
    const node = els.swarmStrip.querySelector(`[data-agent="${agent.id}"]`);
    if (!node) return;
    const st = agent.status === "pending" ? "idle" : agent.status;
    node.dataset.state = st;

    const timeEl = node.querySelector(".swarm-time");
    const detailEl = node.querySelector(".swarm-detail");
    if (agent.status === "running") {
      if (!state.agentTimers[agent.id]) {
        state.agentTimers[agent.id] = performance.now();
      }
      if (detailEl && agent.detail) detailEl.textContent = agent.detail;
    } else if (agent.duration_ms != null) {
      delete state.agentTimers[agent.id];
      if (timeEl) timeEl.textContent = fmtDuration(agent.duration_ms);
      if (detailEl && agent.detail) detailEl.textContent = agent.detail;
    } else {
      delete state.agentTimers[agent.id];
      if (timeEl) timeEl.textContent = "—";
      if (detailEl && agent.detail) detailEl.textContent = agent.detail;
    }
  }

  function renderSwarmAgents(agents) {
    if (!Array.isArray(agents) || !agents.length) return;
    agents.forEach(updateSwarmNode);
  }

  function startLiveTimers() {
    stopLiveTimers();
    state.swarmStartPerf = performance.now();
    state.liveTimerInterval = window.setInterval(() => {
      const now = performance.now();
      Object.entries(state.agentTimers).forEach(([id, t0]) => {
        const node = els.swarmStrip.querySelector(`[data-agent="${id}"]`);
        if (node && node.dataset.state === "running") {
          const timeEl = node.querySelector(".swarm-time");
          if (timeEl) timeEl.textContent = fmtDuration(now - t0);
        }
      });
      if (state.swarmStartPerf != null && els.runBtn.disabled) {
        els.kpiLatency.textContent = fmtDuration(now - state.swarmStartPerf);
      }
    }, 100);
  }

  function stopLiveTimers() {
    if (state.liveTimerInterval != null) {
      clearInterval(state.liveTimerInterval);
      state.liveTimerInterval = null;
    }
    state.agentTimers = {};
  }

  /* ── Media Viewer (Desktop / Mobile / IC Card) ─────────────────────────── */
  function renderMediaViewer(memo) {
    const payload = (memo && memo.payload) || {};
    const media = payload.media || {};
    const site = payload.site || {};
    const kind = state.activeMedia;
    const entry = media[kind];

    els.mediaStage.dataset.mode = kind;
    els.mediaTabs.querySelectorAll("button[data-media]").forEach((btn) => {
      const active = btn.dataset.media === kind;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    if (entry && entry.url) {
      const cacheBust = memo.updated_at ? `${entry.url}${entry.url.includes("?") ? "&" : "?"}t=${encodeURIComponent(memo.updated_at)}` : entry.url;
      els.mediaImg.src = cacheBust;
      els.mediaImg.alt = `${memo.company_name || memo.domain} ${kind} capture`;
      els.mediaImg.hidden = false;
      els.mediaPlaceholder.hidden = true;
      els.activeMediaDl.href = entry.download_url || `${entry.url}?download=1`;
      els.activeMediaDl.style.pointerEvents = "auto";
      els.activeMediaDl.style.opacity = "1";
    } else {
      els.mediaImg.hidden = true;
      els.mediaImg.removeAttribute("src");
      els.mediaPlaceholder.hidden = false;
      els.mediaPlaceholder.textContent =
        kind === "briefing_card"
          ? "Rendering 1200×675 IC Briefing Card PNG via B3IQ Render…"
          : `Capturing ${kind} viewport via B3IQ Browsers…`;
      els.activeMediaDl.href = "#";
      els.activeMediaDl.style.pointerEvents = "none";
      els.activeMediaDl.style.opacity = "0.45";
    }

    els.viewerDomainLink.textContent = memo.domain || "";
    els.viewerDomainLink.href = memo.url || "#";
    els.siteHeadline.textContent = site.headline || site.description || `${memo.company_name || memo.domain} live capture`;

    const tags = []
      .concat(site.pricing_signals || [])
      .concat(site.detected_prices || [])
      .concat(site.product_signals || [])
      .slice(0, 5);
    els.signalTags.innerHTML = tags.map((t) => `<span class="sig-tag">${escapeHtml(t)}</span>`).join("");
  }

  /* ── Quant Fan Chart & Stats ───────────────────────────────────────────── */
  function renderQuant(quant) {
    if (!quant || !quant.year3_p50_m) {
      els.fanChartStage.innerHTML = '<div class="chart-skeleton">Running 2,000-path Python simulation in egress:deny microVM…</div>';
      els.qP10.textContent = "—";
      els.qP50.textContent = "—";
      els.qP90.textContent = "—";
      els.qBm.textContent = "—";
      return;
    }

    const audit = quant.audit || {};
    const isVm = audit.execution_mode === "firecracker_sandbox";
    const paths = Number(quant.paths || 2000).toLocaleString();
    els.quantModeLabel.textContent = isVm ? `Firecracker VM · ${paths} paths` : `Deterministic · ${paths} paths`;

    if (quant.svg_fan_chart) {
      els.fanChartStage.innerHTML = quant.svg_fan_chart;
    }
    els.qP10.textContent = fmtMoneyM(quant.year3_p10_m);
    els.qP50.textContent = fmtMoneyM(quant.year3_p50_m);
    els.qP90.textContent = fmtMoneyM(quant.year3_p90_m);
    els.qBm.textContent = quant.implied_burn_multiple != null ? `${Number(quant.implied_burn_multiple).toFixed(2)}x` : "—";

    els.kpiP50Arr.textContent = fmtMoneyM(quant.year3_p50_m);
    els.kpiArrRange.textContent = `P10 ${fmtMoneyM(quant.year3_p10_m)} – P90 ${fmtMoneyM(quant.year3_p90_m)}`;
  }

  /* ── Bull vs Bear Debate & 5-Axis Scorecard ────────────────────────────── */
  function renderDebateView() {
    els.debateGrid.dataset.view = state.activeDebateView;
    els.debateTabs.querySelectorAll("button[data-debate]").forEach((btn) => {
      const active = btn.dataset.debate === state.activeDebateView;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
  }

  function renderIC(ic, memo) {
    if (!ic || !ic.verdict) {
      els.kpiVerdictPill.textContent = "Analyzing";
      els.kpiVerdictPill.dataset.tone = "brand";
      els.kpiConviction.textContent = "—";
      els.icSummary.textContent = "Synthesizing live site capture, Hacker News threads, and Firecracker Monte Carlo percentiles…";
      els.bullList.innerHTML = "";
      els.bearList.innerHTML = "";
      els.scorecardBars.innerHTML = "";
      return;
    }

    els.kpiVerdictPill.textContent = ic.verdict;
    els.kpiVerdictPill.dataset.tone = verdictTone(ic.verdict);
    els.kpiConviction.textContent = `${Math.round(Number(ic.conviction_score || 0))} / 100`;
    els.kpiCompanySub.textContent = `${memo.company_name || memo.domain} · ${memo.domain}`;

    els.icSummary.textContent = ic.executive_summary || "";
    els.scorecardModelTag.textContent = ic.model || "b3os/default";

    const renderPoints = (pts) =>
      (pts || [])
        .map(
          (p) =>
            `<li class="debate-item"><div class="debate-claim">${escapeHtml(p.claim)}</div><div class="debate-ev">${escapeHtml(p.evidence)}</div></li>`
        )
        .join("");

    els.bullList.innerHTML = renderPoints(ic.bull_points);
    els.bearList.innerHTML = renderPoints(ic.bear_points);

    const rows = Array.isArray(ic.scorecard) ? ic.scorecard : [];
    const maxScore = rows.reduce((acc, r) => Math.max(acc, Number(r.score || 0)), 0);
    let leaderAssigned = false;
    els.scorecardBars.innerHTML = rows
      .map((r) => {
        const sc = Math.max(0, Math.min(100, Number(r.score || 0)));
        const isLeader = !leaderAssigned && sc === maxScore && sc > 0;
        if (isLeader) leaderAssigned = true;
        return (
          `<div class="score-row${isLeader ? " is-leader" : ""}">` +
          `<span class="score-label">${escapeHtml(r.label)}</span>` +
          `<div class="score-track"><div class="score-fill" style="width:${sc.toFixed(0)}%"></div></div>` +
          `<span class="score-val">${sc.toFixed(0)}</span>` +
          `</div>`
        );
      })
      .join("");
  }

  /* ── Community Signals (HN + Wikipedia) ────────────────────────────────── */
  function renderSignals(hn, wiki) {
    const stories = (hn && Array.isArray(hn.stories)) ? hn.stories : [];
    const pts = Number((hn && hn.points_total) || 0);
    els.hnSummaryStat.textContent = stories.length
      ? `${pts.toLocaleString()} pts · ${stories.length} ${stories.length === 1 ? "thread" : "threads"}`
      : "Hacker News";

    if (!stories.length) {
      els.hnList.innerHTML = '<li class="hn-empty">No recent Hacker News threads matched this domain.</li>';
    } else {
      els.hnList.innerHTML = stories
        .slice(0, 5)
        .map(
          (s) =>
            `<li class="hn-row">` +
            `<a class="hn-link" href="${escapeHtml(s.hn_url || s.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.title)}</a>` +
            `<span class="hn-metrics tabular-nums">${Number(s.points || 0).toLocaleString()} pts · ${Number(s.comments || 0)} cmt</span>` +
            `</li>`
        )
        .join("");
    }

    if (wiki && wiki.extract) {
      els.wikiCallout.hidden = false;
      els.wikiExtract.textContent = wiki.extract;
      els.wikiLink.href = wiki.url || "#";
    } else {
      els.wikiCallout.hidden = true;
    }
  }

  /* ── Export Links Wiring ───────────────────────────────────────────────── */
  function updateExportLinks(memo) {
    const ready = Boolean(memo && memo.id);
    const links = [els.exportCardLink, els.exportMdLink, els.exportJsonLink];
    if (!ready) {
      links.forEach((a) => {
        a.href = "#";
        a.setAttribute("aria-disabled", "true");
        a.style.pointerEvents = "none";
        a.style.opacity = "0.45";
      });
      return;
    }
    const id = encodeURIComponent(memo.id);
    els.exportCardLink.href = `./api/memos/${id}/media/briefing_card?download=1`;
    els.exportMdLink.href = `./api/memos/${id}/export.md`;
    els.exportJsonLink.href = `./api/memos/${id}/export.json`;
    links.forEach((a) => {
      a.removeAttribute("aria-disabled");
      a.style.pointerEvents = "auto";
      a.style.opacity = "1";
    });
  }

  /* ── Render Full Memo Snapshot ─────────────────────────────────────────── */
  function renderMemo(memo, { reveal = false } = {}) {
    state.activeMemo = memo;
    els.emptyState.hidden = true;
    els.memoCanvas.hidden = false;

    if (reveal) {
      els.memoCanvas.classList.remove("is-revealing");
      void els.memoCanvas.offsetWidth;
      els.memoCanvas.classList.add("is-revealing");
    }

    const payload = memo.payload || {};
    els.urlInput.value = memo.domain || memo.url || "";
    if (memo.stage) els.stageSelect.value = memo.stage;
    els.kpiStageTag.textContent = memo.stage || "Series A";
    els.kpiCompanySub.textContent = `${memo.company_name || memo.domain} · ${memo.domain}`;

    if (memo.swarm_latency_ms != null) {
      els.kpiLatency.textContent = fmtDuration(memo.swarm_latency_ms);
    } else if (memo.status !== "running") {
      els.kpiLatency.textContent = "—";
    }

    renderSwarmAgents(payload.agents || []);
    renderMediaViewer(memo);
    renderQuant(payload.quant);
    renderIC(payload.ic, memo);
    renderSignals(payload.hn, payload.wiki);
    updateExportLinks(memo);
  }

  /* ── Firecracker Audit Dialog ──────────────────────────────────────────── */
  function openAuditDialog() {
    closeMenus();
    const memo = state.activeMemo;
    const quant = (memo && memo.payload && memo.payload.quant) || {};
    const audit = quant.audit || {};
    const mode = audit.execution_mode || "pending";
    els.auditMetaLine.textContent = `${mode} · egress: ${audit.egress || "deny"} · ${quant.paths || 2000} paths`;
    els.auditMetaStrip.innerHTML =
      `<div class="audit-cell"><span>Sandbox ID</span><strong class="mono">${escapeHtml(audit.sandbox_id || "—")}</strong></div>` +
      `<div class="audit-cell"><span>Execution</span><strong>${audit.verified_in_firecracker ? "Firecracker VM" : escapeHtml(mode)}</strong></div>` +
      `<div class="audit-cell"><span>Wall time</span><strong class="tabular-nums">${escapeHtml(fmtDuration(audit.duration_ms))}</strong></div>`;
    els.auditStdout.textContent = audit.stdout || "Run a diligence swarm to inspect Firecracker sandbox output.";
    els.auditScript.textContent = audit.script || "# Script unavailable";
    els.auditDialog.showModal();
  }

  /* ── History Drawer ────────────────────────────────────────────────────── */
  async function refreshHistory() {
    try {
      const resp = await fetch("./api/memos?limit=40");
      if (!resp.ok) return;
      const data = await resp.json();
      state.history = Array.isArray(data.memos) ? data.memos : [];
      els.historyCount.textContent = String(state.history.length);
      renderHistoryList();
    } catch (_) {}
  }

  function renderHistoryList() {
    if (!state.history.length) {
      els.historyList.innerHTML = '<div class="b3-well">No saved memos yet. Run any startup URL to persist a diligence memo.</div>';
      return;
    }
    els.historyList.innerHTML = state.history
      .map((m) => {
        const tone = verdictTone(m.verdict);
        const verdict = m.verdict || m.status;
        const p50 = m.p50_arr_m != null ? `3Y P50 ${fmtMoneyM(m.p50_arr_m)}` : m.stage;
        const lat = m.swarm_latency_ms != null ? fmtDuration(m.swarm_latency_ms) : "";
        return (
          `<div class="history-row">` +
          `<button type="button" class="history-row-btn" data-load-memo="${escapeHtml(m.id)}">` +
          `<div class="history-row-title"><span>${escapeHtml(m.company_name || m.domain)}</span><span class="b3-label mono">${escapeHtml(m.domain)}</span></div>` +
          `<div class="history-row-meta">${escapeHtml(m.stage)} · ${escapeHtml(p50)}${lat ? " · " + escapeHtml(lat) : ""}</div>` +
          `</button>` +
          `<span class="b3-pill" data-tone="${tone}">${escapeHtml(verdict)}</span>` +
          `<button type="button" class="b3-btn b3-btn-ghost" data-size="xs" data-del-memo="${escapeHtml(m.id)}" aria-label="Delete memo">&times;</button>` +
          `</div>`
        );
      })
      .join("");
  }

  async function loadMemoById(memoId, { reveal = true } = {}) {
    try {
      const resp = await fetch(`./api/memos/${encodeURIComponent(memoId)}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const memo = await resp.json();
      state.activeMedia = "desktop";
      renderMemo(memo, { reveal });
      if (memo.status === "running" || memo.status === "queued") {
        attachStream(memo.id);
      }
    } catch (err) {
      showError("Load failed", String(err.message || err));
    }
  }

  /* ── SSE Streaming Pipeline Client ─────────────────────────────────────── */
  function closeStream() {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
  }

  function attachStream(memoId) {
    closeStream();
    startLiveTimers();
    setRunningUI(true);

    const es = new EventSource(`./api/memos/${encodeURIComponent(memoId)}/stream`);
    state.eventSource = es;

    es.addEventListener("agent_update", (e) => {
      try {
        const ev = JSON.parse(e.data);
        const agent = ev.data && ev.data.agent;
        if (agent) updateSwarmNode(agent);
      } catch (_) {}
    });

    es.addEventListener("media_ready", (e) => {
      try {
        const ev = JSON.parse(e.data);
        if (state.activeMemo && ev.data) {
          state.activeMemo.payload = state.activeMemo.payload || {};
          if (ev.data.media) state.activeMemo.payload.media = ev.data.media;
          if (ev.data.site) state.activeMemo.payload.site = ev.data.site;
          state.activeMemo.updated_at = ev.created_at;
          renderMediaViewer(state.activeMemo);
        }
      } catch (_) {}
    });

    es.addEventListener("quant_ready", (e) => {
      try {
        const ev = JSON.parse(e.data);
        if (state.activeMemo && ev.data && ev.data.quant) {
          state.activeMemo.payload = state.activeMemo.payload || {};
          state.activeMemo.payload.quant = ev.data.quant;
          renderQuant(ev.data.quant);
        }
      } catch (_) {}
    });

    es.addEventListener("memo_completed", (e) => {
      try {
        const ev = JSON.parse(e.data);
        const fullMemo = ev.data && ev.data.memo;
        stopLiveTimers();
        closeStream();
        setRunningUI(false);
        if (fullMemo) {
          renderMemo(fullMemo, { reveal: false });
        } else {
          loadMemoById(memoId, { reveal: false });
        }
        refreshHistory();
      } catch (_) {
        stopLiveTimers();
        closeStream();
        setRunningUI(false);
      }
    });

    es.addEventListener("memo_failed", (e) => {
      try {
        const ev = JSON.parse(e.data);
        const detail = (ev.data && ev.data.error && ev.data.error.detail) || ev.message || "Swarm failed";
        showError("Swarm failed", detail);
      } catch (_) {
        showError("Swarm failed", "Unexpected pipeline failure.");
      }
      stopLiveTimers();
      closeStream();
      setRunningUI(false);
      setDeskStatus("error", "Error");
      refreshHistory();
    });

    es.onerror = () => {
      if (state.activeMemo && state.activeMemo.status === "completed") {
        closeStream();
        return;
      }
      // Poll once to verify whether run already completed
      window.setTimeout(async () => {
        try {
          const r = await fetch(`./api/memos/${encodeURIComponent(memoId)}`);
          if (r.ok) {
            const m = await r.json();
            if (m.status === "completed") {
              stopLiveTimers();
              closeStream();
              setRunningUI(false);
              renderMemo(m, { reveal: false });
              refreshHistory();
            }
          }
        } catch (_) {}
      }, 600);
    };
  }

  /* ── Submit Diligence Run ──────────────────────────────────────────────── */
  async function launchDiligence(urlOverride, stageOverride) {
    hideError();
    closeMenus();
    const rawUrl = (urlOverride != null ? urlOverride : els.urlInput.value).trim();
    const stage = stageOverride || els.stageSelect.value || "Series A";
    if (!rawUrl) {
      els.urlInput.focus();
      return;
    }

    const body = { url: rawUrl, stage };
    const maybeNum = (inputEl, key) => {
      const v = inputEl && inputEl.value.trim();
      if (v !== "") {
        const parsed = Number(v);
        if (!Number.isNaN(parsed)) body[key] = parsed;
      }
    };
    maybeNum(els.optArr, "starting_arr_m");
    maybeNum(els.optGrowth, "annual_growth_pct");
    maybeNum(els.optNrr, "nrr_pct");
    maybeNum(els.optBurn, "monthly_burn_m");

    setRunningUI(true);
    try {
      const resp = await fetch("./api/memos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const msg =
          typeof data.detail === "string"
            ? data.detail
            : Array.isArray(data.detail) && data.detail[0]
            ? data.detail[0].msg
            : `HTTP ${resp.status}`;
        showError("Invalid target", msg);
        setRunningUI(false);
        return;
      }
      state.activeMedia = "desktop";
      renderMemo(data, { reveal: true });
      attachStream(data.id);
      refreshHistory();
    } catch (err) {
      showError("Network error", String(err.message || err));
      setRunningUI(false);
    }
  }

  /* ── Event Wiring ──────────────────────────────────────────────────────── */
  els.form.addEventListener("submit", (e) => {
    e.preventDefault();
    launchDiligence();
  });

  document.querySelectorAll(".chip[data-url]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const u = chip.dataset.url;
      const st = chip.dataset.stage || "Series A";
      els.urlInput.value = u;
      els.stageSelect.value = st;
      launchDiligence(u, st);
    });
  });

  els.resetModelBtn.addEventListener("click", () => {
    els.optArr.value = "";
    els.optGrowth.value = "";
    els.optNrr.value = "";
    els.optBurn.value = "";
  });

  els.mediaTabs.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-media]");
    if (!btn) return;
    state.activeMedia = btn.dataset.media;
    if (state.activeMemo) renderMediaViewer(state.activeMemo);
  });

  els.debateTabs.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-debate]");
    if (!btn) return;
    state.activeDebateView = btn.dataset.debate;
    renderDebateView();
  });

  els.themeToggle.addEventListener("click", toggleTheme);
  els.dismissError.addEventListener("click", hideError);

  els.historyBtn.addEventListener("click", async () => {
    closeMenus();
    await refreshHistory();
    els.historyDialog.showModal();
  });

  els.historyList.addEventListener("click", async (e) => {
    const loadBtn = e.target.closest("[data-load-memo]");
    if (loadBtn) {
      const id = loadBtn.dataset.loadMemo;
      els.historyDialog.close();
      await loadMemoById(id, { reveal: true });
      return;
    }
    const delBtn = e.target.closest("[data-del-memo]");
    if (delBtn) {
      const id = delBtn.dataset.delMemo;
      await fetch(`./api/memos/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (state.activeMemo && state.activeMemo.id === id) {
        state.activeMemo = null;
        els.memoCanvas.hidden = true;
        els.emptyState.hidden = false;
      }
      await refreshHistory();
    }
  });

  els.openAuditBtn.addEventListener("click", openAuditDialog);
  els.inspectSandboxBtn.addEventListener("click", openAuditDialog);

  els.copyScriptBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(els.auditScript.textContent || "");
      els.copyScriptBtn.textContent = "Copied";
      window.setTimeout(() => {
        els.copyScriptBtn.textContent = "Copy script";
      }, 1400);
    } catch (_) {}
  });

  document.addEventListener("click", (e) => {
    if (els.exportMenu && els.exportMenu.open && !els.exportMenu.contains(e.target)) {
      els.exportMenu.open = false;
    }
    if (els.modelMenu && els.modelMenu.open && !els.modelMenu.contains(e.target)) {
      els.modelMenu.open = false;
    }
  });

  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      els.urlInput.focus();
      els.urlInput.select();
    } else if (e.key === "Escape") {
      closeMenus();
    }
  });

  /* ── Boot Initialization ───────────────────────────────────────────────── */
  async function boot() {
    updateExportLinks(null);
    try {
      const h = await fetch("./healthz");
      if (h.ok) {
        const data = await h.json();
        setDeskStatus("live", data.demo_mode ? "Demo" : "Ready");
      }
    } catch (_) {
      setDeskStatus("warning", "Offline");
    }

    await refreshHistory();
    const latestCompleted = state.history.find((m) => m.status === "completed");
    if (latestCompleted) {
      await loadMemoById(latestCompleted.id, { reveal: false });
    }
  }

  boot();
})();
