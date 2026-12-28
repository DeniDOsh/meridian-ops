"""Static bundle builder for Meridian Ops GitHub Pages deployment.

Copies web/, src/meridian/*.py, and src/sql/*.sql into dist/,
pre-builds dist/data/meridian_ops.sqlite natively (Python 3.12+),
emits <15 KB dist/data/preview_kpis.json for <200 ms first paint,
and asserts zero root-absolute asset URLs inside dist/.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
WEB_DIR = ROOT / "web"
SQL_DIR = SRC_DIR / "sql"
PY_PKG_DIR = SRC_DIR / "meridian"
DIST_DIR = ROOT / "dist"

sys.path.insert(0, str(SRC_DIR))

from meridian import api as meridian_api  # noqa: E402
from meridian.db import get_connection  # noqa: E402
from meridian.seed import seed_database  # noqa: E402

FORBIDDEN_ROOT_RE = re.compile(r"""(?:src|href|fetch\(|importScripts\()\s*["']/(?:data|py|sql|js|css)/""")
FORBIDDEN_TRACKERS = (
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "googletagmanager",
    "google-analytics",
    "goatcounter",
    "cloudflareinsights",
)


def build() -> None:
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Copy web shell
    shutil.copytree(WEB_DIR, DIST_DIR, dirs_exist_ok=True)

    # 2. Copy Python core and SQL definitions
    py_out = DIST_DIR / "py" / "meridian"
    py_out.mkdir(parents=True, exist_ok=True)
    py_files: list[str] = []
    for p in sorted(PY_PKG_DIR.glob("*.py")):
        shutil.copy2(p, py_out / p.name)
        py_files.append(p.name)

    sql_out = DIST_DIR / "sql"
    sql_out.mkdir(parents=True, exist_ok=True)
    sql_files: list[str] = []
    for s in sorted(SQL_DIR.glob("*.sql")):
        shutil.copy2(s, sql_out / s.name)
        sql_files.append(s.name)

    manifest = {"py_files": py_files, "sql_files": sql_files}
    (DIST_DIR / "py" / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # 3. Pre-build SQLite DB natively (fast browser boot)
    data_out = DIST_DIR / "data"
    data_out.mkdir(parents=True, exist_ok=True)
    db_path = data_out / "meridian_ops.sqlite"
    seed_stats = seed_database(db_path, SQL_DIR, force=True)

    # 4. Generate lightweight <15 KB preview_kpis.json for instant paint while Pyodide boots
    meridian_api.configure(db_path, SQL_DIR)
    resp = meridian_api.dispatch("get_executive_bi", {"hub_code": "ALL"})
    if not resp["ok"]:
        raise RuntimeError(f"Failed generating preview KPIs: {resp['error']}")
    bi = resp["data"]

    conn = get_connection(db_path)
    try:
        total_rows = sum(
            int(conn.execute(f'SELECT COUNT(*) FROM "{r[0]}"').fetchone()[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        )
    finally:
        conn.close()

    preview = {
        "as_of_date": bi["kpis"]["as_of_date"],
        "kpis": bi["kpis"],
        "impact_roi": bi["impact_roi"],
        "hub_performance": bi["hub_performance"],
        "monthly_trend": bi["monthly_trend"],
        "abc_xyz": bi["abc_xyz"],
        "supplier_otif": [
            {
                "supplier_id": s["supplier_id"],
                "supplier_name": s["supplier_name"],
                "otif_pct": s["otif_pct"],
                "otif_alert_pct": s["otif_alert_pct"],
                "is_below_otif_alert": s["is_below_otif_alert"],
            }
            for s in bi["supplier_otif"]
        ],
        "slice_counts": bi["slice_counts"],
        "db_stats": {
            "table_count": bi["slice_counts"]["table_count"],
            "view_count": bi["slice_counts"]["view_count"],
            "total_rows": total_rows,
        },
    }
    preview_path = data_out / "preview_kpis.json"
    preview_bytes = json.dumps(preview, separators=(",", ":")).encode("utf-8")
    preview_path.write_bytes(preview_bytes)

    if len(preview_bytes) >= 15360:
        raise RuntimeError(f"preview_kpis.json exceeds 15 KB budget: {len(preview_bytes)} bytes")

    # 5. Assert zero root-absolute asset URLs and zero third-party trackers/font CDNs inside dist/
    violations: list[str] = []
    tracker_hits: list[str] = []
    scan_files = (
        list(DIST_DIR.glob("*.html"))
        + list((DIST_DIR / "js").glob("*.js"))
        + list((DIST_DIR / "css").glob("*.css"))
    )
    for path in scan_files:
        text = path.read_text(encoding="utf-8")
        rel = str(path.relative_to(DIST_DIR))
        if path.suffix in (".html", ".js") and FORBIDDEN_ROOT_RE.search(text):
            violations.append(rel)
        for tracker in FORBIDDEN_TRACKERS:
            if tracker in text:
                tracker_hits.append(f"{rel}: {tracker}")
    if violations:
        raise RuntimeError(f"Forbidden root-absolute URLs found in: {violations}")
    if tracker_hits:
        raise RuntimeError(f"Zero-tracking violation(s) found in dist/: {tracker_hits}")

    print(
        f"Built dist/ OK | DB: {db_path.stat().st_size / 1024:.1f} KB "
        f"| preview_kpis.json: {len(preview_bytes) / 1024:.1f} KB "
        f"| sales_rows: {seed_stats['sales_rows']} | total_rows: {total_rows}"
    )


if __name__ == "__main__":
    build()
