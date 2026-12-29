"""Single JSON-serializable RPC facade for Meridian Ops (Pyodide Worker & native tests)."""

from __future__ import annotations

import csv
import io
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import Any

from meridian import __version__
from meridian import operations as ops
from meridian.db import (
    get_anchor_date,
    get_connection,
    get_view_sql_map,
    shift_dates_to_today,
)
from meridian.rules import update_rule
from meridian.seed import seed_database
from meridian.sql_sandbox import SandboxError, run_readonly_sql

ROLES = ["Ops Coordinator", "Procurement Approver", "Systems Admin"]
HUB_CODES = ["ALL", "RTM", "EIN", "ANR"]

_STATE: dict[str, Path] = {
    "db_path": Path("/tmp/meridian_ops.sqlite"),
    "sql_dir": Path("/sql"),
}

MUTATING_ACTIONS = {
    "reset_demo",
    "run_mrp",
    "decide_po",
    "draft_manual_po",
    "update_rule",
    "run_sync",
    "upload_csv",
    "resolve_exception",
    "run_nightly_batch",
}


def configure(db_path: str | Path, sql_dir: str | Path) -> None:
    """Point the facade at the active SQLite database and SQL definitions directory."""
    _STATE["db_path"] = Path(db_path)
    _STATE["sql_dir"] = Path(sql_dir)


def _row_dict(row: sqlite3.Row | None) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _rows_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _get_slice_counts(conn: sqlite3.Connection) -> dict[str, int]:
    pending_pos = conn.execute(
        "SELECT COUNT(*) FROM purchase_orders WHERE status = 'PENDING_APPROVAL'"
    ).fetchone()[0]
    cand_pos = conn.execute("SELECT COUNT(*) FROM v_replenishment_candidates").fetchone()[0]
    open_exc = conn.execute(
        "SELECT COUNT(*) FROM reconciliation_exceptions WHERE status = 'OPEN'"
    ).fetchone()[0]
    # Query dynamic v_three_way_match so live tolerance rule edits stay in sync everywhere.
    twm_holds = conn.execute(
        "SELECT COUNT(*) FROM v_three_way_match WHERE match_status IN ('PRICE_HOLD', 'QTY_HOLD', 'NO_GR_HOLD')"
    ).fetchone()[0]
    tables = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchone()[0]
    views = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='view'"
    ).fetchone()[0]
    return {
        "pending_po_approvals": int(pending_pos),
        "replenishment_candidates": int(cand_pos),
        "open_exceptions": int(open_exc),
        "three_way_holds": int(twm_holds),
        "table_count": int(tables),
        "view_count": int(views),
    }


def _build_hub_supplier_otif(conn: sqlite3.Connection, hub: str) -> list[dict[str, Any]]:
    alert_row = conn.execute(
        "SELECT COALESCE(rule_value, 88.0) FROM governance_rules WHERE rule_key = 'supplier_otif_alert_pct'"
    ).fetchone()
    alert_pct = float(alert_row[0]) if alert_row else 88.0
    rows = conn.execute(
        """
        SELECT
            sup.supplier_id,
            sup.supplier_name,
            sup.region,
            sup.country,
            sup.contract_lead_days,
            COUNT(a.asn_id) AS receipt_count,
            ROUND(100.0 * SUM(CASE WHEN a.actual_receipt_date <= a.promised_date THEN 1 ELSE 0 END) / NULLIF(COUNT(a.asn_id), 0), 1) AS on_time_pct,
            ROUND(100.0 * SUM(CASE WHEN a.quality_passed_qty >= po.ordered_qty THEN 1 ELSE 0 END) / NULLIF(COUNT(a.asn_id), 0), 1) AS in_full_pct,
            ROUND(100.0 * SUM(CASE WHEN a.actual_receipt_date <= a.promised_date AND a.quality_passed_qty >= po.ordered_qty THEN 1 ELSE 0 END) / NULLIF(COUNT(a.asn_id), 0), 1) AS otif_pct,
            ROUND(AVG(julianday(a.actual_receipt_date) - julianday(a.promised_date)), 1) AS avg_lead_drift_days
        FROM suppliers sup
        INNER JOIN asn_receipts a ON a.supplier_id = sup.supplier_id AND a.is_duplicate = 0 AND a.hub_code = ?
        INNER JOIN purchase_orders po ON po.po_id = a.po_id
        GROUP BY sup.supplier_id, sup.supplier_name, sup.region, sup.country, sup.contract_lead_days
        ORDER BY otif_pct DESC, sup.supplier_id ASC
        """,
        (hub,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for idx, r in enumerate(rows, start=1):
        item = dict(r)
        item["otif_rank"] = idx
        item["otif_alert_pct"] = alert_pct
        item["is_below_otif_alert"] = 1 if float(item["otif_pct"] or 0.0) < alert_pct else 0
        result.append(item)
    return result


def _build_executive_bi(conn: sqlite3.Connection, hub_code: str = "ALL") -> dict[str, Any]:
    hub = (hub_code or "ALL").upper()
    if hub not in HUB_CODES:
        raise SandboxError("VALIDATION_ERROR", f"Invalid hub_code '{hub_code}'. Expected one of {HUB_CODES}.")

    net_kpis = _row_dict(conn.execute("SELECT * FROM v_executive_kpis").fetchone())
    hub_perf = _rows_dicts(
        conn.execute("SELECT * FROM v_hub_performance ORDER BY annual_revenue_eur DESC").fetchall()
    )
    abc_xyz = _rows_dicts(
        conn.execute(
            """
            SELECT abc_class, xyz_class, abc_xyz_class,
                   COUNT(*) AS sku_count,
                   ROUND(SUM(annual_revenue_eur), 2) AS revenue_eur,
                   ROUND(AVG(cv), 2) AS avg_cv
            FROM v_abc_xyz_matrix
            GROUP BY abc_class, xyz_class, abc_xyz_class
            ORDER BY abc_class, xyz_class
            """
        ).fetchall()
    )
    forecast_summary = _rows_dicts(
        conn.execute(
            """
            SELECT abc_xyz_class, model_name, COUNT(*) AS series_count,
                   ROUND(AVG(mape_pct), 1) AS avg_mape_pct,
                   ROUND(AVG(bias_pct), 1) AS avg_bias_pct
            FROM v_forecast_accuracy
            GROUP BY abc_xyz_class, model_name
            ORDER BY abc_xyz_class
            """
        ).fetchall()
    )

    if hub == "ALL":
        kpis = dict(net_kpis)
        supplier_otif = _rows_dicts(
            conn.execute("SELECT * FROM v_supplier_otif_scorecard ORDER BY otif_rank ASC").fetchall()
        )
        monthly = _rows_dicts(
            conn.execute(
                """
                SELECT month,
                       SUM(ordered_units) AS ordered_units,
                       SUM(shipped_units) AS shipped_units,
                       ROUND(SUM(ordered_revenue_eur), 2) AS ordered_revenue_eur,
                       ROUND(SUM(shipped_revenue_eur), 2) AS shipped_revenue_eur,
                       ROUND(100.0 * SUM(shipped_units) / NULLIF(SUM(ordered_units), 0), 2) AS fill_rate_pct
                FROM v_monthly_demand_trend
                GROUP BY month
                ORDER BY month ASC
                """
            ).fetchall()
        )
        revs = [float(m["ordered_revenue_eur"] or 0.0) for m in monthly]
        for idx, m in enumerate(monthly):
            window = revs[max(0, idx - 2) : idx + 1]
            m["ma3_revenue_eur"] = round(sum(window) / len(window), 2)

        top_at_risk = _rows_dicts(
            conn.execute(
                """
                SELECT sku_id, sku_name, category, hub_code, supplier_name, supplier_region,
                       wms_physical_qty, erp_on_hand_qty, on_order_qty, rop, safety_stock,
                       days_of_supply, stockout_risk_30d_eur, erp_wms_variance_eur,
                       has_variance_flag, health_status, mape_pct
                FROM v_inventory_health
                ORDER BY stockout_risk_30d_eur DESC, days_of_supply ASC
                LIMIT 15
                """
            ).fetchall()
        )
    else:
        row_h = next((h for h in hub_perf if h["hub_code"] == hub), None)
        supplier_otif = _build_hub_supplier_otif(conn, hub)
        kpis = dict(net_kpis)
        if row_h:
            kpis["fill_rate_pct"] = row_h["fill_rate_pct"]
            kpis["annual_revenue_eur"] = row_h["annual_revenue_eur"]
            kpis["working_capital_eur"] = row_h["working_capital_eur"]
            kpis["excess_inventory_eur"] = row_h["excess_inventory_eur"]
            kpis["stockout_risk_30d_eur"] = row_h["stockout_risk_30d_eur"]
            kpis["stockout_risk_skus"] = row_h["stockout_risk_skus"]
            kpis["reorder_due_skus"] = row_h["reorder_due_skus"]
            kpis["open_exceptions_count"] = row_h["open_exceptions"]

        # Hub-scoped sub-metrics so KPI card badges stay internally consistent.
        kpis["excess_skus"] = int(
            conn.execute(
                "SELECT COUNT(*) FROM v_inventory_health WHERE hub_code = ? AND health_status = 'EXCESS'",
                (hub,),
            ).fetchone()[0]
        )
        kpis["open_critical_exceptions"] = int(
            conn.execute(
                "SELECT COUNT(*) FROM reconciliation_exceptions WHERE hub_code = ? AND status = 'OPEN' AND severity = 'CRITICAL'",
                (hub,),
            ).fetchone()[0]
        )
        kpis["pending_po_approvals"] = int(
            conn.execute(
                "SELECT COUNT(*) FROM purchase_orders WHERE hub_code = ? AND status = 'PENDING_APPROVAL'",
                (hub,),
            ).fetchone()[0]
        )
        kpis["avg_forecast_mape_pct"] = float(
            conn.execute(
                "SELECT COALESCE(ROUND(AVG(mape_pct), 1), 0.0) FROM v_forecast_accuracy WHERE hub_code = ?",
                (hub,),
            ).fetchone()[0]
        )
        if supplier_otif:
            kpis["supplier_otif_pct"] = round(
                sum(float(s["otif_pct"] or 0.0) for s in supplier_otif) / len(supplier_otif), 1
            )
            kpis["suppliers_below_alert"] = sum(int(s["is_below_otif_alert"]) for s in supplier_otif)

        twm_hub = conn.execute(
            """
            SELECT COUNT(*), COALESCE(ROUND(SUM(exposure_eur), 2), 0.0)
            FROM v_three_way_match
            WHERE hub_code = ? AND match_status IN ('PRICE_HOLD', 'QTY_HOLD', 'NO_GR_HOLD')
            """,
            (hub,),
        ).fetchone()
        kpis["three_way_holds_count"] = int(twm_hub[0])
        kpis["three_way_exposure_eur"] = float(twm_hub[1])

        monthly = _rows_dicts(
            conn.execute(
                "SELECT * FROM v_monthly_demand_trend WHERE hub_code = ? ORDER BY month ASC",
                (hub,),
            ).fetchall()
        )
        top_at_risk = _rows_dicts(
            conn.execute(
                """
                SELECT sku_id, sku_name, category, hub_code, supplier_name, supplier_region,
                       wms_physical_qty, erp_on_hand_qty, on_order_qty, rop, safety_stock,
                       days_of_supply, stockout_risk_30d_eur, erp_wms_variance_eur,
                       has_variance_flag, health_status, mape_pct
                FROM v_inventory_health
                WHERE hub_code = ?
                ORDER BY stockout_risk_30d_eur DESC, days_of_supply ASC
                LIMIT 15
                """,
                (hub,),
            ).fetchall()
        )

    impact_roi = {
        "touchless_po_rate_pct": net_kpis.get("touchless_po_rate_pct", 0.0),
        "exceptions_auto_caught": net_kpis.get("exceptions_auto_caught", 0),
        "est_hours_saved_wk": net_kpis.get("est_hours_saved_wk", 0.0),
        "three_way_exposure_eur": kpis.get("three_way_exposure_eur", 0.0),
        "excess_inventory_eur": kpis.get("excess_inventory_eur", 0.0),
        "avg_forecast_mape_pct": kpis.get("avg_forecast_mape_pct", 0.0),
    }

    return {
        "hub_code": hub,
        "kpis": kpis,
        "impact_roi": impact_roi,
        "hub_performance": hub_perf,
        "monthly_trend": monthly,
        "abc_xyz": abc_xyz,
        "supplier_otif": supplier_otif,
        "top_at_risk": top_at_risk,
        "forecast_summary": forecast_summary,
        "slice_counts": _get_slice_counts(conn),
    }


def _get_schema_catalog(conn: sqlite3.Connection) -> dict[str, Any]:
    view_sql_map = get_view_sql_map(_STATE["sql_dir"])
    tables: list[dict[str, Any]] = []
    views: list[dict[str, Any]] = []

    objs = conn.execute(
        """
        SELECT name, type
        FROM sqlite_master
        WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'
        ORDER BY type ASC, name ASC
        """
    ).fetchall()

    for obj in objs:
        name = str(obj["name"])
        obj_type = str(obj["type"])
        cols = [
            {
                "name": str(c["name"]),
                "type": str(c["type"] or "TEXT"),
                "notnull": bool(c["notnull"]),
                "pk": bool(c["pk"]),
            }
            for c in conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        ]
        if obj_type == "table":
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
            tables.append({"name": name, "row_count": cnt, "columns": cols})
        else:
            views.append({"name": name, "columns": cols, "sql_text": view_sql_map.get(name, "")})

    return {"tables": tables, "views": views}


def _export_csv(columns: list[str], rows: list[list[Any]]) -> dict[str, str]:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for r in rows:
        writer.writerow(["" if v is None else v for v in r])
    return {
        "filename": "meridian_ops_query_export.csv",
        "content_type": "text/csv;charset=utf-8",
        "csv_text": "\ufeff" + buf.getvalue(),
    }


def _bootstrap_payload(conn: sqlite3.Connection, shift_info: dict[str, Any]) -> dict[str, Any]:
    hubs = _rows_dicts(conn.execute("SELECT hub_code, hub_name, city, country FROM warehouses ORDER BY hub_code").fetchall())
    queries = _rows_dicts(
        conn.execute("SELECT query_id, title, category, description, sql_text FROM saved_sql_queries ORDER BY query_id").fetchall()
    )
    view_sql_map = get_view_sql_map(_STATE["sql_dir"])
    exec_bi = _build_executive_bi(conn, "ALL")

    total_rows = 0
    tbl_names = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for t in tbl_names:
        total_rows += int(conn.execute(f'SELECT COUNT(*) FROM "{t["name"]}"').fetchone()[0])

    return {
        "as_of_date": get_anchor_date(conn),
        "shifted": shift_info,
        "hubs": hubs,
        "roles": ROLES,
        "kpis": exec_bi["kpis"],
        "executive_bi": exec_bi,
        "slice_counts": exec_bi["slice_counts"],
        "saved_queries": queries,
        "view_sql_map": view_sql_map,
        "db_stats": {
            "table_count": exec_bi["slice_counts"]["table_count"],
            "view_count": exec_bi["slice_counts"]["view_count"],
            "total_rows": total_rows,
        },
    }


def dispatch(action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute one RPC action and return the canonical API contract envelope."""
    started = time.perf_counter()
    req = payload or {}
    db_path = _STATE["db_path"]
    sql_dir = _STATE["sql_dir"]
    as_of_date = ""
    mutated = False

    try:
        if action == "reset_demo":
            seed_database(db_path, sql_dir, force=True)
            conn = get_connection(db_path)
            try:
                target_str = req.get("target_date")
                target_d = date.fromisoformat(target_str) if target_str else date.today()
                shift_info = shift_dates_to_today(conn, target_d)
                data = _bootstrap_payload(conn, shift_info)
                as_of_date = data["as_of_date"]
                mutated = True
            finally:
                conn.close()
        else:
            if not db_path.exists():
                seed_database(db_path, sql_dir, force=True)
            conn = get_connection(db_path)
            try:
                if action == "bootstrap":
                    shift_info = {"shifted": False, "delta_days": 0, "as_of_date": get_anchor_date(conn)}
                    if req.get("shift_to_today", True):
                        target_str = req.get("target_date")
                        target_d = date.fromisoformat(target_str) if target_str else date.today()
                        shift_info = shift_dates_to_today(conn, target_d)
                    data = _bootstrap_payload(conn, shift_info)
                elif action == "get_executive_bi":
                    data = _build_executive_bi(conn, str(req.get("hub_code", "ALL")))
                elif action == "get_view_sql":
                    view_name = str(req.get("view_name", "")).strip()
                    vmap = get_view_sql_map(sql_dir)
                    if view_name not in vmap:
                        raise SandboxError("NOT_FOUND", f"Unknown SQL view '{view_name}'.")
                    data = {"view_name": view_name, "sql_text": vmap[view_name]}
                elif action == "get_schema_catalog":
                    data = _get_schema_catalog(conn)
                elif action == "run_sql":
                    data = run_readonly_sql(conn, str(req.get("sql", "")), max_rows=int(req.get("max_rows", 500)))
                elif action == "get_saved_queries":
                    data = {
                        "queries": _rows_dicts(
                            conn.execute(
                                "SELECT query_id, title, category, description, sql_text FROM saved_sql_queries ORDER BY query_id"
                            ).fetchall()
                        )
                    }
                elif action == "export_query_csv":
                    cols = req.get("columns", [])
                    rows = req.get("rows", [])
                    if not isinstance(cols, list) or not isinstance(rows, list):
                        raise SandboxError("VALIDATION_ERROR", "Expected columns and rows arrays.")
                    data = _export_csv(cols, rows)
                elif action == "get_slice_preview_counts":
                    data = _get_slice_counts(conn)
                # v1.0 Live Operations Actions
                elif action == "get_replenishment":
                    data = ops.get_replenishment_workspace(
                        conn, str(req.get("hub_code", "ALL")), str(req.get("sku_filter", ""))
                    )
                elif action == "run_mrp":
                    data = ops.run_mrp(conn, str(req.get("actor_role", "Ops Coordinator")), str(req.get("hub_code", "ALL")))
                    mutated = True
                elif action == "decide_po":
                    data = ops.decide_po(
                        conn,
                        str(req.get("actor_role", "Ops Coordinator")),
                        str(req.get("po_id", "")),
                        str(req.get("decision", "")),
                        str(req.get("note", "")),
                    )
                    mutated = True
                elif action == "draft_manual_po":
                    data = ops.draft_manual_po(
                        conn,
                        str(req.get("actor_role", "Ops Coordinator")),
                        str(req.get("sku_id", "")),
                        str(req.get("hub_code", "RTM")),
                        int(req.get("qty", 50)),
                    )
                    mutated = True
                elif action == "update_rule":
                    data = update_rule(
                        conn,
                        str(req.get("actor_role", "Ops Coordinator")),
                        str(req.get("rule_key", "")),
                        req.get("rule_value"),
                    )
                    mutated = True
                elif action == "get_sync":
                    data = ops.get_sync_workspace(conn, str(req.get("hub_code", "ALL")))
                elif action == "run_sync":
                    data = ops.run_sync(
                        conn,
                        str(req.get("actor_role", "Ops Coordinator")),
                        str(req.get("batch_label", "daily-erp-wms-sync")),
                        bool(req.get("inject_messy", False)),
                    )
                    mutated = data.get("status") != "SKIPPED_IDEMPOTENT"
                elif action == "get_sample_csv":
                    data = ops.get_sample_csv()
                elif action == "upload_csv":
                    data = ops.upload_csv(
                        conn,
                        str(req.get("actor_role", "Ops Coordinator")),
                        str(req.get("filename", "upload.csv")),
                        str(req.get("csv_text", "")),
                    )
                    mutated = data.get("status") != "SKIPPED_IDEMPOTENT"
                elif action == "resolve_exception":
                    data = ops.resolve_exception(
                        conn,
                        str(req.get("actor_role", "Ops Coordinator")),
                        str(req.get("exc_id", "")),
                        str(req.get("resolution_action", "RESOLVED")),
                        str(req.get("note", "")),
                    )
                    mutated = True
                elif action == "run_nightly_batch":
                    data = ops.run_nightly_batch(conn, str(req.get("actor_role", "Ops Coordinator")))
                    mutated = True
                elif action == "run_what_if":
                    commit = bool(req.get("commit_mitigation", False))
                    data = ops.run_what_if(
                        conn,
                        float(req.get("demand_mult", 1.0)),
                        int(req.get("eu_lead_delta", 0)),
                        int(req.get("asia_lead_delta", 0)),
                        str(req.get("hub_code", "ALL")),
                        commit,
                        str(req.get("actor_role", "Ops Coordinator")),
                    )
                    mutated = commit and int(data.get("drafted_pos", 0)) > 0
                elif action == "get_ops_docs":
                    data = ops.get_ops_docs(conn, sql_dir)
                elif action == "export_pack":
                    data = ops.export_pack(conn, str(req.get("format", "xlsx")))
                else:
                    raise SandboxError("UNKNOWN_ACTION", f"Unsupported RPC action '{action}'.")
                as_of_date = get_anchor_date(conn)
            finally:
                conn.close()

        return {
            "ok": True,
            "data": data,
            "error": None,
            "meta": {
                "as_of_date": as_of_date,
                "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
                "action": action,
                "version": __version__,
                "mutated": mutated,
            },
        }
    except SandboxError as exc:
        return {
            "ok": False,
            "data": None,
            "error": {"code": exc.code, "message": exc.message},
            "meta": {
                "as_of_date": as_of_date,
                "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
                "action": action,
                "version": __version__,
                "mutated": False,
            },
        }
    except Exception as exc:  # pragma: no cover
        return {
            "ok": False,
            "data": None,
            "error": {"code": "INTERNAL_ERROR", "message": str(exc)},
            "meta": {
                "as_of_date": as_of_date,
                "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
                "action": action,
                "version": __version__,
                "mutated": False,
            },
        }
