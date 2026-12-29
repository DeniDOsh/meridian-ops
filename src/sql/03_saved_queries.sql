DELETE FROM saved_sql_queries;

INSERT INTO saved_sql_queries (query_id, title, category, description, sql_text) VALUES
(
    'Q01',
    'Executive KPIs & Impact Strip',
    'Executive BI',
    'Single-row network rollup across Fill Rate, Supplier OTIF, Stockout Risk, dynamic 3-Way Match holds, and auditable impact metrics.',
    'SELECT * FROM v_executive_kpis;'
),
(
    'Q02',
    'Top 15 Stockout Risks (Benelux Hubs)',
    'Inventory Risk',
    'Ranks SKU x Hub combinations by 30-day projected stockout revenue at risk with dynamic Safety Stock, ROP, and Days of Supply.',
    'SELECT sku_id, sku_name, hub_code, supplier_region, wms_physical_qty, on_order_qty, rop, safety_stock, days_of_supply, stockout_risk_30d_eur, health_status
FROM v_inventory_health
ORDER BY stockout_risk_30d_eur DESC, days_of_supply ASC
LIMIT 15;'
),
(
    'Q03',
    'ABC / XYZ Segmentation Summary',
    'Analytics',
    'Uses a cumulative revenue window function (SUM OVER) and full 365-day demand coefficient of variation (CV) to group all 60 SKUs.',
    'SELECT abc_xyz_class, COUNT(*) AS sku_count, ROUND(SUM(annual_revenue_eur), 2) AS revenue_eur, ROUND(AVG(cv), 2) AS avg_cv
FROM v_abc_xyz_matrix
GROUP BY abc_xyz_class
ORDER BY revenue_eur DESC;'
),
(
    'Q04',
    'Supplier OTIF Scorecard & Drift',
    'Procurement',
    'Ranks all 12 EU/Asia suppliers by On-Time In-Full % and flags vendors breaching the live governance OTIF alert rule.',
    'SELECT otif_rank, supplier_id, supplier_name, region, country, contract_lead_days, receipt_count, on_time_pct, in_full_pct, otif_pct, avg_lead_drift_days, is_below_otif_alert
FROM v_supplier_otif_scorecard
ORDER BY otif_rank ASC;'
),
(
    'Q05',
    'Three-Way Match Invoice Holds',
    'P2P Controls',
    'Exposes supplier invoices dynamically held for price variance, short-shipped Goods Receipt quantity, or missing GR/ASN.',
    'SELECT invoice_id, po_id, asn_id, hub_code, sku_id, supplier_name, po_qty, gr_passed_qty, billed_qty, price_var_pct, qty_var, exposure_eur, match_status, hold_reason
FROM v_three_way_match
WHERE match_status IN (''PRICE_HOLD'', ''QTY_HOLD'', ''NO_GR_HOLD'')
ORDER BY exposure_eur DESC;'
),
(
    'Q06',
    'MRP Replenishment & Auto-Approve Routing',
    'Automation',
    'Shows SKUs below Reorder Point rounded to MOQ / order multiple, split between AUTO_APPROVE and APPROVAL_REQUIRED.',
    'SELECT sku_id, hub_code, supplier_name, nip, rop, safety_stock, recommended_qty, est_po_excl_vat_eur, est_po_incl_vat_eur, approval_route
FROM v_replenishment_candidates
ORDER BY stockout_risk_30d_eur DESC, est_po_excl_vat_eur DESC;'
),
(
    'Q07',
    'Forecast Accuracy (WAPE & Bias) by Class',
    'Forecasting',
    'Evaluates pure-stdlib weekly Exponential Smoothing (SES) backtest error and bias across ABC/XYZ demand segments.',
    'SELECT abc_xyz_class, model_name, COUNT(*) AS series_count, ROUND(AVG(mape_pct), 1) AS avg_wape_pct, ROUND(AVG(bias_pct), 1) AS avg_bias_pct
FROM v_forecast_accuracy
GROUP BY abc_xyz_class, model_name
ORDER BY abc_xyz_class ASC;'
),
(
    'Q08',
    'Monthly Demand Trend + 3-Mo Moving Avg',
    'BI Trends',
    'Windowed LAG() month-over-month revenue delta and 3-month rolling average across Rotterdam, Eindhoven, and Antwerp.',
    'SELECT month, hub_code, ordered_units, shipped_units, fill_rate_pct, ordered_revenue_eur, mom_delta_pct, ma3_revenue_eur
FROM v_monthly_demand_trend
ORDER BY month DESC, hub_code ASC
LIMIT 36;'
);
