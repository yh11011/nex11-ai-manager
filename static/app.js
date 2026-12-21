/* NEX11 AI Manager — Precision Industrial Dispatch Console (Desktop + Mobile PWA) */
(() => {
  "use strict";

  const STATUS_LABELS = {
    queued: "排隊中",
    running: "執行中",
    waiting_input: "待回應",
    waiting_device: "等待裝置",
    completed: "已完成",
    failed: "失敗",
    canceled: "已取消",
    paused: "已暫停",
  };

  const SYNC_LABELS = {
    synced: "已同步",
    diverged: "分支／版本不同",
    dirty: "有未提交／未推送",
    single_device: "單機專案",
  };

  const DIFFICULTY_LABELS = {
    simple: "簡單",
    moderate: "中等",
    complex: "複雜",
  };

  const ICONS = {
    back: `<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>`,
    plus: `<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`,
    copy: `<svg class="ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    refresh: `<svg class="ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>`,
    folder: `<svg class="ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>`,
    branch: `<svg class="ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/></svg>`,
    shield: `<svg class="ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
    message: `<svg class="ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`,
    alert: `<svg class="ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
    chevron: `<svg class="ico summary-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>`,
    terminal: `<svg class="ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>`,
    send: `<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>`,
    device: `<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="4" width="20" height="12" rx="2"/><line x1="6" y1="20" x2="18" y2="20"/><line x1="12" y1="16" x2="12" y2="20"/></svg>`,
    sliders: `<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>`,
    close: `<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`,
  };

  const state = {
    authenticated: false,
    plans: [],
    filter: "all",
    search: "",
    selectedPlanId: null,
    selectedStepId: null,
    activePlan: null,
    activeEvents: [],
    models: [],
    workspaces: [],
    overview: { devices: [], projects: [], unpaired: [] },
    sse: null,
    pollTimer: null,
    deviceTimer: null,
    deferredInstallPrompt: null,
    pushSubscribed: false,
    pushEndpoint: null,
    draftFollowUps: {},
    eventsOpenMap: {},
    modalEscHandler: null,
  };

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function padSeq(n) {
    return String(n ?? 0).padStart(2, "0");
  }

  function toast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function formatTime(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
  }

  /* Theme management (Field Aluminum Light / Anodized Lab Dark) */
  function syncThemeUI() {
    const current = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
    const meta = $("metaThemeColor");
    if (meta) meta.content = current === "dark" ? "#18191d" : "#e1e0da";
    document.querySelectorAll(".theme-switch-val").forEach((el) => {
      el.textContent = current.toUpperCase();
    });
  }

  function toggleTheme() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("nex11_ai_theme", next);
    } catch {}
    syncThemeUI();
  }

  /* Lightweight, XSS-safe Markdown Renderer for Antigravity Outputs */
  function formatInlineMd(rawText) {
    const codeTokens = [];
    let safe = esc(rawText).replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = codeTokens.length;
      codeTokens.push(`<code class="md-inline-code">${code}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });
    safe = safe.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    safe = safe.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, `<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>`);
    safe = safe.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => codeTokens[Number(i)] || "");
    return safe;
  }

  function renderTextBlockMd(block) {
    const lines = block.replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let inUl = false;
    let inOl = false;
    let para = [];

    const flushPara = () => {
      if (para.length) {
        out.push(`<p>${para.map(formatInlineMd).join("<br/>")}</p>`);
        para = [];
      }
    };
    const closeLists = () => {
      if (inUl) {
        out.push("</ul>");
        inUl = false;
      }
      if (inOl) {
        out.push("</ol>");
        inOl = false;
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        flushPara();
        closeLists();
        continue;
      }
      const hMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
      if (hMatch) {
        flushPara();
        closeLists();
        const level = hMatch[1].length;
        out.push(`<h${level}>${formatInlineMd(hMatch[2])}</h${level}>`);
        continue;
      }
      if (/^([-*_]){3,}$/.test(trimmed)) {
        flushPara();
        closeLists();
        out.push("<hr/>");
        continue;
      }
      const bqMatch = trimmed.match(/^>\s?(.*)$/);
      if (bqMatch) {
        flushPara();
        closeLists();
        out.push(`<blockquote>${formatInlineMd(bqMatch[1])}</blockquote>`);
        continue;
      }
      const ulMatch = trimmed.match(/^[-*+]\s+(.*)$/);
      if (ulMatch) {
        flushPara();
        if (inOl) {
          out.push("</ol>");
          inOl = false;
        }
        if (!inUl) {
          out.push("<ul>");
          inUl = true;
        }
        out.push(`<li>${formatInlineMd(ulMatch[1])}</li>`);
        continue;
      }
      const olMatch = trimmed.match(/^\d+\.\s+(.*)$/);
      if (olMatch) {
        flushPara();
        if (inUl) {
          out.push("</ul>");
          inUl = false;
        }
        if (!inOl) {
          out.push("<ol>");
          inOl = true;
        }
        out.push(`<li>${formatInlineMd(olMatch[1])}</li>`);
        continue;
      }
      closeLists();
      para.push(line);
    }

    flushPara();
    closeLists();
    return out.join("");
  }

  function renderMarkdown(raw) {
    const text = String(raw ?? "");
    const fenceRe = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g;
    let last = 0;
    let html = "";
    let match;
    let blockIdx = 0;

    while ((match = fenceRe.exec(text)) !== null) {
      if (match.index > last) {
        html += renderTextBlockMd(text.slice(last, match.index));
      }
      const lang = match[1] ? match[1].toLowerCase() : "text";
      const code = match[2].replace(/\n$/, "");
      html += `
        <div class="md-code-block">
          <div class="md-code-head">
            <span>${esc(lang)}</span>
            <button type="button" class="md-copy-btn" data-copy-code="${blockIdx}">複製</button>
          </div>
          <pre><code data-code-block="${blockIdx}">${esc(code)}</code></pre>
        </div>`;
      blockIdx += 1;
      last = fenceRe.lastIndex;
    }

    if (last < text.length) {
      html += renderTextBlockMd(text.slice(last));
    }

    return `<div class="md-body">${html}</div>`;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    if (res.status === 401) {
      showLogin();
      throw new Error("需要重新登入");
    }
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return data;
  }

  function showLogin() {
    state.authenticated = false;
    closeStream();
    clearInterval(state.pollTimer);
    clearInterval(state.deviceTimer);
    $("loginView").classList.remove("hidden");
    $("appView").classList.add("hidden");
  }

  function showApp() {
    state.authenticated = true;
    $("loginView").classList.add("hidden");
    $("appView").classList.remove("hidden");
  }

  function closeStream() {
    if (state.sse) {
      state.sse.close();
      state.sse = null;
    }
  }

  function openPlanStream(planId) {
    closeStream();
    if (!planId) return;
    const es = new EventSource(`/ai/api/plans/${encodeURIComponent(planId)}/stream`, { withCredentials: true });
    state.sse = es;
    es.addEventListener("snapshot", (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (data.plan && data.plan.id === state.selectedPlanId) {
          state.activePlan = data.plan;
          state.activeEvents = data.active_events || [];
          syncDefaultStepSelection();
          renderDetail();
        }
      } catch {}
    });
    es.onerror = () => {
      // EventSource automatically reconnects; keep console steady.
    };
  }

  function syncDefaultStepSelection() {
    const plan = state.activePlan;
    if (!plan || !plan.steps || !plan.steps.length) {
      state.selectedStepId = null;
      return;
    }
    const exists = plan.steps.some((s) => s.id === state.selectedStepId);
    if (!exists) {
      const preferred =
        plan.steps.find((s) => s.status === "waiting_input") ||
        plan.steps.find((s) => s.status === "running") ||
        plan.steps.find((s) => s.status === "failed") ||
        plan.steps[plan.steps.length - 1];
      state.selectedStepId = preferred.id;
    }
  }

  async function refreshPlans() {
    try {
      const list = await api("/ai/api/plans");
      state.plans = Array.isArray(list) ? list : [];
      renderPlanList();
      if (!state.activePlan) renderDetail();
    } catch {}
  }

  async function refreshDevicesOverview(refreshVps = false) {
    try {
      const url = refreshVps ? "/ai/api/devices/overview?refresh_vps=true" : "/ai/api/devices/overview";
      const data = await api(url);
      if (data && Array.isArray(data.devices)) {
        state.overview = data;
        renderDeviceStrip();
        if (!state.activePlan) renderDetail();
      }
    } catch {}
  }

  function renderDeviceStrip() {
    const strip = $("deviceStrip");
    if (!strip) return;
    const devices = state.overview.devices || [];
    if (!devices.length) {
      strip.innerHTML = `<span class="device-pill"><span class="led"></span><span>尚無裝置</span></span>`;
      return;
    }
    strip.innerHTML = devices
      .map((d) => {
        const busy = d.active_tasks && d.active_tasks.length;
        const ledClass = busy ? "led-running" : d.online ? "led-online" : "";
        return `
          <span class="device-pill ${d.online ? "online" : ""}">
            <span class="led ${ledClass}"></span>
            <span>${esc(d.name)}</span>
            ${busy ? `<span class="device-busy-tag">RUN</span>` : ""}
          </span>`;
      })
      .join("");
  }

  function machineOptionsHtml(selected = "auto") {
    const names = (state.overview.devices || []).map((d) => d.name);
    if (!names.includes("vps")) names.unshift("vps");
    const opts = [{ value: "auto", label: "自動挑選 (優先 VPS)" }].concat(
      names.map((n) => ({ value: n, label: n }))
    );
    return opts
      .map((o) => `<option value="${esc(o.value)}" ${o.value === selected ? "selected" : ""}>${esc(o.label)}</option>`)
      .join("");
  }

  async function openDevicesModal() {
    await refreshDevicesOverview(true);
    const { devices = [], projects = [], unpaired = [] } = state.overview;
    const devicesHtml = devices.length
      ? devices
          .map((d) => {
            const tools = d.tools || {};
            const toolChips = ["git", "gh", "agy"]
              .map((k) => {
                const t = tools[k];
                const ok = t && t.available;
                const title = t ? (t.version || t.error || "") : "尚未回報";
                return `<span class="tool-chip ${ok ? "ok" : "bad"}" title="${esc(title)}">${esc(k)}: ${ok ? "OK" : "缺少"}</span>`;
              })
              .join("");
            const activeCount = (d.active_tasks || []).length;
            return `
              <div class="sync-card">
                <div class="sync-card-head">
                  <strong>${esc(d.name)}</strong>
                  <span class="badge ${d.online ? "badge-completed" : "badge-canceled"}">
                    <span class="led ${d.online ? "led-online" : ""}"></span>
                    ${d.online ? "在線" : "離線"}
                  </span>
                </div>
                <div class="sync-meta tabular">
                  平台：${esc(d.platform || "-")} · 執行中：${activeCount} · 最後回報：${d.last_seen ? esc(formatTime(d.last_seen)) : "尚無"}
                </div>
                <div class="sync-tools">${toolChips}</div>
              </div>`;
          })
          .join("")
      : `<div class="modal-section-desc">尚無已註冊裝置</div>`;

    const projectsHtml = projects.length
      ? projects
          .map((p) => {
            const mBoxes = Object.values(p.machines || {})
              .map(
                (m) => `
                <div class="sync-machine-box">
                  <div class="sync-machine-top">
                    <strong>${esc(m.machine)}</strong>
                    <span class="mono">${esc(m.branch || "-")} @ ${esc(m.short_sha || "-")}</span>
                  </div>
                  <div class="sync-machine-cwd">${esc(m.cwd)}</div>
                  <div class="sync-machine-stats tabular">
                    未提交：${m.dirty_count || 0} · 領先：${m.ahead || 0} · 落後：${m.behind || 0}
                  </div>
                </div>`
              )
              .join("");
            return `
              <div class="sync-project-row">
                <div class="sync-project-head">
                  <div>
                    <strong>${esc(p.name)}</strong>
                    <span class="sync-repo-key">${esc(p.repo_key)}</span>
                  </div>
                  <span class="badge sync-badge-${esc(p.sync_state)}">${esc(SYNC_LABELS[p.sync_state] || p.sync_state)}</span>
                </div>
                <div class="sync-project-machines">${mBoxes}</div>
              </div>`;
          })
          .join("")
      : `<div class="modal-section-desc">尚未偵測到跨裝置 Git 專案（請確認 Windows 代理已設定 --roots 並連線）。</div>`;

    showModal(
      "裝置即時狀態與專案同步",
      `
      <div class="sync-intro">
        <span class="modal-section-desc">相同 Git remote 會自動配對 VPS 與 Windows 專案路徑，並以 <code class="md-inline-code">ai-sync/&lt;plan&gt;</code> 分支接力。</span>
        <button type="button" class="btn btn-sm" id="refreshSyncBtn">${ICONS.refresh}<span>重新掃描</span></button>
      </div>
      <div class="sync-section-title">裝置狀態與工具健康</div>
      <div class="sync-grid">${devicesHtml}</div>
      <div class="sync-section-title">跨裝置專案同步對照（${projects.length} 個）</div>
      <div>${projectsHtml}</div>
      ${
        unpaired.length
          ? `<div class="sync-section-title">無 remote 的本機專案（${unpaired.length} 個）</div>
             <div class="sync-machine-cwd">${unpaired.map((u) => `${esc(u.machine)}: ${esc(u.cwd)}`).join("<br/>")}</div>`
          : ""
      }`,
      (close) => {
        $("refreshSyncBtn")?.addEventListener("click", async () => {
          toast("正在重新掃描 VPS 與同步狀態...");
          close();
          await openDevicesModal();
        });
      }
    );
  }

  function clearPlanSelection() {
    closeStream();
    state.selectedPlanId = null;
    state.selectedStepId = null;
    state.activePlan = null;
    state.activeEvents = [];
    $("workspace").classList.remove("show-detail");
    const url = new URL(window.location.href);
    url.searchParams.delete("plan");
    url.searchParams.delete("step");
    window.history.replaceState({}, "", url.toString());
    renderPlanList();
    renderDetail();
  }

  async function selectPlan(planId, stepId = null) {
    state.selectedPlanId = planId;
    state.selectedStepId = stepId;
    $("workspace").classList.add("show-detail");
    const url = new URL(window.location.href);
    url.searchParams.set("plan", planId);
    if (stepId) url.searchParams.set("step", stepId);
    else url.searchParams.delete("step");
    window.history.replaceState({}, "", url.toString());

    renderPlanList();
    try {
      const plan = await api(`/ai/api/plans/${encodeURIComponent(planId)}`);
      state.activePlan = plan;
      syncDefaultStepSelection();
      if (state.selectedStepId) {
        const detail = await api(`/ai/api/plans/${encodeURIComponent(planId)}/steps/${encodeURIComponent(state.selectedStepId)}`);
        state.activeEvents = detail.events || [];
      }
      renderDetail();
      openPlanStream(planId);
    } catch (err) {
      toast(err.message);
    }
  }

  async function selectStep(stepId) {
    state.selectedStepId = stepId;
    if (state.selectedPlanId) {
      const url = new URL(window.location.href);
      url.searchParams.set("step", stepId);
      window.history.replaceState({}, "", url.toString());
      try {
        const detail = await api(`/ai/api/plans/${encodeURIComponent(state.selectedPlanId)}/steps/${encodeURIComponent(stepId)}`);
        state.activeEvents = detail.events || [];
      } catch {}
    }
    renderDetail();
  }

  function renderPlanList() {
    const container = $("planList");
    const q = state.search.trim().toLowerCase();
    const filtered = state.plans.filter((p) => {
      if (state.filter === "attention" && !(p.status === "waiting_input" || p.status === "waiting_device" || p.pending_requests > 0)) {
        return false;
      }
      if (state.filter === "active" && !["queued", "running", "waiting_input", "waiting_device"].includes(p.status)) {
        return false;
      }
      if (state.filter === "done" && !["completed", "failed", "canceled"].includes(p.status)) {
        return false;
      }
      if (q) {
        const haystack = [p.title, p.goal, p.cwd, p.current_step && p.current_step.model].filter(Boolean).join(" ").toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });

    const attentionCount = state.plans.filter(
      (p) => p.status === "waiting_input" || p.status === "waiting_device" || p.pending_requests > 0
    ).length;
    const attnPill = document.querySelector('[data-filter="attention"]');
    if (attnPill) {
      attnPill.innerHTML = attentionCount > 0
        ? `待回應 <span class="filter-count">${attentionCount}</span>`
        : "待回應";
    }

    if (!filtered.length) {
      container.innerHTML = `<div class="plan-list-empty">${q ? "找不到符合關鍵字的計畫" : "尚無符合條件的計畫"}</div>`;
      return;
    }

    container.innerHTML = filtered
      .map((p) => {
        const isActive = p.id === state.selectedPlanId;
        const isAttn = p.status === "waiting_input" || p.status === "waiting_device" || p.pending_requests > 0;
        const total = Math.max(1, Number(p.step_count || 0));
        const done = Math.min(total, Number(p.completed_steps || 0));
        const pct = Math.round((done / total) * 100);
        const curModel = p.current_step ? p.current_step.model : "";
        return `
          <button type="button" class="plan-card plan-card-${esc(p.status)} ${isActive ? "active" : ""} ${isAttn ? "attention" : ""}" data-plan-id="${esc(p.id)}">
            <div class="plan-card-top">
              <div class="plan-title-wrap">
                <span class="led led-${esc(p.status)}" aria-hidden="true"></span>
                <span class="plan-title">${esc(p.title)}</span>
              </div>
              <span class="plan-status-tag">${esc(STATUS_LABELS[p.status] || p.status)}</span>
            </div>
            <div class="progress-track" aria-hidden="true"><div class="progress-fill" style="width:${pct}%"></div></div>
            <div class="plan-meta">
              <span class="plan-meta-left tabular">
                <span class="mono">${done}/${p.step_count || 0}</span>
                ${curModel ? `<span class="plan-model-snip mono">· ${esc(curModel)}</span>` : ""}
              </span>
              <span class="tabular mono">${esc(formatTime(p.updated_at))}</span>
            </div>
          </button>`;
      })
      .join("");

    container.querySelectorAll("[data-plan-id]").forEach((btn) => {
      btn.addEventListener("click", () => selectPlan(btn.dataset.planId));
    });
  }

  function renderEventSummary(ev) {
    let msg = ev.message || "";
    if (ev.kind === "acp_tool_call" || ev.kind === "acp_tool_call_update") {
      try {
        const obj = JSON.parse(msg);
        const title = obj.title || obj.toolCallId || obj.kind || "tool";
        const status = obj.status ? ` [${obj.status}]` : "";
        msg = `${title}${status}`;
      } catch {}
    } else if (ev.kind === "acp_settings") {
      try {
        const obj = JSON.parse(msg);
        msg = `模型已確認：${JSON.stringify(obj.verified || {})}`;
      } catch {}
    } else if (ev.kind === "acp_plan") {
      try {
        const obj = JSON.parse(msg);
        const entries = Array.isArray(obj.entries) ? obj.entries.map((e) => `${e.status || ""}: ${e.content || ""}`).join(" / ") : msg;
        msg = entries || msg;
      } catch {}
    }
    return `
      <div class="event-row">
        <span class="event-kind">${esc(ev.kind)}</span>
        <span class="event-msg">${esc(msg.slice(0, 400))}</span>
      </div>`;
  }

  function renderAcpRequestCard(req) {
    if (req.method === "session/request_permission") {
      const params = req.params || {};
      const toolCall = params.toolCall || {};
      const options = Array.isArray(params.options) ? params.options : [];
      const summary = toolCall.title || toolCall.kind || "Antigravity 請求執行權限";
      return `
        <div class="signal-panel" data-acp-id="${esc(req.id)}" data-acp-method="permission">
          <div class="signal-panel-head">
            ${ICONS.shield}
            <span>Antigravity 權限請求：${esc(summary)}</span>
          </div>
          <pre>${esc(JSON.stringify(toolCall, null, 2))}</pre>
          <div class="acp-actions">
            ${options
              .map(
                (opt) =>
                  `<button type="button" class="btn btn-primary" data-perm-opt="${esc(opt.optionId)}">${esc(opt.name || opt.kind || opt.optionId)}</button>`
              )
              .join("")}
            <button type="button" class="btn btn-danger" data-perm-cancel="1">拒絕／取消</button>
          </div>
        </div>`;
    }
    if (req.method === "elicitation/create") {
      const params = req.params || {};
      const schema = params.requestedSchema || {};
      const props = schema.properties || {};
      const required = new Set(schema.required || []);
      const fieldsHtml = Object.entries(props)
        .map(([key, prop]) => {
          const label = prop.title || key;
          const desc = prop.description ? `<div class="field-hint">${esc(prop.description)}</div>` : "";
          const reqMark = required.has(key) ? " *" : "";
          if (prop.type === "boolean") {
            return `
              <div class="field">
                <label class="checkbox-label">
                  <input type="checkbox" name="${esc(key)}" ${prop.default ? "checked" : ""} />
                  <span>${esc(label)}${reqMark}</span>
                </label>
                ${desc}
              </div>`;
          }
          if (Array.isArray(prop.enum) && prop.enum.length) {
            return `
              <div class="field">
                <label>${esc(label)}${reqMark}</label>
                ${desc}
                <select class="select" name="${esc(key)}" ${required.has(key) ? "required" : ""}>
                  ${prop.enum.map((v) => `<option value="${esc(v)}" ${v === prop.default ? "selected" : ""}>${esc(v)}</option>`).join("")}
                </select>
              </div>`;
          }
          const inputType = prop.type === "number" || prop.type === "integer" ? "number" : "text";
          return `
            <div class="field">
              <label>${esc(label)}${reqMark}</label>
              ${desc}
              <input class="input" type="${inputType}" name="${esc(key)}" data-ftype="${esc(prop.type)}" value="${esc(prop.default ?? "")}" ${required.has(key) ? "required" : ""} />
            </div>`;
        })
        .join("");

      return `
        <form class="signal-panel" data-acp-id="${esc(req.id)}" data-acp-method="form">
          <div class="signal-panel-head">
            ${ICONS.message}
            <span>Antigravity 提問：${esc(params.message || "請填寫以下資訊以繼續執行")}</span>
          </div>
          ${fieldsHtml}
          <div class="acp-actions">
            <button type="submit" class="btn btn-primary">送出回答並繼續</button>
            <button type="button" class="btn btn-danger" data-form-decline="1">略過／拒絕</button>
          </div>
        </form>`;
    }
    return "";
  }

  function renderStandby(pane) {
    const totalPlans = state.plans.length;
    const runningPlans = state.plans.filter((p) => ["queued", "running"].includes(p.status)).length;
    const attentionPlans = state.plans.filter(
      (p) => p.status === "waiting_input" || p.status === "waiting_device" || p.pending_requests > 0
    ).length;
    const devices = state.overview.devices || [];
    const onlineDevices = devices.filter((d) => d.online).length;

    pane.innerHTML = `
      <div class="standby-view">
        <div class="standby-hero">
          <h2>多步驟派工與跨裝置調度控制台</h2>
          <p>由 ChatGPT、Claude、Gemini 網頁版或 Antigravity 透過標準 MCP 指派任務，或直接在此建立計畫、即時審批權限與追蹤各裝置同步進度。</p>
        </div>

        <div class="telemetry-bar" aria-label="系統即時概況">
          <div class="telemetry-cell">
            <span class="telemetry-label">計畫總數</span>
            <span class="telemetry-value">${totalPlans}</span>
          </div>
          <div class="telemetry-cell">
            <span class="telemetry-label">進行中</span>
            <span class="telemetry-value"><span class="led ${runningPlans ? "led-running" : ""}"></span>${runningPlans}</span>
          </div>
          <div class="telemetry-cell">
            <span class="telemetry-label">待回應</span>
            <span class="telemetry-value"><span class="led ${attentionPlans ? "led-waiting_input" : ""}"></span>${attentionPlans}</span>
          </div>
          <div class="telemetry-cell">
            <span class="telemetry-label">在線裝置</span>
            <span class="telemetry-value"><span class="led ${onlineDevices ? "led-online" : ""}"></span>${onlineDevices}/${devices.length || 0}</span>
          </div>
        </div>

        <div class="standby-endpoint">
          <span class="standby-endpoint-label">標準 MCP 端點（OAuth 2.1 DCR · 12 工具）</span>
          <div class="mcp-bar">
            <code>https://nex11.me/ai/mcp</code>
            <button type="button" class="btn btn-sm" id="copyMcpEmpty">${ICONS.copy}<span>複製端點</span></button>
          </div>
        </div>

        <div class="standby-actions">
          <button type="button" class="btn btn-primary" id="emptyNewPlanBtn">${ICONS.plus}<span>建立多步驟計畫</span></button>
          <button type="button" class="btn" id="emptyDevicesBtn">${ICONS.device}<span>檢視裝置同步</span></button>
          <button type="button" class="btn" id="emptySettingsBtn">${ICONS.sliders}<span>PWA 與推播設定</span></button>
        </div>
      </div>`;

    $("copyMcpEmpty")?.addEventListener("click", () => copyText("https://nex11.me/ai/mcp"));
    $("emptyNewPlanBtn")?.addEventListener("click", openCreatePlanModal);
    $("emptyDevicesBtn")?.addEventListener("click", openDevicesModal);
    $("emptySettingsBtn")?.addEventListener("click", openSettingsModal);
  }

  function renderDetail() {
    const pane = $("detailPane");
    const plan = state.activePlan;
    if (!plan) {
      renderStandby(pane);
      return;
    }

    const steps = plan.steps || [];
    const step = steps.find((s) => s.id === state.selectedStepId) || steps[0];
    const stepId = step ? step.id : null;

    // Preserve active typing state, scroll offset, and user's accordion toggle across SSE snapshots.
    const prevInput = $("followUpInput");
    const wasFocused = prevInput && document.activeElement === prevInput;
    const prevSelStart = wasFocused ? prevInput.selectionStart : null;
    const prevSelEnd = wasFocused ? prevInput.selectionEnd : null;
    if (prevInput && stepId && prevInput.dataset.stepId === stepId) {
      state.draftFollowUps[stepId] = prevInput.value;
    }
    const prevWorkspace = pane.querySelector(".step-workspace");
    const prevScrollTop = prevWorkspace ? prevWorkspace.scrollTop : 0;

    const pendingReqs = step ? (step.acp_requests || []).filter((r) => r.state === "pending") : [];
    const canCancel = ["queued", "running", "waiting_input", "waiting_device"].includes(plan.status);
    const eventsOpen = step
      ? step.id in state.eventsOpenMap
        ? state.eventsOpenMap[step.id]
        : step.status === "running"
      : false;
    const draftValue = stepId ? state.draftFollowUps[stepId] || "" : "";

    pane.innerHTML = `
      <div class="plan-header-band">
        <div class="plan-header-row">
          <div class="plan-header-main">
            <div class="plan-header-title-line">
              <button type="button" class="btn btn-sm mobile-back" id="mobileBackBtn">${ICONS.back}<span>清單</span></button>
              <h2>${esc(plan.title)}</h2>
              <span class="badge badge-${esc(plan.status)}">
                <span class="led led-${esc(plan.status)}" aria-hidden="true"></span>
                ${esc(STATUS_LABELS[plan.status] || plan.status)}
              </span>
            </div>
            <div class="plan-header-meta">
              <span class="meta-item mono">${ICONS.folder}<span>${esc(plan.cwd)}</span></span>
              <span class="meta-item mono tabular">進度 ${plan.completed_steps}/${plan.step_count}</span>
              ${plan.sync_branch ? `<span class="meta-item mono">${ICONS.branch}<span>${esc(plan.sync_branch)}</span></span>` : ""}
            </div>
          </div>
          <div class="plan-header-actions">
            <button type="button" class="btn btn-sm" id="appendStepBtn">${ICONS.plus}<span>追加步驟</span></button>
            ${canCancel ? `<button type="button" class="btn btn-sm btn-danger" id="cancelPlanBtn">取消計畫</button>` : ""}
          </div>
        </div>
        ${plan.goal ? `<p class="plan-goal-inline">${esc(plan.goal)}</p>` : ""}
      </div>

      <div class="step-track-band" role="tablist" aria-label="計畫步驟軌道">
        ${steps
          .map(
            (s) => `
            <button type="button" role="tab" aria-selected="${step && s.id === step.id ? "true" : "false"}" class="step-chip ${step && s.id === step.id ? "selected" : ""}" data-step-id="${esc(s.id)}">
              <div class="step-chip-head">
                <span class="step-seq tabular"><span class="led led-${esc(s.status)}" aria-hidden="true"></span>${padSeq(s.seq)}</span>
                <span class="step-chip-status status-${esc(s.status)}">${esc(STATUS_LABELS[s.status] || s.status)}</span>
              </div>
              <div class="step-chip-title">${esc(s.title)}</div>
              <div class="step-chip-sub">${esc(s.model)} · ${esc(s.assigned_machine || s.target_machine || "auto")}</div>
            </button>`
          )
          .join("")}
      </div>

      ${
        step
          ? `
        <div class="step-workspace">
          <div class="step-toolbar">
            <div class="step-toolbar-info">
              <h3>步驟 ${padSeq(step.seq)}：${esc(step.title)}</h3>
              <div class="step-tags">
                <span class="spec-tag spec-tag-model">${esc(step.model)} (${esc(step.effort)})</span>
                <span class="spec-tag">${esc(DIFFICULTY_LABELS[step.difficulty] || step.difficulty)}</span>
                <span class="spec-tag">${step.mode === "plan" ? "唯讀規劃" : "實際執行"}</span>
                <span class="spec-tag mono">裝置 ${esc(step.assigned_machine || step.target_machine || "auto")}</span>
                ${step.sync_head_after ? `<span class="spec-tag mono">HEAD ${esc(step.sync_head_after.slice(0, 7))}</span>` : ""}
                ${step.sync_status ? `<span class="spec-tag">${esc(step.sync_status)}</span>` : ""}
                ${step.reason ? `<span class="spec-tag">${esc(step.reason)}</span>` : ""}
              </div>
            </div>
            <div class="step-toolbar-controls">
              ${
                !["running", "waiting_input"].includes(step.status)
                  ? `<select class="select machine-select-inline" id="stepMachineSelect" title="切換執行裝置" aria-label="切換執行裝置">${machineOptionsHtml(step.target_machine || "auto")}</select>
                     <button type="button" class="btn btn-sm" id="retryStepBtn">${ICONS.refresh}<span>重試／換模型</span></button>`
                  : ""
              }
            </div>
          </div>

          ${
            step.error
              ? `<div class="signal-panel signal-panel-error">
                   <div class="signal-panel-head">${ICONS.alert}<span>執行錯誤</span></div>
                   <pre>${esc(step.error)}</pre>
                 </div>`
              : ""
          }

          ${pendingReqs.map(renderAcpRequestCard).join("")}

          <details class="events-details" id="eventsDetails" ${eventsOpen ? "open" : ""}>
            <summary>
              <span class="summary-left">${ICONS.chevron}<span>執行指令與工具過程</span></span>
              <span class="mono tabular">${state.activeEvents.length} 筆事件</span>
            </summary>
            <div class="events-body">
              <div class="step-instruction-box">${esc(step.instruction)}</div>
              <div class="event-list">
                ${
                  state.activeEvents.length
                    ? state.activeEvents.map(renderEventSummary).join("")
                    : `<div class="event-empty">尚無工具或進度事件</div>`
                }
              </div>
            </div>
          </details>

          <div class="output-section">
            <div class="output-head">
              <span class="output-label">${ICONS.terminal}<span>即時輸出與結果</span></span>
              ${step.output ? `<button type="button" class="btn btn-sm btn-ghost" id="copyOutputBtn">${ICONS.copy}<span>複製全文</span></button>` : ""}
            </div>
            <div class="output-box" id="outputBox">
              ${
                step.output
                  ? renderMarkdown(step.output)
                  : `<div class="output-placeholder">${esc(step.status === "queued" ? "等待前序步驟完成..." : "等待 Antigravity 輸出...")}</div>`
              }
            </div>
          </div>
        </div>

        <div class="composer-dock">
          <form class="composer" id="followUpForm">
            <textarea class="textarea" id="followUpInput" data-step-id="${esc(step.id)}" rows="1" placeholder="${
              ["running", "waiting_input"].includes(step.status)
                ? "執行中補充指示（Ctrl+Enter 送出）..."
                : "對這一步追問或要求修正..."
            }">${esc(draftValue)}</textarea>
            <button type="submit" class="btn btn-primary">${ICONS.send}<span>送出</span></button>
          </form>
        </div>`
          : ""
      }`;

    // Restore scroll offset & composer focus seamlessly.
    const nextWorkspace = pane.querySelector(".step-workspace");
    if (nextWorkspace && prevScrollTop > 0) {
      nextWorkspace.scrollTop = prevScrollTop;
    }

    const followUpInput = $("followUpInput");
    if (followUpInput) {
      const autoResize = () => {
        followUpInput.style.height = "auto";
        followUpInput.style.height = `${Math.min(132, Math.max(40, followUpInput.scrollHeight))}px`;
      };
      autoResize();
      followUpInput.addEventListener("input", () => {
        state.draftFollowUps[step.id] = followUpInput.value;
        autoResize();
      });
      followUpInput.addEventListener("keydown", (e) => {
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
          e.preventDefault();
          $("followUpForm")?.requestSubmit();
        }
      });
      if (wasFocused) {
        followUpInput.focus();
        if (prevSelStart !== null && prevSelEnd !== null) {
          try {
            followUpInput.setSelectionRange(prevSelStart, prevSelEnd);
          } catch {}
        }
      }
    }

    $("eventsDetails")?.addEventListener("toggle", (e) => {
      if (step) state.eventsOpenMap[step.id] = e.target.open;
    });

    $("copyOutputBtn")?.addEventListener("click", () => {
      if (step && step.output) copyText(step.output);
    });

    pane.querySelectorAll("[data-copy-code]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const codeEl = pane.querySelector(`[data-code-block="${btn.dataset.copyCode}"]`);
        if (codeEl) copyText(codeEl.textContent || "");
      });
    });

    $("mobileBackBtn")?.addEventListener("click", () => {
      $("workspace").classList.remove("show-detail");
    });

    pane.querySelectorAll("[data-step-id]").forEach((btn) => {
      btn.addEventListener("click", () => selectStep(btn.dataset.stepId));
    });

    $("cancelPlanBtn")?.addEventListener("click", async () => {
      if (!confirm("確定要取消這個計畫嗎？")) return;
      try {
        await api(`/ai/api/plans/${encodeURIComponent(plan.id)}/cancel`, { method: "POST" });
        toast("已取消計畫");
        refreshPlans();
      } catch (err) {
        toast(err.message);
      }
    });

    $("appendStepBtn")?.addEventListener("click", () => openAppendStepModal(plan));
    $("retryStepBtn")?.addEventListener("click", () => step && openRetryStepModal(plan, step));
    $("stepMachineSelect")?.addEventListener("change", async (e) => {
      if (!step) return;
      const target = e.target.value;
      try {
        const updated = await api(`/ai/api/plans/${encodeURIComponent(plan.id)}/steps/${encodeURIComponent(step.id)}/machine`, {
          method: "POST",
          body: JSON.stringify({ machine: target }),
        });
        state.activePlan = updated;
        renderDetail();
        refreshPlans();
        toast(`步驟 ${step.seq} 已改派至 ${target}`);
      } catch (err) {
        toast(err.message);
      }
    });

    // Bind ACP Permission & Form handlers
    pane.querySelectorAll('[data-acp-method="permission"]').forEach((card) => {
      const reqId = card.dataset.acpId;
      card.querySelectorAll("[data-perm-opt]").forEach((btn) => {
        btn.addEventListener("click", () =>
          submitAcpAnswer(reqId, { outcome: { outcome: "selected", optionId: btn.dataset.permOpt } })
        );
      });
      card.querySelector("[data-perm-cancel]")?.addEventListener("click", () =>
        submitAcpAnswer(reqId, { outcome: { outcome: "cancelled" } })
      );
    });

    pane.querySelectorAll('[data-acp-method="form"]').forEach((form) => {
      const reqId = form.dataset.acpId;
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const content = {};
        form.querySelectorAll("input, select, textarea").forEach((el) => {
          if (!el.name) return;
          if (el.type === "checkbox") {
            content[el.name] = el.checked;
          } else if (el.dataset.ftype === "integer") {
            content[el.name] = parseInt(el.value, 10);
          } else if (el.dataset.ftype === "number") {
            content[el.name] = parseFloat(el.value);
          } else {
            content[el.name] = el.value;
          }
        });
        submitAcpAnswer(reqId, { action: "accept", content });
      });
      form.querySelector("[data-form-decline]")?.addEventListener("click", () =>
        submitAcpAnswer(reqId, { action: "decline" })
      );
    });

    $("followUpForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!step) return;
      const input = $("followUpInput");
      const text = input.value.trim();
      if (!text) return;
      input.disabled = true;
      try {
        await api(`/ai/api/plans/${encodeURIComponent(plan.id)}/steps/${encodeURIComponent(step.id)}/message`, {
          method: "POST",
          body: JSON.stringify({ text }),
        });
        input.value = "";
        delete state.draftFollowUps[step.id];
        toast("已送出追問給 Antigravity");
        refreshPlans();
      } catch (err) {
        toast(err.message);
      } finally {
        input.disabled = false;
      }
    });
  }

  async function submitAcpAnswer(requestId, result) {
    try {
      await api(`/ai/api/acp-requests/${encodeURIComponent(requestId)}/answer`, {
        method: "POST",
        body: JSON.stringify({ result }),
      });
      toast("已送出回應，Antigravity 繼續執行中");
      refreshPlans();
    } catch (err) {
      toast(err.message);
    }
  }

  function showModal(title, bodyHtml, onMount) {
    const root = $("modalRoot");
    if (state.modalEscHandler) {
      document.removeEventListener("keydown", state.modalEscHandler);
      state.modalEscHandler = null;
    }
    root.innerHTML = `
      <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-label="${esc(title)}">
        <div class="modal-card">
          <div class="modal-head">
            <h3>${esc(title)}</h3>
            <button type="button" class="btn btn-sm btn-ghost" id="closeModalBtn" aria-label="關閉">${ICONS.close}<span>關閉</span></button>
          </div>
          <div class="modal-body" id="modalBody">${bodyHtml}</div>
        </div>
      </div>`;
    const close = () => {
      if (state.modalEscHandler) {
        document.removeEventListener("keydown", state.modalEscHandler);
        state.modalEscHandler = null;
      }
      root.innerHTML = "";
    };
    state.modalEscHandler = (e) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("keydown", state.modalEscHandler);
    $("closeModalBtn").addEventListener("click", close);
    $("modalBackdrop").addEventListener("click", (e) => {
      if (e.target.id === "modalBackdrop") close();
    });
    if (onMount) onMount(close);
  }

  async function ensureCatalogs() {
    if (!state.models.length) {
      try {
        const res = await api("/ai/api/models");
        state.models = res.models || [];
      } catch {}
    }
    if (!state.workspaces.length) {
      try {
        const res = await api("/ai/api/workspaces");
        state.workspaces = Array.isArray(res) ? res : res.active || [];
      } catch {}
    }
  }

  function modelOptionsHtml(selectedId = "") {
    if (!state.models.length) {
      return `<option value="gemini-4-neon-medium">gemini-4-neon-medium</option>`;
    }
    return state.models
      .map((m) => `<option value="${esc(m.id)}" ${m.id === selectedId ? "selected" : ""}>${esc(m.name)} (${esc(m.id)})</option>`)
      .join("");
  }

  async function openCreatePlanModal() {
    await ensureCatalogs();
    const wsOptions = state.workspaces
      .map((w) => `<option value="${esc(w.cwd || w.path || w)}">${esc(w.name || w.cwd || w)}</option>`)
      .join("");
    showModal(
      "建立多步驟計畫",
      `
      <form id="createPlanForm">
        <div class="field">
          <label>計畫標題</label>
          <input class="input" name="title" required placeholder="例如：重構登入驗證流程" />
        </div>
        <div class="form-grid-2">
          <div class="field">
            <label>工作專案目錄 (VPS cwd，可不選)</label>
            ${wsOptions ? `<select class="select" name="cwd"><option value="">（不指定，自動建立空白工作區）</option>${wsOptions}</select>` : `<input class="input mono" name="cwd" placeholder="留空＝自動建立空白工作區" />`}
          </div>
          <div class="field">
            <label>預設執行裝置</label>
            <select class="select" name="default_machine">${machineOptionsHtml("auto")}</select>
          </div>
        </div>
        <div class="field">
          <label>無對應 Antigravity 專案時</label>
          <select class="select" name="hub_project_mode">
            <option value="outside_of_project" selected>成為未歸類對話（預設）</option>
            <option value="create_project">獨立建立新的 Antigravity 專案</option>
          </select>
        </div>
        <div class="field">
          <label>總目標與驗收條件</label>
          <textarea class="textarea" name="goal" required placeholder="描述這個計畫要達成的目標..."></textarea>
        </div>
        <div id="stepDrafts"></div>
        <div class="modal-actions-row">
          <button type="button" class="btn" id="addDraftStepBtn">${ICONS.plus}<span>新增步驟</span></button>
          <button type="submit" class="btn btn-primary">建立並自動執行</button>
        </div>
      </form>`,
      (close) => {
        const drafts = $("stepDrafts");
        const addRow = () => {
          const idx = drafts.children.length + 1;
          const div = document.createElement("div");
          div.className = "draft-step-block";
          div.innerHTML = `
            <div class="draft-step-head">
              <strong class="mono">STEP ${padSeq(idx)}</strong>
              ${idx > 1 ? `<button type="button" class="btn btn-sm btn-danger remove-step">移除</button>` : ""}
            </div>
            <div class="field"><label>步驟名稱</label><input class="input s-title" required placeholder="例如：盤點現有程式碼" /></div>
            <div class="field"><label>Antigravity 模型</label><select class="select s-model">${modelOptionsHtml()}</select></div>
            <div class="form-grid-3">
              <div class="field"><label>模式</label><select class="select s-mode"><option value="execute">實際執行</option><option value="plan">唯讀規劃</option></select></div>
              <div class="field"><label>難度</label><select class="select s-diff"><option value="simple">簡單</option><option value="moderate" selected>中等</option><option value="complex">複雜</option></select></div>
              <div class="field"><label>裝置</label><select class="select s-machine">${machineOptionsHtml("auto")}</select></div>
            </div>
            <div class="field"><label>執行指示</label><textarea class="textarea s-inst" required placeholder="這一步具體要做什麼..."></textarea></div>`;
          div.querySelector(".remove-step")?.addEventListener("click", () => div.remove());
          drafts.appendChild(div);
        };
        addRow();
        $("addDraftStepBtn").addEventListener("click", addRow);
        $("createPlanForm").addEventListener("submit", async (e) => {
          e.preventDefault();
          const form = e.target;
          const steps = Array.from(drafts.children).map((el) => ({
            title: el.querySelector(".s-title").value.trim(),
            model: el.querySelector(".s-model").value,
            mode: el.querySelector(".s-mode").value,
            difficulty: el.querySelector(".s-diff").value,
            machine: el.querySelector(".s-machine")?.value || form.default_machine.value || "auto",
            instruction: el.querySelector(".s-inst").value.trim(),
          }));
          try {
            const created = await api("/ai/api/plans", {
              method: "POST",
              body: JSON.stringify({
                title: form.title.value.trim(),
                cwd: form.cwd.value.trim(),
                goal: form.goal.value.trim(),
                default_machine: form.default_machine?.value || "auto",
                hub_project_mode: form.hub_project_mode?.value || "outside_of_project",
                steps,
              }),
            });
            close();
            toast("計畫已建立並開始執行");
            await refreshPlans();
            selectPlan(created.id);
          } catch (err) {
            toast(err.message);
          }
        });
      }
    );
  }

  async function openAppendStepModal(plan) {
    await ensureCatalogs();
    showModal(
      "追加計畫步驟",
      `
      <form id="appendStepForm">
        <div class="field"><label>步驟名稱</label><input class="input" name="title" required /></div>
        <div class="field"><label>Antigravity 模型</label><select class="select" name="model">${modelOptionsHtml()}</select></div>
        <div class="form-grid-2">
          <div class="field"><label>模式</label><select class="select" name="mode"><option value="execute">實際執行</option><option value="plan">唯讀規劃</option></select></div>
          <div class="field"><label>難度</label><select class="select" name="difficulty"><option value="simple">簡單</option><option value="moderate" selected>中等</option><option value="complex">複雜</option></select></div>
        </div>
        <div class="field"><label>執行指示</label><textarea class="textarea" name="instruction" required></textarea></div>
        <button type="submit" class="btn btn-primary btn-block">追加並繼續執行</button>
      </form>`,
      (close) => {
        $("appendStepForm").addEventListener("submit", async (e) => {
          e.preventDefault();
          const f = e.target;
          try {
            await api(`/ai/api/plans/${encodeURIComponent(plan.id)}/steps`, {
              method: "POST",
              body: JSON.stringify({
                steps: [
                  {
                    title: f.title.value.trim(),
                    model: f.model.value,
                    mode: f.mode.value,
                    difficulty: f.difficulty.value,
                    instruction: f.instruction.value.trim(),
                  },
                ],
              }),
            });
            close();
            toast("已追加步驟");
            refreshPlans();
          } catch (err) {
            toast(err.message);
          }
        });
      }
    );
  }

  async function openRetryStepModal(plan, step) {
    await ensureCatalogs();
    showModal(
      `重試步驟 ${padSeq(step.seq)}：${step.title}`,
      `
      <form id="retryStepForm">
        <div class="field"><label>改派 Antigravity 模型</label><select class="select" name="model">${modelOptionsHtml(step.model)}</select></div>
        <div class="field"><label>補充修正指示（選填）</label><textarea class="textarea" name="patch" placeholder="例如：改用更嚴謹的方式處理邊界條件..."></textarea></div>
        <button type="submit" class="btn btn-primary btn-block">重新執行此步驟</button>
      </form>`,
      (close) => {
        $("retryStepForm").addEventListener("submit", async (e) => {
          e.preventDefault();
          const f = e.target;
          try {
            await api(`/ai/api/plans/${encodeURIComponent(plan.id)}/steps/${encodeURIComponent(step.id)}/retry`, {
              method: "POST",
              body: JSON.stringify({
                model: f.model.value,
                instruction_patch: f.patch.value.trim() || null,
              }),
            });
            close();
            toast("已重新排入執行");
            refreshPlans();
          } catch (err) {
            toast(err.message);
          }
        });
      }
    );
  }

  // Web Push & PWA helpers
  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const rawData = atob(base64);
    const out = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; ++i) out[i] = rawData.charCodeAt(i);
    return out;
  }

  async function initPwaAndPush() {
    if (!("serviceWorker" in navigator)) return;
    try {
      const reg = await navigator.serviceWorker.register("/ai/sw.js", { scope: "/ai/" });
      if ("PushManager" in window) {
        const sub = await reg.pushManager.getSubscription();
        state.pushSubscribed = Boolean(sub);
        state.pushEndpoint = sub ? sub.endpoint : null;
      }
      navigator.serviceWorker.addEventListener("message", (event) => {
        if (event.data && event.data.type === "navigate" && event.data.url) {
          const target = new URL(event.data.url, window.location.origin);
          const pid = target.searchParams.get("plan");
          const sid = target.searchParams.get("step");
          if (pid) selectPlan(pid, sid);
        }
      });
    } catch {}
  }

  async function enablePush() {
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
      throw new Error("此瀏覽器不支援 Web Push 推播");
    }
    const perm = await Notification.requestPermission();
    if (perm !== "granted") {
      throw new Error("未授予通知權限");
    }
    const reg = await navigator.serviceWorker.ready;
    const { public_key } = await api("/ai/api/push/vapid-public-key");
    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(public_key),
    });
    const json = sub.toJSON();
    await api("/ai/api/push/subscribe", {
      method: "POST",
      body: JSON.stringify({
        endpoint: json.endpoint,
        keys: { p256dh: json.keys.p256dh, auth: json.keys.auth },
      }),
    });
    state.pushSubscribed = true;
    state.pushEndpoint = json.endpoint;
  }

  async function disablePush() {
    if (!("serviceWorker" in navigator)) return;
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      await api("/ai/api/push/subscribe", {
        method: "DELETE",
        body: JSON.stringify({ endpoint: sub.endpoint }),
      }).catch(() => {});
      await sub.unsubscribe();
    }
    state.pushSubscribed = false;
    state.pushEndpoint = null;
  }

  function openSettingsModal() {
    const canInstall = Boolean(state.deferredInstallPrompt);
    showModal(
      "MCP、PWA 與推播設定",
      `
      <div class="modal-section">
        <div class="modal-section-title">通用標準 MCP 連線網址</div>
        <div class="modal-section-desc">支援 ChatGPT、Claude、Gemini 網頁版與 Antigravity（OAuth 2.1 DCR，12 個精簡工具）。</div>
        <div class="mcp-bar">
          <code>https://nex11.me/ai/mcp</code>
          <button type="button" class="btn btn-sm" id="copyMcpModal">${ICONS.copy}<span>複製</span></button>
        </div>
      </div>

      <div class="modal-section">
        <div class="modal-section-title">手機背景推播通知（VAPID Web Push）</div>
        <div class="modal-section-desc">目前狀態：<strong>${state.pushSubscribed ? "已開啟" : "未開啟"}</strong>。Antigravity 需要確認權限、提問、失敗或計畫完成時會即時通知。</div>
        <div class="modal-actions-row">
          <button type="button" class="btn ${state.pushSubscribed ? "btn-danger" : "btn-primary"}" id="togglePushBtn">
            ${state.pushSubscribed ? "關閉此裝置推播" : "開啟手機背景推播"}
          </button>
          <button type="button" class="btn" id="testPushBtn">發送測試通知</button>
        </div>
      </div>

      <div class="modal-section">
        <div class="modal-section-title">安裝為手機應用程式 (PWA)</div>
        <div class="modal-section-desc">在 Android Chrome 點右上角選單 →「安裝應用程式」，即可全螢幕獨立開啟並接收推播。</div>
        ${canInstall ? `<button type="button" class="btn btn-primary" id="installPwaBtn">立即安裝到主畫面</button>` : ""}
      </div>

      <div class="modal-actions-row">
        <button type="button" class="btn" id="refreshModelsBtn">${ICONS.refresh}<span>重新整理 Antigravity 模型清單</span></button>
        <button type="button" class="btn btn-danger" id="logoutBtn">登出</button>
      </div>`,
      (close) => {
        $("copyMcpModal").addEventListener("click", () => copyText("https://nex11.me/ai/mcp"));
        $("togglePushBtn").addEventListener("click", async () => {
          try {
            if (state.pushSubscribed) {
              await disablePush();
              toast("已關閉此裝置推播");
            } else {
              await enablePush();
              toast("已開啟背景推播通知");
            }
            close();
            openSettingsModal();
          } catch (err) {
            toast(err.message);
          }
        });
        $("testPushBtn").addEventListener("click", async () => {
          try {
            const res = await api("/ai/api/push/test", { method: "POST" });
            toast(`已發送測試通知（成功 ${res.sent}、失敗 ${res.failed}）`);
          } catch (err) {
            toast(err.message);
          }
        });
        $("installPwaBtn")?.addEventListener("click", async () => {
          if (!state.deferredInstallPrompt) return;
          state.deferredInstallPrompt.prompt();
          await state.deferredInstallPrompt.userChoice;
          state.deferredInstallPrompt = null;
          close();
        });
        $("refreshModelsBtn").addEventListener("click", async () => {
          toast("正在向 Antigravity 探測最新模型清單...");
          try {
            const res = await api("/ai/api/models?refresh=true");
            state.models = res.models || [];
            toast(`已更新 ${state.models.length} 個 Antigravity 模型`);
          } catch (err) {
            toast(err.message);
          }
        });
        $("logoutBtn").addEventListener("click", async () => {
          await api("/ai/api/logout", { method: "POST" }).catch(() => {});
          close();
          showLogin();
        });
      }
    );
  }

  function copyText(text) {
    navigator.clipboard?.writeText(text).then(
      () => toast("已複製到剪貼簿"),
      () => toast(text)
    );
  }

  async function bootApp() {
    showApp();
    initPwaAndPush();
    await Promise.all([refreshPlans(), refreshDevicesOverview()]);
    const params = new URLSearchParams(window.location.search);
    const pid = params.get("plan");
    const sid = params.get("step");
    if (pid) {
      selectPlan(pid, sid);
    } else if (state.plans.length && window.innerWidth > 840) {
      selectPlan(state.plans[0].id);
    } else {
      renderDetail();
    }
    clearInterval(state.pollTimer);
    clearInterval(state.deviceTimer);
    state.pollTimer = setInterval(refreshPlans, 5000);
    state.deviceTimer = setInterval(() => refreshDevicesOverview(false), 10000);
  }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstallPrompt = e;
  });

  document.addEventListener("DOMContentLoaded", async () => {
    syncThemeUI();
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", toggleTheme);
    });

    $("brandHomeBtn")?.addEventListener("click", clearPlanSelection);

    $("loginForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = $("loginError");
      errEl.classList.add("hidden");
      try {
        await api("/ai/api/login", {
          method: "POST",
          body: JSON.stringify({
            username: $("loginUser").value.trim(),
            password: $("loginPass").value,
          }),
        });
        await bootApp();
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      }
    });

    $("newPlanBtn").addEventListener("click", openCreatePlanModal);
    $("settingsBtn").addEventListener("click", openSettingsModal);
    $("devicesBtn")?.addEventListener("click", openDevicesModal);
    $("deviceStrip")?.addEventListener("click", openDevicesModal);
    $("deviceStrip")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openDevicesModal();
      }
    });

    $("planSearch")?.addEventListener("input", (e) => {
      state.search = e.target.value;
      renderPlanList();
    });

    document.querySelectorAll(".filter-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.filter = pill.dataset.filter;
        document.querySelectorAll(".filter-pill").forEach((p) => {
          const active = p === pill;
          p.classList.toggle("active", active);
          p.setAttribute("aria-selected", active ? "true" : "false");
        });
        renderPlanList();
      });
    });

    try {
      await api("/ai/api/me");
      await bootApp();
    } catch {
      showLogin();
    }
  });
})();
