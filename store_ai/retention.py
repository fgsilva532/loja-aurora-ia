"""Deletes old records. The API does this at startup and once a day.

Run: python -m store_ai.retention           shows what would be deleted, without deleting
     python -m store_ai.retention --delete  deletes; it cannot be undone
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .database import connect, prepare
from .config import get_settings


def clean_up(banco: Path, dias: int, metrics_days: int, delete: bool) -> dict[str, int]:
    """Customers, orders and open tickets are never cleaned up."""
    now = datetime.now(UTC)
    cutoff, metrics_cutoff, instant = (
        x.isoformat(timespec="seconds") for x in (now - timedelta(days=dias), now - timedelta(days=metrics_days), now))
    rules = {
        "atendimentos": ("criado_em < ?", cutoff),
        "avaliacoes_usuario": ("criado_em < ?", cutoff),
        "chamados": ("status <> 'aberto' AND coalesce(resolvido_em, criado_em) < ?", cutoff),
        "pedidos_acompanhados": ("coalesce(mudou_em, criado_em) < ?", cutoff),
        "acessos": ("criado_em < ?", cutoff),
        "recusas": ("minuto < ?", cutoff),
        "metricas": ("criado_em < ?", metrics_cutoff),
        # Codes stay for one hour, to count how many were requested.
        "login_codigos": ("criado_em < ?", (now - timedelta(hours=1)).isoformat(timespec="seconds")),
        "login_passes": ("expira_em < ?", instant),
    }
    total = {}
    with connect(banco) as con:
        con.execute("PRAGMA secure_delete = ON")  # also wipes the content inside the database file
        for table, (condition, limit) in rules.items():
            if delete:
                total[table] = con.execute(f"DELETE FROM {table} WHERE {condition}", (limit,)).rowcount
            else:
                total[table] = con.execute(f"SELECT count(*) FROM {table} WHERE {condition}", (limit,)).fetchone()[0]
        if delete:  # the history goes with the ticket
            con.execute("DELETE FROM chamado_mensagens WHERE chamado_id NOT IN (SELECT id FROM chamados)")
    return total


def clean_up_from_settings(delete: bool = True) -> dict[str, int]:
    cfg = get_settings()
    return clean_up(cfg.banco, cfg.retencao_dias, cfg.retencao_metricas_dias, delete)


def main() -> None:
    delete = "--delete" in sys.argv[1:]
    prepare(get_settings().banco)
    print("Deleted:" if delete else "Would be deleted (nothing was removed):")
    for table, n in clean_up_from_settings(delete).items():
        print(f"  {table}: {n}")


if __name__ == "__main__":
    main()
