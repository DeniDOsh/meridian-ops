-- Meridian Ops — 10 Analytical SQL Views (Dual-Runtime SQLite)
-- Uses deterministic SQRT() and CEIL() UDFs registered by meridian.db.
-- Anchors all date windows to governance_rules.rule_text ('sim_business_date').

DROP VIEW IF EXISTS v_executive_kpis;
DROP VIEW IF EXISTS v_replenishment_candidates;
DROP VIEW IF EXISTS v_forecast_accuracy;
DROP VIEW IF EXISTS v_three_way_match;
DROP VIEW IF EXISTS v_monthly_demand_trend;
DROP VIEW IF EXISTS v_reconciliation_queue;
DROP VIEW IF EXISTS v_hub_performance;
DROP VIEW IF EXISTS v_supplier_otif_scorecard;
DROP VIEW IF EXISTS v_abc_xyz_matrix;
DROP VIEW IF EXISTS v_inventory_health;

-- 1. Inventory Health (SKU x Hub) with Dynamic SS, ROP, NIP & 30d Risk
CREATE VIEW v_inventory_health AS
WITH anchor AS (
    SELECT COALESCE(rule_text, '2026-12-28') AS as_of_date
    FROM governance_rules
    WHERE rule_key = 'sim_business_date'
),
rules AS (
    SELECT
        MAX(CASE WHEN rule_key = 'target_service_level_pct' THEN rule_value END) AS svc_pct,
        MAX(CASE WHEN rule_key = 'demand_source' THEN rule_value END) AS demand_source,
        MAX(CASE WHEN rule_key = 'erp_wms_variance_pct' THEN rule_value END) AS var_pct_tol,
        MAX(CASE WHEN rule_key = 'erp_wms_variance_eur' THEN rule_value END) AS var_eur_tol
    FROM governance_rules
),
daily_90 AS (
    SELECT
        o.sku_id,
        o.hub_code,
        o.order_date,
        SUM(o.ordered_qty) AS qty_day
    FROM sales_orders_daily o
    CROSS JOIN anchor a
    WHERE o.order_date >= date(a.as_of_date, '-89 days')
      AND o.order_date <= a.as_of_date
    GROUP BY o.sku_id, o.hub_code, o.order_date
),
hist_stats AS (
    SELECT
        sku_id,
        hub_code,
        SUM(qty_day) / 90.0 AS hist_mu_d,
        SQRT(MAX(0.0, (SUM(qty_day * qty_day) / 90.0) - ((SUM(qty_day) / 90.0) * (SUM(qty_day) / 90.0)))) AS hist_sigma_d
    FROM daily_90
    GROUP BY sku_id, hub_code
),
latest_fc AS (
    SELECT f.sku_id, f.hub_code, f.forecast_daily_qty, f.forecast_std_daily, f.mape_pct, f.model_name
    FROM sku_forecasts f
    INNER JOIN (
        SELECT sku_id, hub_code, MAX(as_of_date) AS max_date
        FROM sku_forecasts
        GROUP BY sku_id, hub_code
    ) m ON f.sku_id = m.sku_id AND f.hub_code = m.hub_code AND f.as_of_date = m.max_date
),
base AS (
    SELECT
        e.sku_id,
        s.sku_name,
        s.category,
        s.is_critical,
        e.hub_code,
        w.hub_name,
        s.primary_supplier_id AS supplier_id,
        sup.supplier_name,
        sup.region AS supplier_region,
        sup.contract_lead_days AS lead_days,
        sup.lead_time_std_days AS lead_std_days,
        s.unit_cost_eur,
        s.unit_price_eur,
        s.moq_units,
        s.order_multiple,
        s.vat_rate,
        e.on_hand_qty AS erp_on_hand_qty,
        e.allocated_qty,
        e.on_order_qty,
        COALESCE(wm.physical_qty, 0) AS wms_physical_qty,
        COALESCE(wm.damaged_qty, 0) AS wms_damaged_qty,
        COALESCE(wm.quarantine_qty, 0) AS wms_quarantine_qty,
        wm.bin_location,
        e.last_sync_ts,
        wm.last_scan_ts,
        CASE
            WHEN COALESCE(r.demand_source, 1) >= 0.5 AND lf.forecast_daily_qty IS NOT NULL
                THEN lf.forecast_daily_qty
            ELSE COALESCE(h.hist_mu_d, 0.0)
        END AS mu_d,
        CASE
            WHEN COALESCE(r.demand_source, 1) >= 0.5 AND lf.forecast_std_daily IS NOT NULL
                THEN lf.forecast_std_daily
            ELSE COALESCE(h.hist_sigma_d, 0.0)
        END AS sigma_d,
        CASE
            WHEN COALESCE(r.svc_pct, 95) >= 99 THEN 2.33
            WHEN COALESCE(r.svc_pct, 95) >= 98 THEN 2.05
            WHEN COALESCE(r.svc_pct, 95) >= 95 THEN 1.65
            WHEN COALESCE(r.svc_pct, 95) >= 90 THEN 1.28
            ELSE 1.04
        END AS z_score,
        COALESCE(r.var_pct_tol, 2.0) AS var_pct_tol,
        COALESCE(r.var_eur_tol, 500.0) AS var_eur_tol,
        COALESCE(lf.mape_pct, 0.0) AS mape_pct,
        COALESCE(lf.model_name, 'SES') AS forecast_model
    FROM inventory_erp e
    INNER JOIN skus s ON s.sku_id = e.sku_id
    INNER JOIN warehouses w ON w.hub_code = e.hub_code
    INNER JOIN suppliers sup ON sup.supplier_id = s.primary_supplier_id
    LEFT JOIN inventory_wms wm ON wm.sku_id = e.sku_id AND wm.hub_code = e.hub_code
    LEFT JOIN hist_stats h ON h.sku_id = e.sku_id AND h.hub_code = e.hub_code
    LEFT JOIN latest_fc lf ON lf.sku_id = e.sku_id AND lf.hub_code = e.hub_code
    CROSS JOIN rules r
),
calc AS (
    SELECT
        *,
        CAST(CEIL(z_score * SQRT(MAX(0.0, lead_days * sigma_d * sigma_d + mu_d * mu_d * lead_std_days * lead_std_days))) AS INTEGER) AS safety_stock,
        (erp_on_hand_qty - allocated_qty + on_order_qty) AS nip,
        (wms_physical_qty - erp_on_hand_qty) AS erp_wms_delta_qty,
        ROUND(ABS(wms_physical_qty - erp_on_hand_qty) * unit_cost_eur, 2) AS erp_wms_variance_eur,
        ROUND(
            CASE WHEN erp_on_hand_qty > 0 THEN 100.0 * ABS(wms_physical_qty - erp_on_hand_qty) / erp_on_hand_qty
                 WHEN wms_physical_qty > 0 THEN 100.0
                 ELSE 0.0
            END, 2
        ) AS erp_wms_variance_pct
    FROM base
)
SELECT
    sku_id,
    sku_name,
    category,
    is_critical,
    hub_code,
    hub_name,
    supplier_id,
    supplier_name,
    supplier_region,
    lead_days,
    lead_std_days,
    unit_cost_eur,
    unit_price_eur,
    moq_units,
    order_multiple,
    vat_rate,
    erp_on_hand_qty,
    wms_physical_qty,
    wms_damaged_qty,
    wms_quarantine_qty,
    allocated_qty,
    on_order_qty,
    bin_location,
    ROUND(mu_d, 2) AS mu_d,
    ROUND(sigma_d, 2) AS sigma_d,
    z_score,
    safety_stock,
    CAST(CEIL(mu_d * lead_days) AS INTEGER) + safety_stock AS rop,
    nip,
    ROUND(CASE WHEN mu_d > 0.01 THEN MAX(0, wms_physical_qty - allocated_qty) / mu_d ELSE 999.0 END, 1) AS days_of_supply,
    ROUND(
        MAX(0, CAST(CEIL(30.0 * mu_d) AS INTEGER) - MAX(0, wms_physical_qty + on_order_qty - allocated_qty)) * unit_price_eur,
        2
    ) AS stockout_risk_30d_eur,
    ROUND(wms_physical_qty * unit_cost_eur, 2) AS inventory_value_eur,
    erp_wms_delta_qty,
    erp_wms_variance_eur,
    erp_wms_variance_pct,
    CASE
        WHEN erp_wms_variance_pct > var_pct_tol OR erp_wms_variance_eur > var_eur_tol THEN 1
        ELSE 0
    END AS has_variance_flag,
    mape_pct,
    forecast_model,
    last_sync_ts,
    last_scan_ts,
    CASE
        WHEN MAX(0, CAST(CEIL(30.0 * mu_d) AS INTEGER) - MAX(0, wms_physical_qty + on_order_qty - allocated_qty)) > 0
            THEN 'STOCKOUT_RISK'
        WHEN nip <= (CAST(CEIL(mu_d * lead_days) AS INTEGER) + safety_stock)
            THEN 'REORDER_DUE'
        WHEN mu_d > 0.01 AND (wms_physical_qty - allocated_qty) / mu_d > MAX(90.0, lead_days * 2.5)
            THEN 'EXCESS'
        ELSE 'HEALTHY'
    END AS health_status
FROM calc;

-- 2. ABC / XYZ Inventory Segmentation Matrix (Window Functions)
CREATE VIEW v_abc_xyz_matrix AS
WITH daily_sku AS (
    SELECT
        o.sku_id,
        o.order_date,
        SUM(o.ordered_qty) AS qty_day,
        SUM(o.shipped_qty * o.unit_price_eur) AS rev_day
    FROM sales_orders_daily o
    GROUP BY o.sku_id, o.order_date
),
sku_agg AS (
    SELECT
        s.sku_id,
        s.sku_name,
        s.category,
        COALESCE(SUM(d.qty_day), 0) AS total_units,
        ROUND(COALESCE(SUM(d.rev_day), 0), 2) AS annual_revenue_eur,
        COALESCE(SUM(d.qty_day), 0) / 365.0 AS avg_day_qty,
        SQRT(MAX(0.0, (COALESCE(SUM(d.qty_day * d.qty_day), 0) / 365.0) - ((COALESCE(SUM(d.qty_day), 0) / 365.0) * (COALESCE(SUM(d.qty_day), 0) / 365.0)))) AS std_day_qty
    FROM skus s
    LEFT JOIN daily_sku d ON d.sku_id = s.sku_id
    GROUP BY s.sku_id, s.sku_name, s.category
),
ranked AS (
    SELECT
        *,
        ROUND(
            100.0 * SUM(annual_revenue_eur) OVER (ORDER BY annual_revenue_eur DESC, sku_id ASC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
            / NULLIF(SUM(annual_revenue_eur) OVER (), 0),
            2
        ) AS cum_revenue_pct,
        ROUND(CASE WHEN avg_day_qty > 0 THEN std_day_qty / avg_day_qty ELSE 2.0 END, 2) AS cv
    FROM sku_agg
)
SELECT
    sku_id,
    sku_name,
    category,
    total_units,
    annual_revenue_eur,
    cum_revenue_pct,
    cv,
    CASE
        WHEN cum_revenue_pct <= 80.0 THEN 'A'
        WHEN cum_revenue_pct <= 95.0 THEN 'B'
        ELSE 'C'
    END AS abc_class,
    CASE
        WHEN cv <= 0.65 THEN 'X'
        WHEN cv <= 1.20 THEN 'Y'
        ELSE 'Z'
    END AS xyz_class,
    (CASE WHEN cum_revenue_pct <= 80.0 THEN 'A' WHEN cum_revenue_pct <= 95.0 THEN 'B' ELSE 'C' END) ||
    (CASE WHEN cv <= 0.65 THEN 'X' WHEN cv <= 1.20 THEN 'Y' ELSE 'Z' END) AS abc_xyz_class
FROM ranked;

-- 3. Supplier OTIF Scorecard & Lead-Time Drift
CREATE VIEW v_supplier_otif_scorecard AS
WITH otif_rule AS (
    SELECT COALESCE(rule_value, 88.0) AS otif_alert_pct
    FROM governance_rules
    WHERE rule_key = 'supplier_otif_alert_pct'
),
receipt_metrics AS (
    SELECT
        a.supplier_id,
        COUNT(*) AS receipt_count,
        SUM(CASE WHEN a.actual_receipt_date <= a.promised_date THEN 1 ELSE 0 END) AS on_time_count,
        SUM(CASE WHEN a.quality_passed_qty >= po.ordered_qty THEN 1 ELSE 0 END) AS in_full_count,
        SUM(CASE WHEN a.actual_receipt_date <= a.promised_date AND a.quality_passed_qty >= po.ordered_qty THEN 1 ELSE 0 END) AS otif_count,
        AVG(julianday(a.actual_receipt_date) - julianday(a.promised_date)) AS avg_lead_drift_days,
        SUM(po.total_excl_vat_eur) AS total_spend_eur
    FROM asn_receipts a
    INNER JOIN purchase_orders po ON po.po_id = a.po_id
    WHERE a.is_duplicate = 0
    GROUP BY a.supplier_id
)
SELECT
    sup.supplier_id,
    sup.supplier_name,
    sup.region,
    sup.country,
    sup.contract_lead_days,
    COALESCE(rm.receipt_count, 0) AS receipt_count,
    ROUND(100.0 * COALESCE(rm.on_time_count, 0) / NULLIF(rm.receipt_count, 0), 1) AS on_time_pct,
    ROUND(100.0 * COALESCE(rm.in_full_count, 0) / NULLIF(rm.receipt_count, 0), 1) AS in_full_pct,
    ROUND(100.0 * COALESCE(rm.otif_count, 0) / NULLIF(rm.receipt_count, 0), 1) AS otif_pct,
    ROUND(COALESCE(rm.avg_lead_drift_days, 0.0), 1) AS avg_lead_drift_days,
    ROUND(COALESCE(rm.total_spend_eur, 0.0), 2) AS total_spend_eur,
    RANK() OVER (ORDER BY COALESCE(100.0 * rm.otif_count / NULLIF(rm.receipt_count, 0), 0.0) DESC, sup.supplier_id ASC) AS otif_rank,
    r.otif_alert_pct,
    CASE
        WHEN COALESCE(100.0 * rm.otif_count / NULLIF(rm.receipt_count, 0), 0.0) < r.otif_alert_pct THEN 1
        ELSE 0
    END AS is_below_otif_alert
FROM suppliers sup
LEFT JOIN receipt_metrics rm ON rm.supplier_id = sup.supplier_id
CROSS JOIN otif_rule r;

-- 4. Hub Performance (RTM / EIN / ANR)
CREATE VIEW v_hub_performance AS
WITH sales_hub AS (
    SELECT
        hub_code,
        SUM(ordered_qty) AS total_ordered,
        SUM(shipped_qty) AS total_shipped,
        SUM(shipped_qty * unit_price_eur) AS total_revenue_eur
    FROM sales_orders_daily
    GROUP BY hub_code
),
inv_hub AS (
    SELECT
        hub_code,
        COUNT(*) AS sku_count,
        SUM(wms_physical_qty) AS total_units,
        SUM(inventory_value_eur) AS working_capital_eur,
        ROUND(SUM(CASE WHEN health_status = 'EXCESS' THEN inventory_value_eur ELSE 0.0 END), 2) AS excess_inventory_eur,
        SUM(stockout_risk_30d_eur) AS stockout_risk_30d_eur,
        SUM(CASE WHEN health_status = 'STOCKOUT_RISK' THEN 1 ELSE 0 END) AS stockout_risk_skus,
        SUM(CASE WHEN health_status = 'REORDER_DUE' THEN 1 ELSE 0 END) AS reorder_due_skus
    FROM v_inventory_health
    GROUP BY hub_code
),
exc_hub AS (
    SELECT
        hub_code,
        COUNT(*) AS open_exceptions
    FROM reconciliation_exceptions
    WHERE status = 'OPEN' AND hub_code IS NOT NULL
    GROUP BY hub_code
)
SELECT
    w.hub_code,
    w.hub_name,
    w.city,
    w.country,
    w.pallet_capacity,
    COALESCE(ih.sku_count, 0) AS sku_count,
    ROUND(100.0 * COALESCE(sh.total_shipped, 0) / NULLIF(sh.total_ordered, 0), 2) AS fill_rate_pct,
    ROUND(COALESCE(sh.total_revenue_eur, 0.0), 2) AS annual_revenue_eur,
    ROUND(COALESCE(ih.working_capital_eur, 0.0), 2) AS working_capital_eur,
    COALESCE(ih.excess_inventory_eur, 0.0) AS excess_inventory_eur,
    ROUND(COALESCE(ih.stockout_risk_30d_eur, 0.0), 2) AS stockout_risk_30d_eur,
    COALESCE(ih.stockout_risk_skus, 0) AS stockout_risk_skus,
    COALESCE(ih.reorder_due_skus, 0) AS reorder_due_skus,
    COALESCE(eh.open_exceptions, 0) AS open_exceptions,
    -- Assumes average 18 industrial SKU units per standard Euro-pallet
    ROUND(MIN(100.0, 100.0 * (COALESCE(ih.total_units, 0) / 18.0) / NULLIF(w.pallet_capacity, 0)), 1) AS pallet_utilization_pct
FROM warehouses w
LEFT JOIN sales_hub sh ON sh.hub_code = w.hub_code
LEFT JOIN inv_hub ih ON ih.hub_code = w.hub_code
LEFT JOIN exc_hub eh ON eh.hub_code = w.hub_code;

-- 5. MRP Replenishment Candidates & Earned-Autonomy Routing
CREATE VIEW v_replenishment_candidates AS
WITH rules AS (
    SELECT
        MAX(CASE WHEN rule_key = 'review_cycle_days' THEN rule_value END) AS review_days,
        MAX(CASE WHEN rule_key = 'po_auto_approve_eur' THEN rule_value END) AS auto_cap_eur
    FROM governance_rules
),
cand AS (
    SELECT
        ih.sku_id,
        ih.sku_name,
        ih.hub_code,
        ih.hub_name,
        ih.supplier_id,
        ih.supplier_name,
        ih.supplier_region,
        ih.lead_days,
        ih.mu_d,
        ih.safety_stock,
        ih.rop,
        ih.nip,
        ih.moq_units,
        ih.order_multiple,
        ih.unit_cost_eur,
        ih.vat_rate,
        ih.stockout_risk_30d_eur,
        CAST(
            CEIL(
                MAX(ih.moq_units, (ih.mu_d * COALESCE(r.review_days, 14) + ih.rop) - ih.nip)
                / (1.0 * ih.order_multiple)
            ) AS INTEGER
        ) * ih.order_multiple AS recommended_qty,
        COALESCE(r.auto_cap_eur, 2500.0) AS auto_cap_eur
    FROM v_inventory_health ih
    CROSS JOIN rules r
    WHERE ih.nip <= ih.rop
)
SELECT
    sku_id,
    sku_name,
    hub_code,
    hub_name,
    supplier_id,
    supplier_name,
    supplier_region,
    lead_days,
    mu_d,
    safety_stock,
    rop,
    nip,
    moq_units,
    order_multiple,
    recommended_qty,
    unit_cost_eur,
    ROUND(recommended_qty * unit_cost_eur, 2) AS est_po_excl_vat_eur,
    ROUND(recommended_qty * unit_cost_eur * (1.0 + vat_rate), 2) AS est_po_incl_vat_eur,
    stockout_risk_30d_eur,
    CASE
        WHEN (recommended_qty * unit_cost_eur) < auto_cap_eur THEN 'AUTO_APPROVE'
        ELSE 'APPROVAL_REQUIRED'
    END AS approval_route
FROM cand;

-- 6. Unified Reconciliation & Exception Queue
CREATE VIEW v_reconciliation_queue AS
SELECT
    ex.exc_id,
    ex.run_id,
    ex.detected_ts,
    ex.exc_type,
    ex.severity,
    CASE ex.severity
        WHEN 'CRITICAL' THEN 1
        WHEN 'HIGH' THEN 2
        WHEN 'MEDIUM' THEN 3
        ELSE 4
    END AS severity_rank,
    ex.hub_code,
    w.hub_name,
    ex.sku_id,
    s.sku_name,
    ex.ref_id,
    ex.erp_qty,
    ex.wms_qty,
    ex.variance_eur,
    ex.status,
    ex.resolution_action,
    ex.resolved_by_role,
    ex.resolved_ts,
    ex.note
FROM reconciliation_exceptions ex
LEFT JOIN warehouses w ON w.hub_code = ex.hub_code
LEFT JOIN skus s ON s.sku_id = ex.sku_id;

-- 7. Monthly Demand Trend w/ MoM Delta % & 3-Month Moving Average
CREATE VIEW v_monthly_demand_trend AS
WITH monthly AS (
    SELECT
        strftime('%Y-%m', order_date) AS month,
        hub_code,
        SUM(ordered_qty) AS ordered_units,
        SUM(shipped_qty) AS shipped_units,
        ROUND(SUM(ordered_qty * unit_price_eur), 2) AS ordered_revenue_eur,
        ROUND(SUM(shipped_qty * unit_price_eur), 2) AS shipped_revenue_eur
    FROM sales_orders_daily
    GROUP BY strftime('%Y-%m', order_date), hub_code
)
SELECT
    month,
    hub_code,
    ordered_units,
    shipped_units,
    ordered_revenue_eur,
    shipped_revenue_eur,
    ROUND(100.0 * shipped_units / NULLIF(ordered_units, 0), 2) AS fill_rate_pct,
    ROUND(
        100.0 * (ordered_revenue_eur - LAG(ordered_revenue_eur) OVER (PARTITION BY hub_code ORDER BY month))
        / NULLIF(LAG(ordered_revenue_eur) OVER (PARTITION BY hub_code ORDER BY month), 0),
        1
    ) AS mom_delta_pct,
    ROUND(
        AVG(ordered_revenue_eur) OVER (
            PARTITION BY hub_code
            ORDER BY month
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ),
        2
    ) AS ma3_revenue_eur
FROM monthly;

-- 8. Three-Way Match (PO <-> Goods Receipt/ASN <-> Supplier Invoice)
CREATE VIEW v_three_way_match AS
WITH tol AS (
    SELECT COALESCE(rule_value, 3.0) AS price_tol_pct
    FROM governance_rules
    WHERE rule_key = 'invoice_price_tolerance_pct'
),
calc AS (
    SELECT
        i.invoice_id,
        i.invoice_date,
        i.po_id,
        i.asn_id,
        po.hub_code,
        po.sku_id,
        s.sku_name,
        i.supplier_id,
        sup.supplier_name,
        po.ordered_qty AS po_qty,
        COALESCE(a.quality_passed_qty, 0) AS gr_passed_qty,
        i.billed_qty,
        po.unit_cost_eur AS po_unit_cost_eur,
        i.billed_unit_cost_eur,
        ROUND(100.0 * (i.billed_unit_cost_eur - po.unit_cost_eur) / NULLIF(po.unit_cost_eur, 0), 2) AS price_var_pct,
        (i.billed_qty - COALESCE(a.quality_passed_qty, 0)) AS qty_var,
        ROUND(ABS(i.total_excl_vat_eur - (COALESCE(a.quality_passed_qty, 0) * po.unit_cost_eur)), 2) AS exposure_eur,
        i.total_excl_vat_eur,
        i.vat_amount_eur,
        i.total_incl_vat_eur,
        t.price_tol_pct,
        i.match_status AS raw_status,
        i.hold_reason AS stored_reason
    FROM supplier_invoices i
    INNER JOIN purchase_orders po ON po.po_id = i.po_id
    INNER JOIN skus s ON s.sku_id = po.sku_id
    INNER JOIN suppliers sup ON sup.supplier_id = i.supplier_id
    LEFT JOIN asn_receipts a ON a.asn_id = i.asn_id
    CROSS JOIN tol t
)
SELECT
    invoice_id,
    invoice_date,
    po_id,
    asn_id,
    hub_code,
    sku_id,
    sku_name,
    supplier_id,
    supplier_name,
    po_qty,
    gr_passed_qty,
    billed_qty,
    po_unit_cost_eur,
    billed_unit_cost_eur,
    price_var_pct,
    qty_var,
    exposure_eur,
    total_excl_vat_eur,
    vat_amount_eur,
    total_incl_vat_eur,
    price_tol_pct,
    CASE
        WHEN raw_status = 'APPROVED_PAY' THEN 'APPROVED_PAY'
        WHEN asn_id IS NULL THEN 'NO_GR_HOLD'
        WHEN ABS(price_var_pct) > price_tol_pct THEN 'PRICE_HOLD'
        WHEN qty_var > 0 THEN 'QTY_HOLD'
        ELSE 'MATCHED'
    END AS match_status,
    CASE
        WHEN raw_status = 'APPROVED_PAY' THEN stored_reason
        WHEN asn_id IS NULL THEN 'Supplier invoice received before matching Goods Receipt (GR/ASN)'
        WHEN ABS(price_var_pct) > price_tol_pct THEN printf('Unit price variance %+.1f%% exceeds %.1f%% tolerance', price_var_pct, price_tol_pct)
        WHEN qty_var > 0 THEN printf('Billed %d units vs %d quality-passed GR units', billed_qty, gr_passed_qty)
        ELSE NULL
    END AS hold_reason
FROM calc;

-- 9. Demand Forecast Accuracy (MAPE & Bias vs ABC/XYZ Class)
CREATE VIEW v_forecast_accuracy AS
WITH anchor AS (
    SELECT COALESCE(rule_text, '2026-12-28') AS as_of_date
    FROM governance_rules
    WHERE rule_key = 'sim_business_date'
)
SELECT
    f.sku_id,
    s.sku_name,
    s.category,
    f.hub_code,
    ax.abc_class,
    ax.xyz_class,
    ax.abc_xyz_class,
    f.as_of_date,
    ROUND(f.forecast_daily_qty, 2) AS forecast_daily_qty,
    ROUND(f.forecast_std_daily, 2) AS forecast_std_daily,
    ROUND(f.mape_pct, 1) AS mape_pct,
    ROUND(f.bias_pct, 1) AS bias_pct,
    f.model_name,
    f.alpha_param
FROM sku_forecasts f
INNER JOIN skus s ON s.sku_id = f.sku_id
INNER JOIN v_abc_xyz_matrix ax ON ax.sku_id = f.sku_id
CROSS JOIN anchor a
WHERE f.as_of_date = (
    SELECT MAX(f2.as_of_date)
    FROM sku_forecasts f2
    WHERE f2.sku_id = f.sku_id AND f2.hub_code = f.hub_code AND f2.as_of_date <= a.as_of_date
);

-- 10. Executive KPIs + Automation Impact ROI Strip (Single-Row Network Snapshot)
CREATE VIEW v_executive_kpis AS
WITH anchor AS (
    SELECT COALESCE(rule_text, '2026-12-28') AS as_of_date
    FROM governance_rules
    WHERE rule_key = 'sim_business_date'
),
sales AS (
    SELECT
        ROUND(100.0 * SUM(shipped_qty) / NULLIF(SUM(ordered_qty), 0), 2) AS fill_rate_pct,
        ROUND(SUM(shipped_qty * unit_price_eur), 2) AS annual_revenue_eur,
        COUNT(*) AS sales_row_count
    FROM sales_orders_daily
),
inv AS (
    SELECT
        ROUND(SUM(inventory_value_eur), 2) AS working_capital_eur,
        ROUND(SUM(CASE WHEN health_status = 'EXCESS' THEN inventory_value_eur ELSE 0.0 END), 2) AS excess_inventory_eur,
        ROUND(SUM(stockout_risk_30d_eur), 2) AS stockout_risk_30d_eur,
        SUM(CASE WHEN health_status = 'STOCKOUT_RISK' THEN 1 ELSE 0 END) AS stockout_risk_skus,
        SUM(CASE WHEN health_status = 'REORDER_DUE' THEN 1 ELSE 0 END) AS reorder_due_skus,
        SUM(CASE WHEN health_status = 'EXCESS' THEN 1 ELSE 0 END) AS excess_skus
    FROM v_inventory_health
),
otif AS (
    SELECT
        ROUND(AVG(otif_pct), 1) AS supplier_otif_pct,
        SUM(is_below_otif_alert) AS suppliers_below_alert
    FROM v_supplier_otif_scorecard
),
exc AS (
    SELECT
        SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END) AS open_exceptions_count,
        SUM(CASE WHEN status = 'OPEN' AND severity = 'CRITICAL' THEN 1 ELSE 0 END) AS open_critical_exceptions,
        COUNT(*) AS exceptions_auto_caught
    FROM reconciliation_exceptions
),
po AS (
    SELECT
        SUM(CASE WHEN status = 'PENDING_APPROVAL' THEN 1 ELSE 0 END) AS pending_po_approvals,
        SUM(CASE WHEN status = 'AUTO_APPROVED' OR approved_by_role = 'SYSTEM_RULE' THEN 1 ELSE 0 END) AS touchless_pos,
        COUNT(*) AS total_pos,
        ROUND(
            100.0 * SUM(CASE WHEN status = 'AUTO_APPROVED' OR approved_by_role = 'SYSTEM_RULE' THEN 1 ELSE 0 END)
            / NULLIF(COUNT(*), 0),
            1
        ) AS touchless_po_rate_pct
    FROM purchase_orders
),
twm AS (
    SELECT
        SUM(CASE WHEN match_status IN ('PRICE_HOLD', 'QTY_HOLD', 'NO_GR_HOLD') THEN 1 ELSE 0 END) AS three_way_holds_count,
        ROUND(SUM(CASE WHEN match_status IN ('PRICE_HOLD', 'QTY_HOLD', 'NO_GR_HOLD') THEN exposure_eur ELSE 0 END), 2) AS three_way_exposure_eur
    FROM v_three_way_match
),
fc AS (
    SELECT ROUND(AVG(mape_pct), 1) AS avg_forecast_mape_pct
    FROM v_forecast_accuracy
)
SELECT
    a.as_of_date,
    s.fill_rate_pct,
    s.annual_revenue_eur,
    s.sales_row_count,
    o.supplier_otif_pct,
    COALESCE(o.suppliers_below_alert, 0) AS suppliers_below_alert,
    inv.stockout_risk_30d_eur,
    inv.working_capital_eur,
    inv.excess_inventory_eur,
    inv.stockout_risk_skus,
    inv.reorder_due_skus,
    inv.excess_skus,
    COALESCE(e.open_exceptions_count, 0) AS open_exceptions_count,
    COALESCE(e.open_critical_exceptions, 0) AS open_critical_exceptions,
    COALESCE(p.pending_po_approvals, 0) AS pending_po_approvals,
    COALESCE(t.three_way_holds_count, 0) AS three_way_holds_count,
    COALESCE(t.three_way_exposure_eur, 0.0) AS three_way_exposure_eur,
    COALESCE(f.avg_forecast_mape_pct, 0.0) AS avg_forecast_mape_pct,
    -- Auditable Automation Impact Metrics (no unexplained fudge constants)
    COALESCE(p.touchless_po_rate_pct, 0.0) AS touchless_po_rate_pct,
    COALESCE(e.exceptions_auto_caught, 0) AS exceptions_auto_caught,
    -- Assumes 10 min manual work avoided per touchless PO (weekly avg over 52 wks) + 15 min per auto-triaged open exception
    ROUND(((COALESCE(p.touchless_pos, 0) * 10.0 / 60.0) / 52.0) + (COALESCE(e.open_exceptions_count, 0) * 15.0 / 60.0), 1) AS est_hours_saved_wk
FROM anchor a
CROSS JOIN sales s
CROSS JOIN inv
CROSS JOIN otif o
CROSS JOIN exc e
CROSS JOIN po p
CROSS JOIN twm t
CROSS JOIN fc f;
