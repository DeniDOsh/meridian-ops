# Meridian Ops

An interactive **Python 3.12 + SQLite Supply Chain, Inventory & Procurement Control Tower** that runs 100% inside the browser via WebAssembly (no backend server, no login wall, no cookies, no tracking).

> **Disclaimer:** *Meridian Technische Groothandel B.V.* is a fictional Benelux industrial wholesale distributor operating hubs in **Rotterdam (`RTM`)**, **Eindhoven (`EIN`)**, and **Antwerp (`ANR`)**. All SKUs, suppliers, orders, invoices, and figures are 100% synthetic.

## In Simple Words: What It Is & Why It Matters

When warehouse counts, supplier deliveries, and invoices live in separate spreadsheets, businesses lose money quietly. They run out of fast-moving stock, tie up cash in excess inventory, and pay supplier invoices that do not match what actually arrived on the loading dock.

**Meridian Ops** puts those three checks on one screen. It spots errors automatically, makes large purchase orders wait for a second person's approval (Maker-Checker control), lets you test "what if a port closes for 10 days?" before buying extra stock, and lets you download real Excel (`.xlsx`) workbooks or inspect every SQL query behind the numbers.

## What Is Live in `v1.0.0` (All 6 Modules)

| Module | What You Can Do |
| --- | --- |
| **Executive BI Overview** | Filter by hub (`All`, `RTM`, `EIN`, `ANR`), inspect auditable KPI & impact cards, click `</> SQL` to read any backing view, view 4 theme-reactive ECharts graphs, and jump from any at-risk SKU row directly into MRP. |
| **Replenishment & POs (`MRP`)** | Run automated MRP sweeps, draft manual POs, test **Maker-Checker Separation of Duties** (`SOD-PO-01`, `SOD-MC-01`), edit live `governance_rules` as `Systems Admin` (`SOD-GOV-01`), review weekly **WAPE** forecast accuracy, inspect outbound JSON webhooks, and audit every action. |
| **ERP↔WMS Sync & 3-Way Match** | Run daily syncs, trigger **SHA-256 idempotency** (`SKIPPED_IDEMPOTENT`), inject messy batches, download & upload a messy CSV sample with quarantine reporting (including an XSS test string rendered safely as plain text), and resolve dynamic `PRICE_HOLD` / `QTY_HOLD` / `NO_GR_HOLD` invoice exceptions. |
| **What-If & Nightly Batch** | Execute the **6-step Nightly Batch (`Advance +1 Day`)** orchestration pipeline and stress-test port/demand shocks non-destructively with sliders, preset scenarios, an ECharts risk chart, and optional mitigation PO drafting. |
| **Interactive SQL Workbench** | Query all **16 OLTP tables** and **10 analytical views** with 1 click, protected by Python's SQLite `set_authorizer()` read-only lock, 2-second timeout, 500-row cap, and UTF-8 BOM CSV export. |
| **Ops Docs** | Browse the visual Procure-to-Pay process map, RACI + Maker-Checker matrix, exception-handling SOPs, and a searchable **live Data Dictionary** queried directly via SQLite `PRAGMA table_info` & `foreign_key_list`. |

Also included: **2 calm light themes** (`Notion Minimalist` and `DuckDuckGo Colorful`), **IndexedDB persistence** across browser reloads, **5-sheet native `.xlsx` workbook export** (pure Python stdlib OpenXML), **live `.sqlite` database download**, **Printable Executive Brief** (`@media print`), and a **5-step 60-Second Guided Tour**.

## Languages, Stack & Tools

- **Backend / Core Logic:** Python 3.12 (100% standard library: `sqlite3`, `math`, `csv`, `json`, `hashlib`, `zipfile`, `xml.sax.saxutils`, `datetime`, `pathlib`)
- **Database & Analytics:** SQL / SQLite (16 normalized tables with `FOREIGN KEY` and `CHECK` constraints, 10 views using CTEs, `SUM() OVER`, `AVG() OVER`, `LAG()`, `RANK() OVER`, deterministic `SQRT()`/`CEIL()` UDFs, and `set_authorizer()`)
- **In-Browser Runtime:** WebAssembly via **Pyodide `v0.26.4`** (`loadPackage("sqlite3")`), classic Web Workers, and IndexedDB
- **Frontend & Visualization:** Semantic HTML5, modular CSS3 (custom properties, zero Tailwind Play CDN, local system typography), vanilla JavaScript (XSS-safe `textContent` rendering), **Apache ECharts `5.5.1`**
- **Automation, Testing & CI/CD:** `unittest` / `pytest`, `uv`, GitHub Actions (`ci.yml` + `deploy-pages.yml`), GitHub Pages
- **Documentation & Exports:** Pure-stdlib OpenXML `.xlsx` generator, UTF-8 BOM CSV, Markdown SOPs/ADRs

## Local Quickstart

Requires Python `>=3.12` (verified on CPython `3.12.0` / SQLite `3.42.0`).

```bash
# Run full automated test suite (stdlib unittest, zero third-party deps)
python3.12 -m unittest discover -s tests -v

# Or run with uv + pytest
uv run --group dev pytest -v

# Build static dist/ (pre-seeds meridian_ops.sqlite + <15 KB preview_kpis.json + zero-tracking audit)
python3.12 scripts/build_dist.py

# Serve locally
python3.12 -m http.server 8765 --directory dist
```

## Documentation

- [Operations Guide & SOPs](docs/OPERATIONS_GUIDE_AND_SOPS.md) — P2P flow, RACI, SoD rules, exception playbooks, governance thresholds
- [Architecture & ADRs](docs/ARCHITECTURE_AND_ADRS.md) — Dual-Runtime design and key trade-off decisions
- [API & RPC Contract](docs/API_CONTRACT.md) — Canonical `meridian.api.dispatch()` envelope, actions, and error codes
- [Changelog](CHANGELOG.md) — Release history (`v0.1.0` to `v1.0.0`)

## Nederlands (Samenvatting)

**Meridian Ops** is een interactieve **Python 3.12 + SQLite Control Tower** voor voorraadbeheer, inkoop en datakwaliteit die volledig in de browser draait (WebAssembly via Pyodide, zonder server of tracking). De app modelleert een fictieve Benelux-groothandel (**Rotterdam**, **Eindhoven**, **Antwerpen**) en laat in één oogopslag zien hoe ik **Operations & Business Systems**, **procesautomatisering**, **BI/data-analyse** en **data governance** inricht: 16 relationele tabellen, 10 SQL-views, dynamische **3-weg matching** (`PO ↔ GR/ASN ↔ Factuur`), **Maker-Checker SoD**, idempotente synchronisatie, CSV-quarantaine, What-If-simulatie, een 6-staps nachtbatch en directe Excel (`.xlsx`) / SQLite-exports.

## Ownership Note

Architected, specified, and validated by **Deni Dosh** with AI-assisted implementation. Every SQL view, formula, governance rule, and test is open for inspection in this repository.
