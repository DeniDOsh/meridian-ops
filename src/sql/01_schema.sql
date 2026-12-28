PRAGMA foreign_keys = ON;

-- 1. Warehouses (Benelux regional hubs)
CREATE TABLE IF NOT EXISTS warehouses (
    hub_code TEXT PRIMARY KEY CHECK (hub_code IN ('RTM', 'EIN', 'ANR')),
    hub_name TEXT NOT NULL,
    city TEXT NOT NULL,
    country TEXT NOT NULL CHECK (country IN ('NL', 'BE')),
    pallet_capacity INTEGER NOT NULL CHECK (pallet_capacity > 0),
    holding_cost_rate_annual REAL NOT NULL CHECK (holding_cost_rate_annual BETWEEN 0.05 AND 0.50)
);

-- 2. Suppliers (EU & Asia industrial vendors)
CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id TEXT PRIMARY KEY,
    supplier_name TEXT NOT NULL,
    region TEXT NOT NULL CHECK (region IN ('EU', 'ASIA')),
    country TEXT NOT NULL,
    contract_lead_days INTEGER NOT NULL CHECK (contract_lead_days > 0),
    lead_time_std_days REAL NOT NULL CHECK (lead_time_std_days >= 0),
    min_order_value_eur REAL NOT NULL CHECK (min_order_value_eur >= 0),
    payment_terms_days INTEGER NOT NULL CHECK (payment_terms_days >= 0),
    reliability_baseline REAL NOT NULL CHECK (reliability_baseline BETWEEN 0.0 AND 1.0),
    contact_email TEXT NOT NULL
);

-- 3. Material Master (SKUs)
CREATE TABLE IF NOT EXISTS skus (
    sku_id TEXT PRIMARY KEY,
    sku_name TEXT NOT NULL,
    category TEXT NOT NULL,
    primary_supplier_id TEXT NOT NULL,
    backup_supplier_id TEXT,
    unit_cost_eur REAL NOT NULL CHECK (unit_cost_eur > 0),
    unit_price_eur REAL NOT NULL CHECK (unit_price_eur >= unit_cost_eur),
    moq_units INTEGER NOT NULL CHECK (moq_units > 0),
    order_multiple INTEGER NOT NULL CHECK (order_multiple > 0),
    vat_rate REAL NOT NULL DEFAULT 0.21 CHECK (vat_rate BETWEEN 0.0 AND 0.30),
    is_critical INTEGER NOT NULL DEFAULT 0 CHECK (is_critical IN (0, 1)),
    FOREIGN KEY (primary_supplier_id) REFERENCES suppliers(supplier_id),
    FOREIGN KEY (backup_supplier_id) REFERENCES suppliers(supplier_id)
);

-- 4. ERP Inventory Ledger
CREATE TABLE IF NOT EXISTS inventory_erp (
    sku_id TEXT NOT NULL,
    hub_code TEXT NOT NULL,
    on_hand_qty INTEGER NOT NULL CHECK (on_hand_qty >= 0),
    allocated_qty INTEGER NOT NULL CHECK (allocated_qty >= 0),
    on_order_qty INTEGER NOT NULL CHECK (on_order_qty >= 0),
    unit_cost_eur REAL NOT NULL CHECK (unit_cost_eur > 0),
    last_sync_ts TEXT NOT NULL,
    PRIMARY KEY (sku_id, hub_code),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id),
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code)
);

-- 5. WMS Physical Bin Counts
CREATE TABLE IF NOT EXISTS inventory_wms (
    sku_id TEXT NOT NULL,
    hub_code TEXT NOT NULL,
    physical_qty INTEGER NOT NULL CHECK (physical_qty >= 0),
    damaged_qty INTEGER NOT NULL DEFAULT 0 CHECK (damaged_qty >= 0),
    quarantine_qty INTEGER NOT NULL DEFAULT 0 CHECK (quarantine_qty >= 0),
    bin_location TEXT NOT NULL,
    last_scan_ts TEXT NOT NULL,
    PRIMARY KEY (sku_id, hub_code),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id),
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code)
);

-- 6. Daily B2B Sales Orders
CREATE TABLE IF NOT EXISTS sales_orders_daily (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_date TEXT NOT NULL,
    hub_code TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    ordered_qty INTEGER NOT NULL CHECK (ordered_qty > 0),
    shipped_qty INTEGER NOT NULL CHECK (shipped_qty >= 0 AND shipped_qty <= ordered_qty),
    unit_price_eur REAL NOT NULL CHECK (unit_price_eur > 0),
    vat_amount_eur REAL NOT NULL CHECK (vat_amount_eur >= 0),
    customer_tier TEXT NOT NULL CHECK (customer_tier IN ('ENTERPRISE', 'MID_MARKET', 'SME')),
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id)
);

-- 7. Demand Forecasts (Exponential Smoothing / Seasonal-Naive)
CREATE TABLE IF NOT EXISTS sku_forecasts (
    sku_id TEXT NOT NULL,
    hub_code TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    forecast_daily_qty REAL NOT NULL CHECK (forecast_daily_qty >= 0),
    forecast_std_daily REAL NOT NULL CHECK (forecast_std_daily >= 0),
    mape_pct REAL NOT NULL CHECK (mape_pct >= 0),
    bias_pct REAL NOT NULL,
    model_name TEXT NOT NULL CHECK (model_name IN ('SES', 'SEASONAL_NAIVE')),
    alpha_param REAL NOT NULL CHECK (alpha_param BETWEEN 0.0 AND 1.0),
    PRIMARY KEY (sku_id, hub_code, as_of_date),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id),
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code)
);

-- 8. Purchase Orders (Maker-Checker SoD columns included)
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_id TEXT PRIMARY KEY,
    created_ts TEXT NOT NULL,
    hub_code TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    ordered_qty INTEGER NOT NULL CHECK (ordered_qty > 0),
    unit_cost_eur REAL NOT NULL CHECK (unit_cost_eur > 0),
    total_excl_vat_eur REAL NOT NULL CHECK (total_excl_vat_eur > 0),
    total_incl_vat_eur REAL NOT NULL CHECK (total_incl_vat_eur >= total_excl_vat_eur),
    status TEXT NOT NULL CHECK (status IN (
        'DRAFT', 'PENDING_APPROVAL', 'AUTO_APPROVED', 'APPROVED', 'REJECTED', 'DISPATCHED', 'CLOSED'
    )),
    source TEXT NOT NULL CHECK (source IN ('AUTO_ROP', 'WHAT_IF_MITIGATION', 'MANUAL', 'CSV_IMPORT')),
    expected_date TEXT NOT NULL,
    created_by_role TEXT NOT NULL,
    approved_by_role TEXT,
    approved_ts TEXT,
    approval_note TEXT,
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id),
    FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id)
);

-- 9. Goods Receipts / Advance Shipping Notices (GR / ASN)
CREATE TABLE IF NOT EXISTS asn_receipts (
    asn_id TEXT PRIMARY KEY,
    po_id TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    hub_code TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    promised_date TEXT NOT NULL,
    actual_receipt_date TEXT NOT NULL,
    shipped_qty INTEGER NOT NULL CHECK (shipped_qty > 0),
    received_qty INTEGER NOT NULL CHECK (received_qty >= 0),
    quality_passed_qty INTEGER NOT NULL CHECK (quality_passed_qty >= 0 AND quality_passed_qty <= received_qty),
    status TEXT NOT NULL CHECK (status IN ('RECEIVED', 'PARTIAL', 'DAMAGED', 'DUPLICATE_FLAGGED')),
    is_duplicate INTEGER NOT NULL DEFAULT 0 CHECK (is_duplicate IN (0, 1)),
    FOREIGN KEY (po_id) REFERENCES purchase_orders(po_id),
    FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id),
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id)
);

-- 10. Supplier Invoices (Enables Three-Way Match: PO <-> GR/ASN <-> Invoice)
CREATE TABLE IF NOT EXISTS supplier_invoices (
    invoice_id TEXT PRIMARY KEY,
    po_id TEXT NOT NULL,
    asn_id TEXT,
    supplier_id TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    billed_qty INTEGER NOT NULL CHECK (billed_qty > 0),
    billed_unit_cost_eur REAL NOT NULL CHECK (billed_unit_cost_eur > 0),
    total_excl_vat_eur REAL NOT NULL CHECK (total_excl_vat_eur > 0),
    vat_amount_eur REAL NOT NULL CHECK (vat_amount_eur >= 0),
    total_incl_vat_eur REAL NOT NULL CHECK (total_incl_vat_eur >= total_excl_vat_eur),
    match_status TEXT NOT NULL CHECK (match_status IN (
        'MATCHED', 'PRICE_HOLD', 'QTY_HOLD', 'NO_GR_HOLD', 'APPROVED_PAY'
    )),
    hold_reason TEXT,
    FOREIGN KEY (po_id) REFERENCES purchase_orders(po_id),
    FOREIGN KEY (asn_id) REFERENCES asn_receipts(asn_id),
    FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id)
);

-- 11. Idempotent Pipeline & Nightly Batch Runs
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id TEXT PRIMARY KEY,
    started_ts TEXT NOT NULL,
    source_name TEXT NOT NULL,
    batch_label TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    rows_in INTEGER NOT NULL DEFAULT 0 CHECK (rows_in >= 0),
    rows_accepted INTEGER NOT NULL DEFAULT 0 CHECK (rows_accepted >= 0),
    rows_quarantined INTEGER NOT NULL DEFAULT 0 CHECK (rows_quarantined >= 0),
    exceptions_found INTEGER NOT NULL DEFAULT 0 CHECK (exceptions_found >= 0),
    status TEXT NOT NULL CHECK (status IN ('SUCCESS', 'SUCCESS_WITH_WARNINGS', 'SKIPPED_IDEMPOTENT', 'FAILED')),
    actor_role TEXT NOT NULL,
    summary_json TEXT NOT NULL
);

-- 12. Unified Reconciliation & Data Quality Exceptions Queue
CREATE TABLE IF NOT EXISTS reconciliation_exceptions (
    exc_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    detected_ts TEXT NOT NULL,
    exc_type TEXT NOT NULL CHECK (exc_type IN (
        'PHANTOM_STOCK', 'UNRECORDED_SURPLUS', 'DUPLICATE_ASN', 'STALE_SYNC',
        'INVOICE_PRICE_VARIANCE', 'INVOICE_QTY_VARIANCE', 'INVOICE_WITHOUT_GR', 'CSV_QUARANTINE'
    )),
    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW')),
    hub_code TEXT,
    sku_id TEXT,
    ref_id TEXT,
    erp_qty INTEGER,
    wms_qty INTEGER,
    variance_eur REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'RESOLVED', 'IGNORED')),
    resolution_action TEXT,
    resolved_by_role TEXT,
    resolved_ts TEXT,
    note TEXT,
    FOREIGN KEY (run_id) REFERENCES pipeline_runs(run_id),
    FOREIGN KEY (hub_code) REFERENCES warehouses(hub_code),
    FOREIGN KEY (sku_id) REFERENCES skus(sku_id)
);

-- 13. Live Editable Governance Rules (+ sim_business_date anchor)
CREATE TABLE IF NOT EXISTS governance_rules (
    rule_key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    rule_value REAL NOT NULL,
    rule_text TEXT,
    unit TEXT NOT NULL,
    min_val REAL NOT NULL,
    max_val REAL NOT NULL,
    description TEXT NOT NULL,
    updated_by_role TEXT NOT NULL,
    updated_ts TEXT NOT NULL,
    CHECK (rule_value >= min_val AND rule_value <= max_val)
);

-- 14. Simulated Outbound Dispatches (ERP Webhook, Slack, Supplier Email)
CREATE TABLE IF NOT EXISTS outbound_dispatches (
    dispatch_id TEXT PRIMARY KEY,
    created_ts TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('ERP_WEBHOOK', 'SLACK_ALERT', 'SUPPLIER_EMAIL')),
    ref_type TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    target TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('QUEUED', 'SENT_SIMULATED', 'FAILED')),
    payload_json TEXT NOT NULL
);

-- 15. Append-Only Governance Audit Log
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_ts TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    details_json TEXT NOT NULL,
    run_id TEXT,
    FOREIGN KEY (run_id) REFERENCES pipeline_runs(run_id)
);

-- 16. Curated Saved SQL Queries for Workbench
CREATE TABLE IF NOT EXISTS saved_sql_queries (
    query_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    sql_text TEXT NOT NULL
);

-- Performance Indexes
CREATE INDEX IF NOT EXISTS idx_sales_date_hub_sku ON sales_orders_daily(order_date, hub_code, sku_id);
CREATE INDEX IF NOT EXISTS idx_po_status_hub ON purchase_orders(status, hub_code, sku_id);
CREATE INDEX IF NOT EXISTS idx_asn_po_supplier ON asn_receipts(po_id, supplier_id);
CREATE INDEX IF NOT EXISTS idx_inv_po_status ON supplier_invoices(po_id, match_status);
CREATE INDEX IF NOT EXISTS idx_exc_status_type ON reconciliation_exceptions(status, exc_type);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(event_ts);
