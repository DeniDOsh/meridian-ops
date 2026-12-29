"""Interactive operational workflows for Meridian Ops v1.0.0.

Covers MRP/PO replenishment, Maker-Checker SoD approvals, idempotent ERP/WMS sync,
safe CSV upload with quarantine, dynamic Three-Way Match resolution, 6-step Nightly Batch,
shadow What-If disruption simulator, Ops Docs metadata, and multi-format exports.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import math
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from meridian.db import get_anchor_date
from meridian.rules import (
    check_po_approval_sod,
    get_rule_value,
    list_rules,
    log_audit,
    validate_role,
)
from meridian.sql_sandbox import SandboxError
from meridian.xlsx_writer import build_workbook_bytes


def _next_id(conn: sqlite3.Connection, table: str, pk_col: str, prefix: str, width: int = 4) -> str:
    rows = conn.execute(f'SELECT "{pk_col}" FROM "{table}" WHERE "{pk_col}" LIKE ?', (f"{prefix}%",)).fetchall()
    max_num = 0
    for r in rows:
        tail = str(r[0])[len(prefix) :]
        if tail.isdigit():
            max_num = max(max_num, int(tail))
    return f"{prefix}{max_num + 1:0{width}d}"


def _rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _create_dispatch(
    conn: sqlite3.Connection,
    channel: str,
    ref_type: str,
    ref_id: str,
    target: str,
    payload: dict[str, Any],
    status: str = "QUEUED",
    created_ts: str | None = None,
) -> str:
    did = _next_id(conn, "outbound_dispatches", "dispatch_id", "DSP-")
    ts = created_ts or f"{get_anchor_date(conn)} 12:05:00"
    conn.execute(
        "INSERT INTO outbound_dispatches VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (did, ts, channel, ref_type, ref_id, target, status, json.dumps(payload)),
    )
    return did


# ---------------------------------------------------------------------------
# Replenishment, MRP, PO Approval Queue & Governance
# ---------------------------------------------------------------------------

def get_replenishment_workspace(conn: sqlite3.Connection, hub_code: str = "ALL", sku_filter: str = "") -> dict[str, Any]:
    hub = (hub_code or "ALL").upper()
    sku_q = (sku_filter or "").strip().upper()

    cand_sql = "SELECT * FROM v_replenishment_candidates WHERE 1=1"
    cand_params: list[Any] = []
    if hub != "ALL":
        cand_sql += " AND hub_code = ?"
        cand_params.append(hub)
    if sku_q:
        cand_sql += " AND (UPPER(sku_id) LIKE ? OR UPPER(sku_name) LIKE ?)"
        cand_params.extend([f"%{sku_q}%", f"%{sku_q}%"])
    cand_sql += " ORDER BY stockout_risk_30d_eur DESC, est_po_excl_vat_eur DESC"

    po_sql = """
        SELECT po.*, s.sku_name, sup.supplier_name
        FROM purchase_orders po
        INNER JOIN skus s ON s.sku_id = po.sku_id
        INNER JOIN suppliers sup ON sup.supplier_id = po.supplier_id
        WHERE 1=1
    """
    po_params: list[Any] = []
    if hub != "ALL":
        po_sql += " AND po.hub_code = ?"
        po_params.append(hub)
    if sku_q:
        po_sql += " AND (UPPER(po.sku_id) LIKE ? OR UPPER(s.sku_name) LIKE ?)"
        po_params.extend([f"%{sku_q}%", f"%{sku_q}%"])
    po_sql += """
        ORDER BY CASE po.status
            WHEN 'PENDING_APPROVAL' THEN 1
            WHEN 'AUTO_APPROVED' THEN 2
            WHEN 'APPROVED' THEN 3
            WHEN 'DRAFT' THEN 4
            WHEN 'REJECTED' THEN 5
            ELSE 6
        END, po.created_ts DESC, po.po_id DESC
        LIMIT 40
    """

    forecast_summary = _rows(
        conn.execute(
            """
            SELECT abc_xyz_class, model_name, COUNT(*) AS series_count,
                   ROUND(AVG(mape_pct), 1) AS avg_wape_pct,
                   ROUND(AVG(bias_pct), 1) AS avg_bias_pct
            FROM v_forecast_accuracy
            GROUP BY abc_xyz_class, model_name
            ORDER BY abc_xyz_class ASC
            """
        ).fetchall()
    )

    return {
        "hub_code": hub,
        "sku_filter": sku_q,
        "candidates": _rows(conn.execute(cand_sql, cand_params).fetchall()),
        "purchase_orders": _rows(conn.execute(po_sql, po_params).fetchall()),
        "rules": list_rules(conn),
        "dispatches": _rows(
            conn.execute("SELECT * FROM outbound_dispatches ORDER BY dispatch_id DESC LIMIT 25").fetchall()
        ),
        "audit_log": _rows(
            conn.execute("SELECT * FROM audit_log ORDER BY audit_id DESC LIMIT 30").fetchall()
        ),
        "forecast_summary": forecast_summary,
    }


def run_mrp(conn: sqlite3.Connection, actor_role: str, hub_code: str = "ALL") -> dict[str, Any]:
    role = validate_role(actor_role)
    hub = (hub_code or "ALL").upper()
    as_of = get_anchor_date(conn)
    ts = f"{as_of} 12:00:00"
    year = as_of[:4]
    auto_cap = get_rule_value(conn, "po_auto_approve_eur", 2500.0)

    sql = "SELECT * FROM v_replenishment_candidates"
    params: list[Any] = []
    if hub != "ALL":
        sql += " WHERE hub_code = ?"
        params.append(hub)
    candidates = conn.execute(sql, params).fetchall()

    # Track SKU x Hub pairs that already have an active PO awaiting approval or approved
    existing_open = {
        (str(r[0]), str(r[1]))
        for r in conn.execute(
            "SELECT sku_id, hub_code FROM purchase_orders WHERE status IN ('DRAFT', 'PENDING_APPROVAL', 'AUTO_APPROVED', 'APPROVED')"
        ).fetchall()
    }

    created_auto = 0
    created_pending = 0
    skipped_covered = 0

    with conn:
        for cand in candidates:
            pair = (str(cand["sku_id"]), str(cand["hub_code"]))
            if pair in existing_open:
                skipped_covered += 1
                continue

            po_id = _next_id(conn, "purchase_orders", "po_id", f"PO-{year}-")
            qty = int(cand["recommended_qty"])
            excl = round(float(cand["est_po_excl_vat_eur"]), 2)
            incl = round(float(cand["est_po_incl_vat_eur"]), 2)
            expected = (date.fromisoformat(as_of) + timedelta(days=int(cand["lead_days"]))).isoformat()
            is_auto = excl < auto_cap

            status = "AUTO_APPROVED" if is_auto else "PENDING_APPROVAL"
            approved_by = "SYSTEM_RULE" if is_auto else None
            approved_ts = ts if is_auto else None
            note = (
                f"Earned-Autonomy auto-approval (< €{auto_cap:,.0f} cap)"
                if is_auto
                else f"Held for Maker-Checker approval (>= €{auto_cap:,.0f} cap)"
            )

            conn.execute(
                "INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    po_id, ts, cand["hub_code"], cand["sku_id"], cand["supplier_id"],
                    qty, cand["unit_cost_eur"], excl, incl, status, "AUTO_ROP",
                    expected, role, approved_by, approved_ts, note,
                ),
            )
            existing_open.add(pair)

            if is_auto:
                created_auto += 1
                conn.execute(
                    "UPDATE inventory_erp SET on_order_qty = on_order_qty + ? WHERE sku_id = ? AND hub_code = ?",
                    (qty, cand["sku_id"], cand["hub_code"]),
                )
                _create_dispatch(
                    conn,
                    "ERP_WEBHOOK",
                    "PO",
                    po_id,
                    "https://erp.meridian.example/webhooks/po",
                    {"event": "po.auto_approved", "po_id": po_id, "sku_id": cand["sku_id"], "hub_code": cand["hub_code"], "qty": qty, "total_incl_vat_eur": incl},
                    status="SENT_SIMULATED",
                    created_ts=ts,
                )
            else:
                created_pending += 1
                _create_dispatch(
                    conn,
                    "SLACK_ALERT",
                    "PO",
                    po_id,
                    "#ops-approvals",
                    {"event": "po.pending_sod", "po_id": po_id, "created_by": role, "total_excl_vat_eur": excl, "cap_eur": auto_cap},
                    status="QUEUED",
                    created_ts=ts,
                )

        log_audit(
            conn,
            role,
            "MRP_SWEEP_COMPLETED",
            "PURCHASE_ORDER",
            hub,
            {"auto_approved": created_auto, "pending_approval": created_pending, "skipped_covered": skipped_covered},
            event_ts=ts,
        )

    return {
        "created_auto_approved": created_auto,
        "created_pending_approval": created_pending,
        "skipped_covered": skipped_covered,
        "auto_cap_eur": auto_cap,
    }


def decide_po(
    conn: sqlite3.Connection,
    actor_role: str,
    po_id: str,
    decision: str,
    note: str = "",
) -> dict[str, Any]:
    role = validate_role(actor_role)
    act = (decision or "").strip().upper()
    if act not in ("APPROVE", "REJECT"):
        raise SandboxError("VALIDATION_ERROR", "Decision must be 'APPROVE' or 'REJECT'.")

    po_row = conn.execute("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone()
    if po_row is None:
        raise SandboxError("NOT_FOUND", f"Purchase Order '{po_id}' was not found.")

    # Enforce Maker-Checker (SOD-MC-01) and Approval Authority (SOD-PO-01)
    check_po_approval_sod(conn, role, po_row)

    new_status = "APPROVED" if act == "APPROVE" else "REJECTED"
    ts = f"{get_anchor_date(conn)} 13:10:00"
    clean_note = (note or f"{new_status} by {role}").strip()[:240]

    with conn:
        conn.execute(
            """
            UPDATE purchase_orders
            SET status = ?, approved_by_role = ?, approved_ts = ?, approval_note = ?
            WHERE po_id = ?
            """,
            (new_status, role, ts, clean_note, po_id),
        )
        if new_status == "APPROVED":
            conn.execute(
                "UPDATE inventory_erp SET on_order_qty = on_order_qty + ? WHERE sku_id = ? AND hub_code = ?",
                (int(po_row["ordered_qty"]), po_row["sku_id"], po_row["hub_code"]),
            )
            _create_dispatch(
                conn,
                "ERP_WEBHOOK",
                "PO",
                po_id,
                "https://erp.meridian.example/webhooks/po",
                {
                    "event": "po.approved",
                    "po_id": po_id,
                    "created_by_role": po_row["created_by_role"],
                    "approved_by_role": role,
                    "total_excl_vat_eur": po_row["total_excl_vat_eur"],
                    "total_incl_vat_eur": po_row["total_incl_vat_eur"],
                    "vat_rate": 0.21,
                },
                status="SENT_SIMULATED",
                created_ts=ts,
            )
        log_audit(
            conn,
            role,
            f"PO_{new_status}",
            "PURCHASE_ORDER",
            po_id,
            {"created_by_role": po_row["created_by_role"], "amount_eur": po_row["total_excl_vat_eur"], "note": clean_note},
            event_ts=ts,
        )

    return dict(conn.execute("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone())


def draft_manual_po(
    conn: sqlite3.Connection,
    actor_role: str,
    sku_id: str,
    hub_code: str,
    qty: int,
) -> dict[str, Any]:
    """Allow any role to draft a PO so Maker-Checker self-approval blocking can be tested live."""
    role = validate_role(actor_role)
    hub = (hub_code or "").upper()
    sku = conn.execute("SELECT * FROM skus WHERE sku_id = ?", (sku_id,)).fetchone()
    if sku is None:
        raise SandboxError("NOT_FOUND", f"SKU '{sku_id}' not found.")
    if hub not in ("RTM", "EIN", "ANR"):
        raise SandboxError("VALIDATION_ERROR", f"Invalid hub '{hub}'.")

    order_qty = max(int(sku["moq_units"]), int(qty))
    as_of = get_anchor_date(conn)
    ts = f"{as_of} 12:30:00"
    year = as_of[:4]
    po_id = _next_id(conn, "purchase_orders", "po_id", f"PO-{year}-")
    sup = conn.execute("SELECT contract_lead_days FROM suppliers WHERE supplier_id = ?", (sku["primary_supplier_id"],)).fetchone()
    expected = (date.fromisoformat(as_of) + timedelta(days=int(sup[0]))).isoformat()
    excl = round(order_qty * float(sku["unit_cost_eur"]), 2)
    incl = round(excl * (1.0 + float(sku["vat_rate"])), 2)
    cap = get_rule_value(conn, "po_auto_approve_eur", 2500.0)
    status = "AUTO_APPROVED" if excl < cap else "PENDING_APPROVAL"
    approved_by = "SYSTEM_RULE" if status == "AUTO_APPROVED" else None

    with conn:
        conn.execute(
            "INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                po_id, ts, hub, sku_id, sku["primary_supplier_id"], order_qty, sku["unit_cost_eur"],
                excl, incl, status, "MANUAL", expected, role, approved_by, ts if approved_by else None,
                "Manual draft submitted from Control Tower",
            ),
        )
        if status == "AUTO_APPROVED":
            conn.execute(
                "UPDATE inventory_erp SET on_order_qty = on_order_qty + ? WHERE sku_id = ? AND hub_code = ?",
                (order_qty, sku_id, hub),
            )
        log_audit(conn, role, "PO_MANUAL_DRAFT", "PURCHASE_ORDER", po_id, {"status": status, "amount_eur": excl}, event_ts=ts)

    return dict(conn.execute("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone())


# ---------------------------------------------------------------------------
# ERP <-> WMS Sync, Dynamic 3-Way Match, Idempotency & Safe CSV Upload
# ---------------------------------------------------------------------------

def get_sync_workspace(conn: sqlite3.Connection, hub_code: str = "ALL") -> dict[str, Any]:
    hub = (hub_code or "ALL").upper()
    exc_sql = "SELECT * FROM v_reconciliation_queue WHERE 1=1"
    exc_params: list[Any] = []
    if hub != "ALL":
        exc_sql += " AND hub_code = ?"
        exc_params.append(hub)
    exc_sql += " ORDER BY CASE status WHEN 'OPEN' THEN 0 WHEN 'ACKNOWLEDGED' THEN 1 ELSE 2 END, severity_rank ASC, detected_ts DESC LIMIT 60"

    twm_sql = """
        SELECT * FROM v_three_way_match
        WHERE match_status IN ('PRICE_HOLD', 'QTY_HOLD', 'NO_GR_HOLD', 'APPROVED_PAY')
    """
    twm_params: list[Any] = []
    if hub != "ALL":
        twm_sql += " AND hub_code = ?"
        twm_params.append(hub)
    twm_sql += " ORDER BY CASE match_status WHEN 'APPROVED_PAY' THEN 2 ELSE 1 END, exposure_eur DESC"

    matched_cnt_sql = "SELECT COUNT(*) FROM v_three_way_match WHERE match_status = 'MATCHED'"
    matched_params: list[Any] = []
    if hub != "ALL":
        matched_cnt_sql += " AND hub_code = ?"
        matched_params.append(hub)
    matched_count = int(conn.execute(matched_cnt_sql, matched_params).fetchone()[0])

    return {
        "hub_code": hub,
        "exceptions": _rows(conn.execute(exc_sql, exc_params).fetchall()),
        "three_way_holds": _rows(conn.execute(twm_sql, twm_params).fetchall()),
        "three_way_matched_count": matched_count,
        "pipeline_runs": _rows(
            conn.execute("SELECT * FROM pipeline_runs ORDER BY started_ts DESC, run_id DESC LIMIT 20").fetchall()
        ),
        "price_tolerance_pct": get_rule_value(conn, "invoice_price_tolerance_pct", 3.0),
    }


def run_sync(
    conn: sqlite3.Connection,
    actor_role: str,
    batch_label: str = "daily-erp-wms-sync",
    inject_messy: bool = False,
) -> dict[str, Any]:
    role = validate_role(actor_role)
    if role == "Procurement Approver":
        log_audit(conn, role, "SOD_BLOCKED_SYNC", "PIPELINE", batch_label, {"rule": "SOD-OPS-01"})
        conn.commit()
        raise SandboxError(
            "SOD_GOV_01",
            "Operational SoD: Procurement Approver is read-only for ERP/WMS sync runs. Switch to Ops Coordinator or Systems Admin.",
        )

    as_of = get_anchor_date(conn)
    ts = f"{as_of} 14:00:00"
    label = (batch_label or "daily-erp-wms-sync").strip()[:64]
    source_name = "MESSY_SYNC_SIM" if inject_messy else "ERP_WMS_DAILY"
    idem_key = _sha256(f"{source_name}:{label}:{as_of}")

    existing = conn.execute(
        "SELECT run_id, started_ts, status FROM pipeline_runs WHERE idempotency_key = ?",
        (idem_key,),
    ).fetchone()
    if existing is not None:
        log_audit(
            conn,
            role,
            "SYNC_SKIPPED_IDEMPOTENT",
            "PIPELINE_RUN",
            str(existing["run_id"]),
            {"idempotency_key": idem_key, "batch_label": label},
            run_id=str(existing["run_id"]),
            event_ts=ts,
        )
        conn.commit()
        return {
            "status": "SKIPPED_IDEMPOTENT",
            "existing_run_id": str(existing["run_id"]),
            "idempotency_key": idem_key,
            "batch_label": label,
            "exceptions_found": 0,
            "message": f"Duplicate idempotency key ({idem_key[:12]}…) matched {existing['run_id']}. No rows duplicated.",
        }

    run_id = _next_id(conn, "pipeline_runs", "run_id", "RUN-SYNC-")
    new_exc = 0
    rows_in = 180

    with conn:
        # Insert pipeline_runs first to satisfy FK from reconciliation_exceptions
        conn.execute(
            "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, ts, source_name, label, idem_key, rows_in, rows_in, 0, 0, "SUCCESS", role, "{}"),
        )

        if inject_messy:
            rows_in = 183
            # 1) Phantom stock break on MRD-010 RTM
            row_inv = conn.execute(
                "SELECT e.on_hand_qty, w.physical_qty, s.unit_cost_eur FROM inventory_erp e "
                "INNER JOIN inventory_wms w ON w.sku_id=e.sku_id AND w.hub_code=e.hub_code "
                "INNER JOIN skus s ON s.sku_id=e.sku_id WHERE e.sku_id='MRD-010' AND e.hub_code='RTM'"
            ).fetchone()
            if row_inv:
                new_phys = max(0, int(row_inv["physical_qty"]) - 14)
                conn.execute(
                    "UPDATE inventory_wms SET physical_qty=?, last_scan_ts=? WHERE sku_id='MRD-010' AND hub_code='RTM'",
                    (new_phys, ts),
                )
                var_eur = round(abs(new_phys - int(row_inv["on_hand_qty"])) * float(row_inv["unit_cost_eur"]), 2)
                exc_id = _next_id(conn, "reconciliation_exceptions", "exc_id", "EXC-")
                conn.execute(
                    "INSERT INTO reconciliation_exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        exc_id, run_id, ts, "PHANTOM_STOCK", "CRITICAL" if var_eur > 500 else "HIGH",
                        "RTM", "MRD-010", None, int(row_inv["on_hand_qty"]), new_phys, var_eur,
                        "OPEN", None, None, None, f"Injected messy batch variance: -14 units (€{var_eur:,.2f}).",
                    ),
                )
                new_exc += 1

            # 2) Duplicate ASN flagged
            sample_asn = conn.execute("SELECT * FROM asn_receipts WHERE is_duplicate=0 ORDER BY asn_id DESC LIMIT 1").fetchone()
            if sample_asn:
                dup_id = _next_id(conn, "asn_receipts", "asn_id", f"ASN-{as_of[:4]}-")
                conn.execute(
                    "INSERT INTO asn_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        dup_id, sample_asn["po_id"], sample_asn["supplier_id"], sample_asn["hub_code"],
                        sample_asn["sku_id"], sample_asn["promised_date"], as_of,
                        sample_asn["shipped_qty"], sample_asn["received_qty"], sample_asn["quality_passed_qty"],
                        "DUPLICATE_FLAGGED", 1,
                    ),
                )
                exc_id = _next_id(conn, "reconciliation_exceptions", "exc_id", "EXC-")
                conn.execute(
                    "INSERT INTO reconciliation_exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        exc_id, run_id, ts, "DUPLICATE_ASN", "HIGH",
                        sample_asn["hub_code"], sample_asn["sku_id"], dup_id, None, None,
                        round(float(sample_asn["shipped_qty"]) * 18.0, 2),
                        "OPEN", None, None, None, f"Duplicate ASN {dup_id} on {sample_asn['po_id']} blocked from double-receipt.",
                    ),
                )
                new_exc += 1

            # 3) Overpriced supplier invoice triggering dynamic v_three_way_match PRICE_HOLD
            matched_inv = conn.execute(
                "SELECT po.po_id, po.sku_id, po.hub_code, po.supplier_id, po.unit_cost_eur, a.asn_id, a.quality_passed_qty "
                "FROM purchase_orders po INNER JOIN asn_receipts a ON a.po_id = po.po_id "
                "LEFT JOIN supplier_invoices si ON si.po_id = po.po_id "
                "WHERE a.is_duplicate=0 AND si.invoice_id IS NULL LIMIT 1"
            ).fetchone()
            if matched_inv is None:
                matched_inv = conn.execute(
                    "SELECT po.po_id, po.sku_id, po.hub_code, po.supplier_id, po.unit_cost_eur, a.asn_id, a.quality_passed_qty "
                    "FROM purchase_orders po INNER JOIN asn_receipts a ON a.po_id = po.po_id "
                    "WHERE a.is_duplicate=0 LIMIT 1"
                ).fetchone()
            if matched_inv:
                inv_id = _next_id(conn, "supplier_invoices", "invoice_id", f"INV-{as_of[:4]}-")
                billed_cost = round(float(matched_inv["unit_cost_eur"]) * 1.09, 2)
                b_qty = int(matched_inv["quality_passed_qty"])
                excl = round(billed_cost * b_qty, 2)
                vat = round(excl * 0.21, 2)
                conn.execute(
                    "INSERT INTO supplier_invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        inv_id, matched_inv["po_id"], matched_inv["asn_id"], matched_inv["supplier_id"],
                        as_of, b_qty, billed_cost, excl, vat, round(excl + vat, 2),
                        "PRICE_HOLD", "Billed +9.0% above PO price (dynamic 3-Way Match hold)",
                    ),
                )
                exc_id = _next_id(conn, "reconciliation_exceptions", "exc_id", "EXC-")
                exp_eur = round((billed_cost - float(matched_inv["unit_cost_eur"])) * b_qty, 2)
                conn.execute(
                    "INSERT INTO reconciliation_exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        exc_id, run_id, ts, "INVOICE_PRICE_VARIANCE", "HIGH",
                        matched_inv["hub_code"], matched_inv["sku_id"], inv_id, b_qty, b_qty,
                        exp_eur, "OPEN", None, None, None,
                        f"Invoice {inv_id} billed +9.0% above PO unit cost (€{exp_eur:,.2f} exposure).",
                    ),
                )
                new_exc += 1

        else:
            # Clean sync checks live inventory_erp vs inventory_wms drift
            var_pct = get_rule_value(conn, "erp_wms_variance_pct", 2.0)
            var_eur = get_rule_value(conn, "erp_wms_variance_eur", 500.0)
            drifts = conn.execute(
                """
                SELECT sku_id, hub_code, erp_on_hand_qty, wms_physical_qty, erp_wms_variance_eur, erp_wms_variance_pct
                FROM v_inventory_health
                WHERE erp_wms_variance_pct > ? OR erp_wms_variance_eur > ?
                """,
                (var_pct, var_eur),
            ).fetchall()
            open_pairs = {
                (str(r[0]), str(r[1]))
                for r in conn.execute(
                    "SELECT sku_id, hub_code FROM reconciliation_exceptions WHERE status='OPEN' AND exc_type IN ('PHANTOM_STOCK','UNRECORDED_SURPLUS')"
                ).fetchall()
            }
            for d in drifts:
                if (str(d["sku_id"]), str(d["hub_code"])) not in open_pairs:
                    exc_id = _next_id(conn, "reconciliation_exceptions", "exc_id", "EXC-")
                    etype = "PHANTOM_STOCK" if int(d["wms_physical_qty"]) < int(d["erp_on_hand_qty"]) else "UNRECORDED_SURPLUS"
                    sev = "CRITICAL" if float(d["erp_wms_variance_eur"]) > var_eur else "HIGH"
                    conn.execute(
                        "INSERT INTO reconciliation_exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            exc_id, run_id, ts, etype, sev, d["hub_code"], d["sku_id"], None,
                            int(d["erp_on_hand_qty"]), int(d["wms_physical_qty"]), float(d["erp_wms_variance_eur"]),
                            "OPEN", None, None, None, f"Auto-detected variance ({d['erp_wms_variance_pct']}%).",
                        ),
                    )
                    new_exc += 1

        status = "SUCCESS_WITH_WARNINGS" if new_exc > 0 else "SUCCESS"
        summary = {"inject_messy": inject_messy, "new_exceptions": new_exc}
        conn.execute(
            "UPDATE pipeline_runs SET rows_in=?, rows_accepted=?, exceptions_found=?, status=?, summary_json=? WHERE run_id=?",
            (rows_in, rows_in - (1 if inject_messy else 0), new_exc, status, json.dumps(summary), run_id),
        )
        log_audit(conn, role, "SYNC_COMPLETED", "PIPELINE_RUN", run_id, {"status": status, "idempotency_key": idem_key, **summary}, run_id=run_id, event_ts=ts)

    return {
        "run_id": run_id,
        "status": status,
        "idempotency_key": idem_key,
        "batch_label": label,
        "exceptions_found": new_exc,
        "message": f"Run {run_id} finished ({status}) with {new_exc} new exception(s).",
    }


def get_sample_csv() -> dict[str, str]:
    """Return a realistic messy WMS snapshot CSV containing defects and an XSS test string."""
    csv_text = "\n".join([
        "sku_id,hub_code,physical_qty,damaged_qty,bin_location,note",
        "MRD-001,RTM,112,0,RTM-B-02,Routine cycle count",
        "MRD-002,EIN,94,1,EIN-C-03,Count verified by handheld scanner",
        "MRD-003,ANR,88,0,ANR-D-04,Clean receipt bin check",
        "MRD-005,RTM,140,0,RTM-A-06,Pallet restocked <img src=x onerror=alert(1)>",
        "MRD-999,RTM,45,0,RTM-X-01,Unknown SKU should quarantine",
        "MRD-007,AMS,30,0,AMS-A-01,Invalid hub code should quarantine",
        "MRD-008,EIN,-15,0,EIN-B-08,Negative quantity should quarantine",
        "MRD-010,ANR,notanumber,0,ANR-A-10,Non-integer quantity should quarantine",
    ]) + "\n"
    return {
        "filename": "meridian_messy_wms_sample.csv",
        "content_type": "text/csv;charset=utf-8",
        "csv_text": csv_text,
    }


def upload_csv(
    conn: sqlite3.Connection,
    actor_role: str,
    filename: str,
    csv_text: str,
) -> dict[str, Any]:
    role = validate_role(actor_role)
    if role == "Procurement Approver":
        raise SandboxError(
            "SOD_GOV_01",
            "Operational SoD: Procurement Approver cannot ingest WMS CSV files. Switch to Ops Coordinator or Systems Admin.",
        )

    required = {"sku_id", "hub_code", "physical_qty"}
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    headers = {h.strip() for h in (reader.fieldnames or []) if h}
    if not required.issubset(headers):
        missing = sorted(required - headers)
        raise SandboxError("VALIDATION_ERROR", f"CSV missing required column(s): {', '.join(missing)}.")

    as_of = get_anchor_date(conn)
    ts = f"{as_of} 14:30:00"
    idem_key = _sha256(f"CSV_UPLOAD:{filename}:{csv_text}")
    existing = conn.execute("SELECT run_id FROM pipeline_runs WHERE idempotency_key = ?", (idem_key,)).fetchone()
    if existing is not None:
        return {
            "status": "SKIPPED_IDEMPOTENT",
            "run_id": str(existing[0]),
            "idempotency_key": idem_key,
            "rows_in": 0,
            "rows_accepted": 0,
            "rows_quarantined": 0,
            "quarantine_errors": [],
            "message": f"Identical CSV already ingested in {existing[0]} (SHA-256 match).",
        }

    valid_skus = {str(r[0]) for r in conn.execute("SELECT sku_id FROM skus").fetchall()}
    valid_hubs = {str(r[0]) for r in conn.execute("SELECT hub_code FROM warehouses").fetchall()}

    accepted = 0
    quarantine_errors: list[dict[str, Any]] = []
    rows_list = list(reader)
    run_id = _next_id(conn, "pipeline_runs", "run_id", "RUN-CSV-")

    with conn:
        conn.execute(
            "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, ts, "CSV_UPLOAD", filename[:64], idem_key, len(rows_list), 0, 0, 0, "SUCCESS", role, "{}"),
        )

        for idx, raw in enumerate(rows_list, start=2):
            sku_id = str(raw.get("sku_id") or "").strip().upper()
            hub_code = str(raw.get("hub_code") or "").strip().upper()
            qty_raw = str(raw.get("physical_qty") or "").strip()
            dmg_raw = str(raw.get("damaged_qty") or "0").strip()
            bin_loc = str(raw.get("bin_location") or f"{hub_code}-CSV").strip()[:48]
            note_raw = str(raw.get("note") or "").strip()[:160]

            reason: str | None = None
            qty = 0
            dmg = 0
            if sku_id not in valid_skus:
                reason = f"Unknown SKU '{sku_id}' (FK violation against skus)"
            elif hub_code not in valid_hubs:
                reason = f"Unknown hub '{hub_code}' (expected RTM, EIN, or ANR)"
            else:
                try:
                    qty = int(qty_raw)
                    dmg = int(dmg_raw) if dmg_raw else 0
                    if qty < 0 or dmg < 0:
                        reason = f"Negative quantity rejected (physical_qty={qty_raw}, damaged_qty={dmg_raw})"
                except ValueError:
                    reason = f"Non-integer quantity rejected (physical_qty='{qty_raw}')"

            if reason:
                quarantine_errors.append({
                    "line": idx,
                    "sku_id": sku_id or "(empty)",
                    "hub_code": hub_code or "(empty)",
                    "reason": reason,
                    "note": note_raw,
                })
                exc_id = _next_id(conn, "reconciliation_exceptions", "exc_id", "EXC-")
                fk_hub = hub_code if hub_code in valid_hubs else None
                fk_sku = sku_id if sku_id in valid_skus else None
                conn.execute(
                    "INSERT INTO reconciliation_exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        exc_id, run_id, ts, "CSV_QUARANTINE", "MEDIUM",
                        fk_hub, fk_sku, f"{filename}:L{idx}", None, None, 0.0,
                        "OPEN", None, None, None, f"{reason}. Note: {note_raw}" if note_raw else reason,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE inventory_wms SET physical_qty=?, damaged_qty=?, bin_location=?, last_scan_ts=? WHERE sku_id=? AND hub_code=?",
                    (qty, dmg, bin_loc, ts, sku_id, hub_code),
                )
                accepted += 1
                if note_raw:
                    log_audit(conn, role, "CSV_ROW_NOTE", "WMS", f"{sku_id}@{hub_code}", {"note": note_raw, "physical_qty": qty}, run_id=run_id, event_ts=ts)

        q_count = len(quarantine_errors)
        status = "SUCCESS_WITH_WARNINGS" if q_count > 0 else "SUCCESS"
        conn.execute(
            "UPDATE pipeline_runs SET rows_accepted=?, rows_quarantined=?, exceptions_found=?, status=?, summary_json=? WHERE run_id=?",
            (accepted, q_count, q_count, status, json.dumps({"filename": filename, "quarantined": q_count}), run_id),
        )
        log_audit(conn, role, "CSV_UPLOADED", "PIPELINE_RUN", run_id, {"filename": filename, "accepted": accepted, "quarantined": q_count}, run_id=run_id, event_ts=ts)

    return {
        "run_id": run_id,
        "status": status,
        "idempotency_key": idem_key,
        "rows_in": len(rows_list),
        "rows_accepted": accepted,
        "rows_quarantined": len(quarantine_errors),
        "quarantine_errors": quarantine_errors,
        "message": f"Ingested {accepted}/{len(rows_list)} row(s); quarantined {len(quarantine_errors)} defect row(s).",
    }


def resolve_exception(
    conn: sqlite3.Connection,
    actor_role: str,
    exc_id: str,
    resolution_action: str = "ACKNOWLEDGED",
    note: str = "",
) -> dict[str, Any]:
    role = validate_role(actor_role)
    exc = conn.execute("SELECT * FROM reconciliation_exceptions WHERE exc_id = ?", (exc_id,)).fetchone()
    if exc is None:
        raise SandboxError("NOT_FOUND", f"Exception '{exc_id}' not found.")

    act = (resolution_action or "RESOLVED").strip().upper()
    ts = f"{get_anchor_date(conn)} 15:00:00"
    new_status = "ACKNOWLEDGED" if act == "ACKNOWLEDGE" else "RESOLVED"

    if act == "APPROVE_INVOICE_VARIANCE" and role == "Ops Coordinator":
        raise SandboxError(
            "SOD_PO_01",
            "Payment Control SoD: Ops Coordinator cannot release held invoices for payment. Switch to Procurement Approver or Systems Admin.",
        )

    if float(exc["variance_eur"] or 0.0) >= 2500.0 and role == "Ops Coordinator" and act != "ACKNOWLEDGE":
        raise SandboxError(
            "SOD_PO_01",
            "Variance SoD: Exceptions >= €2,500 require Procurement Approver or Systems Admin to resolve.",
        )

    with conn:
        if act == "SYNC_ERP_TO_WMS" and exc["sku_id"] and exc["hub_code"]:
            wms = conn.execute(
                "SELECT physical_qty FROM inventory_wms WHERE sku_id=? AND hub_code=?",
                (exc["sku_id"], exc["hub_code"]),
            ).fetchone()
            if wms is not None:
                conn.execute(
                    "UPDATE inventory_erp SET on_hand_qty=?, last_sync_ts=? WHERE sku_id=? AND hub_code=?",
                    (int(wms[0]), ts, exc["sku_id"], exc["hub_code"]),
                )
        elif act == "APPROVE_INVOICE_VARIANCE" and exc["ref_id"]:
            conn.execute(
                "UPDATE supplier_invoices SET match_status='APPROVED_PAY', hold_reason=? WHERE invoice_id=?",
                (f"Released by {role}: {note or 'Approved after vendor check'}", exc["ref_id"]),
            )

        conn.execute(
            """
            UPDATE reconciliation_exceptions
            SET status=?, resolution_action=?, resolved_by_role=?, resolved_ts=?, note=COALESCE(NULLIF(?, ''), note)
            WHERE exc_id=?
            """,
            (new_status, act, role, ts, note, exc_id),
        )
        log_audit(conn, role, f"EXCEPTION_{new_status}", "EXCEPTION", exc_id, {"action": act, "exc_type": exc["exc_type"]}, event_ts=ts)

    return dict(conn.execute("SELECT * FROM reconciliation_exceptions WHERE exc_id = ?", (exc_id,)).fetchone())


# ---------------------------------------------------------------------------
# 6-Step Orchestrated Clock ("Run Nightly Batch / Advance 1 Day")
# ---------------------------------------------------------------------------

def run_nightly_batch(conn: sqlite3.Connection, actor_role: str) -> dict[str, Any]:
    role = validate_role(actor_role)
    if role == "Procurement Approver":
        raise SandboxError(
            "SOD_GOV_01",
            "Operational SoD: Procurement Approver cannot trigger the nightly batch clock. Switch to Ops Coordinator or Systems Admin.",
        )

    old_date = date.fromisoformat(get_anchor_date(conn))
    new_date = old_date + timedelta(days=1)
    new_str = new_date.isoformat()
    ts = f"{new_str} 02:00:00"
    idem_key = _sha256(f"NIGHTLY_BATCH:{new_str}")
    run_id = _next_id(conn, "pipeline_runs", "run_id", "RUN-NIGHT-")
    steps: list[dict[str, Any]] = []

    with conn:
        # Advance business date clock by +1 day
        conn.execute(
            "UPDATE governance_rules SET rule_text = ?, updated_ts = ? WHERE rule_key = 'sim_business_date'",
            (new_str, ts),
        )
        conn.execute(
            "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, ts, "NIGHTLY_BATCH", f"nightly-{new_str}", idem_key, 0, 0, 0, 0, "SUCCESS", role, "{}"),
        )

        # Step 1: Simulate daily B2B demand & WMS consumption
        t0 = time.perf_counter()
        fc_rows = conn.execute(
            "SELECT f.sku_id, f.hub_code, f.forecast_daily_qty, s.unit_price_eur, s.vat_rate "
            "FROM sku_forecasts f INNER JOIN skus s ON s.sku_id=f.sku_id "
            "WHERE f.as_of_date = (SELECT MAX(as_of_date) FROM sku_forecasts f2 WHERE f2.sku_id=f.sku_id AND f2.hub_code=f.hub_code)"
        ).fetchall()
        orders_inserted = 0
        for r in fc_rows:
            qty = max(0, int(round(float(r["forecast_daily_qty"]) * (0.9 if new_date.weekday() < 5 else 0.25))))
            if qty <= 0:
                continue
            inv = conn.execute(
                "SELECT physical_qty FROM inventory_wms WHERE sku_id=? AND hub_code=?",
                (r["sku_id"], r["hub_code"]),
            ).fetchone()
            avail = int(inv[0]) if inv else 0
            shipped = min(qty, avail)
            vat = round(shipped * float(r["unit_price_eur"]) * float(r["vat_rate"]), 2)
            conn.execute(
                "INSERT INTO sales_orders_daily (order_date, hub_code, sku_id, ordered_qty, shipped_qty, unit_price_eur, vat_amount_eur, customer_tier) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (new_str, r["hub_code"], r["sku_id"], qty, shipped, r["unit_price_eur"], vat, "MID_MARKET"),
            )
            new_phys = max(0, avail - shipped)
            conn.execute("UPDATE inventory_wms SET physical_qty=?, last_scan_ts=? WHERE sku_id=? AND hub_code=?", (new_phys, ts, r["sku_id"], r["hub_code"]))
            conn.execute("UPDATE inventory_erp SET on_hand_qty=MAX(0, on_hand_qty-?), last_sync_ts=? WHERE sku_id=? AND hub_code=?", (shipped, ts, r["sku_id"], r["hub_code"]))
            orders_inserted += 1
        steps.append({"step": 1, "name": "ERP / WMS Demand Sync", "detail": f"Processed {orders_inserted} daily order line(s) for {new_str}", "ms": round((time.perf_counter() - t0) * 1000, 1), "status": "OK"})

        # Step 2: Receive any POs due on or before new_str
        t0 = time.perf_counter()
        due_pos = conn.execute(
            "SELECT * FROM purchase_orders WHERE status IN ('AUTO_APPROVED','APPROVED') AND expected_date <= ?",
            (new_str,),
        ).fetchall()
        received_cnt = 0
        for po in due_pos:
            asn_id = _next_id(conn, "asn_receipts", "asn_id", f"ASN-{new_str[:4]}-")
            qty = int(po["ordered_qty"])
            conn.execute(
                "INSERT INTO asn_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (asn_id, po["po_id"], po["supplier_id"], po["hub_code"], po["sku_id"], po["expected_date"], new_str, qty, qty, qty, "RECEIVED", 0),
            )
            conn.execute("UPDATE purchase_orders SET status='CLOSED' WHERE po_id=?", (po["po_id"],))
            conn.execute("UPDATE inventory_erp SET on_hand_qty=on_hand_qty+?, on_order_qty=MAX(0, on_order_qty-?) WHERE sku_id=? AND hub_code=?", (qty, qty, po["sku_id"], po["hub_code"]))
            conn.execute("UPDATE inventory_wms SET physical_qty=physical_qty+? WHERE sku_id=? AND hub_code=?", (qty, po["sku_id"], po["hub_code"]))
            received_cnt += 1
        steps.append({"step": 2, "name": "Goods Receipt & 3-Way Match", "detail": f"Received {received_cnt} due PO(s); re-checked dynamic invoice holds", "ms": round((time.perf_counter() - t0) * 1000, 1), "status": "OK"})

        # Step 3: Refresh demand forecast date stamp (SES single-step update)
        t0 = time.perf_counter()
        fc_updated = 0
        for r in fc_rows:
            d_row = conn.execute(
                "SELECT COALESCE(SUM(ordered_qty), 0) FROM sales_orders_daily WHERE order_date=? AND sku_id=? AND hub_code=?",
                (new_str, r["sku_id"], r["hub_code"]),
            ).fetchone()
            actual = float(d_row[0])
            old_fc = conn.execute(
                "SELECT forecast_daily_qty, forecast_std_daily, mape_pct, bias_pct, model_name, alpha_param FROM sku_forecasts WHERE sku_id=? AND hub_code=? ORDER BY as_of_date DESC LIMIT 1",
                (r["sku_id"], r["hub_code"]),
            ).fetchone()
            alpha = float(old_fc["alpha_param"])
            new_lvl = round(max(0.05, alpha * actual + (1.0 - alpha) * float(old_fc["forecast_daily_qty"])), 3)
            conn.execute(
                "INSERT OR REPLACE INTO sku_forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["sku_id"], r["hub_code"], new_str, new_lvl, old_fc["forecast_std_daily"], old_fc["mape_pct"], old_fc["bias_pct"], old_fc["model_name"], alpha),
            )
            fc_updated += 1
        steps.append({"step": 3, "name": "SES Forecast Refresh", "detail": f"Updated {fc_updated} SKU×Hub exponential smoothing series", "ms": round((time.perf_counter() - t0) * 1000, 1), "status": "OK"})

    # Steps 4 & 5: MRP sweep & Earned-Autonomy dispatch (reuse existing helpers cleanly)
    t0 = time.perf_counter()
    mrp_res = run_mrp(conn, actor_role=role, hub_code="ALL")
    steps.append({"step": 4, "name": "MRP / Auto-ROP Sweep", "detail": f"Drafted {mrp_res['created_auto_approved']} auto-approved & {mrp_res['created_pending_approval']} pending PO(s)", "ms": round((time.perf_counter() - t0) * 1000, 1), "status": "OK"})

    t0 = time.perf_counter()
    open_exc = int(conn.execute("SELECT COUNT(*) FROM reconciliation_exceptions WHERE status='OPEN'").fetchone()[0])
    twm_holds = int(conn.execute("SELECT COUNT(*) FROM v_three_way_match WHERE match_status IN ('PRICE_HOLD','QTY_HOLD','NO_GR_HOLD')").fetchone()[0])
    steps.append({"step": 5, "name": "Earned-Autonomy & Dispatches", "detail": f"Tracked {twm_holds} invoice hold(s) and {open_exc} open exception(s)", "ms": round((time.perf_counter() - t0) * 1000, 1), "status": "OK"})

    # Step 6: Refresh KPI snapshot summary
    t0 = time.perf_counter()
    kpi = dict(conn.execute("SELECT fill_rate_pct, stockout_risk_30d_eur, working_capital_eur FROM v_executive_kpis").fetchone())
    steps.append({"step": 6, "name": "KPI Snapshot Published", "detail": f"Fill {kpi['fill_rate_pct']}% · 30d Risk €{kpi['stockout_risk_30d_eur']:,.0f}", "ms": round((time.perf_counter() - t0) * 1000, 1), "status": "OK"})

    with conn:
        conn.execute(
            "UPDATE pipeline_runs SET rows_in=?, rows_accepted=?, exceptions_found=?, status=?, summary_json=? WHERE run_id=?",
            (orders_inserted, orders_inserted, open_exc, "SUCCESS", json.dumps({"new_date": new_str, "steps": steps}), run_id),
        )
        log_audit(conn, role, "NIGHTLY_BATCH_COMPLETED", "PIPELINE_RUN", run_id, {"old_date": old_date.isoformat(), "new_date": new_str, "orders": orders_inserted}, run_id=run_id, event_ts=ts)

    return {"run_id": run_id, "previous_date": old_date.isoformat(), "as_of_date": new_str, "steps": steps}


# ---------------------------------------------------------------------------
# Shadow What-If Disruption Simulator
# ---------------------------------------------------------------------------

def run_what_if(
    conn: sqlite3.Connection,
    demand_mult: float = 1.0,
    eu_lead_delta: int = 0,
    asia_lead_delta: int = 0,
    hub_code: str = "ALL",
    commit_mitigation: bool = False,
    actor_role: str = "Ops Coordinator",
) -> dict[str, Any]:
    role = validate_role(actor_role)
    hub = (hub_code or "ALL").upper()
    dm = max(0.5, min(2.5, float(demand_mult)))
    eu_d = max(-5, min(45, int(eu_lead_delta)))
    asia_d = max(-5, min(45, int(asia_lead_delta)))

    sql = "SELECT * FROM v_inventory_health"
    params: list[Any] = []
    if hub != "ALL":
        sql += " WHERE hub_code = ?"
        params.append(hub)
    rows = conn.execute(sql, params).fetchall()

    base_risk_total = 0.0
    stress_risk_total = 0.0
    base_stockout_skus = 0
    stress_stockout_skus = 0
    total_mitigation_eur = 0.0
    impacted: list[dict[str, Any]] = []

    for r in rows:
        mu = float(r["mu_d"])
        sig = float(r["sigma_d"])
        lead = int(r["lead_days"])
        lead_std = float(r["lead_std_days"])
        phys = int(r["wms_physical_qty"])
        on_ord = int(r["on_order_qty"])
        alloc = int(r["allocated_qty"])
        unit_price = float(r["unit_price_eur"])
        unit_cost = float(r["unit_cost_eur"])
        moq = int(r["moq_units"])
        mult = int(r["order_multiple"])
        z = float(r["z_score"])

        base_risk = float(r["stockout_risk_30d_eur"])
        base_risk_total += base_risk
        if base_risk > 0:
            base_stockout_skus += 1

        stress_mu = mu * dm
        delta_l = eu_d if r["supplier_region"] == "EU" else asia_d
        stress_lead = max(1, lead + delta_l)
        horizon_days = 30 + max(0, delta_l)
        avail = max(0, phys + on_ord - alloc)
        projected_demand = math.ceil(horizon_days * stress_mu)
        shortfall = max(0, projected_demand - avail)
        stress_risk = round(shortfall * unit_price, 2)
        stress_risk_total += stress_risk
        if shortfall > 0:
            stress_stockout_skus += 1

        stress_ss = math.ceil(z * math.sqrt(max(0.0, stress_lead * sig * sig * dm + stress_mu * stress_mu * lead_std * lead_std)))
        stress_rop = math.ceil(stress_mu * stress_lead) + stress_ss
        mit_qty = 0
        mit_eur = 0.0
        if shortfall > 0:
            raw_mit = max(moq, shortfall + max(0, stress_rop - avail))
            mit_qty = math.ceil(raw_mit / mult) * mult
            mit_eur = round(mit_qty * unit_cost, 2)
            total_mitigation_eur += mit_eur

        if stress_risk > 0 or base_risk > 0:
            impacted.append({
                "sku_id": r["sku_id"],
                "sku_name": r["sku_name"],
                "hub_code": r["hub_code"],
                "supplier_id": r["supplier_id"],
                "supplier_region": r["supplier_region"],
                "baseline_dos": round(float(r["days_of_supply"]), 1),
                "stressed_dos": round((max(0, phys - alloc) / stress_mu) if stress_mu > 0.01 else 999.0, 1),
                "baseline_risk_eur": round(base_risk, 2),
                "stressed_risk_eur": stress_risk,
                "delta_risk_eur": round(stress_risk - base_risk, 2),
                "mitigation_qty": mit_qty,
                "mitigation_eur": mit_eur,
                "unit_cost_eur": unit_cost,
                "lead_days": stress_lead,
                "vat_rate": float(r["vat_rate"]),
            })

    impacted.sort(key=lambda x: x["stressed_risk_eur"], reverse=True)
    top_impacted = impacted[:12]

    drafted_pos = 0
    if commit_mitigation and top_impacted:
        as_of = get_anchor_date(conn)
        ts = f"{as_of} 16:00:00"
        cap = get_rule_value(conn, "po_auto_approve_eur", 2500.0)
        with conn:
            for item in top_impacted:
                if item["mitigation_qty"] <= 0:
                    continue
                po_id = _next_id(conn, "purchase_orders", "po_id", f"PO-{as_of[:4]}-")
                excl = item["mitigation_eur"]
                incl = round(excl * (1.0 + item["vat_rate"]), 2)
                is_auto = excl < cap
                status = "AUTO_APPROVED" if is_auto else "PENDING_APPROVAL"
                expected = (date.fromisoformat(as_of) + timedelta(days=item["lead_days"])).isoformat()
                conn.execute(
                    "INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        po_id, ts, item["hub_code"], item["sku_id"], item["supplier_id"],
                        item["mitigation_qty"], item["unit_cost_eur"], excl, incl, status,
                        "WHAT_IF_MITIGATION", expected, role, "SYSTEM_RULE" if is_auto else None,
                        ts if is_auto else None, f"What-If mitigation (demand {dm:.2f}x, EU {eu_d:+d}d, Asia {asia_d:+d}d)",
                    ),
                )
                drafted_pos += 1
            log_audit(conn, role, "WHAT_IF_MITIGATION_DRAFTED", "PURCHASE_ORDER", hub, {"drafted_pos": drafted_pos, "demand_mult": dm, "eu_lead_delta": eu_d, "asia_lead_delta": asia_d}, event_ts=ts)

    return {
        "parameters": {"demand_mult": dm, "eu_lead_delta": eu_d, "asia_lead_delta": asia_d, "hub_code": hub},
        "baseline_risk_eur": round(base_risk_total, 2),
        "stressed_risk_eur": round(stress_risk_total, 2),
        "delta_risk_eur": round(stress_risk_total - base_risk_total, 2),
        "baseline_stockout_skus": base_stockout_skus,
        "stressed_stockout_skus": stress_stockout_skus,
        "total_mitigation_eur": round(total_mitigation_eur, 2),
        "top_impacted": top_impacted,
        "drafted_pos": drafted_pos,
    }


# ---------------------------------------------------------------------------
# In-App Ops Docs (Auto Data Dictionary, RACI, SoD, SOPs)
# ---------------------------------------------------------------------------

def get_ops_docs(conn: sqlite3.Connection, sql_dir: str | Path) -> dict[str, Any]:
    objs = conn.execute(
        "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type ASC, name ASC"
    ).fetchall()
    dictionary: list[dict[str, Any]] = []
    for obj in objs:
        name = str(obj["name"])
        obj_type = str(obj["type"])
        fks = {
            str(fk["from"]): f"{fk['table']}.{fk['to']}"
            for fk in conn.execute(f'PRAGMA foreign_key_list("{name}")').fetchall()
        }
        cols = [
            {
                "name": str(c["name"]),
                "type": str(c["type"] or "TEXT"),
                "notnull": bool(c["notnull"]),
                "pk": bool(c["pk"]),
                "fk": fks.get(str(c["name"]), ""),
            }
            for c in conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        ]
        cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]) if obj_type == "table" else None
        dictionary.append({"name": name, "type": obj_type, "row_count": cnt, "columns": cols})

    raci = [
        {"process": "Material Master & Hub Data", "ops": "R", "proc": "C", "admin": "A", "sys": "I"},
        {"process": "ERP <-> WMS Daily Sync & CSV Upload", "ops": "R", "proc": "I", "admin": "A", "sys": "R"},
        {"process": "MRP Sweep & Auto-ROP PO Drafting", "ops": "R", "proc": "C", "admin": "I", "sys": "R"},
        {"process": "PO Approval < €2,500 (Earned Autonomy)", "ops": "I", "proc": "I", "admin": "A", "sys": "R"},
        {"process": "PO Approval >= €2,500 (Maker-Checker SoD)", "ops": "I (Maker)", "proc": "R / A (Checker)", "admin": "C", "sys": "I"},
        {"process": "3-Way Match Hold Release (Price/Qty/GR)", "ops": "C", "proc": "R / A", "admin": "I", "sys": "I"},
        {"process": "Edit Governance Rules Thresholds", "ops": "I", "proc": "C", "admin": "R / A", "sys": "I"},
        {"process": "Nightly Batch Clock (Advance 1 Day)", "ops": "R", "proc": "I", "admin": "A", "sys": "R"},
        {"process": "Reset Demo Database", "ops": "R", "proc": "R", "admin": "R", "sys": "I"},
    ]

    sops = [
        {"code": "SOP-01", "exc_type": "PHANTOM_STOCK / UNRECORDED_SURPLUS", "sla": "24 hours", "steps": "1. Verify physical bin recount in WMS. 2. Check pending Goods Receipts not yet posted. 3. If delta < €2,500, Ops Coordinator aligns ERP to WMS; if >= €2,500 escalate to Procurement Approver or Systems Admin."},
        {"code": "SOP-02", "exc_type": "INVOICE_PRICE_VARIANCE (PRICE_HOLD)", "sla": "48 hours", "steps": "1. Compare supplier invoice unit price against PO line. 2. Confirm whether variance stems from valid surcharge or billing error. 3. Request credit note OR release via Procurement Approver with audit reason."},
        {"code": "SOP-03", "exc_type": "INVOICE_QTY_VARIANCE / NO_GR_HOLD", "sla": "48 hours", "steps": "1. Confirm Goods Receipt (GR/ASN) posting in WMS dock log. 2. Hold payment until quality-passed quantity matches billed quantity. 3. Close hold once GR posts or supplier adjusts invoice."},
        {"code": "SOP-04", "exc_type": "DUPLICATE_ASN", "sla": "Immediate", "steps": "1. Automated ingestion flags is_duplicate = 1 and blocks double-receiving. 2. Notify vendor logistics contact to cancel duplicate EDI transmission. 3. Mark exception RESOLVED after verification."},
        {"code": "SOP-05", "exc_type": "CSV_QUARANTINE", "sla": "Same day", "steps": "1. Review exact row line and FK/type error in Quarantine Report. 2. Valid rows are already committed atomically. 3. Fix defective rows at source and re-upload (SHA-256 prevents double-loading)."},
    ]

    return {"dictionary": dictionary, "raci": raci, "sops": sops, "sql_dir_hint": str(sql_dir)}


# ---------------------------------------------------------------------------
# Multi-Format Exports (.xlsx workbook, PO CSV, Outbound Dispatches JSON)
# ---------------------------------------------------------------------------

def export_pack(conn: sqlite3.Connection, fmt: str) -> dict[str, Any]:
    kind = (fmt or "xlsx").lower()
    as_of = get_anchor_date(conn)

    if kind == "xlsx":
        def _sheet(name: str, query: str) -> tuple[str, list[str], list[list[Any]]]:
            cur = conn.execute(query)
            cols = [d[0] for d in (cur.description or [])]
            return (name, cols, [list(r) for r in cur.fetchall()])

        sheets = [
            _sheet("Executive_KPIs", "SELECT * FROM v_executive_kpis"),
            _sheet("Replenishment_POs", "SELECT po_id, hub_code, sku_id, supplier_id, ordered_qty, unit_cost_eur, total_excl_vat_eur, total_incl_vat_eur, status, created_by_role, approved_by_role, expected_date FROM purchase_orders ORDER BY created_ts DESC LIMIT 100"),
            _sheet("Three_Way_Match", "SELECT invoice_id, po_id, asn_id, hub_code, sku_id, po_qty, gr_passed_qty, billed_qty, price_var_pct, exposure_eur, match_status, hold_reason FROM v_three_way_match WHERE match_status != 'MATCHED' ORDER BY exposure_eur DESC"),
            _sheet("Open_Exceptions", "SELECT exc_id, exc_type, severity, hub_code, sku_id, ref_id, erp_qty, wms_qty, variance_eur, status, note FROM v_reconciliation_queue WHERE status = 'OPEN' ORDER BY severity_rank ASC"),
            _sheet("Supplier_OTIF", "SELECT otif_rank, supplier_id, supplier_name, region, country, receipt_count, on_time_pct, in_full_pct, otif_pct, avg_lead_drift_days, is_below_otif_alert FROM v_supplier_otif_scorecard ORDER BY otif_rank ASC"),
        ]
        raw = build_workbook_bytes(sheets)
        return {
            "filename": f"meridian_ops_workbook_{as_of}.xlsx",
            "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "base64": base64.b64encode(raw).decode("ascii"),
            "size_bytes": len(raw),
        }

    if kind == "csv_po":
        cur = conn.execute(
            "SELECT po_id, created_ts, hub_code, sku_id, supplier_id, ordered_qty, unit_cost_eur, total_excl_vat_eur, ROUND(total_incl_vat_eur - total_excl_vat_eur, 2) AS vat_21_eur, total_incl_vat_eur, status, created_by_role, approved_by_role, expected_date FROM purchase_orders ORDER BY created_ts DESC"
        )
        cols = [d[0] for d in (cur.description or [])]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(cols)
        for r in cur.fetchall():
            writer.writerow(["" if v is None else v for v in r])
        return {
            "filename": f"meridian_ops_purchase_orders_{as_of}.csv",
            "content_type": "text/csv;charset=utf-8",
            "text": "\ufeff" + buf.getvalue(),
        }

    if kind == "json_dispatches":
        items = _rows(conn.execute("SELECT * FROM outbound_dispatches ORDER BY dispatch_id DESC").fetchall())
        for item in items:
            try:
                item["payload"] = json.loads(item["payload_json"])
            except Exception:
                item["payload"] = item["payload_json"]
        return {
            "filename": f"meridian_ops_dispatches_{as_of}.json",
            "content_type": "application/json;charset=utf-8",
            "text": json.dumps({"as_of_date": as_of, "dispatches": items}, indent=2),
        }

    raise SandboxError("VALIDATION_ERROR", f"Unsupported export format '{fmt}'. Expected xlsx, csv_po, or json_dispatches.")
