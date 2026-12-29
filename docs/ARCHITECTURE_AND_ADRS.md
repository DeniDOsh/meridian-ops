# Architecture & Decision Records (ADRs)

## ADR-001: Dual-Runtime Python 3.12 + SQLite in WebAssembly

- **Context:** Portfolio apps hosted on free backend tiers routinely sleep, break, or require sign-in walls. Recruiters clicking from LinkedIn leave within 10 seconds if a demo fails to load.
- **Decision:** Keep the entire domain engine in pure **Python 3.12 stdlib + SQLite** (`src/meridian/` and `src/sql/`). Pre-build `dist/data/meridian_ops.sqlite` and a `<15 KB` `preview_kpis.json` during CI, and run the exact same Python/SQL files inside the browser via a pinned **Pyodide `v0.26.4` Web Worker** (`await pyodide.loadPackage("sqlite3")`) with **IndexedDB** snapshot persistence.
- **Consequences:** `$0` static hosting on GitHub Pages, zero cold-server sleep, automatic per-tab isolation, and full native `unittest`/`pytest` testability. Trade-off: first cold visit downloads Pyodide from jsDelivr (~4s), mitigated by instant `<200ms` preview KPI hydration.

## ADR-002: Engine-Layer Maker-Checker SoD & Hardened Read-Only SQL

- **Context:** UI-only disabled buttons do not prove real governance or security.
- **Decision:**
  1. Enforce Separation of Duties inside `src/meridian/rules.py` before any SQLite write (`SOD-PO-01`, `SOD-MC-01`, `SOD-GOV-01`, `SOD-OPS-01`), logging blocked attempts to `audit_log`.
  2. Guard the interactive SQL Workbench with SQLite's native `conn.set_authorizer()` allowing only `SELECT`, `READ`, `FUNCTION`, and `RECURSIVE`, combined with comment/literal masking to prevent stacked-statement `;` smuggling while still permitting semicolons inside valid string literals, plus a 2000 ms progress-handler timeout and 500-row cap.
- **Consequences:** Controls hold up even if someone calls `meridian.api.dispatch()` directly without the UI.

## ADR-003: Zero Tracking & Local System Typography (EU/GDPR Hygiene)

- **Context:** Loading Google Fonts CDN or third-party analytics contradicts a clean "zero tracking / GDPR-pure" architecture, especially for EU/Benelux organizations.
- **Decision:** Use native local system font stacks (`-apple-system`, `Segoe UI`, `ui-monospace`), zero cookies, zero external analytics scripts, and enforce an automated zero-tracking check inside `scripts/build_dist.py`.
- **Consequences:** Zero visitor IP leakage to third-party font/analytics servers and faster first paint.
