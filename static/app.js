/* NEX11 AI Manager — Streamlined Plan & Antigravity ACP Console (Desktop + Mobile PWA) */
(() => {
  "use strict";

  const STATUS_LABELS = {
    queued: "排隊中",
    running: "執行中",
    waiting_input: "待回應",
    completed: "已完成",
    failed: "失敗",
    canceled: "已取消",
    paused: "已暫停",
  };

  const DIFFICULTY_LABELS = {
    simple: "簡單",
    moderate: "中等",
    complex: "複雜",
  };

  const state = {
    authenticated: false,
    plans: [],
    filter: "all",
    selectedPlanId: null,
    selectedStepId: null,
    activePlan: null,
    activeEvents: [],
    models: [],
    workspaces: [],
    sse: null,
    pollTimer: null,
    deferredInstallPrompt: null,
    pushSubscribed: false,
    pushEndpoint: null,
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
      // EventSource automatically reconnects; keep UI calm.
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
    } catch {}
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
      try {
        const detail = await api(`/ai/api/plans/${encodeURIComponent(state.selectedPlanId)}/steps/${encodeURIComponent(stepId)}`);
        state.activeEvents = detail.events || [];
      } catch {}
    }
    renderDetail();
  }

  function renderPlanList() {
    const container = $("planList");
    const filtered = state.plans.filter((p) => {
      if (state.filter === "attention") return p.status === "waiting_input" || p.pending_requests > 0;
      if (state.filter === "active") return ["queued", "running", "waiting_input"].includes(p.status);
      if (state.filter === "done") return ["completed", "failed", "canceled"].includes(p.status);
      return true;
    });

    const attentionCount = state.plans.filter((p) => p.status === "waiting_input" || p.pending_requests > 0).length;
    const attnPill = document.querySelector('[data-filter="attention"]');
    if (attnPill) {
      attnPill.textContent = attentionCount > 0 ? `待回應 (${attentionCount})` : "待回應";
    }

    if (!filtered.length) {
      container.innerHTML = `<div style="padding:24px 12px;text-align:center;color:var(--text-subtle);font-size:13px;">尚無符合條件的計畫</div>`;
      return;
    }

    container.innerHTML = filtered
      .map((p) => {
        const isActive = p.id === state.selectedPlanId;
        const isAttn = p.status === "waiting_input" || p.pending_requests > 0;
        const stepProgress = `${p.completed_steps || 0}/${p.step_count || 0} 步`;
        const curModel = p.current_step ? p.current_step.model : "";
        return `
          <button class="plan-card ${isActive ? "active" : ""} ${isAttn ? "attention" : ""}" data-plan-id="${esc(p.id)}">
            <div class="plan-card-top">
              <span class="plan-title">${esc(p.title)}</span>
              <span class="badge badge-${esc(p.status)}">${esc(STATUS_LABELS[p.status] || p.status)}</span>
            </div>
            <div class="plan-meta">
              <span class="tabular">${esc(stepProgress)}${curModel ? ` · <span class="mono">${esc(curModel)}</span>` : ""}</span>
              <span class="tabular">${esc(formatTime(p.updated_at))}</span>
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
        <div class="acp-card" data-acp-id="${esc(req.id)}" data-acp-method="permission">
          <h4>⚠️ Antigravity 權限請求：${esc(summary)}</h4>
          <pre>${esc(JSON.stringify(toolCall, null, 2))}</pre>
          <div class="acp-actions">
            ${options
              .map(
                (opt) =>
                  `<button class="btn btn-primary" data-perm-opt="${esc(opt.optionId)}">${esc(opt.name || opt.kind || opt.optionId)}</button>`
              )
              .join("")}
            <button class="btn btn-danger" data-perm-cancel="1">拒絕／取消</button>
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
          const desc = prop.description ? `<div style="font-size:12px;color:var(--text-muted);">${esc(prop.description)}</div>` : "";
          const reqMark = required.has(key) ? " *" : "";
          if (prop.type === "boolean") {
            return `
              <div class="field">
                <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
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
        <form class="acp-card" data-acp-id="${esc(req.id)}" data-acp-method="form">
          <h4>💬 Antigravity 提問：${esc(params.message || "請填寫以下資訊以繼續執行")}</h4>
          ${fieldsHtml}
          <div class="acp-actions">
            <button type="submit" class="btn btn-primary">送出回答並繼續</button>
            <button type="button" class="btn btn-danger" data-form-decline="1">略過／拒絕</button>
          </div>
        </form>`;
    }
    return "";
  }

  function renderDetail() {
    const pane = $("detailPane");
    const plan = state.activePlan;
    if (!plan) {
      pane.innerHTML = `
        <div class="empty-state">
          <h2>從網頁版 AI 派工，在這裡監控與互動</h2>
          <p>將 ChatGPT、Claude、Gemini 網頁版或 Antigravity 連上標準 MCP，就能先查詢可用模型、拆解多步驟並依難度指派模型自動執行。</p>
          <div class="mcp-pill">
            <span>https://nex11.me/ai/mcp</span>
            <button class="btn btn-sm" id="copyMcpEmpty">複製</button>
          </div>
          <div style="display:flex;gap:10px;margin-top:6px;">
            <button class="btn btn-primary" id="emptyNewPlanBtn">手動建立多步驟計畫</button>
            <button class="btn" id="emptySettingsBtn">PWA 與推播設定</button>
          </div>
        </div>`;
      $("copyMcpEmpty")?.addEventListener("click", () => copyText("https://nex11.me/ai/mcp"));
      $("emptyNewPlanBtn")?.addEventListener("click", openCreatePlanModal);
      $("emptySettingsBtn")?.addEventListener("click", openSettingsModal);
      return;
    }

    const steps = plan.steps || [];
    const step = steps.find((s) => s.id === state.selectedStepId) || steps[0];
    const pendingReqs = step ? (step.acp_requests || []).filter((r) => r.state === "pending") : [];
    const canCancel = ["queued", "running", "waiting_input"].includes(plan.status);

    pane.innerHTML = `
      <div class="detail-header">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
            <button class="btn btn-sm mobile-back" id="mobileBackBtn">← 清單</button>
            <h2>${esc(plan.title)}</h2>
            <span class="badge badge-${esc(plan.status)}">${esc(STATUS_LABELS[plan.status] || plan.status)}</span>
          </div>
          <div class="detail-cwd mono">${esc(plan.cwd)} · 進度 ${plan.completed_steps}/${plan.step_count}</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn btn-sm" id="appendStepBtn">+ 追加步驟</button>
          ${canCancel ? `<button class="btn btn-sm btn-danger" id="cancelPlanBtn">取消計畫</button>` : ""}
        </div>
      </div>

      <div class="detail-goal">${esc(plan.goal)}</div>

      <div class="steps-strip">
        ${steps
          .map(
            (s) => `
            <button class="step-chip ${step && s.id === step.id ? "selected" : ""}" data-step-id="${esc(s.id)}">
              <div class="step-chip-head">
                <span class="step-seq tabular">步驟 ${s.seq}</span>
                <span class="badge badge-${esc(s.status)}">${esc(STATUS_LABELS[s.status] || s.status)}</span>
              </div>
              <div class="step-chip-title">${esc(s.title)}</div>
              <span class="model-tag">${esc(s.model)}</span>
            </button>`
          )
          .join("")}
      </div>

      ${
        step
          ? `
        <div class="step-panel">
          <div class="step-panel-head">
            <div>
              <h3 style="margin:0 0 6px;font-size:16px;">步驟 ${step.seq}：${esc(step.title)}</h3>
              <div class="step-tags">
                <span class="model-tag">${esc(step.model)} (${esc(step.effort)})</span>
                <span class="tag">${esc(DIFFICULTY_LABELS[step.difficulty] || step.difficulty)}</span>
                <span class="tag">${step.mode === "plan" ? "唯讀規劃" : "實際執行"}</span>
                ${step.reason ? `<span class="tag">${esc(step.reason)}</span>` : ""}
              </div>
            </div>
            <div style="display:flex;gap:8px;">
              ${
                !["running", "waiting_input"].includes(step.status)
                  ? `<button class="btn btn-sm" id="retryStepBtn">重試／換模型</button>`
                  : ""
              }
            </div>
          </div>

          ${step.error ? `<div class="acp-card" style="border-color:rgba(251,113,133,0.5);background:rgba(251,113,133,0.09);"><h4 style="color:#fda4af;">執行錯誤</h4><pre>${esc(step.error)}</pre></div>` : ""}

          ${pendingReqs.map(renderAcpRequestCard).join("")}

          <details class="events-details" ${step.status === "running" ? "open" : ""}>
            <summary>執行指令與工具過程（${state.activeEvents.length} 筆事件）</summary>
            <div style="margin-top:8px;font-size:12.5px;color:var(--text-muted);white-space:pre-wrap;padding:8px;background:rgba(11,14,20,0.45);border-radius:6px;">${esc(step.instruction)}</div>
            <div class="event-list">
              ${
                state.activeEvents.length
                  ? state.activeEvents.map(renderEventSummary).join("")
                  : `<div style="color:var(--text-subtle);font-size:12px;">尚無工具或進度事件</div>`
              }
            </div>
          </details>

          <div>
            <div style="font-size:12px;font-weight:600;color:var(--text-muted);margin-bottom:6px;">即時輸出與結果</div>
            <div class="output-box" id="outputBox">${esc(step.output || (step.status === "queued" ? "等待前序步驟完成..." : "等待 Antigravity 輸出..."))}</div>
          </div>

          <form class="composer" id="followUpForm">
            <textarea class="textarea" id="followUpInput" rows="1" placeholder="${
              ["running", "waiting_input"].includes(step.status)
                ? "執行中補充指示（送出後由 ACP 接續）..."
                : "對這個步驟追問或要求修正（沿用原 Antigravity 對話）..."
            }"></textarea>
            <button type="submit" class="btn btn-primary" style="min-height:44px;">送出</button>
          </form>
        </div>`
          : ""
      }`;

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
    root.innerHTML = `
      <div class="modal-backdrop" id="modalBackdrop">
        <div class="modal-card">
          <div class="modal-head">
            <h3>${esc(title)}</h3>
            <button class="btn btn-sm" id="closeModalBtn">關閉</button>
          </div>
          <div id="modalBody">${bodyHtml}</div>
        </div>
      </div>`;
    const close = () => {
      root.innerHTML = "";
    };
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
        <div class="field">
          <label>工作專案目錄 (VPS cwd)</label>
          ${wsOptions ? `<select class="select" name="cwd">${wsOptions}</select>` : `<input class="input mono" name="cwd" required placeholder="/home/ubuntu/nex11/..." />`}
        </div>
        <div class="field">
          <label>總目標與驗收條件</label>
          <textarea class="textarea" name="goal" required placeholder="描述這個計畫要達成的目標..."></textarea>
        </div>
        <div id="stepDrafts"></div>
        <div style="display:flex;justify-content:space-between;gap:8px;margin-top:12px;">
          <button type="button" class="btn" id="addDraftStepBtn">+ 新增步驟</button>
          <button type="submit" class="btn btn-primary">建立並自動執行</button>
        </div>
      </form>`,
      (close) => {
        const drafts = $("stepDrafts");
        const addRow = () => {
          const idx = drafts.children.length + 1;
          const div = document.createElement("div");
          div.className = "step-panel";
          div.style.marginBottom = "10px";
          div.innerHTML = `
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13px;">步驟 ${idx}</strong>
              ${idx > 1 ? `<button type="button" class="btn btn-sm btn-danger remove-step">移除</button>` : ""}
            </div>
            <div class="field"><label>步驟名稱</label><input class="input s-title" required placeholder="例如：盤點現有程式碼" /></div>
            <div class="field"><label>Antigravity 模型</label><select class="select s-model">${modelOptionsHtml()}</select></div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <div class="field"><label>模式</label><select class="select s-mode"><option value="execute">實際執行</option><option value="plan">唯讀規劃</option></select></div>
              <div class="field"><label>難度</label><select class="select s-diff"><option value="simple">簡單</option><option value="moderate" selected>中等</option><option value="complex">複雜</option></select></div>
            </div>
            <div class="field" style="margin-bottom:0;"><label>執行指示</label><textarea class="textarea s-inst" required placeholder="這一步具體要做什麼..."></textarea></div>`;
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
            instruction: el.querySelector(".s-inst").value.trim(),
          }));
          try {
            const created = await api("/ai/api/plans", {
              method: "POST",
              body: JSON.stringify({
                title: form.title.value.trim(),
                cwd: form.cwd.value.trim(),
                goal: form.goal.value.trim(),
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
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <div class="field"><label>模式</label><select class="select" name="mode"><option value="execute">實際執行</option><option value="plan">唯讀規劃</option></select></div>
          <div class="field"><label>難度</label><select class="select" name="difficulty"><option value="simple">簡單</option><option value="moderate" selected>中等</option><option value="complex">複雜</option></select></div>
        </div>
        <div class="field"><label>執行指示</label><textarea class="textarea" name="instruction" required></textarea></div>
        <button type="submit" class="btn btn-primary" style="width:100%;">追加並繼續執行</button>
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
      `重試步驟 ${step.seq}：${step.title}`,
      `
      <form id="retryStepForm">
        <div class="field"><label>改派 Antigravity 模型</label><select class="select" name="model">${modelOptionsHtml(step.model)}</select></div>
        <div class="field"><label>補充修正指示（選填）</label><textarea class="textarea" name="patch" placeholder="例如：改用更嚴謹的方式處理邊界條件..."></textarea></div>
        <button type="submit" class="btn btn-primary" style="width:100%;">重新執行此步驟</button>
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
      <div class="step-panel" style="margin-bottom:12px;">
        <div style="font-size:13px;font-weight:700;">通用標準 MCP 連線網址</div>
        <div style="font-size:12.5px;color:var(--text-muted);">支援 ChatGPT、Claude、Gemini 網頁版與 Antigravity（OAuth 2.1 DCR，12 個精簡工具）。</div>
        <div class="mcp-pill" style="justify-content:space-between;">
          <span>https://nex11.me/ai/mcp</span>
          <button class="btn btn-sm" id="copyMcpModal">複製</button>
        </div>
      </div>

      <div class="step-panel" style="margin-bottom:12px;">
        <div style="font-size:13px;font-weight:700;">手機背景推播通知（VAPID Web Push）</div>
        <div style="font-size:12.5px;color:var(--text-muted);">目前狀態：<strong>${state.pushSubscribed ? "已開啟" : "未開啟"}</strong>。Antigravity 需要確認權限、提問、失敗或計畫完成時會推播通知。</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn ${state.pushSubscribed ? "btn-danger" : "btn-primary"}" id="togglePushBtn">
            ${state.pushSubscribed ? "關閉此裝置推播" : "開啟手機背景推播"}
          </button>
          <button class="btn" id="testPushBtn">發送測試通知</button>
        </div>
      </div>

      <div class="step-panel" style="margin-bottom:12px;">
        <div style="font-size:13px;font-weight:700;">安裝為手機應用程式 (PWA)</div>
        <div style="font-size:12.5px;color:var(--text-muted);">在 Android Chrome 點右上角選單 →「安裝應用程式」，即可全螢幕獨立開啟並取代原生 App。</div>
        ${canInstall ? `<button class="btn btn-primary" id="installPwaBtn">立即安裝到主畫面</button>` : ""}
      </div>

      <div style="display:flex;justify-content:space-between;gap:8px;">
        <button class="btn" id="refreshModelsBtn">重新整理 Antigravity 模型清單</button>
        <button class="btn btn-danger" id="logoutBtn">登出</button>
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
    await refreshPlans();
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
    state.pollTimer = setInterval(refreshPlans, 5000);
  }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstallPrompt = e;
  });

  document.addEventListener("DOMContentLoaded", async () => {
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

    document.querySelectorAll(".filter-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.filter = pill.dataset.filter;
        document.querySelectorAll(".filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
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
