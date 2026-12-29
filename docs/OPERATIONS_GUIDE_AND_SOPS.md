# Operations Guide, RACI & Exception SOPs

This guide documents the operational controls modeled inside **Meridian Ops** (*Meridian Technische Groothandel B.V.*, fictional Benelux distributor across `RTM`, `EIN`, and `ANR`).

## 1. End-to-End Procure-to-Pay (P2P) Flow

1. **Demand Forecasting (`sku_forecasts`):** Weekly Exponential Smoothing (`SES`) calculates daily demand rate and forecast volatility, scored with out-of-sample 12-week **WAPE** and **Bias**.
2. **MRP Draft Generation (`v_replenishment_candidates`):** Flags SKU×Hub positions where Net Inventory Position (`ERP On-Hand − Allocated + On-Order`) is at or below Reorder Point (`ROP`), rounding quantities to supplier `MOQ` and `order_multiple`.
3. **Earned Autonomy & Maker-Checker Gate (`purchase_orders`):**
   - POs `< po_auto_approve_eur` (default `€2,500` excl. BTW) auto-approve under `SYSTEM_RULE` and generate an `ERP_WEBHOOK` payload.
   - POs `>= po_auto_approve_eur` pause at `PENDING_APPROVAL` and require a **second, authorized role** (`created_by_role != approved_by_role`).
4. **Goods Receipt & Duplicate Detection (`asn_receipts`):** Incoming shipments are checked for late delivery, short-shipments, quality failures, and duplicate ASN EDI transmissions.
5. **Dynamic Three-Way Match (`v_three_way_match`):** Compares PO, quality-passed Goods Receipt (`GR/ASN`), and Supplier Invoice dynamically against `invoice_price_tolerance_pct` (default `±3.0%`).
6. **Audit & Export (`audit_log`, `.xlsx`, `.sqlite`):** Every rule edit, SoD block, PO decision, CSV quarantine, sync skip, and nightly batch run writes an append-only audit record.

## 2. Role & Maker-Checker SoD Controls

| Control ID | Rule | Blocked Role(s) | Allowed Role(s) |
| --- | --- | --- | --- |
| `SOD-PO-01` | POs `>= po_auto_approve_eur` require procurement sign-off | `Ops Coordinator`, `Systems Admin` (for non-Procurement drafts) | `Procurement Approver` |
| `SOD-MC-01` | Creator cannot approve their own PO (`created_by_role != actor_role`) | Self-approving creator | Second authorized checker (`Procurement Approver`, or `Systems Admin` if Procurement drafted it) |
| `SOD-GOV-01` | Editing `governance_rules` thresholds or running system overrides | `Ops Coordinator`, `Procurement Approver` | `Systems Admin` |
| `SOD-OPS-01` | Running operational ERP↔WMS sync, CSV upload, or nightly batch | `Procurement Approver` | `Ops Coordinator`, `Systems Admin` |

*Note:* `Reset Demo` is intentionally universal across all roles so visitors can restart the sandbox anytime.

## 3. Standard Operating Procedures (SOPs)

- **SOP-01 (`PHANTOM_STOCK` / `UNRECORDED_SURPLUS`, SLA 24h):** Confirm physical WMS bin recount and unposted Goods Receipts. Below `€2,500`, `Ops Coordinator` aligns ERP to WMS; `>= €2,500` escalates to `Procurement Approver` or `Systems Admin`.
- **SOP-02 (`INVOICE_PRICE_VARIANCE` / `PRICE_HOLD`, SLA 48h):** Verify contract unit cost vs. invoice line. Either obtain supplier credit note or have `Procurement Approver` release payment with a recorded audit note.
- **SOP-03 (`INVOICE_QTY_VARIANCE` / `NO_GR_HOLD`, SLA 48h):** Hold payment until dock Goods Receipt (`GR/ASN`) posts quality-passed units matching the invoice quantity.
- **SOP-04 (`DUPLICATE_ASN`, SLA Immediate):** Duplicate ASNs are flagged `is_duplicate = 1` automatically so stock is never double-counted. Close after vendor confirms cancellation.
- **SOP-05 (`CSV_QUARANTINE`, SLA Same day):** Valid rows commit atomically; review line-level FK/type errors in the Quarantine Report, correct the source file, and re-upload safely (SHA-256 prevents duplicates).

## 4. Live Governance Thresholds (`governance_rules`)

| Key | Default | Range | Effect |
| --- | --- | --- | --- |
| `po_auto_approve_eur` | `2500 EUR` | `0–25000` | Threshold between `AUTO_APPROVED` and `PENDING_APPROVAL` |
| `target_service_level_pct` | `95 %` | `85–99` | Adjusts Z-score (`1.04`–`2.33`) in Safety Stock & ROP |
| `erp_wms_variance_pct` | `2.0 %` | `0.5–15.0` | Relative variance threshold for stock discrepancy alerts |
| `erp_wms_variance_eur` | `500 EUR` | `100–10000` | Euro exposure threshold elevating variances to `CRITICAL` |
| `invoice_price_tolerance_pct` | `3.0 %` | `0.5–10.0` | Dynamically triggers/clears `PRICE_HOLD` inside `v_three_way_match` |
| `supplier_otif_alert_pct` | `88 %` | `60–99` | Flags underperforming suppliers on the OTIF scorecard |
| `stale_sync_hours` | `48 h` | `6–168` | Flags old WMS bin scans as `STALE_SYNC` |
| `review_cycle_days` | `14 d` | `7–45` | Target order-up-to days in MRP order sizing |
| `demand_source` | `1` (SES) | `0–1` | `1` = Weekly SES forecast, `0` = 90-day rolling mean |
