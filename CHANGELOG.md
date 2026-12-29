# Changelog

All notable changes to **Meridian Ops** are documented in this file.

## `v1.0.0` (2026-12-28) — Publish-Ready Control Tower
- Upgraded all 6 navigation modules to live, interactive functionality (removed all placeholder views):
  - **Replenishment & POs (`MRP`):** automated MRP sweep, manual PO drafting, **Maker-Checker SoD** (`SOD-PO-01`, `SOD-MC-01`), live editable governance rules (`SOD-GOV-01`), weekly WAPE table, outbound webhook/Slack/email JSON previews, and append-only audit log.
  - **ERP↔WMS Sync & 3-Way Match:** daily sync, SHA-256 idempotency verification (`SKIPPED_IDEMPOTENT`), messy batch simulator, custom CSV upload with quarantine report and XSS test payload, and interactive exception resolution.
  - **What-If & Nightly Batch:** 6-step **`Run Nightly Batch (+1 Day)`** orchestration pipeline with timeline, plus shadow disruption simulator (4 presets, 3 sliders, ECharts risk comparison, and mitigation PO drafting).
  - **Ops Docs:** inline SVG Procure-to-Pay map, RACI + SoD matrix, exception SOPs (`SOP-01` to `SOP-05`), and searchable live Data Dictionary (`PRAGMA table_info` + `foreign_key_list`).
- Added **2-theme toggle** (`Notion Minimalist` and `DuckDuckGo Colorful`) updating CSS tokens and Apache ECharts live.
- Added **IndexedDB persistence** across reloads, **live `.sqlite` binary download**, pure-stdlib **5-sheet `.xlsx` workbook export**, PO CSV (UTF-8 BOM), outbound JSON export, and Printable Executive Brief.
- Fixed bugs and polish items:
  - Fixed `_get_slice_counts` to query dynamic `v_three_way_match` instead of static table flags.
  - Fixed hub filtering (`RTM`/`EIN`/`ANR`) so KPI sub-badges (`excess_skus`, `critical`, `3-way`, `OTIF`) match the selected hub accurately.
  - Fixed `sql_sandbox.py` semicolon false-positive inside quoted SQL string literals.
  - Populated all 9 cells of the ABC/XYZ matrix (`AX` through `CZ`) by adding realistic intermittent A/B project SKUs.
  - Added `Query` buttons to all 16 OLTP tables in SQL Workbench, auto-ran `Q01` on first visit, and added `MRP →` row action on every Top At-Risk SKU row.
  - Fixed right-edge glossary tooltip clipping and removed hardcoded `"Inter"` font reference from ECharts.
- Added complete documentation suite (`OPERATIONS_GUIDE_AND_SOPS.md`, `ARCHITECTURE_AND_ADRS.md`).

## `v0.1.1` (2026-12-28) — Anti-Slop Hardening
- Made `v_three_way_match` dynamically evaluate `invoice_price_tolerance_pct`.
- Replaced unexplained ROI multipliers with auditable SQL figures (`3-Way Holds Protected`, `Excess Stock Flagged`, transparent triage time formula).
- Fixed 365-day ABC/XYZ CV calculation to include zero-order days and moved forecast scoring to weekly WAPE.
- Removed Google Fonts CDN and enforced a zero-tracking check in `scripts/build_dist.py`.

## `v0.1.0` (2026-12-28) — Live Foundation
- Frozen 16-table schema, 10 analytical views, 8 saved queries, deterministic Benelux seed generator, Pyodide `v0.26.4` Worker, Executive BI, SQL Workbench, mobile responsive layout, and GitHub Actions CI/Pages workflows.
