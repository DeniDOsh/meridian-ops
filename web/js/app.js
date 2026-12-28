/* Meridian Ops — App Controller (XSS-safe, Preview Hydration + Pyodide Worker RPC) */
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
    viewSqlMap: {},
    savedQueries: [],
    lastQueryResult: null,
    currentDrawerView: null,
    tourIndex: -1,
    execBi: null,
  };

  const TOUR_STEPS = [
    {
      label: "Step 1 of 4 · Executive BI & Impact Strip",
      view: "bi",
      text: "Meridian Ops runs real Python 3.12 + SQLite in your browser with no backend server and no tracking. The Impact Strip reports live SQL counts for touchless POs, caught exceptions, triage time, held invoices, and excess stock.",
    },
    {
      label: "Step 2 of 4 · Live View SQL Transparency",
      view: "bi",
      openDrawer: "v_executive_kpis",
      text: "Every KPI and chart links to its backing SQL view (CTEs, window functions, dynamic Safety Stock UDFs). Click 'Open in SQL Workbench' to inspect or edit it directly.",
    },
    {
      label: "Step 3 of 4 · Interactive SQL Workbench",
      view: "sql",
      queryId: "Q05",
      text: "Explore all 16 tables (including supplier_invoices 3-Way Match and sku_forecasts) and 10 views. Here is Q05 showing live Three-Way Match invoice holds.",
    },
    {
      label: "Step 4 of 4 · Read-Only Security Authorizer",
      view: "sql",
      testDelete: true,
      text: "The SQL Workbench wraps SQLite in a Python authorizer that blocks DELETE, DROP, ALTER, and ATTACH statements. Executing DELETE below triggers a clean SQL_FORBIDDEN block.",
    },
  ];

  // Formatting & strict XSS safety helpers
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

  function toast(msg) {
    const t = document.getElementById("toast");
    if (!t) return;
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(window.__meridianToast);
    window.__meridianToast = setTimeout(() => t.classList.remove("show"), 2600);
  }

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  // Worker RPC
  function rpc(action, payload) {
    return new Promise((resolve) => {
      if (!state.engineReady || !state.worker) {
        resolve({ ok: false, data: null, error: { code: "NOT_READY", message: "Python SQLite engine is still loading." } });
        return;
      }
      const id = state.rpcSeq++;
      state.pending.set(id, resolve);
      state.worker.postMessage({ type: "rpc", id, action, payload: payload || {} });
    });
  }

  function setEngineBadge(kind, label, pulsing) {
    const badge = document.getElementById("engineStatus");
    if (!badge) return;
    badge.className = `badge ${kind} hide-tablet`;
    badge.textContent = "";
    const dot = makeEl("span", pulsing ? "dot pulsing" : "dot");
    const txt = makeEl("span", "", label);
    badge.appendChild(dot);
    badge.appendChild(txt);
  }

  function showCdnNotice(message) {
    const box = document.getElementById("cdnNotice");
    const txt = document.getElementById("cdnNoticeText");
    if (box && txt) {
      txt.textContent = message;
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

  // Render Executive BI + Impact Strip + Table
  function renderExecutiveBi(bi) {
    if (!bi) return;
    state.execBi = bi;
    const k = bi.kpis || {};
    const roi = bi.impact_roi || {};
    const counts = bi.slice_counts || {};

    setText("asOfBadge", `Data as of ${k.as_of_date || "…"}`);
    setText("hubPillActive", bi.hub_code === "ALL" || !bi.hub_code ? "Scope: All Hubs (RTM · EIN · ANR)" : `Scope: Hub ${bi.hub_code}`);

    // Auditable Automation Impact Strip
    setText("roiTouchless", `${Number(roi.touchless_po_rate_pct || 0).toFixed(1)}%`);
    setText("roiExceptions", String(roi.exceptions_auto_caught ?? 0));
    setText("roiHours", `${Number(roi.est_hours_saved_wk || 0).toFixed(1)} h`);
    setText("roiTwmProtected", fmtEurShort(roi.three_way_exposure_eur));
    setText("roiExcessEur", fmtEurShort(roi.excess_inventory_eur));

    // Core ERP KPIs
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

    // Upcoming slice badges & preview counts
    setText("badgePendingPOs", String(counts.pending_po_approvals ?? "–"));
    setText("badgeExceptions", String(counts.open_exceptions ?? "–"));
    setText("prevPendingPOs", String(counts.pending_po_approvals ?? "–"));
    setText("prevMrpCands", String(counts.replenishment_candidates ?? "–"));
    setText("prevOpenExc", String(counts.open_exceptions ?? "–"));
    setText("prevTwmHolds", String(counts.three_way_holds ?? "–"));

    if (window.MeridianCharts) {
      window.MeridianCharts.renderAll(bi);
    }

    if (bi.top_at_risk) {
      renderAtRiskTable(bi.top_at_risk);
    }
  }

  function renderAtRiskTable(rows) {
    const body = document.getElementById("atRiskBody");
    if (!body) return;
    body.textContent = "";
    if (!rows.length) {
      const tr = makeEl("tr");
      const td = makeEl("td", "", "No positions match this filter.");
      td.colSpan = 11;
      td.style.textAlign = "center";
      td.style.color = "var(--ink-muted)";
      tr.appendChild(td);
      body.appendChild(tr);
      return;
    }

    for (const r of rows) {
      const tr = makeEl("tr");
      tr.appendChild(makeEl("td", "sticky-col", r.sku_id));
      tr.appendChild(makeEl("td", "", r.sku_name));
      tr.appendChild(makeEl("td", "mono", r.hub_code));
      tr.appendChild(makeEl("td", "", `${r.supplier_name} (${r.supplier_region})`));
      tr.appendChild(makeEl("td", "num", r.wms_physical_qty));
      tr.appendChild(makeEl("td", "num", r.on_order_qty));
      tr.appendChild(makeEl("td", "num", r.rop));
      tr.appendChild(makeEl("td", "num", `${Number(r.days_of_supply || 0).toFixed(1)}d`));
      tr.appendChild(makeEl("td", "num", `${Number(r.mape_pct || 0).toFixed(1)}%`));
      tr.appendChild(makeEl("td", "num", fmtEur(r.stockout_risk_30d_eur)));

      const statusTd = makeEl("td");
      const cls =
        r.health_status === "STOCKOUT_RISK"
          ? "badge-crit"
          : r.health_status === "REORDER_DUE"
          ? "badge-warn"
          : r.health_status === "EXCESS"
          ? "badge-info"
          : "badge-ok";
      statusTd.appendChild(makeEl("span", `badge ${cls}`, r.health_status));
      tr.appendChild(statusTd);
      body.appendChild(tr);
    }
  }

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
      sum.appendChild(makeEl("span", "nav-count", t.row_count.toLocaleString("en-IE")));
      det.appendChild(sum);
      const cols = makeEl("div", "schema-cols");
      for (const c of t.columns) {
        const pk = c.pk ? " [PK]" : "";
        cols.appendChild(makeEl("div", "", `${c.name}: ${c.type}${pk}`));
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
      metaBar.textContent = `Blocked/failed in ${resp.meta && resp.meta.elapsed_ms ? resp.meta.elapsed_ms : 0} ms`;
      head.textContent = "";
      body.textContent = "";
      return;
    }

    const res = resp.data;
    state.lastQueryResult = res;
    expBtn.disabled = !res.rows.length;

    head.textContent = "";
    body.textContent = "";
    const trHead = makeEl("tr");
    res.columns.forEach((col, idx) => {
      const th = makeEl("th", idx === 0 ? "sticky-col" : "", col);
      trHead.appendChild(th);
    });
    head.appendChild(trHead);

    if (!res.rows.length) {
      const tr = makeEl("tr");
      const td = makeEl("td", "", "Query returned 0 rows.");
      td.colSpan = Math.max(1, res.columns.length);
      td.style.color = "var(--ink-muted)";
      td.style.padding = "14px";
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

  // Navigation
  function switchView(viewId) {
    state.activeView = viewId;
    document.querySelectorAll(".view-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `view-${viewId}`);
    });
    document.querySelectorAll(".nav-btn, .bottom-nav-btn[data-view]").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === viewId);
    });
    if (viewId === "bi" && window.MeridianCharts) {
      setTimeout(() => window.MeridianCharts.resizeAll(), 40);
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  // Modals & Drawers
  function openSqlDrawer(viewName) {
    state.currentDrawerView = viewName;
    const sqlText = state.viewSqlMap[viewName] || `-- SQL definition for ${viewName} loads when SQLite boots.`;
    setText("sqlDrawerTitle", viewName);
    setText("sqlDrawerSub", "Source: src/sql/02_views.sql · Read-only analytical view");
    setText("sqlDrawerCode", sqlText);
    document.getElementById("sqlDrawerOverlay").classList.add("open");
  }

  function closeOverlay(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
  }

  function openOverlay(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("open");
  }

  // Guided Tour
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
    if (step.openDrawer) {
      openSqlDrawer(step.openDrawer);
    } else {
      closeOverlay("sqlDrawerOverlay");
    }
    if (step.queryId && state.engineReady) {
      const q = state.savedQueries.find((x) => x.query_id === step.queryId);
      if (q) {
        document.getElementById("sqlEditor").value = q.sql_text;
        executeWorkbenchSql(q.sql_text);
      }
    }
    if (step.testDelete && state.engineReady) {
      const delSql = "DELETE FROM skus WHERE sku_id = 'MRD-001';";
      document.getElementById("sqlEditor").value = delSql;
      executeWorkbenchSql(delSql);
    }
  }

  // Hydrate preview JSON (<200 ms first paint)
  async function hydratePreview() {
    try {
      const res = await fetch("./data/preview_kpis.json", { cache: "no-store" });
      if (!res.ok) return;
      const preview = await res.json();
      renderExecutiveBi({
        hub_code: "ALL",
        kpis: preview.kpis,
        impact_roi: preview.impact_roi,
        hub_performance: preview.hub_performance,
        monthly_trend: preview.monthly_trend,
        abc_xyz: preview.abc_xyz,
        supplier_otif: preview.supplier_otif,
        top_at_risk: [],
        slice_counts: preview.slice_counts,
      });
      if (preview.db_stats) {
        setText(
          "railDbMeta",
          `Preview · ${preview.db_stats.table_count}t · ${preview.db_stats.view_count}v · ${(preview.db_stats.total_rows / 1000).toFixed(1)}k rows`
        );
      }
    } catch (_err) {
      // Non-fatal: Pyodide boot will hydrate live data
    }
  }

  async function applyBootstrapData(data) {
    state.viewSqlMap = data.view_sql_map || {};
    renderSavedQueries(data.saved_queries || []);
    renderExecutiveBi(data.executive_bi);
    if (data.db_stats) {
      setText(
        "railDbMeta",
        `SQLite · ${data.db_stats.table_count}t · ${data.db_stats.view_count}v · ${(data.db_stats.total_rows / 1000).toFixed(1)}k rows`
      );
    }
    setEngineBadge("badge-ok", `SQLite Ready · ${(data.db_stats.total_rows / 1000).toFixed(1)}k`, false);
    const catResp = await rpc("get_schema_catalog", {});
    if (catResp.ok) {
      renderSchemaCatalog(catResp.data);
    }
  }

  function startWorker() {
    if (state.worker) {
      state.worker.terminate();
    }
    state.engineReady = false;
    hideCdnNotice();
    setEngineBadge("badge-info", "Booting Python…", true);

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
            await applyBootstrapData(msg.result.data);
            if (state.activeHub !== "ALL") {
              const hubResp = await rpc("get_executive_bi", { hub_code: state.activeHub });
              if (hubResp.ok) renderExecutiveBi(hubResp.data);
            }
          } else {
            showCdnNotice(`SQLite bootstrap failed: ${msg.result?.error?.message || "Unknown error"}`);
            setEngineBadge("badge-warn", "Preview Only", false);
          }
          return;
        }
        if (msg.type === "init_error") {
          setEngineBadge("badge-warn", "Preview Only", false);
          showCdnNotice(`Live Python/SQLite could not load from CDN (${msg.message}). Instant preview KPIs remain available.`);
          return;
        }
        if (msg.type === "rpc_result") {
          const resolve = state.pending.get(msg.id);
          if (resolve) {
            state.pending.delete(msg.id);
            resolve(msg.result);
          }
        }
      };

      worker.onerror = () => {
        setEngineBadge("badge-warn", "Preview Only", false);
        showCdnNotice("Web Worker failed to initialize. Preview KPIs remain available.");
      };

      worker.postMessage({ type: "init" });
    } catch (err) {
      setEngineBadge("badge-warn", "Preview Only", false);
      showCdnNotice(`Browser could not start Worker (${err.message}).`);
    }
  }

  function wireEvents() {
    // Intro strip dismiss state
    const intro = document.getElementById("introBanner");
    if (localStorage.getItem("meridian_intro_dismissed") === "1" && intro) {
      intro.classList.add("is-dismissed");
    }
    const dismissIntro = () => {
      localStorage.setItem("meridian_intro_dismissed", "1");
      if (intro) intro.classList.add("is-dismissed");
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

    // Tour controls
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

    // Nav buttons
    document.querySelectorAll(".nav-btn[data-view], .bottom-nav-btn[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    // Hub filter
    document.querySelectorAll("#hubFilter .seg-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const hub = btn.dataset.hub;
        state.activeHub = hub;
        document.querySelectorAll("#hubFilter .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        if (!state.engineReady) {
          toast("Hub filter applies once live SQLite finishes booting.");
          return;
        }
        const resp = await rpc("get_executive_bi", { hub_code: hub });
        if (resp.ok) {
          renderExecutiveBi(resp.data);
          toast(hub === "ALL" ? "Showing all Benelux hubs" : `Filtered to Hub ${hub}`);
        }
      });
    });

    // Role Switcher
    const roleSel = document.getElementById("roleSwitcher");
    if (roleSel) {
      roleSel.value = state.activeRole;
      roleSel.addEventListener("change", () => {
        state.activeRole = roleSel.value;
        localStorage.setItem("meridian_role", state.activeRole);
        toast(`Active role: ${state.activeRole}`);
      });
    }

    // View SQL buttons
    document.querySelectorAll("[data-sql-view]").forEach((btn) => {
      btn.addEventListener("click", () => openSqlDrawer(btn.dataset.sqlView));
    });

    // Upcoming slice jump buttons
    document.querySelectorAll("[data-jump-query]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const qid = btn.dataset.jumpQuery;
        switchView("sql");
        const q = state.savedQueries.find((x) => x.query_id === qid);
        if (q) {
          document.getElementById("sqlEditor").value = q.sql_text;
          executeWorkbenchSql(q.sql_text);
        }
      });
    });

    // SQL Drawer actions
    document.getElementById("btnCloseSqlDrawer")?.addEventListener("click", () => closeOverlay("sqlDrawerOverlay"));
    document.getElementById("sqlDrawerOverlay")?.addEventListener("click", (e) => {
      if (e.target.id === "sqlDrawerOverlay") closeOverlay("sqlDrawerOverlay");
    });
    document.getElementById("btnCopySqlDrawer")?.addEventListener("click", async () => {
      const code = document.getElementById("sqlDrawerCode").textContent;
      try {
        await navigator.clipboard.writeText(code);
        toast("SQL copied to clipboard");
      } catch (_err) {
        toast("Copy unavailable in this context");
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

    // SQL Workbench actions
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
      const resp = await rpc("export_query_csv", {
        columns: state.lastQueryResult.columns,
        rows: state.lastQueryResult.rows,
      });
      if (!resp.ok) {
        toast("Export failed: " + resp.error.message);
        return;
      }
      const blob = new Blob([resp.data.csv_text], { type: resp.data.content_type });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = resp.data.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast("Downloaded UTF-8 BOM CSV for Excel");
    });

    // Modals (Arch, Contact, Reset)
    document.getElementById("btnArchModal")?.addEventListener("click", () => openOverlay("archModalOverlay"));
    document.getElementById("btnDocsOpenArch")?.addEventListener("click", () => openOverlay("archModalOverlay"));
    document.getElementById("btnMobileArch")?.addEventListener("click", () => openOverlay("archModalOverlay"));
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
      const pitch = "Meridian Ops: Live Python + SQL Supply Chain Control Tower (Pyodide + SQLite WASM, zero tracking) with 16 tables, 10 analytical views, dynamic 3-Way Match, weekly SES forecasting (WAPE), and read-only SQL Workbench.";
      try {
        await navigator.clipboard.writeText(pitch);
        toast("1-line summary copied");
      } catch (_err) {
        toast("Copy unavailable in this context");
      }
    });
    document.getElementById("btnContactOpenArch")?.addEventListener("click", () => {
      closeOverlay("contactModalOverlay");
      openOverlay("archModalOverlay");
    });
    document.getElementById("btnContactOpenSql")?.addEventListener("click", () => {
      closeOverlay("contactModalOverlay");
      switchView("sql");
    });

    document.getElementById("btnResetDemo")?.addEventListener("click", () => openOverlay("resetModalOverlay"));
    document.getElementById("btnCloseResetModal")?.addEventListener("click", () => closeOverlay("resetModalOverlay"));
    document.getElementById("btnCancelReset")?.addEventListener("click", () => closeOverlay("resetModalOverlay"));
    document.getElementById("btnConfirmReset")?.addEventListener("click", async () => {
      closeOverlay("resetModalOverlay");
      if (!state.engineReady) {
        toast("SQLite is not ready yet.");
        return;
      }
      const d = new Date();
      const target = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      const resp = await rpc("reset_demo", { actor_role: state.activeRole, target_date: target });
      if (resp.ok) {
        await applyBootstrapData(resp.data);
        toast("Demo database reset to pristine today-shifted seed");
      } else {
        toast("Reset failed: " + resp.error.message);
      }
    });

    document.getElementById("btnRetryBoot")?.addEventListener("click", startWorker);

    // Escape closes active overlay
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeOverlay("sqlDrawerOverlay");
        closeOverlay("archModalOverlay");
        closeOverlay("contactModalOverlay");
        closeOverlay("resetModalOverlay");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireEvents();
    hydratePreview();
    startWorker();
  });
})();
