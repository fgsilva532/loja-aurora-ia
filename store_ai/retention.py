"""Deletes old records. The API does this at startup and once a day.

Run: python -m store_ai.retention           shows what would be deleted, without deleting
     python -m store_ai.retention --delete  deletes; it cannot be undone
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .database import connect, prepare
from .config import get_settings


def clean_up(db: Path, days: int, metrics_days: int, delete: bool) -> dict[str, int]:
    """Customers, orders and open tickets are never cleaned up."""
    now = datetime.now(UTC)
    cutoff, metrics_cutoff, instant = (
        x.isoformat(timespec="seconds") for x in (now - timedelta(days=days), now - timedelta(days=metrics_days), now))
    rules = {
        "support_requests": ("created_at < ?", cutoff),
        "feedback": ("created_at < ?", cutoff),
        "tickets": ("status <> 'open' AND coalesce(resolved_at, created_at) < ?", cutoff),
        "tracked_orders": ("coalesce(changed_at, created_at) < ?", cutoff),
        "access_log": ("created_at < ?", cutoff),
        "refusals": ("minute < ?", cutoff),
        "metrics": ("created_at < ?", metrics_cutoff),
        # Codes stay for one hour, to count how many were requested.
        "login_codes": ("created_at < ?", (now - timedelta(hours=1)).isoformat(timespec="seconds")),
        "login_passes": ("expires_at < ?", instant),
    }
    total = {}
    with connect(db) as con:
        con.execute("PRAGMA secure_delete = ON")  # also wipes the content inside the database file
        for table, (condition, limit) in rules.items():
            if delete:
                total[table] = con.execute(f"DELETE FROM {table} WHERE {condition}", (limit,)).rowcount
            else:
                total[table] = con.execute(f"SELECT count(*) FROM {table} WHERE {condition}", (limit,)).fetchone()[0]
        if delete:  # the history goes with the ticket
            con.execute("DELETE FROM ticket_messages WHERE ticket_id NOT IN (SELECT id FROM tickets)")
    return total


def clean_up_from_settings(delete: bool = True) -> dict[str, int]:
    cfg = get_settings()
    return clean_up(cfg.database_path, cfg.retention_days, cfg.metrics_retention_days, delete)


def main() -> None:
    delete = "--delete" in sys.argv[1:]
    prepare(get_settings().database_path)
    print("Deleted:" if delete else "Would be deleted (nothing was removed):")
    for table, n in clean_up_from_settings(delete).items():
        print(f"  {table}: {n}")


if __name__ == "__main__":
    main()
