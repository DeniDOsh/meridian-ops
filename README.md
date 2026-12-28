# Meridian Ops

In-browser **Python 3.12 + SQLite Supply Chain, Inventory & Procurement Control Tower** modeling a fictional Benelux industrial wholesale distributor (*Meridian Technische Groothandel B.V.*) across **Rotterdam (`RTM`)**, **Eindhoven (`EIN`)**, and **Antwerp (`ANR`)**.

> **Disclaimer:** *Meridian Technische Groothandel B.V.* is a fictional company created for portfolio demonstration. All SKUs, suppliers, orders, invoices, and metrics are 100% synthetic.

## Why It Exists

Built to demonstrate practical **Operations & Business Systems Coordinator**, **Process Automation**, **BI / Data Analysis**, and **Data Governance** skills in a single live browser app without sleeping servers, cookies, or third-party tracking:

- **16 normalized OLTP tables** with foreign-key enforcement and `CHECK` constraints (`warehouses`, `suppliers`, `skus`, `inventory_erp`, `inventory_wms`, `sales_orders_daily`, `sku_forecasts`, `purchase_orders`, `asn_receipts`, `supplier_invoices`, `pipeline_runs`, `reconciliation_exceptions`, `governance_rules`, `outbound_dispatches`, `audit_log`, `saved_sql_queries`).
- **10 analytical SQL views** using CTEs, window functions (`SUM() OVER`, `AVG() OVER`, `LAG()`, `RANK() OVER`), deterministic `SQRT()`/`CEIL()` UDFs, full 365-day ABC/XYZ variability (including zero-demand days), and dynamic Three-Way Match tolerance evaluation (`v_three_way_match`).
- **Dual-Runtime architecture:** The exact same Python 3.12 stdlib modules (`src/meridian/`) and SQL files (`src/sql/`) run natively in CI (`pytest` / `unittest`) and in-browser via a pinned **Pyodide `v0.26.4` Web Worker** (`await pyodide.loadPackage("sqlite3")`).
- **Privacy & zero tracking:** Local system fonts (no Google Fonts CDN), zero cookies, and zero third-party analytics. `scripts/build_dist.py` enforces a zero-tracking check on every build.
- **Read-only SQL Workbench:** Uses SQLite `conn.set_authorizer()`, single-statement checks, a 2000 ms progress-handler timeout, and a 500-row result cap.

## Local Quickstart

Requires Python `>=3.12` (verified on CPython `3.12.0` / SQLite `3.42.0`).

```bash
# Run unit & integration tests (stdlib unittest, zero deps needed)
python3.12 -m unittest discover -s tests -v

# Or with uv + pytest
uv run --group dev pytest -v

# Build static dist/ (pre-seeds meridian_ops.sqlite + <15 KB preview_kpis.json)
python3.12 scripts/build_dist.py

# Serve locally
python3.12 -m http.server 8765 --directory dist
```

## Release Roadmap

| Release | Target | Scope | Status |
| --- | --- | --- | --- |
| `v0.1.1` | `2027-01-04` | Frozen contract, prebuilt SQLite, Exec BI, dynamic 3-Way SQL view, weekly WAPE, SQL Workbench, zero-tracking hardening | Ready locally (pending GitHub Pages push) |
| `v0.2` | `2027-01-11` | Demand forecasting actions, MRP/ROP PO queue, Maker-Checker SoD (`created_by_role != approved_by_role`), live rules, `.xlsx` export | Planned (`DEN-82`) |
| `v0.3` | `2027-01-18` | ERP/WMS sync runner, SHA-256 idempotency, CSV upload w/ quarantine & XSS tests | Planned (`DEN-83`) |
| `v0.4` | `2027-01-25` | 6-step Nightly Batch (`Advance 1 Day`), What-If simulator, IndexedDB persistence, `.sqlite` download, DDG theme toggle | Planned (`DEN-84`) |
| `v1.0` | `2027-02-01` | In-app `Ops Docs` (P2P map, RACI, Data Dictionary, SOPs), ADRs, Printable Exec Brief, Interview Defense sheet | Planned (`DEN-85`) |

## Nederlands (Samenvatting)

**Meridian Ops** is een live portfolio-applicatie in **Python 3.12 en SQLite** die volledig in de browser draait (WebAssembly via Pyodide, zonder server of tracking). De app modelleert een fictieve Benelux-groothandel met hubs in **Rotterdam (`RTM`)**, **Eindhoven (`EIN`)** en **Antwerp (`ANR`)** en toont vaardigheden voor functies als **Operations & Business Systems Coordinator**, **Procesautomatisering** en **BI / Data-analyse**: relationeel datamodel (16 tabellen, 10 SQL-views), dynamische 3-weg matching (`PO ↔ GR/ASN ↔ Factuur`), wekelijkse vraagvoorspelling (WAPE), ABC/XYZ-segmentatie en een beveiligde read-only SQL Workbench.

## Ownership Note

Architected, specified, and validated by **Deni Dosh** with AI-assisted implementation. Every SQL view, formula, governance rule, and test is inspectable directly in this repository.
