"""Read a closed, sanitized SQLite copy without loading Flask or connecting to services."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

ASSETS = (
    "ai_project", "training_dataset", "training_job", "ai_model", "ai_pipeline", "camera",
    "camera_topology", "mtmc_global_person", "mtmc_global_vehicle",
    "mtmc_track_event", "mtmc_tracklet", "mtmc_association_edge",
    "mtmc_cross_camera_event", "mtmc_candidate_pair", "mtmc_search_job",
    "mtmc_vehicle_pass", "alert_event", "face_person",
)


def inventory(snapshot):
    path = Path(snapshot).resolve(strict=True)
    if not path.is_file() or any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("请提供已关闭且完整的脱敏快照")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("快照完整性检查失败")
        tables = {t for t, in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        report = {}
        for table in ASSETS:
            if table not in tables:
                report[table] = {"status": "missing"}
                continue
            columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            org = "org" if table == "ai_project" else "work_org"
            assigned = f"{org} > 0" if org in columns else "0"
            total, mapped = conn.execute(
                f"SELECT COUNT(*), COUNT(CASE WHEN {assigned} THEN 1 END) FROM {table}"
            ).fetchone()
            report[table] = dict(total=total, assigned=mapped, pendingReview=total - mapped)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    print(json.dumps(inventory(parser.parse_args().snapshot), indent=2))
