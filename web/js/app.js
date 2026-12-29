/* Meridian Ops v1.0 — Main Controller (XSS-Safe, IndexedDB, 2 Themes, 6 Live Modules) */
(function () {
  "use strict";

  const state = {
    engineReady: false,
    worker: null,
    rpcSeq: 1,
    pending: new Map(),
    activeView: "bi",
    activeHub: "ALL",
    activeRole: localStorage.getItem("meridian_role") || "Ops Coordinator",
    activeTheme: localStorage.getItem("meridian_theme") || "notion",
    viewSqlMap: {},
    savedQueries: [],
    lastQueryResult: null,
    currentDrawerView: null,
    tourIndex: -1,
    sqlAutoRan: false,
    highlightSku: "",
    sodTargetRole: null,
    syncBatchToggle: "daily-erp-wms-sync",
    opsDocsCache: null,
  };

  const TOUR_STEPS = [
    {
      label: "Step 1 of 5 · Executive BI & Impact Strip",
      view: "bi",
      text: "Meridian Ops runs Python 3.12 and SQLite right in your browser with zero backend and zero tracking. Click </> SQL on any KPI card to inspect the backing query, or MRP → on any at-risk row.",
    },
    {
      label: "Step 2 of 5 · Replenishment & Maker-Checker SoD",
      view: "replenishment",
      text: "Try approving a PO above €2,500 as Ops Coordinator to trigger a real Python Separation of Duties lock (SOD-PO-01). Switch to Procurement Approver to release it, or edit live rules as Systems Admin.",
    },
    {
      label: "Step 3 of 5 · Sync, Idempotency & 3-Way Match",
      view: "sync",
      text: "Run Daily Sync twice to watch SHA-256 idempotency skip duplicate batches, inspect dynamic 3-Way Match invoice holds, or download and re-upload the messy sample CSV (with an XSS test payload rendered safely as plain text).",
    },
    {
      label: "Step 4 of 5 · Nightly Batch Clock & What-If",
      view: "whatif",
      text: "Click 'Run Nightly Batch (+1 Day)' to execute the 6-step orchestration pipeline, or stress-test a Rotterdam port delay with non-destructive sliders and mitigation PO drafting.",
    },
    {
      label: "Step 5 of 5 · SQL Workbench & Ops Docs",
      view: "sql",
      testDelete: true,
      text: "Query any of the 16 tables or 10 views with 1 click. DELETE statements are blocked cleanly by Python's read-only SQLite authorizer. Explore Ops Docs for RACI, SOPs, and the live Data Dictionary.",
    },
  ];

  function fmtEur(v) {
    const n = Number(v || 0);
    return "€" + n.toLocaleString("en-IE", { maximumFractionDigits: Math.abs(n) >= 1000 ? 0 : 2 });
  }

  function fmtEurShort(v) {
    const n = Number(v || 0);
    if (Math.abs(n) >= 1_000_000) return `€${(n / 1_000_000).toFixed(2)}M`;
    if (Math.abs(n) >= 10_000) return `€${(n / 1_000).toFixed(1)}k`;
    return fmtEur(n);
  }

  function setText(id, value) {
    const node = document.getElementById(id);
    if (node) node.textContent = value === null || value === undefined ? "–" : String(value);
  }

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function toast(msg) {
    const t = document.getElementById("toast");
    if (!t) return;
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(window.__meridianToast);
    window.__meridianToast = setTimeout(() => t.classList.remove("show"), 2800);
  }

  function showStatusBar(id, kind, msg) {
    const bar = document.getElementById(id);
    if (!bar) return;
    bar.className = `inline-note-bar ${kind}`;
    bar.textContent = msg;
  }

  function applyTheme(themeName) {
    const next = themeName === "ddg" ? "ddg" : "notion";
    state.activeTheme = next;
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("meridian_theme", next);
    const btn = document.getElementById("btnThemeToggle");
    if (btn) btn.textContent = next === "ddg" ? "Notion" : "DDG";
    if (window.MeridianCharts) window.MeridianCharts.setTheme(next);
  }

  function setRole(roleName) {
    state.activeRole = roleName;
    localStorage.setItem("meridian_role", roleName);
    const sel = document.getElementById("roleSwitcher");
    if (sel) sel.value = roleName;
  }

  function openSodModal(message, suggestedRole) {
    state.sodTargetRole = suggestedRole || "Procurement Approver";
    setText("sodModalMessage", message);
    setText("btnSodSwitch", `Switch to ${state.sodTargetRole}`);
    openOverlay("sodModalOverlay");
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function base64ToBytes(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  // Worker RPC
  function rpc(action, payload) {
    return new Promise((resolve) => {
      if (!state.engineReady || !state.worker) {
        resolve({ ok: false, data: null, error: { code: "NOT_READY", message: "Python SQLite engine is still loading." } });
        return;
      }
      const id = state.rpcSeq++;
      state.pending.set(id, { resolve, kind: "rpc" });
      state.worker.postMessage({ type: "rpc", id, action, payload: payload || {} });
    });
  }

  function requestSqliteBytes() {
    return new Promise((resolve) => {
      if (!state.engineReady || !state.worker) {
        resolve(null);
        return;
      }
      const id = state.rpcSeq++;
      state.pending.set(id, { resolve, kind: "sqlite" });
      state.worker.postMessage({ type: "export_sqlite", id });
    });
  }

  function setEngineBadge(kind, label, pulsing) {
    const badge = document.getElementById("engineStatus");
    if (!badge) return;
    badge.className = `badge ${kind} hide-tablet`;
    badge.textContent = "";
    badge.appendChild(makeEl("span", pulsing ? "dot pulsing" : "dot"));
    badge.appendChild(makeEl("span", "", label));
  }

  function showCdnNotice(message) {
    const box = document.getElementById("cdnNotice");
    setText("cdnNoticeText", message);
    if (box) {
      box.classList.add("is-visible");
      box.classList.remove("initial-hidden");
    }
  }

  function hideCdnNotice() {
    const box = document.getElementById("cdnNotice");
    if (box) {
      box.classList.remove("is-visible");
      box.classList.add("initial-hidden");
    }
  }

  // Render Executive BI
  function renderExecutiveBi(bi) {
    if (!bi) return;
    const k = bi.kpis || {};
    const roi = bi.impact_roi || {};
    const counts = bi.slice_counts || {};

    setText("asOfBadge", `Data as of ${k.as_of_date || "…"}`);
    setText("batchDatePill", `Clock: ${k.as_of_date || "…"}`);
    setText("hubPillActive", bi.hub_code === "ALL" || !bi.hub_code ? "Scope: All Hubs (RTM · EIN · ANR)" : `Scope: Hub ${bi.hub_code}`);

    setText("roiTouchless", `${Number(roi.touchless_po_rate_pct || 0).toFixed(1)}%`);
    setText("roiExceptions", String(roi.exceptions_auto_caught ?? 0));
    setText("roiHours", `${Number(roi.est_hours_saved_wk || 0).toFixed(1)} h`);
    setText("roiTwmProtected", fmtEurShort(roi.three_way_exposure_eur));
    setText("roiExcessEur", fmtEurShort(roi.excess_inventory_eur));

    setText("kpiFillRate", `${Number(k.fill_rate_pct || 0).toFixed(2)}%`);
    setText("kpiRevenue", `${fmtEurShort(k.annual_revenue_eur)} rev`);
    setText("kpiOtif", `${Number(k.supplier_otif_pct || 0).toFixed(1)}%`);
    setText("kpiSupAlert", `${k.suppliers_below_alert ?? 0} below`);
    setText("kpiStockoutRisk", fmtEurShort(k.stockout_risk_30d_eur));
    setText("kpiRiskSkus", `${k.stockout_risk_skus ?? 0} SKU×Hubs`);
    setText("kpiWorkingCap", fmtEurShort(k.working_capital_eur));
    setText("kpiExcessSkus", `${k.excess_skus ?? 0} excess items`);
    setText("kpiWape", `WAPE ${Number(k.avg_forecast_mape_pct || 0).toFixed(1)}%`);
    setText("kpiExceptions", String(k.open_exceptions_count ?? 0));
    setText("kpiCritExc", `${k.open_critical_exceptions ?? 0} critical`);
    setText("kpiTwmHolds", `${k.three_way_holds_count ?? 0} 3-way`);

    setText("badgePendingPOs", String(counts.pending_po_approvals ?? "–"));
    setText("badgeExceptions", String(counts.open_exceptions ?? "–"));

    if (window.MeridianCharts) window.MeridianCharts.renderAll(bi);
    if (bi.top_at_risk) renderAtRiskTable(bi.top_at_risk);
  }

  function renderAtRiskTable(rows) {
    const body = document.getElementById("atRiskBody");
    if (!body) return;
    body.textContent = "";
    if (!rows.length) {
      const tr = makeEl("tr");
      const td = makeEl("td", "table-empty-cell", "No positions match this filter.");
      td.colSpan = 12;
      tr.appendChild(td);
      body.appendChild(tr);
      return;
    }

    for (const r of rows) {
      const tr = makeEl("tr");
      tr.appendChild(makeEl("td", "sticky-col", r.sku_id));
      tr.appendChild(elSafe(r.sku_name));
      tr.appendChild(makeEl("td", "mono", r.hub_code));
      tr.appendChild(makeEl("td", "", `${r.supplier_name} (${r.supplier_region})`));
      tr.appendChild(makeEl("td", "num", r.wms_physical_qty));
      tr.appendChild(makeEl("td", "num", r.on_order_qty));
      tr.appendChild(makeEl("td", "num", r.rop));
      tr.appendChild(makeEl("td", "num", `${Number(r.days_of_supply || 0).toFixed(1)}d`));
      tr.appendChild(makeEl("td", "num", `${Number(r.mape_pct || 0).toFixed(1)}%`));
      tr.appendChild(makeEl("td", "num", fmtEur(r.stockout_risk_30d_eur)));

      const statusTd = makeEl("td");
      statusTd.appendChild(window.MeridianOpsViews.statusBadge(r.health_status));
      tr.appendChild(statusTd);

      const actTd = makeEl("td");
      const btn = makeEl("button", "btn btn-xs", "MRP →");
      btn.type = "button";
      btn.addEventListener("click", () => {
        state.highlightSku = r.sku_id;
        const inp = document.getElementById("mrpSkuFilter");
        if (inp) inp.value = r.sku_id;
        switchView("replenishment");
      });
      actTd.appendChild(btn);
      tr.appendChild(actTd);
      body.appendChild(tr);
    }
  }

  function elSafe(val) {
    return makeEl("td", "", val === null || val === undefined ? "" : String(val));
  }

  // Refresh Helpers
  async function refreshBi() {
    if (!state.engineReady) return;
    const resp = await rpc("get_executive_bi", { hub_code: state.activeHub });
    if (resp.ok) renderExecutiveBi(resp.data);
  }

  async function refreshReplenishment() {
    if (!state.engineReady) return;
    const skuFilter = (document.getElementById("mrpSkuFilter")?.value || "").trim();
    const resp = await rpc("get_replenishment", { hub_code: state.activeHub, sku_filter: skuFilter });
    if (!resp.ok) return;
    window.MeridianOpsViews.renderReplenishment(resp.data, {
      highlightSku: state.highlightSku,
      onDecidePo: async (poId, decision) => {
        const res = await rpc("decide_po", { actor_role: state.activeRole, po_id: poId, decision });
        if (!res.ok) {
          if (res.error.code === "SOD_PO_01" || res.error.code === "SOD_MC_01") {
            const suggested = state.activeRole === "Procurement Approver" ? "Systems Admin" : "Procurement Approver";
            openSodModal(`[${res.error.code}] ${res.error.message}`, suggested);
            refreshReplenishment();
            return;
          }
          toast(res.error.message);
          return;
        }
        showStatusBar("mrpStatusBar", "ok", `PO ${poId} marked ${res.data.status} by ${state.activeRole}. Audit log updated.`);
        toast(`PO ${poId} ${res.data.status}`);
        await Promise.all([refreshReplenishment(), refreshBi()]);
      },
      onDraftPo: async (skuId, hubCode, qty) => {
        const res = await rpc("draft_manual_po", { actor_role: state.activeRole, sku_id: skuId, hub_code: hubCode, qty });
        if (!res.ok) {
          toast(res.error.message);
          return;
        }
        showStatusBar("mrpStatusBar", "ok", `Drafted ${res.data.po_id} (${res.data.status}) created by ${state.activeRole}.`);
        await Promise.all([refreshReplenishment(), refreshBi()]);
      },
      onUpdateRule: async (ruleKey, ruleValue) => {
        const res = await rpc("update_rule", { actor_role: state.activeRole, rule_key: ruleKey, rule_value: ruleValue });
        if (!res.ok) {
          if (res.error.code === "SOD_GOV_01") {
            openSodModal(`[${res.error.code}] ${res.error.message}`, "Systems Admin");
            refreshReplenishment();
            return;
          }
          showStatusBar("mrpStatusBar", "crit", `[${res.error.code}] ${res.error.message}`);
          return;
        }
        showStatusBar("mrpStatusBar", "ok", `Updated rule '${ruleKey}' to ${res.data.rule_value}. SQL views recalculated immediately.`);
        toast(`Rule '${ruleKey}' saved`);
        await Promise.all([refreshReplenishment(), refreshBi(), refreshSync()]);
      },
    });
  }

  async function refreshSync() {
    if (!state.engineReady) return;
    const resp = await rpc("get_sync", { hub_code: state.activeHub });
    if (!resp.ok) return;
    window.MeridianOpsViews.renderSync(resp.data, {
      onResolveException: async (excId, action) => {
        const res = await rpc("resolve_exception", { actor_role: state.activeRole, exc_id: excId, resolution_action: action });
        if (!res.ok) {
          if (res.error.code.startsWith("SOD_")) {
            openSodModal(`[${res.error.code}] ${res.error.message}`, "Procurement Approver");
            return;
          }
          showStatusBar("syncStatusBar", "crit", res.error.message);
          return;
        }
        showStatusBar("syncStatusBar", "ok", `Exception ${excId} updated to ${res.data.status} (${action}).`);
        await Promise.all([refreshSync(), refreshBi()]);
      },
    });
  }

  async function refreshWhatIf(commit) {
    if (!state.engineReady) return;
    const dm = Number(document.getElementById("slDemandMult")?.value || 1.0);
    const eu = Number(document.getElementById("slEuDelta")?.value || 0);
    const asia = Number(document.getElementById("slAsiaDelta")?.value || 0);
    setText("valDemandMult", `${dm.toFixed(2)}×`);
    setText("valEuDelta", `+${eu}d`);
    setText("valAsiaDelta", `+${asia}d`);

    const resp = await rpc("run_what_if", {
      demand_mult: dm,
      eu_lead_delta: eu,
      asia_lead_delta: asia,
      hub_code: state.activeHub,
      commit_mitigation: Boolean(commit),
      actor_role: state.activeRole,
    });
    if (!resp.ok) {
      toast(resp.error.message);
      return;
    }
    window.MeridianOpsViews.renderWhatIf(resp.data);
    if (commit && resp.data.drafted_pos > 0) {
      toast(`Drafted ${resp.data.drafted_pos} mitigation PO(s) into Approval Queue`);
      await Promise.all([refreshBi(), refreshReplenishment()]);
    }
  }

  async function refreshOpsDocs() {
    if (!state.engineReady) return;
    if (!state.opsDocsCache) {
      const resp = await rpc("get_ops_docs", {});
      if (resp.ok) state.opsDocsCache = resp.data;
    }
    if (state.opsDocsCache) {
      window.MeridianOpsViews.renderOpsDocs(state.opsDocsCache, "");
    }
  }

  async function triggerNightlyBatch() {
    if (!state.engineReady) {
      toast("SQLite is still booting.");
      return;
    }
    const resp = await rpc("run_nightly_batch", { actor_role: state.activeRole });
    if (!resp.ok) {
      if (resp.error.code.startsWith("SOD_")) {
        openSodModal(`[${resp.error.code}] ${resp.error.message}`, "Ops Coordinator");
        return;
      }
      toast(resp.error.message);
      return;
    }
    window.MeridianOpsViews.renderBatchTimeline(resp.data);
    toast(`Clock advanced to ${resp.data.as_of_date} (6 steps complete)`);
    await Promise.all([refreshBi(), refreshReplenishment(), refreshSync(), refreshWhatIf(false)]);
  }

  // SQL Workbench
  function renderSavedQueries(queries) {
    state.savedQueries = queries || [];
    const list = document.getElementById("savedQueriesList");
    if (!list) return;
    list.textContent = "";
    for (const q of state.savedQueries) {
      const btn = makeEl("button", "saved-query-btn");
      btn.type = "button";
      btn.appendChild(makeEl("span", "saved-query-title", `${q.query_id} · ${q.title}`));
      btn.appendChild(makeEl("span", "saved-query-cat", q.category));
      btn.title = q.description || "";
      btn.addEventListener("click", () => {
        document.getElementById("sqlEditor").value = q.sql_text;
        executeWorkbenchSql(q.sql_text);
      });
      list.appendChild(btn);
    }
  }

  function renderSchemaCatalog(catalog) {
    const tablesBox = document.getElementById("schemaTablesList");
    const viewsBox = document.getElementById("schemaViewsList");
    if (!catalog || !tablesBox || !viewsBox) return;

    tablesBox.textContent = "";
    for (const t of catalog.tables || []) {
      const det = makeEl("details", "schema-item");
      const sum = makeEl("summary");
      sum.appendChild(makeEl("span", "", t.name));
      const right = makeEl("span", "row-gap-sm");
      right.appendChild(makeEl("span", "nav-count", t.row_count.toLocaleString("en-IE")));
      const qBtn = makeEl("button", "btn btn-xs", "Query");
      qBtn.type = "button";
      qBtn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        const sql = `SELECT * FROM ${t.name} LIMIT 100;`;
        document.getElementById("sqlEditor").value = sql;
        executeWorkbenchSql(sql);
      });
      right.appendChild(qBtn);
      sum.appendChild(right);
      det.appendChild(sum);
      const cols = makeEl("div", "schema-cols");
      for (const c of t.columns) {
        cols.appendChild(makeEl("div", "", `${c.name}: ${c.type}${c.pk ? " [PK]" : ""}`));
      }
      det.appendChild(cols);
      tablesBox.appendChild(det);
    }

    viewsBox.textContent = "";
    for (const v of catalog.views || []) {
      const det = makeEl("details", "schema-item");
      const sum = makeEl("summary");
      sum.appendChild(makeEl("span", "", v.name));
      const runBtn = makeEl("button", "btn btn-xs", "Query");
      runBtn.type = "button";
      runBtn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        const sql = `SELECT * FROM ${v.name} LIMIT 100;`;
        document.getElementById("sqlEditor").value = sql;
        executeWorkbenchSql(sql);
      });
      sum.appendChild(runBtn);
      det.appendChild(sum);
      const cols = makeEl("div", "schema-cols");
      for (const c of v.columns) {
        cols.appendChild(makeEl("div", "", `${c.name}: ${c.type}`));
      }
      det.appendChild(cols);
      viewsBox.appendChild(det);
    }
  }

  async function executeWorkbenchSql(sqlOverride) {
    const editor = document.getElementById("sqlEditor");
    const errBox = document.getElementById("sqlErrorBox");
    const metaBar = document.getElementById("sqlMetaBar");
    const head = document.getElementById("sqlResultsHead");
    const body = document.getElementById("sqlResultsBody");
    const expBtn = document.getElementById("btnExportSqlCsv");

    const sql = sqlOverride !== undefined ? sqlOverride : editor.value;
    errBox.classList.remove("is-visible");
    errBox.classList.add("initial-hidden");
    if (!state.engineReady) {
      errBox.textContent = "Python SQLite engine is still booting. Please wait a second and retry.";
      errBox.classList.remove("initial-hidden");
      errBox.classList.add("is-visible");
      return;
    }

    metaBar.textContent = "Executing query in Pyodide SQLite…";
    const resp = await rpc("run_sql", { sql, max_rows: 500 });

    if (!resp.ok) {
      state.lastQueryResult = null;
      expBtn.disabled = true;
      errBox.textContent = `[${resp.error.code}] ${resp.error.message}`;
      errBox.classList.remove("initial-hidden");
      errBox.classList.add("is-visible");
      metaBar.textContent = `Blocked/failed in ${resp.meta?.elapsed_ms ?? 0} ms`;
      head.textContent = "";
      body.textContent = "";
      return;
    }

    state.sqlAutoRan = true;
    const res = resp.data;
    state.lastQueryResult = res;
    expBtn.disabled = !res.rows.length;

    head.textContent = "";
    body.textContent = "";
    const trHead = makeEl("tr");
    res.columns.forEach((col, idx) => trHead.appendChild(makeEl("th", idx === 0 ? "sticky-col" : "", col)));
    head.appendChild(trHead);

    if (!res.rows.length) {
      const tr = makeEl("tr");
      const td = makeEl("td", "table-empty-cell", "Query returned 0 rows.");
      td.colSpan = Math.max(1, res.columns.length);
      tr.appendChild(td);
      body.appendChild(tr);
    } else {
      for (const row of res.rows) {
        const tr = makeEl("tr");
        row.forEach((val, idx) => {
          const isNum = typeof val === "number";
          const cls = idx === 0 ? "sticky-col" : isNum ? "num" : "";
          tr.appendChild(makeEl("td", cls, val === null ? "NULL" : val));
        });
        body.appendChild(tr);
      }
    }

    const trunc = res.truncated ? ` (capped at ${res.max_rows} rows)` : "";
    metaBar.textContent = `Returned ${res.row_count} row(s)${trunc} in ${res.elapsed_ms} ms · Read-only authorizer active`;
  }

  // Exports
  async function handleExport(kind) {
    document.getElementById("exportsMenu")?.classList.remove("open");
    document.getElementById("btnExportsMenu")?.setAttribute("aria-expanded", "false");

    if (kind === "print") {
      switchView("bi");
      setTimeout(() => window.print(), 150);
      return;
    }
    if (!state.engineReady) {
      toast("SQLite is still booting.");
      return;
    }
    if (kind === "sqlite") {
      const bytes = await requestSqliteBytes();
      if (!bytes) {
        toast("SQLite export unavailable.");
        return;
      }
      downloadBlob(new Blob([bytes], { type: "application/x-sqlite3" }), "meridian_ops_live.sqlite");
      toast(`Downloaded live SQLite DB (${(bytes.length / 1024).toFixed(0)} KB)`);
      return;
    }
    const resp = await rpc("export_pack", { format: kind });
    if (!resp.ok) {
      toast("Export failed: " + resp.error.message);
      return;
    }
    if (kind === "xlsx") {
      const bytes = base64ToBytes(resp.data.base64);
      downloadBlob(new Blob([bytes], { type: resp.data.content_type }), resp.data.filename);
      toast("Downloaded 5-sheet Excel workbook (.xlsx)");
    } else {
      downloadBlob(new Blob([resp.data.text], { type: resp.data.content_type }), resp.data.filename);
      toast(`Downloaded ${resp.data.filename}`);
    }
  }

  // Navigation
  function switchView(viewId) {
    state.activeView = viewId;
    document.querySelectorAll(".view-panel").forEach((p) => p.classList.toggle("active", p.id === `view-${viewId}`));
    document.querySelectorAll(".nav-btn, .bottom-nav-btn[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === viewId));

    if (viewId === "bi" && window.MeridianCharts) setTimeout(() => window.MeridianCharts.resizeAll(), 40);
    if (viewId === "replenishment") refreshReplenishment();
    if (viewId === "sync") refreshSync();
    if (viewId === "whatif") refreshWhatIf(false);
    if (viewId === "docs") refreshOpsDocs();
    if (viewId === "sql" && state.engineReady && !state.sqlAutoRan) {
      executeWorkbenchSql(document.getElementById("sqlEditor").value);
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function openSqlDrawer(viewName) {
    state.currentDrawerView = viewName;
    setText("sqlDrawerTitle", viewName);
    setText("sqlDrawerSub", "Source: src/sql/02_views.sql · Read-only analytical view");
    setText("sqlDrawerCode", state.viewSqlMap[viewName] || `-- SQL definition for ${viewName} loads when SQLite boots.`);
    openOverlay("sqlDrawerOverlay");
  }

  function openOverlay(id) {
    document.getElementById(id)?.classList.add("open");
  }

  function closeOverlay(id) {
    document.getElementById(id)?.classList.remove("open");
  }

  function renderTourStep() {
    const bar = document.getElementById("tourBar");
    if (state.tourIndex < 0 || state.tourIndex >= TOUR_STEPS.length) {
      bar.classList.remove("active");
      return;
    }
    const step = TOUR_STEPS[state.tourIndex];
    setText("tourStepLabel", step.label);
    setText("tourStepText", step.text);
    document.getElementById("btnTourPrev").disabled = state.tourIndex === 0;
    document.getElementById("btnTourNext").textContent = state.tourIndex === TOUR_STEPS.length - 1 ? "Finish Tour" : "Next →";
    bar.classList.add("active");
    switchView(step.view);
    if (step.testDelete && state.engineReady) {
      const delSql = "DELETE FROM skus WHERE sku_id = 'MRD-001';";
      document.getElementById("sqlEditor").value = delSql;
      executeWorkbenchSql(delSql);
    }
  }

  async function hydratePreview() {
    try {
      const res = await fetch("./data/preview_kpis.json", { cache: "no-store" });
      if (!res.ok) return;
      const p = await res.json();
      renderExecutiveBi({
        hub_code: "ALL",
        kpis: p.kpis,
        impact_roi: p.impact_roi,
        hub_performance: p.hub_performance,
        monthly_trend: p.monthly_trend,
        abc_xyz: p.abc_xyz,
        supplier_otif: p.supplier_otif,
        top_at_risk: [],
        slice_counts: p.slice_counts,
      });
      if (p.db_stats) {
        setText("railDbMeta", `Preview · ${p.db_stats.table_count}t · ${p.db_stats.view_count}v · ${(p.db_stats.total_rows / 1000).toFixed(1)}k rows`);
      }
    } catch (_err) {
      // Non-fatal preview fallback
    }
  }

  async function applyBootstrapData(data, restored) {
    state.viewSqlMap = data.view_sql_map || {};
    state.opsDocsCache = null;
    renderSavedQueries(data.saved_queries || []);
    renderExecutiveBi(data.executive_bi);
    if (data.db_stats) {
      setText("railDbMeta", `SQLite · ${data.db_stats.table_count}t · ${data.db_stats.view_count}v · ${(data.db_stats.total_rows / 1000).toFixed(1)}k rows`);
    }
    setText("railCacheState", restored ? "Restored from IndexedDB" : "Saved locally (IndexedDB)");
    setEngineBadge("badge-ok", `SQLite Ready · ${(data.db_stats.total_rows / 1000).toFixed(1)}k`, false);
    const catResp = await rpc("get_schema_catalog", {});
    if (catResp.ok) renderSchemaCatalog(catResp.data);
  }

  async function startWorker() {
    if (state.worker) state.worker.terminate();
    state.engineReady = false;
    hideCdnNotice();
    setEngineBadge("badge-info", "Booting Python…", true);

    const cachedBytes = window.MeridianIDB ? await window.MeridianIDB.loadSnapshot() : null;

    try {
      const worker = new Worker("./js/worker.js");
      state.worker = worker;

      worker.onmessage = async (event) => {
        const msg = event.data || {};
        if (msg.type === "status") {
          setEngineBadge("badge-info", msg.stage.replace("…", ""), true);
          return;
        }
        if (msg.type === "ready") {
          state.engineReady = true;
          hideCdnNotice();
          if (msg.result && msg.result.ok) {
            await applyBootstrapData(msg.result.data, msg.restoredFromCache);
            if (state.activeView === "replenishment") refreshReplenishment();
            if (state.activeView === "sync") refreshSync();
            if (state.activeView === "whatif") refreshWhatIf(false);
            if (state.activeView === "docs") refreshOpsDocs();
            if (state.activeView === "sql" && !state.sqlAutoRan) executeWorkbenchSql(document.getElementById("sqlEditor").value);
          } else {
            showCdnNotice(`SQLite bootstrap failed: ${msg.result?.error?.message || "Unknown error"}`);
            setEngineBadge("badge-warn", "Preview Only", false);
          }
          return;
        }
        if (msg.type === "init_error") {
          setEngineBadge("badge-warn", "Preview Only", false);
          showCdnNotice(`Live Python/SQLite could not load from CDN (${msg.message}). Preview KPIs remain visible.`);
          return;
        }
        if (msg.type === "sqlite_bytes") {
          const entry = state.pending.get(msg.id);
          if (entry) {
            state.pending.delete(msg.id);
            entry.resolve(msg.bytes);
          }
          return;
        }
        if (msg.type === "rpc_result") {
          if (msg.snapshot && window.MeridianIDB) {
            window.MeridianIDB.saveSnapshot(msg.snapshot).then((saved) => {
              if (saved) setText("railCacheState", "Saved to IndexedDB");
            });
          }
          const entry = state.pending.get(msg.id);
          if (entry) {
            state.pending.delete(msg.id);
            entry.resolve(msg.result);
          }
        }
      };

      worker.onerror = () => {
        setEngineBadge("badge-warn", "Preview Only", false);
        showCdnNotice("Web Worker failed to initialize. Preview KPIs remain visible.");
      };

      worker.postMessage({ type: "init", dbBytes: cachedBytes });
    } catch (err) {
      setEngineBadge("badge-warn", "Preview Only", false);
      showCdnNotice(`Browser could not start Worker (${err.message}).`);
    }
  }

  function wireSubtabs(attr, prefix) {
    document.querySelectorAll(`[${attr}]`).forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute(attr);
        btn.parentElement.querySelectorAll(".subtab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(`[id^="${prefix}-"]`).forEach((panel) => {
          panel.classList.toggle("hidden", panel.id !== `${prefix}-${target}`);
        });
      });
    });
  }

  function wireEvents() {
    applyTheme(state.activeTheme);
    setRole(state.activeRole);

    // Intro strip
    const intro = document.getElementById("introBanner");
    if (localStorage.getItem("meridian_intro_dismissed") === "1" && intro) intro.classList.add("is-dismissed");
    const dismissIntro = () => {
      localStorage.setItem("meridian_intro_dismissed", "1");
      intro?.classList.add("is-dismissed");
    };
    document.getElementById("btnDismissIntro")?.addEventListener("click", dismissIntro);
    document.getElementById("btnIntroExplore")?.addEventListener("click", dismissIntro);
    document.getElementById("btnIntroSql")?.addEventListener("click", () => {
      dismissIntro();
      switchView("sql");
    });
    document.getElementById("btnIntroTour")?.addEventListener("click", () => {
      dismissIntro();
      state.tourIndex = 0;
      renderTourStep();
    });
    document.getElementById("btnStartTourRail")?.addEventListener("click", () => {
      state.tourIndex = 0;
      renderTourStep();
    });

    // Tour
    document.getElementById("btnTourClose")?.addEventListener("click", () => {
      state.tourIndex = -1;
      renderTourStep();
    });
    document.getElementById("btnTourPrev")?.addEventListener("click", () => {
      if (state.tourIndex > 0) {
        state.tourIndex -= 1;
        renderTourStep();
      }
    });
    document.getElementById("btnTourNext")?.addEventListener("click", () => {
      if (state.tourIndex < TOUR_STEPS.length - 1) {
        state.tourIndex += 1;
        renderTourStep();
      } else {
        state.tourIndex = -1;
        renderTourStep();
        toast("Tour finished.");
      }
    });

    // Nav & Subtabs
    document.querySelectorAll(".nav-btn[data-view], .bottom-nav-btn[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });
    wireSubtabs("data-subtab", "rep");
    wireSubtabs("data-sync-tab", "sync");
    wireSubtabs("data-docs-tab", "docs");

    // Hub filter refreshes active view too
    document.querySelectorAll("#hubFilter .seg-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        state.activeHub = btn.dataset.hub;
        document.querySelectorAll("#hubFilter .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        if (!state.engineReady) {
          toast("Hub filter applies once live SQLite finishes booting.");
          return;
        }
        await refreshBi();
        if (state.activeView === "replenishment") refreshReplenishment();
        if (state.activeView === "sync") refreshSync();
        if (state.activeView === "whatif") refreshWhatIf(false);
        toast(state.activeHub === "ALL" ? "Showing all Benelux hubs" : `Filtered to Hub ${state.activeHub}`);
      });
    });

    // Role Switcher
    document.getElementById("roleSwitcher")?.addEventListener("change", (e) => {
      setRole(e.target.value);
      toast(`Active role: ${state.activeRole}`);
    });

    // Theme Toggle
    const toggleTheme = () => {
      const next = state.activeTheme === "ddg" ? "notion" : "ddg";
      applyTheme(next);
      toast(`Theme: ${next === "ddg" ? "DuckDuckGo Colorful Light" : "Calm Notion Minimalist"}`);
    };
    document.getElementById("btnThemeToggle")?.addEventListener("click", toggleTheme);
    document.getElementById("btnContactToggleTheme")?.addEventListener("click", toggleTheme);

    // Exports Dropdown
    const expBtn = document.getElementById("btnExportsMenu");
    const expMenu = document.getElementById("exportsMenu");
    expBtn?.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const open = expMenu.classList.toggle("open");
      expBtn.setAttribute("aria-expanded", String(open));
    });
    document.addEventListener("click", () => {
      expMenu?.classList.remove("open");
      expBtn?.setAttribute("aria-expanded", "false");
    });
    document.querySelectorAll("[data-export]").forEach((btn) => {
      btn.addEventListener("click", () => handleExport(btn.dataset.export));
    });
    document.getElementById("btnExportXlsxInline")?.addEventListener("click", () => handleExport("xlsx"));
    document.getElementById("btnContactExportXlsx")?.addEventListener("click", () => handleExport("xlsx"));
    document.getElementById("btnContactExportSqlite")?.addEventListener("click", () => handleExport("sqlite"));

    // Replenishment actions
    document.getElementById("mrpSkuFilter")?.addEventListener("input", () => {
      state.highlightSku = "";
      refreshReplenishment();
    });
    document.getElementById("btnRunMrp")?.addEventListener("click", async () => {
      const resp = await rpc("run_mrp", { actor_role: state.activeRole, hub_code: state.activeHub });
      if (!resp.ok) {
        toast(resp.error.message);
        return;
      }
      showStatusBar("mrpStatusBar", "ok", `MRP sweep drafted ${resp.data.created_auto_approved} auto-approved & ${resp.data.created_pending_approval} pending PO(s) (${resp.data.skipped_covered} already covered).`);
      await Promise.all([refreshReplenishment(), refreshBi()]);
    });

    // Sync, Idempotency & CSV Upload
    const runSyncCall = async (label, messy) => {
      const resp = await rpc("run_sync", { actor_role: state.activeRole, batch_label: label, inject_messy: messy });
      if (!resp.ok) {
        if (resp.error.code.startsWith("SOD_")) {
          openSodModal(`[${resp.error.code}] ${resp.error.message}`, "Ops Coordinator");
          return;
        }
        showStatusBar("syncStatusBar", "crit", resp.error.message);
        return;
      }
      const kind = resp.data.status === "SKIPPED_IDEMPOTENT" ? "warn" : resp.data.exceptions_found > 0 ? "warn" : "ok";
      showStatusBar("syncStatusBar", kind, `[${resp.data.status}] ${resp.data.message}`);
      await Promise.all([refreshSync(), refreshBi()]);
    };
    document.getElementById("btnRunSync")?.addEventListener("click", () => {
      state.syncBatchToggle = "daily-erp-wms-sync";
      runSyncCall(state.syncBatchToggle, false);
    });
    document.getElementById("btnRunSyncRepeat")?.addEventListener("click", () => runSyncCall(state.syncBatchToggle, false));
    document.getElementById("btnInjectMessy")?.addEventListener("click", () => {
      state.syncBatchToggle = "messy-sim-batch";
      runSyncCall(state.syncBatchToggle, true);
    });
    document.getElementById("btnDownloadSampleCsv")?.addEventListener("click", async () => {
      const resp = await rpc("get_sample_csv", {});
      if (!resp.ok) {
        toast("SQLite is still booting.");
        return;
      }
      downloadBlob(new Blob([resp.data.csv_text], { type: resp.data.content_type }), resp.data.filename);
      toast("Downloaded messy sample CSV (includes XSS test row)");
    });
    document.getElementById("csvFileInput")?.addEventListener("change", async (ev) => {
      const file = ev.target.files?.[0];
      if (!file) return;
      const csvText = await file.text();
      const resp = await rpc("upload_csv", { actor_role: state.activeRole, filename: file.name, csv_text: csvText });
      ev.target.value = "";
      const qBox = document.getElementById("csvQuarantineBox");
      if (!resp.ok) {
        if (resp.error.code.startsWith("SOD_")) {
          openSodModal(`[${resp.error.code}] ${resp.error.message}`, "Ops Coordinator");
          return;
        }
        showStatusBar("syncStatusBar", "crit", `[${resp.error.code}] ${resp.error.message}`);
        return;
      }
      showStatusBar("syncStatusBar", resp.data.rows_quarantined > 0 ? "warn" : "ok", `[${resp.data.status}] ${resp.data.message}`);
      if (qBox) {
        qBox.textContent = "";
        qBox.classList.remove("initial-hidden");
        if (resp.data.quarantine_errors?.length) {
          qBox.appendChild(makeEl("div", "text-muted-sm", `Quarantine Report (${resp.data.quarantine_errors.length} rejected row(s)):`));
          resp.data.quarantine_errors.forEach((err) => {
            qBox.appendChild(makeEl("div", "inline-note-bar warn", `Line ${err.line} (${err.sku_id} @ ${err.hub_code}): ${err.reason}${err.note ? " | Note: " + err.note : ""}`));
          });
        }
      }
      await Promise.all([refreshSync(), refreshBi()]);
    });

    // Nightly Batch & What-If
    document.getElementById("btnAdvanceDayTop")?.addEventListener("click", () => {
      switchView("whatif");
      triggerNightlyBatch();
    });
    document.getElementById("btnRunNightlyBatch")?.addEventListener("click", triggerNightlyBatch);
    ["slDemandMult", "slEuDelta", "slAsiaDelta"].forEach((id) => {
      document.getElementById(id)?.addEventListener("input", () => refreshWhatIf(false));
    });
    document.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const map = {
          baseline: [1.0, 0, 0],
          port: [1.0, 10, 0],
          q4: [1.35, 0, 0],
          asia: [1.0, 0, 21],
          stress: [1.2, 10, 10],
        };
        const [d, e, a] = map[btn.dataset.preset] || [1.0, 0, 0];
        document.getElementById("slDemandMult").value = String(d);
        document.getElementById("slEuDelta").value = String(e);
        document.getElementById("slAsiaDelta").value = String(a);
        refreshWhatIf(false);
      });
    });
    document.getElementById("btnCommitMitigation")?.addEventListener("click", () => refreshWhatIf(true));

    // View SQL drawer
    document.querySelectorAll("[data-sql-view]").forEach((btn) => btn.addEventListener("click", () => openSqlDrawer(btn.dataset.sqlView)));
    document.getElementById("btnCloseSqlDrawer")?.addEventListener("click", () => closeOverlay("sqlDrawerOverlay"));
    document.getElementById("sqlDrawerOverlay")?.addEventListener("click", (e) => {
      if (e.target.id === "sqlDrawerOverlay") closeOverlay("sqlDrawerOverlay");
    });
    document.getElementById("btnCopySqlDrawer")?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(document.getElementById("sqlDrawerCode").textContent);
        toast("SQL copied");
      } catch (_err) {
        toast("Clipboard unavailable");
      }
    });
    document.getElementById("btnOpenInWorkbench")?.addEventListener("click", () => {
      const vn = state.currentDrawerView;
      closeOverlay("sqlDrawerOverlay");
      switchView("sql");
      if (vn) {
        const q = `SELECT * FROM ${vn} LIMIT 100;`;
        document.getElementById("sqlEditor").value = q;
        executeWorkbenchSql(q);
      }
    });

    // SQL Workbench
    document.getElementById("btnRunSql")?.addEventListener("click", () => executeWorkbenchSql());
    document.getElementById("sqlEditor")?.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        executeWorkbenchSql();
      }
    });
    document.getElementById("btnTestDelete")?.addEventListener("click", () => {
      const sql = "DELETE FROM skus WHERE sku_id = 'MRD-001';";
      document.getElementById("sqlEditor").value = sql;
      executeWorkbenchSql(sql);
    });
    document.getElementById("btnExportSqlCsv")?.addEventListener("click", async () => {
      if (!state.lastQueryResult) return;
      const resp = await rpc("export_query_csv", { columns: state.lastQueryResult.columns, rows: state.lastQueryResult.rows });
      if (!resp.ok) {
        toast("Export failed: " + resp.error.message);
        return;
      }
      downloadBlob(new Blob([resp.data.csv_text], { type: resp.data.content_type }), resp.data.filename);
      toast("Downloaded UTF-8 BOM CSV for Excel");
    });

    // SoD Modal
    document.getElementById("btnCloseSodModal")?.addEventListener("click", () => closeOverlay("sodModalOverlay"));
    document.getElementById("btnSodCancel")?.addEventListener("click", () => closeOverlay("sodModalOverlay"));
    document.getElementById("btnSodSwitch")?.addEventListener("click", () => {
      if (state.sodTargetRole) setRole(state.sodTargetRole);
      closeOverlay("sodModalOverlay");
      toast(`Switched role to ${state.activeRole}. Retry the action to verify.`);
    });

    // Arch, Contact & Reset Modals
    ["btnArchModal", "btnDocsOpenArch", "btnContactOpenArch"].forEach((id) => {
      document.getElementById(id)?.addEventListener("click", () => {
        closeOverlay("contactModalOverlay");
        openOverlay("archModalOverlay");
      });
    });
    document.getElementById("btnCloseArchModal")?.addEventListener("click", () => closeOverlay("archModalOverlay"));
    document.getElementById("archModalOverlay")?.addEventListener("click", (e) => {
      if (e.target.id === "archModalOverlay") closeOverlay("archModalOverlay");
    });

    document.getElementById("btnContactModal")?.addEventListener("click", () => openOverlay("contactModalOverlay"));
    document.getElementById("btnFooterContact")?.addEventListener("click", () => openOverlay("contactModalOverlay"));
    document.getElementById("btnCloseContactModal")?.addEventListener("click", () => closeOverlay("contactModalOverlay"));
    document.getElementById("contactModalOverlay")?.addEventListener("click", (e) => {
      if (e.target.id === "contactModalOverlay") closeOverlay("contactModalOverlay");
    });
    document.getElementById("btnContactCopyPitch")?.addEventListener("click", async () => {
      const pitch = "Meridian Ops catches warehouse stock drift and supplier invoice mismatches before they cost money. It runs Python 3.12 and SQLite directly in the browser with two-person sign-off controls, CSV validation, What-If simulations, and Excel/SQLite exports.";
      try {
        await navigator.clipboard.writeText(pitch);
        toast("Short intro copied");
      } catch (_err) {
        toast("Clipboard unavailable");
      }
    });

    const openReset = () => {
      closeOverlay("contactModalOverlay");
      openOverlay("resetModalOverlay");
    };
    document.getElementById("btnResetDemo")?.addEventListener("click", openReset);
    document.getElementById("btnContactReset")?.addEventListener("click", openReset);
    document.getElementById("btnCloseResetModal")?.addEventListener("click", () => closeOverlay("resetModalOverlay"));
    document.getElementById("btnCancelReset")?.addEventListener("click", () => closeOverlay("resetModalOverlay"));
    document.getElementById("btnConfirmReset")?.addEventListener("click", async () => {
      closeOverlay("resetModalOverlay");
      if (window.MeridianIDB) await window.MeridianIDB.clearSnapshot();
      if (!state.engineReady) {
        toast("SQLite is not ready yet.");
        return;
      }
      const d = new Date();
      const target = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      const resp = await rpc("reset_demo", { actor_role: state.activeRole, target_date: target });
      if (resp.ok) {
        await applyBootstrapData(resp.data, false);
        state.sqlAutoRan = false;
        if (state.activeView === "replenishment") refreshReplenishment();
        if (state.activeView === "sync") refreshSync();
        if (state.activeView === "whatif") refreshWhatIf(false);
        if (state.activeView === "docs") refreshOpsDocs();
        toast("Demo reset to clean baseline");
      }
    });

    document.getElementById("btnRetryBoot")?.addEventListener("click", startWorker);

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        ["sqlDrawerOverlay", "sodModalOverlay", "archModalOverlay", "contactModalOverlay", "resetModalOverlay"].forEach(closeOverlay);
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireEvents();
    hydratePreview();
    startWorker();
  });
})();
