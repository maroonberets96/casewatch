/* ==========================================================================
   CaseWatch — Frontend Controller
   XSS-safe rendering, Property & Contractor autocomplete, Awaab's Law
   countdowns, Repeat Property pattern alerts, and Statutory Letter preview.
   ========================================================================== */

const state = {
  recordTypes: [],
  hazardCategories: [],
  complaintCategories: [],
  severities: [],
  stages: [],
  vulnerabilities: [],
  outcomes: [],
  properties: [],
  contractors: [],
  cases: [],
  summary: {},
  today: "",
  activeView: "cases",
  statusTab: "open",
  search: "",
  filterType: "",
  filterScheme: "",
  selectedCaseId: null,
  themePref: "system",
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtDateUK(iso) {
  if (!iso) return "—";
  const m = String(iso).slice(0, 10).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return esc(iso);
  return `${m[3]}/${m[2]}/${m[1]}`;
}

function slaClass(status) {
  return "sla-" + String(status || "On Track").replace(/\s+/g, "-");
}

function showToast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.style.background = isError ? "#ff453a" : "#0071e3";
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 3200);
}

/* ---------- Theme Management ---------- */
const systemDarkQuery = window.matchMedia("(prefers-color-scheme: dark)");

function resolveEffectiveTheme(pref) {
  if (pref === "light" || pref === "dark") return pref;
  return systemDarkQuery.matches ? "dark" : "light";
}

function applyTheme(pref, persist = false) {
  state.themePref = pref || "system";
  const effective = resolveEffectiveTheme(state.themePref);
  document.documentElement.setAttribute("data-theme", effective);

  const logo = $("#brand-logo");
  if (logo) {
    logo.src = effective === "light" ? "logo-dark.png" : "logo.png";
  }

  $$(".theme-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.themePref === state.themePref);
  });

  if (persist && window.pywebview?.api?.save_settings) {
    window.pywebview.api.save_settings({ theme: state.themePref });
  }
}

systemDarkQuery.addEventListener("change", () => {
  if (state.themePref === "system") applyTheme("system", false);
});

/* ---------- Populate Select & Autocomplete Controls ---------- */
function fillSelect(el, items, placeholder = null) {
  if (!el) return;
  const html = [];
  if (placeholder !== null) {
    html.push(`<option value="">${esc(placeholder)}</option>`);
  }
  for (const item of items) {
    html.push(`<option value="${esc(item)}">${esc(item)}</option>`);
  }
  el.innerHTML = html.join("");
}

function categoriesForType(recType) {
  return recType === "Awaab's Law / Hazard"
    ? state.hazardCategories
    : state.complaintCategories;
}

function populateAutocompletes() {
  const fullList = $("#datalist-properties-full");
  const keyList = $("#datalist-prop-keys");
  const conList = $("#datalist-contractors");

  if (fullList) {
    fullList.innerHTML = state.properties
      .map((p) => `<option value="${esc(p.prop_key)} | ${esc(p.address)} (${esc(p.postcode)})"></option>`)
      .join("");
  }
  if (keyList) {
    keyList.innerHTML = state.properties
      .map((p) => `<option value="${esc(p.prop_key)}">${esc(p.address)} (${esc(p.postcode)})</option>`)
      .join("");
  }
  if (conList) {
    conList.innerHTML = state.contractors
      .map((c) => `<option value="${esc(c.company)}">${esc(c.contact || "")}</option>`)
      .join("");
  }

  const schemes = Array.from(new Set(state.properties.map((p) => p.scheme).filter(Boolean))).sort();
  fillSelect($("#filter-scheme"), schemes, "All Schemes / Blocks");
  fillSelect($("#filter-type"), state.recordTypes, "All Record Types");
}

function syncNewCaseTypeFields() {
  const recType = $("#n-record-type").value;
  fillSelect($("#n-category"), categoriesForType(recType));
  if (recType === "Awaab's Law / Hazard") {
    $("#n-severity").value = "Significant (Awaab's Law 10 WD)";
  } else {
    $("#n-severity").value = "Stage 1 Complaint (10 WD)";
  }
}

/* ---------- Filtering ---------- */
function getFilteredCases() {
  const q = state.search.trim().toLowerCase();
  return state.cases.filter((c) => {
    const isClosed = c.stage === "Closed / Resolved";
    if (state.statusTab === "open" && isClosed) return false;
    if (state.statusTab === "closed" && !isClosed) return false;
    if (state.statusTab === "urgent" && (isClosed || !["Overdue", "Due Soon"].includes(c.sla_status))) {
      return false;
    }
    if (state.statusTab === "hazards" && c.record_type !== "Awaab's Law / Hazard") return false;
    if (state.statusTab === "complaints" && c.record_type === "Awaab's Law / Hazard") return false;
    if (state.statusTab === "repeats" && !c.is_repeat_property) return false;

    if (state.filterType && c.record_type !== state.filterType) return false;
    if (state.filterScheme && c.scheme_name !== state.filterScheme) return false;

    if (q) {
      const hay = [
        c.case_id,
        c.prop_key,
        c.property_address,
        c.postcode,
        c.scheme_name,
        c.tenant_name,
        c.summary,
        c.category,
        c.contractor,
        c.assigned_officer,
        c.pyramid_ref,
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

/* ---------- Render Functions ---------- */
function renderSidebarSummary() {
  const s = state.summary || {};
  $("#nav-badge-open").textContent = s.open ?? 0;
  $("#nav-badge-awaab").textContent = s.hazards_open ?? 0;
  $("#nav-badge-repeats").textContent = s.repeat_property_count ?? 0;

  const pct = s.sla_compliance_pct ?? 100;
  const pctEl = $("#sidebar-sla-pct");
  pctEl.textContent = `${pct}%`;
  pctEl.style.color = pct >= 90 ? "var(--green)" : pct >= 75 ? "var(--amber)" : "var(--red)";

  const overdue = s.overdue ?? 0;
  const dueSoon = s.due_soon ?? 0;
  $("#sidebar-sla-sub").textContent =
    overdue > 0
      ? `${overdue} overdue statutory deadline${overdue === 1 ? "" : "s"}`
      : dueSoon > 0
      ? `${dueSoon} case${dueSoon === 1 ? "" : "s"} due within 2 WD`
      : "All statutory deadlines on track";
}

function renderKPIStrip(targetId = "#kpi-strip") {
  const s = state.summary || {};
  const el = $(targetId);
  if (!el) return;
  el.innerHTML = `
    <div class="kpi-card">
      <div class="kpi-label">Open Active Cases</div>
      <div class="kpi-value" style="color:var(--blue)">${s.open ?? 0}</div>
      <div class="kpi-sub">${s.total ?? 0} total logged</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Awaab's Law Hazards</div>
      <div class="kpi-value">${s.hazards_open ?? 0}</div>
      <div class="kpi-sub">Open damp, mould &amp; HHSRS</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Formal Complaints</div>
      <div class="kpi-value">${s.complaints_open ?? 0}</div>
      <div class="kpi-sub">Stage 1 &amp; Stage 2 open</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Overdue Deadlines</div>
      <div class="kpi-value" style="color:${(s.overdue || 0) > 0 ? "var(--red)" : "var(--green)"}">${s.overdue ?? 0}</div>
      <div class="kpi-sub">${s.due_soon ?? 0} due within 2 WD</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Repeat Properties</div>
      <div class="kpi-value" style="color:${(s.repeat_property_count || 0) > 0 ? "var(--amber)" : "var(--text-primary)"}">${s.repeat_property_count ?? 0}</div>
      <div class="kpi-sub">2+ cases at same unit</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Statutory SLA Rate</div>
      <div class="kpi-value" style="color:var(--green)">${s.sla_compliance_pct ?? 100}%</div>
      <div class="kpi-sub">${s.vulnerable_open ?? 0} vulnerable households</div>
    </div>
  `;
}

function renderCasesTable() {
  const rows = getFilteredCases();
  const tbody = $("#cases-tbody");
  const empty = $("#empty-state");

  if (!rows.length) {
    tbody.innerHTML = "";
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  tbody.innerHTML = rows
    .map((c) => {
      const repeatBadge = c.is_repeat_property
        ? `<span class="repeat-tag" title="Repeat property (${c.property_case_count} cases logged)">REPEAT ×${c.property_case_count}</span>`
        : "";
      const vulnBadge =
        c.vulnerability && c.vulnerability !== "None Known"
          ? `<span class="vuln-tag">${esc(c.vulnerability)}</span>`
          : "";
      return `
        <tr data-id="${esc(c.case_id)}">
          <td>
            <div class="row-id">${esc(c.case_id)}</div>
            <div style="font-size:11px;color:var(--text-tertiary)">${
              c.record_type === "Awaab's Law / Hazard" ? "Awaab's Law" : esc(c.record_type)
            }</div>
          </td>
          <td>
            <div>
              <span class="prop-key-pill">${esc(c.prop_key || "—")}</span>
              ${repeatBadge}
            </div>
            <div style="font-size:11.5px;color:var(--text-secondary);margin-top:3px">${esc(c.property_address || "—")}</div>
          </td>
          <td>
            <div style="font-weight:600">${esc(c.summary)}</div>
            <div style="font-size:11.5px;color:var(--text-secondary);margin-top:2px">
              ${esc(c.category)} ${c.contractor ? " • " + esc(c.contractor) : ""}
              ${vulnBadge}
            </div>
          </td>
          <td>
            <div style="font-weight:500;font-size:12.5px">${esc(c.stage)}</div>
            <div style="font-size:11px;color:var(--text-tertiary)">${esc(c.assigned_officer || "Unassigned")}</div>
          </td>
          <td>
            <div style="font-weight:600;font-size:12px">${esc(c.next_milestone)}</div>
            <div style="font-size:11.5px;color:var(--text-secondary)">Target: ${esc(c.next_due_uk)}</div>
          </td>
          <td>
            <span class="sla-pill ${slaClass(c.sla_status)}">${esc(c.badge_text)}</span>
          </td>
          <td style="font-size:12px;color:var(--text-secondary)">${fmtDateUK(c.reported_date)}</td>
        </tr>
      `;
    })
    .join("");
}

function renderAwaabView() {
  const grid = $("#awaab-cards-grid");
  const hazards = state.cases.filter((c) => c.record_type === "Awaab's Law / Hazard");
  if (!hazards.length) {
    grid.innerHTML = `<div class="empty-state"><div class="empty-title">No Awaab's Law hazard cases logged</div></div>`;
    return;
  }
  grid.innerHTML = hazards
    .map((c) => {
      const stepsHtml = (c.milestones || [])
        .map(
          (m) => `
          <div class="awaab-step">
            <span>${esc(m.name)}</span>
            <span>
              <strong>Due ${esc(m.due_date)}</strong>
              ${m.completed_date ? ` • Done ${esc(m.completed_date)}` : ` (${esc(m.status)})`}
            </span>
          </div>`
        )
        .join("");

      return `
        <div class="awaab-card" data-id="${esc(c.case_id)}">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
            <div>
              <span class="row-id">${esc(c.case_id)}</span>
              <span class="prop-key-pill" style="margin-left:6px">${esc(c.prop_key || "—")}</span>
            </div>
            <span class="sla-pill ${slaClass(c.sla_status)}">${esc(c.badge_text)}</span>
          </div>
          <div style="font-weight:600;margin-bottom:3px">${esc(c.summary)}</div>
          <div style="font-size:12px;color:var(--text-secondary)">
            ${esc(c.property_address)} (${esc(c.postcode)}) • ${esc(c.severity)}
          </div>
          <div class="awaab-steps">${stepsHtml}</div>
        </div>
      `;
    })
    .join("");
}

function renderRepeatsView() {
  const s = state.summary || {};
  const listEl = $("#repeat-properties-list");
  const repeats = s.repeat_properties || [];

  if (!repeats.length) {
    listEl.innerHTML = `<div class="empty-state"><div class="empty-title">No repeat properties currently flagged</div></div>`;
  } else {
    listEl.innerHTML = repeats
      .map(
        (rp) => `
        <div class="repeat-prop-item" data-prop-key="${esc(rp.prop_key)}">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <div>
              <span class="prop-key-pill">${esc(rp.prop_key)}</span>
              <strong style="margin-left:8px">${esc(rp.property_address)}, ${esc(rp.postcode)}</strong>
            </div>
            <span class="repeat-tag">${rp.total_cases} Cases (${rp.open_cases} Open)</span>
          </div>
          <div style="font-size:12px;color:var(--text-secondary);margin-top:6px">
            Scheme: <strong>${esc(rp.scheme_name)}</strong> •
            Hazards: ${rp.hazard_cases} • Complaints: ${rp.complaint_cases} •
            Cases: ${esc(rp.case_ids.join(", "))}
          </div>
          <div style="font-size:11.5px;color:var(--text-tertiary);margin-top:3px">
            Click to view all cases for ${esc(rp.prop_key)}
          </div>
        </div>
      `
      )
      .join("");
  }

  renderBarChart(
    "#scheme-cluster-bars",
    Object.fromEntries((s.scheme_clusters || []).map((sc) => [`${sc.scheme_name} (${sc.unique_units} units)`, sc.total_cases]))
  );
}

function renderBarChart(selector, dictData) {
  const el = $(selector);
  if (!el) return;
  const entries = Object.entries(dictData || {});
  if (!entries.length) {
    el.innerHTML = `<div style="color:var(--text-tertiary);font-size:12px">No data yet</div>`;
    return;
  }
  const maxVal = Math.max(...entries.map(([, v]) => v), 1);
  el.innerHTML = entries
    .map(([label, val]) => {
      const pct = Math.round((val / maxVal) * 100);
      return `
        <div class="bar-row">
          <div class="bar-meta">
            <span>${esc(label)}</span>
            <strong>${val}</strong>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${pct}%"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderAnalyticsView() {
  renderKPIStrip("#analytics-kpis");
  const s = state.summary || {};
  renderBarChart("#chart-category", s.by_category || {});
  renderBarChart("#chart-stage", s.by_stage || {});
}

function renderAll() {
  renderSidebarSummary();
  renderKPIStrip("#kpi-strip");
  renderCasesTable();
  renderAwaabView();
  renderRepeatsView();
  renderAnalyticsView();
}

/* ---------- Detail Drawer ---------- */
function openDrawer(caseId) {
  const c = state.cases.find((x) => x.case_id === caseId);
  if (!c) return;
  state.selectedCaseId = caseId;

  $("#d-id").textContent = c.case_id;
  const badge = $("#d-sla-badge");
  badge.textContent = `${c.sla_status} • ${c.badge_text}`;
  badge.className = `sla-pill ${slaClass(c.sla_status)}`;

  const repBanner = $("#d-repeat-banner");
  if (c.is_repeat_property) {
    repBanner.textContent = `⚠ Repeat Property Alert: ${c.prop_key} (${c.property_address}) has ${c.property_case_count} logged cases in CaseWatch. Check root cause for recurring damp/mould or disrepair.`;
    repBanner.classList.remove("hidden");
  } else {
    repBanner.classList.add("hidden");
  }

  $("#d-milestones").innerHTML = (c.milestones || [])
    .map(
      (m) => `
      <div class="milestone-chip">
        <div style="font-weight:600">${esc(m.name)}</div>
        <div style="color:var(--text-secondary);margin-top:2px">Target: <strong>${esc(m.due_date)}</strong></div>
        <div style="color:var(--text-tertiary);margin-top:2px">
          ${m.completed_date ? `Completed: ${esc(m.completed_date)}` : `Status: ${esc(m.status)}`}
        </div>
      </div>`
    )
    .join("");

  fillSelect($("#d-record-type"), state.recordTypes);
  $("#d-record-type").value = c.record_type;

  const cats = categoriesForType(c.record_type);
  if (c.category && !cats.includes(c.category)) cats.push(c.category);
  fillSelect($("#d-category"), cats);
  $("#d-category").value = c.category;

  fillSelect($("#d-stage"), state.stages);
  $("#d-stage").value = c.stage;

  fillSelect($("#d-severity"), state.severities);
  $("#d-severity").value = c.severity;

  fillSelect($("#d-vulnerability"), state.vulnerabilities);
  $("#d-vulnerability").value = c.vulnerability || "None Known";

  fillSelect($("#d-outcome"), state.outcomes);
  $("#d-outcome").value = c.outcome || "";

  $("#d-prop-key").value = c.prop_key || "";
  $("#d-property-address").value = c.property_address || "";
  $("#d-tenant-name").value = c.tenant_name || "";
  $("#d-tenant-contact").value = c.tenant_contact || "";
  $("#d-summary").value = c.summary || "";
  $("#d-reported-date").value = (c.reported_date || "").slice(0, 10);
  $("#d-acknowledged-date").value = (c.acknowledged_date || "").slice(0, 10);
  $("#d-investigation-date").value = (c.investigation_date || "").slice(0, 10);
  $("#d-written-summary-date").value = (c.written_summary_date || "").slice(0, 10);
  $("#d-works-start-date").value = (c.works_start_date || "").slice(0, 10);
  $("#d-works-complete-date").value = (c.works_complete_date || "").slice(0, 10);
  $("#d-followup-date").value = (c.followup_date || "").slice(0, 10);
  $("#d-extension-days").value = c.extension_days || "0";
  $("#d-assigned-officer").value = c.assigned_officer || "";
  $("#d-contractor").value = c.contractor || "";
  $("#d-pyramid-ref").value = c.pyramid_ref || "";
  $("#d-description").value = c.description || "";
  $("#d-root-cause").value = c.root_cause || "";
  $("#d-findings-actions").value = c.findings_and_actions || "";
  $("#d-remedy-learning").value = c.tenant_remedy_learning || "";

  const actList = $("#d-activity-list");
  const logs = (c.activity || []).slice().reverse();
  actList.innerHTML = logs
    .map((entry) => `<li><span class="act-time">${esc(entry.ts)}</span>${esc(entry.note)}</li>`)
    .join("");

  $("#detail-drawer").classList.remove("hidden");
}

function closeDrawer() {
  state.selectedCaseId = null;
  $("#detail-drawer").classList.add("hidden");
}

/* ---------- Event Listeners & Init ---------- */
function bindEvents() {
  // Navigation
  $$(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(".nav-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const view = btn.dataset.view;
      state.activeView = view;

      $$(".view-section").forEach((s) => s.classList.add("hidden"));
      $(`#view-${view}`).classList.remove("hidden");

      const titles = {
        cases: ["Active Case Register", "Awaab's Law hazards (24h / 10 WD / 3 WD / 5 WD) and Housing Ombudsman Stage 1 & 2 complaints"],
        awaab: ["Awaab's Law Watch", "Live statutory countdowns across all damp, mould & emergency hazard cases"],
        repeats: ["Repeat Property Alerts", "Automatic cross-property & scheme cluster detection across your property portfolio"],
        analytics: ["Board & TSM Analytics", "Statutory SLA compliance, hazard breakdown, and Ombudsman complaint metrics"],
      };
      $("#view-title").textContent = titles[view][0];
      $("#view-subtitle").textContent = titles[view][1];
      $("#cases-controls").style.display = view === "cases" ? "flex" : "none";
    });
  });

  // Theme buttons
  $$(".theme-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themePref, true));
  });

  // Segmented tabs
  $$("#status-tabs .seg-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      $$("#status-tabs .seg-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.statusTab = tab.dataset.tab;
      renderCasesTable();
    });
  });

  // Search & filters
  $("#search-input").addEventListener("input", (e) => {
    state.search = e.target.value;
    renderCasesTable();
  });
  $("#filter-type").addEventListener("change", (e) => {
    state.filterType = e.target.value;
    renderCasesTable();
  });
  $("#filter-scheme").addEventListener("change", (e) => {
    state.filterScheme = e.target.value;
    renderCasesTable();
  });

  // Click case row or Awaab card
  $("#cases-tbody").addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-id]");
    if (tr) openDrawer(tr.dataset.id);
  });
  $("#awaab-cards-grid").addEventListener("click", (e) => {
    const card = e.target.closest(".awaab-card[data-id]");
    if (card) openDrawer(card.dataset.id);
  });

  // Click repeat property card -> jump to filtered register
  $("#repeat-properties-list").addEventListener("click", (e) => {
    const card = e.target.closest(".repeat-prop-item[data-prop-key]");
    if (!card) return;
    const pk = card.dataset.propKey;
    state.search = pk;
    $("#search-input").value = pk;
    state.statusTab = "all";
    $$("#status-tabs .seg-tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === "all"));
    $(`.nav-item[data-view="cases"]`).click();
    renderCasesTable();
  });

  // Drawer events
  $("#btn-close-drawer").addEventListener("click", closeDrawer);
  $("#d-record-type").addEventListener("change", (e) => {
    fillSelect($("#d-category"), categoriesForType(e.target.value));
  });
  $("#d-prop-key").addEventListener("change", (e) => {
    const pk = e.target.value.trim().toUpperCase();
    const match = state.properties.find((p) => p.prop_key.toUpperCase() === pk);
    if (match) {
      $("#d-property-address").value = `${match.address}, ${match.postcode}`;
    }
  });

  $("#drawer-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedCaseId) return;
    const matchProp = state.properties.find(
      (p) => p.prop_key.toUpperCase() === $("#d-prop-key").value.trim().toUpperCase()
    );
    const patch = {
      record_type: $("#d-record-type").value,
      category: $("#d-category").value,
      severity: $("#d-severity").value,
      stage: $("#d-stage").value,
      prop_key: $("#d-prop-key").value.trim().toUpperCase(),
      property_address: $("#d-property-address").value.trim(),
      postcode: matchProp ? matchProp.postcode : "",
      tenant_name: $("#d-tenant-name").value.trim(),
      tenant_contact: $("#d-tenant-contact").value.trim(),
      vulnerability: $("#d-vulnerability").value,
      summary: $("#d-summary").value.trim(),
      reported_date: $("#d-reported-date").value,
      acknowledged_date: $("#d-acknowledged-date").value,
      investigation_date: $("#d-investigation-date").value,
      written_summary_date: $("#d-written-summary-date").value,
      works_start_date: $("#d-works-start-date").value,
      works_complete_date: $("#d-works-complete-date").value,
      followup_date: $("#d-followup-date").value,
      extension_days: $("#d-extension-days").value,
      assigned_officer: $("#d-assigned-officer").value.trim(),
      contractor: $("#d-contractor").value.trim(),
      pyramid_ref: $("#d-pyramid-ref").value.trim(),
      description: $("#d-description").value.trim(),
      root_cause: $("#d-root-cause").value.trim(),
      findings_and_actions: $("#d-findings-actions").value.trim(),
      tenant_remedy_learning: $("#d-remedy-learning").value.trim(),
      outcome: $("#d-outcome").value,
    };
    const res = await window.pywebview.api.update_case(state.selectedCaseId, patch, null);
    if (!res.ok) return showToast(res.error || "Update failed", true);
    state.cases = res.cases;
    state.summary = res.summary;
    renderAll();
    openDrawer(state.selectedCaseId);
    showToast(`Saved ${state.selectedCaseId}`);
  });

  $("#btn-add-note").addEventListener("click", async () => {
    const note = $("#note-input").value.trim();
    if (!note || !state.selectedCaseId) return;
    const res = await window.pywebview.api.add_note(state.selectedCaseId, note);
    if (!res.ok) return showToast(res.error || "Could not add note", true);
    $("#note-input").value = "";
    state.cases = res.cases;
    state.summary = res.summary;
    renderAll();
    openDrawer(state.selectedCaseId);
    showToast("Audit note added");
  });

  $("#btn-print-letter").addEventListener("click", async () => {
    if (!state.selectedCaseId) return;
    const res = await window.pywebview.api.open_statutory_letter(state.selectedCaseId);
    if (!res.ok) showToast(res.error || "Could not open letter preview", true);
  });

  $("#btn-delete-case").addEventListener("click", async () => {
    if (!state.selectedCaseId) return;
    if (!confirm(`Delete case ${state.selectedCaseId}? A daily backup is stored in backups/.`)) return;
    const id = state.selectedCaseId;
    const res = await window.pywebview.api.delete_case(id);
    if (res.ok) {
      state.cases = res.cases;
      state.summary = res.summary;
      closeDrawer();
      renderAll();
      showToast(`Deleted ${id}`);
    }
  });

  // New Case Modal
  $("#btn-new-case").addEventListener("click", () => {
    fillSelect($("#n-record-type"), state.recordTypes);
    fillSelect($("#n-severity"), state.severities);
    fillSelect($("#n-stage"), state.stages);
    fillSelect($("#n-vulnerability"), state.vulnerabilities);
    $("#n-reported-date").value = state.today;
    $("#n-prop-lookup").value = "";
    $("#n-prop-key").value = "";
    $("#n-property-address").value = "";
    $("#n-tenant-name").value = "";
    $("#n-tenant-contact").value = "";
    $("#n-summary").value = "";
    $("#n-description").value = "";
    $("#n-contractor").value = "";
    $("#n-pyramid-ref").value = "";
    syncNewCaseTypeFields();
    $("#modal-backdrop").classList.remove("hidden");
    $("#n-prop-lookup").focus();
  });

  $("#n-record-type").addEventListener("change", syncNewCaseTypeFields);

  $("#n-prop-lookup").addEventListener("input", (e) => {
    const val = e.target.value.trim();
    const pipeIdx = val.indexOf("|");
    const keyCandidate = (pipeIdx > -1 ? val.slice(0, pipeIdx) : val).trim().toUpperCase();
    const match = state.properties.find((p) => p.prop_key.toUpperCase() === keyCandidate);
    if (match) {
      $("#n-prop-key").value = match.prop_key;
      $("#n-property-address").value = `${match.address}, ${match.postcode}`;
    }
  });

  const closeModal = () => $("#modal-backdrop").classList.add("hidden");
  $("#btn-close-modal").addEventListener("click", closeModal);
  $("#btn-cancel-modal").addEventListener("click", closeModal);

  $("#new-case-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const pk = $("#n-prop-key").value.trim().toUpperCase();
    const matchProp = state.properties.find((p) => p.prop_key.toUpperCase() === pk);
    const payload = {
      record_type: $("#n-record-type").value,
      severity: $("#n-severity").value,
      reported_date: $("#n-reported-date").value,
      category: $("#n-category").value,
      stage: $("#n-stage").value,
      prop_key: pk,
      property_address: $("#n-property-address").value.trim() || (matchProp ? matchProp.address : ""),
      postcode: matchProp ? matchProp.postcode : "",
      scheme_name: matchProp ? matchProp.scheme : "",
      tenant_name: $("#n-tenant-name").value.trim(),
      tenant_contact: $("#n-tenant-contact").value.trim(),
      vulnerability: $("#n-vulnerability").value,
      summary: $("#n-summary").value.trim(),
      assigned_officer: $("#n-assigned-officer").value.trim(),
      contractor: $("#n-contractor").value.trim(),
      pyramid_ref: $("#n-pyramid-ref").value.trim(),
      description: $("#n-description").value.trim(),
    };
    const res = await window.pywebview.api.create_case(payload);
    if (!res.ok) return showToast(res.error || "Could not create case", true);
    state.cases = res.cases;
    state.summary = res.summary;
    closeModal();
    renderAll();
    openDrawer(res.case.case_id);
    showToast(`Created ${res.case.case_id}`);
  });

  // Export & Open Folder
  $("#btn-export").addEventListener("click", async () => {
    const res = await window.pywebview.api.export_excel();
    if (res.cancelled) return;
    if (!res.ok) return showToast(res.error || "Export failed", true);
    showToast(`Exported Board Pack to ${res.path}`);
  });

  $("#btn-open-folder").addEventListener("click", () => {
    window.pywebview.api.open_data_folder();
  });
}

async function initApp() {
  bindEvents();
  const waitApi = () =>
    new Promise((resolve) => {
      if (window.pywebview?.api) return resolve();
      window.addEventListener("pywebviewready", () => resolve(), { once: true });
    });
  await waitApi();
  const data = await window.pywebview.api.bootstrap();
  state.recordTypes = data.record_types || [];
  state.hazardCategories = data.hazard_categories || [];
  state.complaintCategories = data.complaint_categories || [];
  state.severities = data.severities || [];
  state.stages = data.stages || [];
  state.vulnerabilities = data.vulnerabilities || [];
  state.outcomes = data.outcomes || [];
  state.properties = data.properties || [];
  state.contractors = data.contractors || [];
  state.cases = data.cases || [];
  state.summary = data.summary || {};
  state.today = data.today || "";

  applyTheme(data.settings?.theme || "system", false);
  populateAutocompletes();
  renderAll();
}

document.addEventListener("DOMContentLoaded", initApp);
