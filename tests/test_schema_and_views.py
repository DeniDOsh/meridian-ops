"""Unit & integration tests for Meridian Ops v0.1 SQL schema, views, seed & sandbox.

Compatible with both `python3.12 -m unittest discover -s tests -v` and `pytest`.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from meridian.db import (  # noqa: E402
    export_db_bytes,
    get_connection,
    get_view_sql_map,
    import_db_bytes,
    shift_dates_to_today,
)
from meridian.seed import seed_database  # noqa: E402
from meridian.sql_sandbox import SandboxError, run_readonly_sql  # noqa: E402

SQL_DIR = ROOT / "src" / "sql"

EXPECTED_TABLES = {
    "warehouses",
    "suppliers",
    "skus",
    "inventory_erp",
    "inventory_wms",
    "sales_orders_daily",
    "sku_forecasts",
    "purchase_orders",
    "asn_receipts",
    "supplier_invoices",
    "pipeline_runs",
    "reconciliation_exceptions",
    "governance_rules",
    "outbound_dispatches",
    "audit_log",
    "saved_sql_queries",
}

EXPECTED_VIEWS = {
    "v_inventory_health",
    "v_abc_xyz_matrix",
    "v_supplier_otif_scorecard",
    "v_hub_performance",
    "v_replenishment_candidates",
    "v_reconciliation_queue",
    "v_monthly_demand_trend",
    "v_three_way_match",
    "v_forecast_accuracy",
    "v_executive_kpis",
}


class SchemaAndViewsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "meridian_test.sqlite"
        self.stats = seed_database(self.db_path, SQL_DIR, force=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_16_tables_10_views_and_fk_integrity(self) -> None:
        conn = get_connection(self.db_path)
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            views = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='view'"
                ).fetchall()
            }
            self.assertEqual(tables, EXPECTED_TABLES)
            self.assertEqual(views, EXPECTED_VIEWS)
            fk_issues = conn.execute("PRAGMA foreign_key_check;").fetchall()
            self.assertEqual(fk_issues, [])
        finally:
            conn.close()

    def test_deterministic_seed_reproducibility(self) -> None:
        db2 = Path(self.tmp.name) / "meridian_test_2.sqlite"
        stats2 = seed_database(db2, SQL_DIR, force=True)
        self.assertEqual(self.stats["sales_rows"], stats2["sales_rows"])
        self.assertEqual(self.stats["po_rows"], stats2["po_rows"])
        self.assertEqual(self.stats["invoice_rows"], stats2["invoice_rows"])
        self.assertEqual(self.stats["exception_rows"], stats2["exception_rows"])

    def test_all_views_return_meaningful_data(self) -> None:
        conn = get_connection(self.db_path)
        try:
            for v in sorted(EXPECTED_VIEWS):
                rows = conn.execute(f"SELECT * FROM {v} LIMIT 5").fetchall()
                self.assertGreater(len(rows), 0, f"View {v} returned 0 rows")

            kpis = dict(conn.execute("SELECT * FROM v_executive_kpis").fetchone())
            self.assertGreaterEqual(kpis["fill_rate_pct"], 85.0)
            self.assertLessEqual(kpis["fill_rate_pct"], 99.9)
            self.assertGreater(kpis["supplier_otif_pct"], 50.0)
            self.assertEqual(kpis["three_way_holds_count"], 6)
            self.assertGreaterEqual(kpis["suppliers_below_alert"], 2)
            self.assertGreater(kpis["stockout_risk_30d_eur"], 0.0)
            self.assertEqual(kpis["pending_po_approvals"], 6)

            cands = conn.execute("SELECT approval_route FROM v_replenishment_candidates").fetchall()
            routes = {r[0] for r in cands}
            self.assertIn("AUTO_APPROVE", routes)
            self.assertIn("APPROVAL_REQUIRED", routes)
        finally:
            conn.close()

    def test_evergreen_date_shift_preserves_kpi_math(self) -> None:
        conn = get_connection(self.db_path)
        try:
            before = dict(conn.execute("SELECT * FROM v_executive_kpis").fetchone())
            shift = shift_dates_to_today(conn, target_date=date(2027, 6, 15))
            self.assertTrue(shift["shifted"])
            self.assertEqual(shift["as_of_date"], "2027-06-15")
            max_order = conn.execute("SELECT MAX(order_date) FROM sales_orders_daily").fetchone()[0]
            self.assertEqual(max_order, "2027-06-15")

            after = dict(conn.execute("SELECT * FROM v_executive_kpis").fetchone())
            self.assertEqual(before["fill_rate_pct"], after["fill_rate_pct"])
            self.assertEqual(before["supplier_otif_pct"], after["supplier_otif_pct"])
            self.assertEqual(before["stockout_risk_30d_eur"], after["stockout_risk_30d_eur"])
            self.assertEqual(before["working_capital_eur"], after["working_capital_eur"])
        finally:
            conn.close()

    def test_bytes_export_import_roundtrip(self) -> None:
        raw = export_db_bytes(self.db_path)
        self.assertGreater(len(raw), 50_000)
        clone_path = Path(self.tmp.name) / "clone.sqlite"
        import_db_bytes(clone_path, raw)
        conn = get_connection(clone_path)
        try:
            cnt = conn.execute("SELECT COUNT(*) FROM skus").fetchone()[0]
            self.assertEqual(cnt, 60)
        finally:
            conn.close()

    def test_sql_sandbox_allows_select_and_caps_500_rows(self) -> None:
        conn = get_connection(self.db_path)
        try:
            res = run_readonly_sql(conn, "SELECT * FROM sales_orders_daily;", max_rows=500)
            self.assertEqual(res["row_count"], 500)
            self.assertTrue(res["truncated"])
            self.assertIn("order_date", res["columns"])
        finally:
            conn.close()

    def test_sql_sandbox_blocks_all_mutations(self) -> None:
        blocked = [
            "DELETE FROM skus WHERE sku_id = 'MRD-001';",
            "DROP TABLE skus;",
            "INSERT INTO warehouses VALUES ('AMS','Amsterdam','Amsterdam','NL',1000,0.2);",
            "UPDATE skus SET unit_cost_eur = 1.0;",
            "ALTER TABLE skus ADD COLUMN hacked TEXT;",
            "ATTACH DATABASE ':memory:' AS evil;",
            "PRAGMA user_version = 99;",
            "SELECT 1; DELETE FROM skus;",
        ]
        conn = get_connection(self.db_path)
        try:
            for stmt in blocked:
                with self.assertRaises(SandboxError, msg=f"Failed to block: {stmt}") as ctx:
                    run_readonly_sql(conn, stmt)
                self.assertEqual(ctx.exception.code, "SQL_FORBIDDEN")
            # Confirm table untouched and connection authorizer cleanly reset
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM skus").fetchone()[0], 60)
        finally:
            conn.close()

    def test_view_sql_map_parses_all_10_views(self) -> None:
        vmap = get_view_sql_map(SQL_DIR)
        self.assertEqual(set(vmap.keys()), EXPECTED_VIEWS)
        for sql in vmap.values():
            self.assertTrue(sql.upper().startswith("CREATE VIEW"))

    def test_three_way_match_respects_dynamic_tolerance(self) -> None:
        conn = get_connection(self.db_path)
        try:
            holds_3 = conn.execute(
                "SELECT COUNT(*) FROM v_three_way_match WHERE match_status IN ('PRICE_HOLD','QTY_HOLD','NO_GR_HOLD')"
            ).fetchone()[0]
            self.assertEqual(holds_3, 6)

            # Widening price tolerance from 3% -> 10% must dynamically clear the 2 PRICE_HOLD invoices
            conn.execute(
                "UPDATE governance_rules SET rule_value = 10.0 WHERE rule_key = 'invoice_price_tolerance_pct'"
            )
            holds_10 = conn.execute(
                "SELECT COUNT(*) FROM v_three_way_match WHERE match_status IN ('PRICE_HOLD','QTY_HOLD','NO_GR_HOLD')"
            ).fetchone()[0]
            self.assertEqual(holds_10, 4)
        finally:
            conn.close()

    def test_abc_xyz_populates_all_nine_cells(self) -> None:
        conn = get_connection(self.db_path)
        try:
            counts = dict(
                conn.execute(
                    "SELECT abc_xyz_class, COUNT(*) FROM v_abc_xyz_matrix GROUP BY abc_xyz_class"
                ).fetchall()
            )
            for cls in ("AX", "AY", "AZ", "BX", "BY", "BZ", "CX", "CY", "CZ"):
                self.assertGreater(counts.get(cls, 0), 0, f"ABC/XYZ cell {cls} is empty: {counts}")
        finally:
            conn.close()

    def test_realistic_forecast_wape_otif_and_excess(self) -> None:
        conn = get_connection(self.db_path)
        try:
            kpis = dict(conn.execute("SELECT * FROM v_executive_kpis").fetchone())
            self.assertGreaterEqual(kpis["avg_forecast_mape_pct"], 5.0)
            self.assertLessEqual(kpis["avg_forecast_mape_pct"], 35.0)
            self.assertGreaterEqual(kpis["suppliers_below_alert"], 2)
            self.assertLessEqual(kpis["suppliers_below_alert"], 4)
            self.assertLessEqual(kpis["excess_skus"], 45)
            self.assertGreater(kpis["excess_inventory_eur"], 0.0)
            self.assertGreater(kpis["three_way_exposure_eur"], 0.0)

            min_otif = conn.execute("SELECT MIN(otif_pct) FROM v_supplier_otif_scorecard").fetchone()[0]
            self.assertGreaterEqual(min_otif, 65.0)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
