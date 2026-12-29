# Meridian Ops — RPC & API Contract (`v1.0.0`)

All browser-to-Python communication routes through one pure-JSON facade:

```python
meridian.api.dispatch(action: str, payload: dict | None = None) -> dict
```

## Response Envelope

```json
{
  "ok": true,
  "data": { ... },
  "error": null,
  "meta": {
    "as_of_date": "2026-12-28",
    "elapsed_ms": 4.2,
    "action": "bootstrap",
    "version": "1.0.0",
    "mutated": false
  }
}
```

When `meta.mutated` is `true`, the Web Worker reads `/tmp/meridian_ops.sqlite` and persists the updated snapshot to browser IndexedDB.

## Error Codes

| Code | Meaning |
| --- | --- |
| `VALIDATION_ERROR` | Missing or invalid payload parameter |
| `NOT_FOUND` | Requested entity, view, or rule does not exist |
| `SQL_FORBIDDEN` | Read-only authorizer blocked DDL/DML/`ATTACH`/`PRAGMA` or stacked statements |
| `SQL_TIMEOUT` | Query exceeded SQLite progress-handler limit (2000 ms) |
| `SQL_ERROR` | SQLite syntax or runtime error |
| `SOD_PO_01` | Approval authority check failed (`>= po_auto_approve_eur` requires `Procurement Approver`, or `Systems Admin` countersigning a Procurement draft) |
| `SOD_MC_01` | Maker-Checker violation (`created_by_role == actor_role`) |
| `SOD_GOV_01` | Governance/operational role guard (e.g., rule edits require `Systems Admin`) |
| `UNKNOWN_ACTION` | Unrecognized RPC action name |

## Implemented Actions (`v1.0.0`)

| Action | Payload | Purpose |
| --- | --- | --- |
| `bootstrap` | `{shift_to_today?, target_date?}` | Loads initial BI, saved queries, view SQL map, DB stats, and hub list |
| `get_executive_bi` | `{hub_code?: "ALL"|"RTM"|"EIN"|"ANR"}` | Hub-scoped KPIs, impact strip, charts, and Top At-Risk SKUs |
| `get_view_sql` | `{view_name}` | Exact `CREATE VIEW` SQL from `src/sql/02_views.sql` |
| `get_schema_catalog` | `{}` | Tables (w/ row counts), views, and columns via `PRAGMA table_info` |
| `run_sql` | `{sql, max_rows?: 500}` | Read-only SQLite sandbox query |
| `get_saved_queries` | `{}` | Returns curated saved SQL queries (`Q01`–`Q08`) |
| `export_query_csv` | `{columns, rows}` | UTF-8 BOM CSV string of the last SQL Workbench result |
| `get_slice_preview_counts` | `{}` | Live counts synced to dynamic `v_three_way_match` |
| `get_replenishment` | `{hub_code?, sku_filter?}` | PO queue, MRP candidates, live rules, WAPE summary, dispatches, audit log |
| `run_mrp` | `{actor_role, hub_code?}` | Drafts uncovered MRP POs with auto-approval routing |
| `decide_po` | `{actor_role, po_id, decision, note?}` | Approves/rejects pending POs enforcing `SOD-MC-01` & `SOD-PO-01` |
| `draft_manual_po` | `{actor_role, sku_id, hub_code, qty}` | Creates a manual PO draft for testing Maker-Checker workflows |
| `update_rule` | `{actor_role, rule_key, rule_value}` | Edits `governance_rules` live (`Systems Admin` only, `SOD-GOV-01`) |
| `get_sync` | `{hub_code?}` | Exception queue, dynamic 3-Way Match holds, and pipeline runs ledger |
| `run_sync` | `{actor_role, batch_label, inject_messy?}` | Idempotent ERP↔WMS sync (`SHA-256` dedupe) with optional messy batch injection |
| `get_sample_csv` | `{}` | Returns `meridian_messy_wms_sample.csv` (valid rows, bad rows, XSS test payload) |
| `upload_csv` | `{actor_role, filename, csv_text}` | Atomic WMS CSV validator with quarantine report & SHA-256 dedupe |
| `resolve_exception` | `{actor_role, exc_id, resolution_action, note?}` | Syncs ERP to WMS, releases held invoices, or resolves exceptions |
| `run_nightly_batch` | `{actor_role}` | Advances business clock `+1 day` across 6 orchestrated pipeline steps |
| `run_what_if` | `{demand_mult, eu_lead_delta, asia_lead_delta, hub_code?, commit_mitigation?, actor_role?}` | Shadow disruption simulation with optional mitigation PO drafting |
| `get_ops_docs` | `{}` | Live auto-generated Data Dictionary, RACI matrix, and SOP playbooks |
| `export_pack` | `{format: "xlsx"|"csv_po"|"json_dispatches"}` | Multi-sheet OpenXML `.xlsx`, UTF-8 BOM PO CSV, or outbound JSON bundle |
| `reset_demo` | `{actor_role?, target_date?}` | Universal reset available to all roles |
