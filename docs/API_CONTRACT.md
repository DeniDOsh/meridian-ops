# Meridian Ops — Frozen RPC & API Contract (v0.1 → v1.0)

All browser-to-Python communication goes through a single pure-JSON facade:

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
    "version": "0.1.0"
  }
}
```

On failure:

```json
{
  "ok": false,
  "data": null,
  "error": {
    "code": "SQL_FORBIDDEN",
    "message": "Read-only SQL Workbench blocked statement action: DELETE."
  },
  "meta": { "as_of_date": "2026-12-28", "elapsed_ms": 0.6, "action": "run_sql", "version": "0.1.0" }
}
```

## Frozen Error Codes

| Code | Meaning |
| --- | --- |
| `VALIDATION_ERROR` | Missing or invalid payload parameter |
| `NOT_FOUND` | Requested entity/view/query does not exist |
| `SQL_FORBIDDEN` | Read-only authorizer blocked DDL/DML/`ATTACH`/`PRAGMA` mutation |
| `SQL_TIMEOUT` | Query exceeded SQLite progress-handler wall-clock cap (2000 ms) |
| `SQL_ERROR` | Syntax or runtime SQL error from SQLite |
| `SOD_PO_01` | Role cannot approve POs `>= po_auto_approve_eur` (requires `Procurement Approver`) |
| `SOD_MC_01` | Maker-Checker violation (`created_by_role == approved_by_role`) |
| `SOD_GOV_01` | Only `Systems Admin` can edit `governance_rules` thresholds |
| `IDEMPOTENT_SKIP` | Duplicate `idempotency_key` detected (returned as `ok: true` with `status: SKIPPED_IDEMPOTENT`) |
| `UNKNOWN_ACTION` | Unrecognized RPC action name |

## Implemented Actions (`v0.1` Live Foundation)

| Action | Payload | Returns |
| --- | --- | --- |
| `bootstrap` | `{shift_to_today?: bool, target_date?: "YYYY-MM-DD"}` | `as_of_date`, `shifted`, `hubs`, `roles`, `kpis`, `executive_bi`, `slice_counts`, `saved_queries`, `view_sql_map`, `db_stats` |
| `get_executive_bi` | `{hub_code?: "ALL"|"RTM"|"EIN"|"ANR"}` | `kpis`, `impact_roi`, `hub_performance`, `monthly_trend`, `abc_xyz`, `supplier_otif`, `top_at_risk`, `forecast_summary`, `slice_counts` |
| `get_view_sql` | `{view_name: str}` | `{view_name, sql_text, description}` |
| `get_schema_catalog` | `{}` | `{tables: [{name, row_count, columns}], views: [{name, columns, sql_text}]}` |
| `run_sql` | `{sql: str, max_rows?: int}` | `{columns, rows, row_count, truncated, elapsed_ms}` |
| `get_saved_queries` | `{}` | `{queries: [{query_id, title, category, description, sql_text}]}` |
| `export_query_csv` | `{columns: [str], rows: [[any]]}` | `{filename, content_type, csv_text}` (UTF-8 BOM) |
| `get_slice_preview_counts` | `{}` | Live counts for upcoming `v0.2`–`v1.0` tabs (`pending_po_approvals`, `replenishment_candidates`, `open_exceptions`, `three_way_holds`, `table_count`, `view_count`) |
| `reset_demo` | `{actor_role?: str, target_date?: "YYYY-MM-DD"}` | Universal reset (allowed for all roles) — restores pristine seeded DB shifted to today, returns fresh `bootstrap` payload |

## Reserved Frozen Signatures (`v0.2` → `v0.4`)

| Slice | Action | Payload Summary |
| --- | --- | --- |
| `v0.2` | `run_forecast` | `{actor_role, sku_id?}` |
| `v0.2` | `run_mrp` | `{actor_role, hub_code?}` |
| `v0.2` | `decide_po` | `{actor_role, po_id, decision: "APPROVE"|"REJECT", note?}` |
| `v0.2` | `update_rule` | `{actor_role, rule_key, rule_value}` |
| `v0.2` | `export_pack` | `{format: "xlsx"|"csv_po"|"json_dispatches"|"exec_brief"}` |
| `v0.3` | `run_sync` | `{actor_role, batch_label, inject_messy?: bool}` |
| `v0.3` | `upload_csv` | `{actor_role, feed_type: "wms"|"asn"|"invoice", filename, csv_text}` |
| `v0.3` | `resolve_exception` | `{actor_role, exc_id, resolution_action, note?}` |
| `v0.4` | `run_nightly_batch` | `{actor_role}` |
| `v0.4` | `run_what_if` | `{demand_mult, eu_lead_delta_days, asia_lead_delta_days, preset?, commit_mitigation?: bool, actor_role?}` |
| `v0.4` | `export_db_bytes` / `import_db_bytes` | Binary snapshot hooks via Worker FS (`/tmp/meridian_ops.sqlite`) |
