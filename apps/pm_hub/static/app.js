/* Interactive PM Control Center (Flowchart, Workflow, Approval Queue, Tracker & Audit Log) */

const state = {
  data: null,
  activeTab: "flowchart",
  activeGraph: "project_phases",
  selectedNodeId: null,
  selectedStageId: null,
  trackerView: "table",
  zoom: 1,
  panX: 0,
  panY: 0,
  isDragging: false,
  dragStartX: 0,
  dragStartY: 0,
};

const NODE_W = 225;
const NODE_H = 84;

const STATUS_LABELS = {};
const RISK_LABELS = {};

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatPersianDate(isoStr) {
  if (!isoStr) return "-";
  try {
    const dt = new Date(isoStr);
    return new Intl.DateTimeFormat("fa-IR-u-ca-persian", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    }).format(dt);
  } catch {
    return isoStr;
  }
}

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 3200);
}

async function apiRequest(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || "خطا در ارتباط با سرور");
  }
  return data;
}

async function loadState() {
  const data = await apiRequest("/api/state");
  applyState(data);
}

function applyState(data) {
  state.data = data;
  data.workflow_stages.forEach((s) => (STATUS_LABELS[s.id] = s.label));
  data.risk_levels.forEach((r) => (RISK_LABELS[r.id] = r.label));

  populateFilterAndFormSelects();
  renderKPIs();
  renderFlowchart();
  renderWorkflow();
  renderTracker();
  renderAuditAndGovernance();
}

function renderKPIs() {
  const m = state.data.metrics;
  $("approval-badge").textContent = m.pending_approval_count;

  const cards = [
    {
      label: "کل تسک‌های ثبت‌شده",
      value: m.total_tasks,
      sub: `${m.in_progress_count} در حال اجرا • ${m.blocked_count} مسدود`,
      accent: "var(--primary)",
    },
    {
      label: "پیشرفت کل پروژه (Python)",
      value: `${m.completion_pct}%`,
      sub: `${m.done_count} از ${m.total_tasks} تسک تکمیل‌شده`,
      accent: "var(--success)",
    },
    {
      label: "در انتظار تایید کنترل‌گر",
      value: m.pending_approval_count,
      sub: "نیازمند بررسی و تصمیم شما",
      accent: "var(--warn)",
    },
    {
      label: "تسک‌های اولویت P0 (فوری)",
      value: m.p0_count,
      sub: "اولویت بحرانی مسیر اصلی",
      accent: "var(--danger)",
    },
    {
      label: "ریسک‌های بالا و بحرانی",
      value: m.high_or_critical_risks,
      sub: "نیازمند کنترل دقیق امنیتی/مالی",
      accent: "var(--purple)",
    },
  ];

  $("kpi-grid").innerHTML = cards
    .map(
      (c) => `
      <div class="kpi-card" style="border-top: 3px solid ${c.accent}">
        <span class="kpi-label">${escapeHtml(c.label)}</span>
        <span class="kpi-value">${escapeHtml(c.value)}</span>
        <span class="kpi-sub">${escapeHtml(c.sub)}</span>
      </div>
    `
    )
    .join("");
}

function populateFilterAndFormSelects() {
  const { phases, priorities, workflow_stages, risk_levels } = state.data;

  const fill = (selectEl, items, includeAllLabel, labelFn) => {
    const prev = selectEl.value;
    selectEl.innerHTML =
      (includeAllLabel ? `<option value="">${includeAllLabel}</option>` : "") +
      items.map((it) => `<option value="${it.id}">${escapeHtml(labelFn(it))}</option>`).join("");
    if (prev && [...selectEl.options].some((o) => o.value === prev)) {
      selectEl.value = prev;
    }
  };

  fill($("filter-phase"), phases, "همه فازها", (p) => `${p.code}: ${p.title}`);
  fill($("filter-priority"), priorities, "همه اولویت‌ها", (p) => p.label);
  fill($("filter-status"), workflow_stages, "همه وضعیت‌ها", (s) => s.label);
  fill($("filter-risk"), risk_levels, "همه سطوح ریسک", (r) => r.label);

  fill($("field-phase"), phases, null, (p) => `${p.code} — ${p.title}`);
  fill($("field-priority"), priorities, null, (p) => p.label);
  fill($("field-status"), workflow_stages, null, (s) => s.label);
  fill($("field-risk"), risk_levels, null, (r) => r.label);
}

/* ---------------- INTERACTIVE FLOWCHART ---------------- */

function nodeColor(kind) {
  switch (kind) {
    case "core":
      return { stroke: "#06b6d4", fill: "rgba(6, 182, 212, 0.16)" };
    case "risk":
      return { stroke: "#f59e0b", fill: "rgba(245, 158, 11, 0.16)" };
    case "critical":
      return { stroke: "#ef4444", fill: "rgba(239, 68, 68, 0.16)" };
    case "gate":
      return { stroke: "#10b981", fill: "rgba(16, 185, 129, 0.16)" };
    case "source":
      return { stroke: "#8b5cf6", fill: "rgba(139, 92, 246, 0.16)" };
    default:
      return { stroke: "#3b82f6", fill: "rgba(59, 130, 246, 0.14)" };
  }
}

function renderFlowchart() {
  const graph = state.data.flowcharts[state.activeGraph];
  $("graph-desc").textContent = graph.description;

  const svg = $("flowchart-svg");
  const nodeMap = new Map(graph.nodes.map((n) => [n.id, n]));
  const phaseMetrics = state.data.metrics.by_phase;

  const edgesSvg = graph.edges
    .map((e) => {
      const from = nodeMap.get(e.from);
      const to = nodeMap.get(e.to);
      if (!from || !to) return "";

      const x1 = from.x + NODE_W / 2;
      const y1 = from.y + NODE_H / 2;
      const x2 = to.x + NODE_W / 2;
      const y2 = to.y + NODE_H / 2;
      const mx = (x1 + x2) / 2;
      const my = (y1 + y2) / 2 - 14;

      return `
        <g class="flow-edge">
          <path d="M ${x1} ${y1} Q ${mx} ${my} ${x2} ${y2}"
                fill="none" stroke="#64748b" stroke-width="2" marker-end="url(#arrow)" opacity="0.85" />
          <rect x="${mx - 58}" y="${my - 11}" width="116" height="20" rx="6"
                fill="var(--surface)" stroke="var(--border)" stroke-width="1" />
          <text x="${mx}" y="${my + 3}" text-anchor="middle" fill="var(--muted)" font-size="10.5">
            ${escapeHtml(e.label)}
          </text>
        </g>
      `;
    })
    .join("");

  const nodesSvg = graph.nodes
    .map((n) => {
      const c = nodeColor(n.kind);
      const pm = phaseMetrics[n.phase_id];
      const pct = pm ? `${pm.completion_pct}%` : "";
      const selected = state.selectedNodeId === n.id;

      return `
        <g class="flow-node" data-node-id="${n.id}" transform="translate(${n.x}, ${n.y})" style="cursor:pointer;">
          <rect width="${NODE_W}" height="${NODE_H}" rx="12"
                fill="var(--surface)" stroke="${c.stroke}" stroke-width="${selected ? 3.5 : 2}" />
          <rect width="${NODE_W}" height="24" rx="10" fill="${c.fill}" />
          <text x="${NODE_W - 10}" y="16" text-anchor="start" fill="${c.stroke}" font-size="10.5" font-weight="700">
            ${escapeHtml(n.phase_id)} ${pct ? `• پیشرفت: ${pct}` : ""}
          </text>
          <text x="${NODE_W / 2}" y="44" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="700">
            ${escapeHtml(n.label)}
          </text>
          <text x="${NODE_W / 2}" y="66" text-anchor="middle" fill="var(--muted)" font-size="10">
            ${escapeHtml(n.subtitle)}
          </text>
        </g>
      `;
    })
    .join("");

  svg.setAttribute("viewBox", `0 0 ${graph.width} ${graph.height}`);
  svg.innerHTML = `
    <defs>
      <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b"></path>
      </marker>
    </defs>
    <g id="viewport-group" transform="translate(${state.panX}, ${state.panY}) scale(${state.zoom})">
      ${edgesSvg}
      ${nodesSvg}
    </g>
  `;

  svg.querySelectorAll(".flow-node").forEach((el) => {
    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      state.selectedNodeId = el.getAttribute("data-node-id");
      renderFlowchart();
      renderNodeInspector();
    });
  });

  if (state.selectedNodeId && nodeMap.has(state.selectedNodeId)) {
    renderNodeInspector();
  } else if (graph.nodes.length > 0) {
    state.selectedNodeId = graph.nodes[0].id;
    renderNodeInspector();
  }
}

function renderNodeInspector() {
  const graph = state.data.flowcharts[state.activeGraph];
  const node = graph.nodes.find((n) => n.id === state.selectedNodeId);
  if (!node) return;

  const phase = state.data.phases.find((p) => p.id === node.phase_id);
  const pm = state.data.metrics.by_phase[node.phase_id];
  const linkedTasks = state.data.tasks.filter((t) => t.phase_id === node.phase_id);

  $("node-inspector").innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
      <span class="pill pill-${node.risk}">ریسک: ${escapeHtml(RISK_LABELS[node.risk] || node.risk)}</span>
      <span class="pill pill-status-${pm?.computed_status || "backlog"}">${escapeHtml(node.phase_id)} • ${pm ? pm.completion_pct : 0}%</span>
    </div>
    <h3>${escapeHtml(node.label)}</h3>
    <p class="muted" style="font-size:12px;margin-top:0;">${escapeHtml(phase ? phase.objective : node.subtitle)}</p>

    <strong style="font-size:12px;">ورودی‌ها (Inputs):</strong>
    <ul class="inspector-list">${(node.inputs || []).map((i) => `<li>${escapeHtml(i)}</li>`).join("")}</ul>

    <strong style="font-size:12px;">خروجی‌ها (Outputs):</strong>
    <ul class="inspector-list">${(node.outputs || []).map((o) => `<li>${escapeHtml(o)}</li>`).join("")}</ul>

    <strong style="font-size:12px;">تسک‌های مرتبط (${linkedTasks.length}):</strong>
    <div style="margin-top:8px;">
      ${
        linkedTasks.length
          ? linkedTasks
              .map(
                (t) => `
            <button class="inspector-task-btn" data-edit-task="${t.id}">
              <span><strong>${escapeHtml(t.id)}</strong> ${escapeHtml(t.title)}</span>
              <span class="pill pill-status-${t.status}">${escapeHtml(STATUS_LABELS[t.status] || t.status)}</span>
            </button>
          `
              )
              .join("")
          : '<p class="muted">تسکی برای این فاز ثبت نشده است.</p>'
      }
    </div>
  `;

  $("node-inspector")
    .querySelectorAll("[data-edit-task]")
    .forEach((btn) =>
      btn.addEventListener("click", () => openTaskModal(btn.getAttribute("data-edit-task")))
    );
}

/* ---------------- INTERACTIVE WORKFLOW & APPROVAL QUEUE ---------------- */

function renderWorkflow() {
  const stages = state.data.workflow_stages;
  const counts = state.data.metrics.by_status;

  $("workflow-pipeline").innerHTML = stages
    .map((s) => {
      const count = counts[s.id] || 0;
      const active = state.selectedStageId === s.id ? "active" : "";
      return `
        <div class="stage-box ${active}" data-stage="${s.id}">
          <div style="font-size:12px;font-weight:700;">${escapeHtml(s.label)}</div>
          <div class="stage-count">${count}</div>
          <div class="muted" style="font-size:11px;">${escapeHtml(s.description)}</div>
        </div>
      `;
    })
    .join("");

  $("workflow-pipeline")
    .querySelectorAll(".stage-box")
    .forEach((el) => {
      el.addEventListener("click", () => {
        const sid = el.getAttribute("data-stage");
        state.selectedStageId = state.selectedStageId === sid ? null : sid;
        renderWorkflow();
      });
    });

  // Approval Queue
  const pending = state.data.tasks.filter((t) => t.status === "pending_approval");
  $("approval-queue-count").textContent = `${pending.length} مورد`;
  $("approval-queue-list").innerHTML = pending.length
    ? pending
        .map(
          (t) => `
      <div class="task-card">
        <div class="task-card-top">
          <div>
            <span class="pill pill-${t.priority.toLowerCase()}">${escapeHtml(t.priority)}</span>
            <span class="pill pill-${t.risk_level}">ریسک: ${escapeHtml(RISK_LABELS[t.risk_level])}</span>
            <span class="muted" style="font-size:11px;">${escapeHtml(t.phase_id)} • ${escapeHtml(t.id)}</span>
          </div>
          <button class="btn btn-sm btn-ghost" data-edit-task="${t.id}">ویرایش</button>
        </div>
        <div class="task-card-title" data-edit-task="${t.id}">${escapeHtml(t.title)}</div>
        <div class="muted" style="font-size:12px;">${escapeHtml(t.description)}</div>
        ${
          t.acceptance_criteria
            ? `<div style="font-size:11.5px;margin-top:6px;"><strong>معیار پذیرش:</strong> ${escapeHtml(t.acceptance_criteria)}</div>`
            : ""
        }
        <div class="approval-actions">
          <input type="text" class="input" id="note-${t.id}" placeholder="یادداشت یا شرط کنترل‌گر (اختیاری)..." value="${escapeHtml(t.controller_notes || "")}" />
          <div class="approval-btns">
            <button class="btn btn-sm btn-success" data-approve="${t.id}">تایید کنترل‌گر (Approve)</button>
            <button class="btn btn-sm btn-warn" data-reject="${t.id}">نیاز به اصلاح (بازگشت به طراحی)</button>
          </div>
        </div>
      </div>
    `
        )
        .join("")
    : '<p class="muted">در حال حاضر هیچ تسکی در صف انتظار تایید نیست.</p>';

  // Stage filtered tasks
  const filtered = state.selectedStageId
    ? state.data.tasks.filter((t) => t.status === state.selectedStageId)
    : state.data.tasks;

  $("stage-tasks-title").textContent = state.selectedStageId
    ? `تسک‌های مرحله: ${STATUS_LABELS[state.selectedStageId]}`
    : "همه تسک‌های چرخه کار";
  $("stage-tasks-count").textContent = `${filtered.length} تسک`;

  $("stage-tasks-list").innerHTML = filtered.length
    ? filtered
        .map(
          (t) => `
      <div class="task-card">
        <div class="task-card-top">
          <div>
            <strong>${escapeHtml(t.id)}</strong>
            <span class="pill pill-${t.priority.toLowerCase()}">${escapeHtml(t.priority)}</span>
            <span class="pill pill-status-${t.status}">${escapeHtml(STATUS_LABELS[t.status])}</span>
          </div>
          <button class="btn btn-sm btn-secondary" data-edit-task="${t.id}">جزئیات</button>
        </div>
        <div class="task-card-title" data-edit-task="${t.id}">${escapeHtml(t.title)}</div>
        <div class="muted" style="font-size:11.5px;">فاز: ${escapeHtml(t.phase_id)} • ماژول: ${escapeHtml(t.module)}</div>
      </div>
    `
        )
        .join("")
    : '<p class="muted">تسکی در این مرحله وجود ندارد.</p>';

  // Wire approval actions & edit buttons
  document.querySelectorAll("#tab-workflow [data-approve]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-approve");
      const note = $(`note-${id}`)?.value || "";
      try {
        const res = await apiRequest(`/api/tasks/${id}/decision`, {
          method: "POST",
          body: JSON.stringify({ decision: "approve", note }),
        });
        applyState(res.state);
        showToast(`تسک ${id} توسط کنترل‌گر تایید شد.`);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll("#tab-workflow [data-reject]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-reject");
      const note = $(`note-${id}`)?.value || "";
      try {
        const res = await apiRequest(`/api/tasks/${id}/decision`, {
          method: "POST",
          body: JSON.stringify({ decision: "request_changes", note }),
        });
        applyState(res.state);
        showToast(`تسک ${id} جهت اصلاح به مرحله طراحی برگشت داده شد.`);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll("#tab-workflow [data-edit-task]").forEach((el) => {
    el.addEventListener("click", () => openTaskModal(el.getAttribute("data-edit-task")));
  });
}

/* ---------------- PRIORITIZED TRACKER (TABLE + KANBAN) ---------------- */

function getFilteredTasks() {
  const q = $("filter-search").value.trim().toLowerCase();
  const phase = $("filter-phase").value;
  const priority = $("filter-priority").value;
  const status = $("filter-status").value;
  const risk = $("filter-risk").value;

  const pRank = { P0: 0, P1: 1, P2: 2, P3: 3 };

  return state.data.tasks
    .filter((t) => {
      if (phase && t.phase_id !== phase) return false;
      if (priority && t.priority !== priority) return false;
      if (status && t.status !== status) return false;
      if (risk && t.risk_level !== risk) return false;
      if (q) {
        const hay = `${t.id} ${t.title} ${t.description} ${t.module} ${t.controller_notes}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    })
    .sort((a, b) => (pRank[a.priority] - pRank[b.priority]) || a.phase_id.localeCompare(b.phase_id) || a.id.localeCompare(b.id));
}

function renderTracker() {
  const tasks = getFilteredTasks();
  const stages = state.data.workflow_stages;
  const priorities = state.data.priorities;

  $("tracker-tbody").innerHTML = tasks.length
    ? tasks
        .map(
          (t) => `
      <tr>
        <td><strong>${escapeHtml(t.id)}</strong></td>
        <td>${escapeHtml(t.phase_id)}</td>
        <td>
          <div class="task-card-title" data-edit-task="${t.id}" style="margin:0;">${escapeHtml(t.title)}</div>
          <div class="muted" style="font-size:11.5px;">${escapeHtml(t.module)}</div>
        </td>
        <td>
          <select class="inline-select" data-quick-priority="${t.id}">
            ${priorities
              .map((p) => `<option value="${p.id}" ${p.id === t.priority ? "selected" : ""}>${p.id}</option>`)
              .join("")}
          </select>
        </td>
        <td>
          <select class="inline-select" data-quick-status="${t.id}">
            ${stages
              .map((s) => `<option value="${s.id}" ${s.id === t.status ? "selected" : ""}>${escapeHtml(s.label)}</option>`)
              .join("")}
          </select>
        </td>
        <td><span class="pill pill-${t.risk_level}">${escapeHtml(RISK_LABELS[t.risk_level])}</span></td>
        <td dir="ltr" style="text-align:right;font-size:12px;">${escapeHtml(t.dependencies.join(", ") || "-")}</td>
        <td><button class="btn btn-sm btn-secondary" data-edit-task="${t.id}">ویرایش</button></td>
      </tr>
    `
        )
        .join("")
    : '<tr><td colspan="8" class="muted" style="text-align:center;padding:24px;">موردی با فیلتر فعلی یافت نشد.</td></tr>';

  // Kanban View
  $("tracker-kanban-view").innerHTML = stages
    .map((s) => {
      const colTasks = tasks.filter((t) => t.status === s.id);
      return `
        <div class="kanban-col">
          <div class="kanban-col-header">
            <span>${escapeHtml(s.label)}</span>
            <span class="pill pill-status-${s.id}">${colTasks.length}</span>
          </div>
          <div class="stack-list">
            ${
              colTasks.length
                ? colTasks
                    .map(
                      (t) => `
                  <div class="task-card">
                    <div class="task-card-top">
                      <span class="pill pill-${t.priority.toLowerCase()}">${escapeHtml(t.priority)}</span>
                      <span class="muted" style="font-size:11px;">${escapeHtml(t.id)} • ${escapeHtml(t.phase_id)}</span>
                    </div>
                    <div class="task-card-title" data-edit-task="${t.id}">${escapeHtml(t.title)}</div>
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
                      <span class="pill pill-${t.risk_level}">${escapeHtml(RISK_LABELS[t.risk_level])}</span>
                      <button class="btn btn-sm btn-ghost" data-edit-task="${t.id}">جزئیات</button>
                    </div>
                  </div>
                `
                    )
                    .join("")
                : '<div class="muted" style="font-size:12px;text-align:center;padding:10px 0;">خالی</div>'
            }
          </div>
        </div>
      `;
    })
    .join("");

  // Toggle table vs kanban
  $("tracker-table-view").classList.toggle("hidden", state.trackerView !== "table");
  $("tracker-kanban-view").classList.toggle("hidden", state.trackerView !== "kanban");

  // Bind quick updates
  document.querySelectorAll("[data-quick-status]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const id = sel.getAttribute("data-quick-status");
      try {
        const res = await apiRequest(`/api/tasks/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: sel.value }),
        });
        applyState(res.state);
        showToast(`وضعیت ${id} به‌روزرسانی شد.`);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll("[data-quick-priority]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const id = sel.getAttribute("data-quick-priority");
      try {
        const res = await apiRequest(`/api/tasks/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ priority: sel.value }),
        });
        applyState(res.state);
        showToast(`اولویت ${id} به ${sel.value} تغییر کرد.`);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll("#tab-tracker [data-edit-task]").forEach((el) => {
    el.addEventListener("click", () => openTaskModal(el.getAttribute("data-edit-task")));
  });
}

/* ---------------- AUDIT LOG & GOVERNANCE ---------------- */

function renderAuditAndGovernance() {
  const logs = state.data.audit_log;
  $("audit-log-list").innerHTML = logs
    .map(
      (l) => `
      <div class="audit-item">
        <div class="audit-meta">
          <span><strong>${escapeHtml(l.actor)}</strong> ${l.task_id ? `• ${escapeHtml(l.task_id)}` : ""}</span>
          <span title="${escapeHtml(l.timestamp)}">${escapeHtml(formatPersianDate(l.timestamp))}</span>
        </div>
        <div>${escapeHtml(l.summary)}</div>
      </div>
    `
    )
    .join("");

  $("governance-rules-list").innerHTML = state.data.governance_rules
    .map(
      (r) => `
      <div class="rule-item">
        <strong>${escapeHtml(r.id)} — ${escapeHtml(r.title)}</strong>
        <div class="muted" style="font-size:12px;">${escapeHtml(r.summary)}</div>
      </div>
    `
    )
    .join("");

  $("sources-list").innerHTML = state.data.project.sources
    .map(
      (s) => `
      <div class="rule-item">
        <strong>${escapeHtml(s.name)}</strong>
        <div style="font-size:12px;direction:ltr;text-align:right;">
          <a href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.url)}</a>
        </div>
      </div>
    `
    )
    .join("");
}

/* ---------------- MODAL CRUD ---------------- */

function openTaskModal(taskId = null) {
  const isEdit = Boolean(taskId);
  const task = isEdit ? state.data.tasks.find((t) => t.id === taskId) : null;

  $("modal-title").textContent = isEdit ? `ویرایش تسک ${task.id}` : "ایجاد تسک جدید";
  $("field-id").value = isEdit ? task.id : "";
  $("field-title").value = isEdit ? task.title : "";
  $("field-phase").value = isEdit ? task.phase_id : "P1";
  $("field-module").value = isEdit ? task.module : "";
  $("field-priority").value = isEdit ? task.priority : "P1";
  $("field-status").value = isEdit ? task.status : "backlog";
  $("field-risk").value = isEdit ? task.risk_level : "medium";
  $("field-deps").value = isEdit ? task.dependencies.join(", ") : "";
  $("field-description").value = isEdit ? task.description : "";
  $("field-acceptance").value = isEdit ? task.acceptance_criteria : "";
  $("field-notes").value = isEdit ? task.controller_notes : "";

  $("btn-delete-task").classList.toggle("hidden", !isEdit);
  $("task-modal").classList.remove("hidden");
}

function closeTaskModal() {
  $("task-modal").classList.add("hidden");
}

/* ---------------- EVENT BINDING ---------------- */

function setupEvents() {
  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeTab = btn.getAttribute("data-tab");
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `tab-${state.activeTab}`);
      });
    });
  });

  // Graph switcher
  document.querySelectorAll("#graph-switcher .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeGraph = btn.getAttribute("data-graph");
      state.selectedNodeId = null;
      state.zoom = 1;
      state.panX = 0;
      state.panY = 0;
      document
        .querySelectorAll("#graph-switcher .seg-btn")
        .forEach((b) => b.classList.toggle("active", b === btn));
      renderFlowchart();
    });
  });

  // Zoom & Pan
  $("btn-zoom-in").addEventListener("click", () => {
    state.zoom = Math.min(2.2, +(state.zoom + 0.15).toFixed(2));
    renderFlowchart();
  });
  $("btn-zoom-out").addEventListener("click", () => {
    state.zoom = Math.max(0.55, +(state.zoom - 0.15).toFixed(2));
    renderFlowchart();
  });
  $("btn-zoom-reset").addEventListener("click", () => {
    state.zoom = 1;
    state.panX = 0;
    state.panY = 0;
    renderFlowchart();
  });

  const wrap = $("canvas-wrapper");
  wrap.addEventListener("wheel", (e) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.08 : -0.08;
    state.zoom = Math.min(2.2, Math.max(0.55, +(state.zoom + delta).toFixed(2)));
    renderFlowchart();
  });
  wrap.addEventListener("mousedown", (e) => {
    if (e.target.closest(".flow-node")) return;
    state.isDragging = true;
    state.dragStartX = e.clientX - state.panX;
    state.dragStartY = e.clientY - state.panY;
  });
  window.addEventListener("mousemove", (e) => {
    if (!state.isDragging) return;
    state.panX = e.clientX - state.dragStartX;
    state.panY = e.clientY - state.dragStartY;
    const vg = document.getElementById("viewport-group");
    if (vg) vg.setAttribute("transform", `translate(${state.panX}, ${state.panY}) scale(${state.zoom})`);
  });
  window.addEventListener("mouseup", () => {
    state.isDragging = false;
  });

  // Workflow stage clear
  $("btn-clear-stage").addEventListener("click", () => {
    state.selectedStageId = null;
    renderWorkflow();
  });

  // Tracker filters & view switch
  ["filter-search", "filter-phase", "filter-priority", "filter-status", "filter-risk"].forEach((id) => {
    $(id).addEventListener("input", renderTracker);
    $(id).addEventListener("change", renderTracker);
  });

  document.querySelectorAll("#tracker-view-switch .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.trackerView = btn.getAttribute("data-view");
      document
        .querySelectorAll("#tracker-view-switch .seg-btn")
        .forEach((b) => b.classList.toggle("active", b === btn));
      renderTracker();
    });
  });

  // Topbar actions
  $("btn-new-task").addEventListener("click", () => openTaskModal(null));
  $("btn-refresh").addEventListener("click", async () => {
    await loadState();
    showToast("داده‌ها از سرور Python به‌روزرسانی شد.");
  });
  $("btn-export-md").addEventListener("click", async () => {
    const res = await fetch("/api/report.md");
    const md = await res.text();
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "investment-antigravity-status-report.md";
    a.click();
    showToast("فایل گزارش Markdown دانلود شد.");
  });
  $("btn-theme").addEventListener("click", () => {
    const html = document.documentElement;
    html.setAttribute("data-theme", html.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });

  // Modal controls
  $("btn-close-modal").addEventListener("click", closeTaskModal);
  $("btn-cancel-modal").addEventListener("click", closeTaskModal);
  $("task-modal").addEventListener("click", (e) => {
    if (e.target === $("task-modal")) closeTaskModal();
  });

  $("task-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("field-id").value;
    const payload = {
      title: $("field-title").value,
      phase_id: $("field-phase").value,
      module: $("field-module").value,
      priority: $("field-priority").value,
      status: $("field-status").value,
      risk_level: $("field-risk").value,
      dependencies: $("field-deps").value,
      description: $("field-description").value,
      acceptance_criteria: $("field-acceptance").value,
      controller_notes: $("field-notes").value,
    };

    try {
      const res = id
        ? await apiRequest(`/api/tasks/${id}`, { method: "PATCH", body: JSON.stringify(payload) })
        : await apiRequest("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
      applyState(res.state);
      closeTaskModal();
      showToast(id ? `تسک ${id} ذخیره شد.` : `تسک جدید ${res.task.id} ایجاد شد.`);
    } catch (err) {
      showToast(err.message);
    }
  });

  $("btn-delete-task").addEventListener("click", async () => {
    const id = $("field-id").value;
    if (!id) return;
    if (!confirm(`آیا از حذف تسک ${id} مطمئن هستید؟`)) return;
    try {
      const res = await apiRequest(`/api/tasks/${id}`, { method: "DELETE" });
      applyState(res.state);
      closeTaskModal();
      showToast(`تسک ${id} حذف شد.`);
    } catch (err) {
      showToast(err.message);
    }
  });
}

setupEvents();
loadState().catch((err) => showToast(`خطا در بارگذاری اولیه: ${err.message}`));
