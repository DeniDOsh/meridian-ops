/* Meridian Ops — XSS-Safe Renderers for Live Modules (POs, Sync/3-Way, What-If/Batch, Ops Docs) */
(function () {
  "use strict";

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function fmtEur(v) {
    const n = Number(v || 0);
    return "€" + n.toLocaleString("en-IE", { maximumFractionDigits: Math.abs(n) >= 1000 ? 0 : 2 });
  }

  function statusBadge(status) {
    const s = String(status || "");
    const cls =
      ["APPROVED", "AUTO_APPROVED", "MATCHED", "APPROVED_PAY", "RESOLVED", "SUCCESS", "OK", "SENT_SIMULATED", "CLOSED"].includes(s)
        ? "badge-ok"
        : ["PENDING_APPROVAL", "QTY_HOLD", "ACKNOWLEDGED", "SUCCESS_WITH_WARNINGS", "SKIPPED_IDEMPOTENT", "QUEUED", "MEDIUM", "HIGH"].includes(s)
        ? "badge-warn"
        : ["REJECTED", "PRICE_HOLD", "NO_GR_HOLD", "CRITICAL", "FAILED"].includes(s)
        ? "badge-crit"
        : "badge-info";
    return el("span", `badge ${cls}`, s);
  }

  function makeTable(headers, rowsBuilder, emptyText) {
    const wrap = el("div", "table-wrap");
    const table = el("table", "data-table");
    const thead = el("thead");
    const thr = el("tr");
    headers.forEach((h, i) => {
      const cls = h.num ? "num" : i === 0 ? "sticky-col" : "";
      thr.appendChild(el("th", cls, h.label));
    });
    thead.appendChild(thr);
    table.appendChild(thead);

    const tbody = el("tbody");
    const trs = rowsBuilder();
    if (!trs.length) {
      const tr = el("tr");
      const td = el("td", "table-empty-cell", emptyText || "No records found.");
      td.colSpan = headers.length;
      tr.appendChild(td);
      tbody.appendChild(tr);
    } else {
      trs.forEach((tr) => tbody.appendChild(tr));
    }
    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function renderReplenishment(data, handlers) {
    // Subtab 1: PO Approval Queue
    const qBox = document.getElementById("rep-po-queue");
    if (qBox) {
      qBox.textContent = "";
      qBox.appendChild(
        el("p", "text-muted-sm", "POs below the governance cap auto-approve via SYSTEM_RULE. Pending POs enforce Maker-Checker SoD (creator cannot self-approve) and require Procurement Approver.")
      );
      qBox.appendChild(
        makeTable(
          [
            { label: "PO ID" },
            { label: "Hub" },
            { label: "SKU" },
            { label: "Item" },
            { label: "Qty", num: true },
            { label: "Excl. VAT", num: true },
            { label: "Created By" },
            { label: "Status" },
            { label: "Actions" },
          ],
          () =>
            (data.purchase_orders || []).map((po) => {
              const tr = el("tr", handlers.highlightSku && po.sku_id === handlers.highlightSku ? "row-highlight" : "");
              tr.appendChild(el("td", "sticky-col", po.po_id));
              tr.appendChild(el("td", "mono", po.hub_code));
              tr.appendChild(el("td", "mono", po.sku_id));
              tr.appendChild(el("td", "", po.sku_name));
              tr.appendChild(el("td", "num", po.ordered_qty));
              tr.appendChild(el("td", "num", fmtEur(po.total_excl_vat_eur)));
              tr.appendChild(el("td", "", po.created_by_role));
              const st = el("td");
              st.appendChild(statusBadge(po.status));
              tr.appendChild(st);
              const act = el("td");
              if (po.status === "PENDING_APPROVAL") {
                const wrap = el("div", "row-gap-sm");
                const btnOk = el("button", "btn btn-xs btn-primary", "Approve");
                btnOk.type = "button";
                btnOk.addEventListener("click", () => handlers.onDecidePo(po.po_id, "APPROVE"));
                const btnNo = el("button", "btn btn-xs btn-danger-outline", "Reject");
                btnNo.type = "button";
                btnNo.addEventListener("click", () => handlers.onDecidePo(po.po_id, "REJECT"));
                wrap.appendChild(btnOk);
                wrap.appendChild(btnNo);
                act.appendChild(wrap);
              } else {
                act.appendChild(el("span", "text-muted-sm", po.approved_by_role || "Closed"));
              }
              tr.appendChild(act);
              return tr;
            }),
          "No purchase orders match this filter."
        )
      );
    }

    // Subtab 2: MRP Candidates
    const cBox = document.getElementById("rep-mrp-candidates");
    if (cBox) {
      cBox.textContent = "";
      cBox.appendChild(el("p", "text-muted-sm", "Items where Net Inventory Position (ERP On-Hand − Allocated + On-Order) is at or below Reorder Point."));
      cBox.appendChild(
        makeTable(
          [
            { label: "SKU" },
            { label: "Hub" },
            { label: "Supplier" },
            { label: "NIP", num: true },
            { label: "ROP", num: true },
            { label: "Safety Stock", num: true },
            { label: "Rec. Qty", num: true },
            { label: "Est. Excl VAT", num: true },
            { label: "Route" },
            { label: "Draft" },
          ],
          () =>
            (data.candidates || []).map((c) => {
              const tr = el("tr", handlers.highlightSku && c.sku_id === handlers.highlightSku ? "row-highlight" : "");
              tr.appendChild(el("td", "sticky-col", c.sku_id));
              tr.appendChild(el("td", "mono", c.hub_code));
              tr.appendChild(el("td", "", c.supplier_name));
              tr.appendChild(el("td", "num", c.nip));
              tr.appendChild(el("td", "num", c.rop));
              tr.appendChild(el("td", "num", c.safety_stock));
              tr.appendChild(el("td", "num", c.recommended_qty));
              tr.appendChild(el("td", "num", fmtEur(c.est_po_excl_vat_eur)));
              const rt = el("td");
              rt.appendChild(statusBadge(c.approval_route));
              tr.appendChild(rt);
              const act = el("td");
              const draftBtn = el("button", "btn btn-xs", "Draft PO");
              draftBtn.type = "button";
              draftBtn.addEventListener("click", () => handlers.onDraftPo(c.sku_id, c.hub_code, c.recommended_qty));
              act.appendChild(draftBtn);
              tr.appendChild(act);
              return tr;
            }),
          "All monitored items are currently above Reorder Point."
        )
      );
    }

    // Subtab 3: Live Governance Rules
    const rBox = document.getElementById("rep-gov-rules");
    if (rBox) {
      rBox.textContent = "";
      rBox.appendChild(el("p", "text-muted-sm", "Changes immediately recalculate SQL views (v_three_way_match, v_inventory_health, v_replenishment_candidates). Editing requires Systems Admin (SOD-GOV-01)."));
      const grid = el("div", "rules-grid");
      for (const r of data.rules || []) {
        const card = el("div", "rule-card");
        const head = el("div", "rule-head");
        head.appendChild(el("span", "", r.label));
        head.appendChild(el("span", "badge badge-neutral mono", r.unit));
        card.appendChild(head);
        card.appendChild(el("p", "text-muted-sm", r.description));
        const row = el("div", "rule-input-row");
        const inp = el("input", "input-sm num");
        inp.type = "number";
        inp.step = r.unit === "flag" ? "1" : r.unit === "%" ? "0.5" : "1";
        inp.min = String(r.min_val);
        inp.max = String(r.max_val);
        inp.value = String(r.rule_value);
        inp.setAttribute("aria-label", r.label);
        const btn = el("button", "btn btn-xs btn-primary", "Save Rule");
        btn.type = "button";
        btn.addEventListener("click", () => handlers.onUpdateRule(r.rule_key, Number(inp.value)));
        row.appendChild(inp);
        row.appendChild(btn);
        row.appendChild(el("span", "text-muted-sm mono", `[${r.min_val}–${r.max_val}]`));
        card.appendChild(row);
        grid.appendChild(card);
      }
      rBox.appendChild(grid);
    }

    // Subtab 4: Forecast Accuracy (WAPE & Bias)
    const fBox = document.getElementById("rep-forecasts");
    if (fBox) {
      fBox.textContent = "";
      fBox.appendChild(el("p", "text-muted-sm", "Weekly Exponential Smoothing (SES) scored with 12-week out-of-sample WAPE and Bias across ABC/XYZ classes."));
      fBox.appendChild(
        makeTable(
          [
            { label: "ABC/XYZ" },
            { label: "Model" },
            { label: "Series", num: true },
            { label: "Avg WAPE %", num: true },
            { label: "Avg Bias %", num: true },
          ],
          () =>
            (data.forecast_summary || []).map((f) => {
              const tr = el("tr");
              tr.appendChild(el("td", "sticky-col", f.abc_xyz_class));
              tr.appendChild(el("td", "mono", f.model_name));
              tr.appendChild(el("td", "num", f.series_count));
              tr.appendChild(el("td", "num", `${Number(f.avg_wape_pct || 0).toFixed(1)}%`));
              tr.appendChild(el("td", "num", `${Number(f.avg_bias_pct || 0).toFixed(1)}%`));
              return tr;
            }),
          "No forecast rows found."
        )
      );
    }

    // Subtab 5: Outbound Dispatches & Audit Log
    const dBox = document.getElementById("rep-dispatches");
    if (dBox) {
      dBox.textContent = "";
      dBox.appendChild(el("h3", "chart-title", "Simulated Outbound Dispatches (ERP Webhook / Slack / Email)"));
      (data.dispatches || []).slice(0, 6).forEach((d) => {
        const card = el("div", "sop-card stack-sm");
        const head = el("div", "row-between");
        head.appendChild(el("strong", "mono", `${d.dispatch_id} · ${d.channel} → ${d.target}`));
        head.appendChild(statusBadge(d.status));
        card.appendChild(head);
        card.appendChild(el("pre", "code-block dispatch-pre", d.payload_json));
        dBox.appendChild(card);
      });
      dBox.appendChild(el("h3", "chart-title", "Append-Only Governance Audit Log"));
      dBox.appendChild(
        makeTable(
          [
            { label: "ID", num: true },
            { label: "Timestamp" },
            { label: "Actor Role" },
            { label: "Action" },
            { label: "Entity" },
            { label: "Details" },
          ],
          () =>
            (data.audit_log || []).map((a) => {
              const tr = el("tr");
              tr.appendChild(el("td", "num sticky-col", a.audit_id));
              tr.appendChild(el("td", "mono", a.event_ts));
              tr.appendChild(el("td", "", a.actor_role));
              tr.appendChild(el("td", "mono", a.action_type));
              tr.appendChild(el("td", "mono", `${a.entity_type}:${a.entity_id}`));
              tr.appendChild(el("td", "mono", a.details_json));
              return tr;
            }),
          "Audit log is empty."
        )
      );
    }
  }

  function renderSync(data, handlers) {
    // Tab 1: Exception Queue
    const eBox = document.getElementById("sync-exceptions");
    if (eBox) {
      eBox.textContent = "";
      eBox.appendChild(
        makeTable(
          [
            { label: "Exc ID" },
            { label: "Severity" },
            { label: "Type" },
            { label: "Hub" },
            { label: "SKU" },
            { label: "Variance (€)", num: true },
            { label: "Status" },
            { label: "Detail" },
            { label: "Action" },
          ],
          () =>
            (data.exceptions || []).map((ex) => {
              const tr = el("tr");
              tr.appendChild(el("td", "sticky-col", ex.exc_id));
              const sev = el("td");
              sev.appendChild(statusBadge(ex.severity));
              tr.appendChild(sev);
              tr.appendChild(el("td", "mono", ex.exc_type));
              tr.appendChild(el("td", "mono", ex.hub_code || "–"));
              tr.appendChild(el("td", "mono", ex.sku_id || "–"));
              tr.appendChild(el("td", "num", fmtEur(ex.variance_eur)));
              const st = el("td");
              st.appendChild(statusBadge(ex.status));
              tr.appendChild(st);
              tr.appendChild(el("td", "", ex.note || ""));
              const act = el("td");
              if (ex.status === "OPEN") {
                const wrap = el("div", "row-gap-sm");
                const isInv = ex.exc_type.startsWith("INVOICE_");
                const isStock = ex.exc_type === "PHANTOM_STOCK" || ex.exc_type === "UNRECORDED_SURPLUS";
                const b = el(
                  "button",
                  "btn btn-xs btn-primary",
                  isInv ? "Release Hold" : isStock ? "Sync ERP=WMS" : "Resolve"
                );
                b.type = "button";
                b.addEventListener("click", () =>
                  handlers.onResolveException(
                    ex.exc_id,
                    isInv ? "APPROVE_INVOICE_VARIANCE" : isStock ? "SYNC_ERP_TO_WMS" : "RESOLVED"
                  )
                );
                wrap.appendChild(b);
                act.appendChild(wrap);
              } else {
                act.appendChild(el("span", "text-muted-sm", ex.resolved_by_role || "Done"));
              }
              tr.appendChild(act);
              return tr;
            }),
          "No reconciliation exceptions open."
        )
      );
    }

    // Tab 2: Three-Way Match Holds
    const tBox = document.getElementById("sync-threeway");
    if (tBox) {
      tBox.textContent = "";
      tBox.appendChild(
        el(
          "p",
          "text-muted-sm",
          `Active price tolerance: ±${data.price_tolerance_pct}% (edit live in Replenishment → Governance Rules). Matched invoices: ${data.three_way_matched_count}.`
        )
      );
      tBox.appendChild(
        makeTable(
          [
            { label: "Invoice ID" },
            { label: "PO ID" },
            { label: "GR / ASN" },
            { label: "Hub" },
            { label: "PO Qty", num: true },
            { label: "GR Qty", num: true },
            { label: "Billed", num: true },
            { label: "Price Var %", num: true },
            { label: "Exposure (€)", num: true },
            { label: "Match Status" },
            { label: "Reason" },
          ],
          () =>
            (data.three_way_holds || []).map((i) => {
              const tr = el("tr");
              tr.appendChild(el("td", "sticky-col", i.invoice_id));
              tr.appendChild(el("td", "mono", i.po_id));
              tr.appendChild(el("td", "mono", i.asn_id || "MISSING"));
              tr.appendChild(el("td", "mono", i.hub_code));
              tr.appendChild(el("td", "num", i.po_qty));
              tr.appendChild(el("td", "num", i.gr_passed_qty));
              tr.appendChild(el("td", "num", i.billed_qty));
              tr.appendChild(el("td", "num", `${Number(i.price_var_pct || 0) >= 0 ? "+" : ""}${Number(i.price_var_pct || 0).toFixed(1)}%`));
              tr.appendChild(el("td", "num", fmtEur(i.exposure_eur)));
              const ms = el("td");
              ms.appendChild(statusBadge(i.match_status));
              tr.appendChild(ms);
              tr.appendChild(el("td", "", i.hold_reason || ""));
              return tr;
            }),
          "All invoices currently pass Three-Way Match."
        )
      );
    }

    // Tab 3: Pipeline Runs Ledger
    const pBox = document.getElementById("sync-runs");
    if (pBox) {
      pBox.textContent = "";
      pBox.appendChild(
        makeTable(
          [
            { label: "Run ID" },
            { label: "Timestamp" },
            { label: "Source" },
            { label: "Batch Label" },
            { label: "SHA-256 Key" },
            { label: "Accepted", num: true },
            { label: "Quarantined", num: true },
            { label: "Exceptions", num: true },
            { label: "Status" },
          ],
          () =>
            (data.pipeline_runs || []).map((r) => {
              const tr = el("tr");
              tr.appendChild(el("td", "sticky-col", r.run_id));
              tr.appendChild(el("td", "mono", r.started_ts));
              tr.appendChild(el("td", "mono", r.source_name));
              tr.appendChild(el("td", "", r.batch_label));
              tr.appendChild(el("td", "mono", String(r.idempotency_key || "").slice(0, 12)));
              tr.appendChild(el("td", "num", r.rows_accepted));
              tr.appendChild(el("td", "num", r.rows_quarantined));
              tr.appendChild(el("td", "num", r.exceptions_found));
              const st = el("td");
              st.appendChild(statusBadge(r.status));
              tr.appendChild(st);
              return tr;
            }),
          "No pipeline runs logged yet."
        )
      );
    }
  }

  function renderBatchTimeline(result) {
    const box = document.getElementById("batchTimeline");
    if (!box || !result) return;
    box.textContent = "";
    (result.steps || []).forEach((s) => {
      const card = el("div", "timeline-step");
      const head = el("div", "timeline-step-head");
      head.appendChild(el("span", "", `${s.step}. ${s.name}`));
      head.appendChild(el("span", "mono", `${s.ms} ms`));
      card.appendChild(head);
      card.appendChild(el("div", "timeline-step-detail", s.detail));
      box.appendChild(card);
    });
  }

  function renderWhatIf(data) {
    const deltas = document.getElementById("whatIfDeltas");
    if (deltas) {
      deltas.textContent = "";
      const tiles = [
        ["Baseline Risk (30d)", fmtEur(data.baseline_risk_eur)],
        ["Scenario Risk (30d)", fmtEur(data.stressed_risk_eur)],
        ["Incremental Risk Δ", `${data.delta_risk_eur >= 0 ? "+" : ""}${fmtEur(data.delta_risk_eur)}`],
        ["Stockout SKUs (Base → Sim)", `${data.baseline_stockout_skus} → ${data.stressed_stockout_skus}`],
        ["Est. Mitigation POs", fmtEur(data.total_mitigation_eur)],
      ];
      tiles.forEach(([label, val]) => {
        const tile = el("div", "delta-tile");
        tile.appendChild(el("div", "impact-label", label));
        tile.appendChild(el("div", "delta-val", val));
        deltas.appendChild(tile);
      });
    }

    if (window.MeridianCharts && window.MeridianCharts.renderWhatIfChart) {
      window.MeridianCharts.renderWhatIfChart(data.top_impacted || []);
    }

    const tblBox = document.getElementById("whatIfTableBox");
    if (tblBox) {
      tblBox.textContent = "";
      const tbl = makeTable(
        [
          { label: "SKU" },
          { label: "Hub" },
          { label: "Region" },
          { label: "Base DOS", num: true },
          { label: "Sim DOS", num: true },
          { label: "Base Risk", num: true },
          { label: "Sim Risk", num: true },
          { label: "Mitigation Qty", num: true },
          { label: "Mitigation (€)", num: true },
        ],
        () =>
          (data.top_impacted || []).map((r) => {
            const tr = el("tr");
            tr.appendChild(el("td", "sticky-col", r.sku_id));
            tr.appendChild(el("td", "mono", r.hub_code));
            tr.appendChild(el("td", "mono", r.supplier_region));
            tr.appendChild(el("td", "num", `${r.baseline_dos}d`));
            tr.appendChild(el("td", "num", `${r.stressed_dos}d`));
            tr.appendChild(el("td", "num", fmtEur(r.baseline_risk_eur)));
            tr.appendChild(el("td", "num", fmtEur(r.stressed_risk_eur)));
            tr.appendChild(el("td", "num", r.mitigation_qty));
            tr.appendChild(el("td", "num", fmtEur(r.mitigation_eur)));
            return tr;
          }),
        "No stockout exposure under these parameters."
      );
      tblBox.appendChild(tbl.firstChild);
    }
  }

  function renderOpsDocs(data, filterText) {
    // RACI
    const raciBox = document.getElementById("docs-raci");
    if (raciBox) {
      raciBox.textContent = "";
      raciBox.appendChild(el("p", "text-muted-sm", "R = Responsible · A = Accountable · C = Consulted · I = Informed. Maker-Checker requires the approver role to differ from the creator role."));
      raciBox.appendChild(
        makeTable(
          [
            { label: "Process / Control" },
            { label: "Ops Coordinator" },
            { label: "Procurement Approver" },
            { label: "Systems Admin" },
            { label: "Rule Engine" },
          ],
          () =>
            (data.raci || []).map((r) => {
              const tr = el("tr");
              tr.appendChild(el("td", "sticky-col", r.process));
              tr.appendChild(el("td", "mono", r.ops));
              tr.appendChild(el("td", "mono", r.proc));
              tr.appendChild(el("td", "mono", r.admin));
              tr.appendChild(el("td", "mono", r.sys));
              return tr;
            }),
          ""
        )
      );
    }

    // SOPs
    const sopsBox = document.getElementById("docs-sops");
    if (sopsBox) {
      sopsBox.textContent = "";
      (data.sops || []).forEach((s) => {
        const card = el("div", "sop-card stack-sm");
        const head = el("div", "row-between");
        head.appendChild(el("strong", "", `${s.code} · ${s.exc_type}`));
        head.appendChild(el("span", "badge badge-info", `SLA: ${s.sla}`));
        card.appendChild(head);
        card.appendChild(el("p", "text-body-sm", s.steps));
        sopsBox.appendChild(card);
      });
    }

    // Auto Data Dictionary
    const dictBox = document.getElementById("docs-dictionary");
    if (dictBox) {
      dictBox.textContent = "";
      const searchRow = el("div", "row-between");
      const inp = el("input", "input-sm search-input");
      inp.type = "search";
      inp.placeholder = "Search tables, views, or column names…";
      inp.value = filterText || "";
      inp.setAttribute("aria-label", "Search data dictionary");
      inp.addEventListener("input", () => renderDictionaryItems(listWrap, data.dictionary || [], inp.value));
      searchRow.appendChild(el("p", "text-muted-sm", "Queried dynamically via SQLite PRAGMA table_info & foreign_key_list."));
      searchRow.appendChild(inp);
      dictBox.appendChild(searchRow);
      const listWrap = el("div", "dict-grid");
      renderDictionaryItems(listWrap, data.dictionary || [], filterText || "");
      dictBox.appendChild(listWrap);
    }
  }

  function renderDictionaryItems(container, items, qRaw) {
    container.textContent = "";
    const q = (qRaw || "").trim().toLowerCase();
    const filtered = items.filter((item) => {
      if (!q) return true;
      if (item.name.toLowerCase().includes(q)) return true;
      return item.columns.some((c) => c.name.toLowerCase().includes(q));
    });
    filtered.forEach((item) => {
      const det = el("details", "schema-item");
      const sum = el("summary");
      const left = el("span", "", `${item.type.toUpperCase()} · ${item.name}`);
      const right = el("span", "nav-count", item.row_count !== null ? `${item.row_count} rows · ${item.columns.length} cols` : `${item.columns.length} cols`);
      sum.appendChild(left);
      sum.appendChild(right);
      det.appendChild(sum);
      const body = el("div", "schema-cols");
      item.columns.forEach((c) => {
        const flags = [c.pk ? "PK" : "", c.notnull ? "NOT NULL" : "", c.fk ? `FK -> ${c.fk}` : ""].filter(Boolean).join(" · ");
        body.appendChild(el("div", "", `${c.name} (${c.type})${flags ? " — " + flags : ""}`));
      });
      det.appendChild(body);
      container.appendChild(det);
    });
  }

  window.MeridianOpsViews = {
    renderReplenishment,
    renderSync,
    renderBatchTimeline,
    renderWhatIf,
    renderOpsDocs,
    statusBadge,
    el,
  };
})();
