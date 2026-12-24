"""Copies a database with the old Portuguese names (loja.db) to the current one (store.db).

The old file is only read, so the previous version of the program still works with it. Logins are not copied:
customers ask for a new code.
"""

import json
import os
import sqlite3
from pathlib import Path

from .database import SCHEMA, connect

TICKET = {"id": "id", "evento_id": "event_id", "cliente_id": "customer_id", "motivo": "reason", "criado_em": "created_at",
          "status": "status", "mensagem_mascarada": "masked_message", "resposta_equipe": "team_answer",
          "resolvido_em": "resolved_at", "resposta_editada_em": "answer_edited_at"}
FEATURES = {"cliente_id": "customer_id", "recencia": "recency", "ritmo": "pace", "atraso_relativo": "relative_silence",
            "compras_90": "purchases_90", "compras_365": "purchases_365", "atrasos_recentes": "recent_delays",
            "reclamacoes_recentes": "recent_complaints"}
# Old table: (new table, {old column: new column})
TABLES = {
    "clientes": ("customers", {
        "cliente_id": "customer_id", "nome": "name", "pais": "country", "documento": "document", "email": "email",
        "telefone": "phone", "cadastro": "registered_on"}),
    "pedidos": ("orders", {
        "pedido_id": "order_id", "cliente_id": "customer_id", "categoria": "category", "valor": "amount",
        "atraso_dias": "delay_days", "reclamou": "complained", "data": "date", "entrega_prevista": "expected_delivery",
        "status": "status"}),
    "atendimentos": ("support_requests", {
        "evento_id": "event_id", "criado_em": "created_at", "cliente_id": "customer_id", "pedido_hash": "request_hash",
        "resposta_json": "answer_json", "mensagem_mascarada": "masked_message"}),
    "chamados": ("tickets", TICKET),
    "chamado_mensagens": ("ticket_messages", {
        "id": "id", "chamado_id": "ticket_id", "autor": "author", "texto": "text", "criado_em": "created_at"}),
    "pedidos_acompanhados": ("tracked_orders", {
        "cliente_id": "customer_id", "pedido_id": "order_id", "status": "status", "criado_em": "created_at",
        "aviso": "notice", "mudou_em": "changed_at"}),
    "metricas": ("metrics", {
        "id": "id", "criado_em": "created_at", "rota": "route", "status": "status", "latencia_ms": "latency_ms",
        "modo": "mode", "modelo": "model", "prompt_versao": "prompt_version", "respondida": "answered", "tokens": "tokens"}),
    "avaliacoes_usuario": ("feedback", {"evento_id": "event_id", "util": "helpful", "criado_em": "created_at"}),
    "acessos": ("access_log", {
        "id": "id", "criado_em": "created_at", "papel": "role", "cliente_id": "customer_id", "metodo": "method",
        "rota": "route", "status": "status", "permitido": "allowed"}),
    "recusas": ("refusals", {"minuto": "minute", "rota": "route", "status": "status", "total": "total"}),
    "previsoes_vendas": ("sales_forecasts", {
        "data_prevista": "target_date", "previsto": "forecast", "limite_inferior": "lower_bound",
        "limite_superior": "upper_bound", "baseline": "baseline", "real": "actual", "data_previsao": "forecast_date",
        "tipo": "kind", "categoria": "category", "modelo_versao": "model_version"}),
    "risco_clientes": ("churn_risk", {
        "cliente_id": "customer_id", "probabilidade": "probability", "alto_risco": "high_risk",
        "data_calculo": "calculated_on", "modelo_versao": "model_version"}),
    "referencia_atributos": ("reference_features", FEATURES),
    "atributos_atuais": ("current_features", FEATURES),
}
STATUS = {"aguardando envio": "awaiting_shipment", "em transporte": "in_transit", "entregue": "delivered"}
CATEGORIES = {"Calçados": "Footwear", "Roupas": "Clothing", "Acessórios": "Accessories"}
SIMULATED = {"simulado": "simulated"}
# Routes in the metrics and in the access log keep the address used at the time.
VALUES = {
    ("orders", "status"): STATUS, ("tracked_orders", "status"): STATUS, ("orders", "category"): CATEGORIES,
    ("sales_forecasts", "category"): CATEGORIES, ("sales_forecasts", "kind"): {"teste": "test", "futuro": "future"},
    ("tickets", "status"): {"aberto": "open", "resolvido": "resolved"},
    ("tickets", "reason"): {"sem_resposta": "no_answer", "pedido_do_cliente": "customer_request"},
    ("ticket_messages", "author"): {"equipe": "team", "cliente": "customer", "edicao": "edit"},
    ("access_log", "role"): {"atendimento": "support", "equipe": "team", "relatorios": "reports"},
    ("metrics", "mode"): SIMULATED, ("metrics", "model"): SIMULATED,
}
ANSWER_FIELDS = {"resposta": "answer", "fontes": "sources", "respondida": "answered", "precisa_humano": "needs_human",
                 "precisa_login": "needs_login", "modo": "mode", "modelo": "model", "prompt_versao": "prompt_version"}


def _translate_answer(answer: str) -> str:
    fields = {ANSWER_FIELDS.get(k, k): v for k, v in json.loads(answer).items()}
    for k in ("mode", "model"):
        fields[k] = SIMULATED.get(fields[k], fields[k])
    return json.dumps(fields, ensure_ascii=False)


def _copy(con: sqlite3.Connection) -> None:
    existing = {row["name"] for row in con.execute("SELECT name FROM old.sqlite_master WHERE type = 'table'")}
    for old_table, (table, names) in TABLES.items():
        if old_table not in existing:
            continue  # the models have not been trained yet
        # Older databases may lack a column, which then stays empty.
        columns = {c["name"]: names[c["name"]] for c in con.execute(f"PRAGMA old.table_info({old_table})")}
        query = "SELECT " + ", ".join(f'"{a}" AS {b}' for a, b in columns.items()) + f" FROM old.{old_table}"
        if con.execute(f"PRAGMA main.table_info({table})").fetchone():
            con.execute(f"INSERT INTO main.{table} ({', '.join(columns.values())}) {query}")
        else:
            con.execute(f"CREATE TABLE main.{table} AS {query}")
    for (table, column), values in VALUES.items():
        if con.execute(f"PRAGMA main.table_info({table})").fetchone():
            con.executemany(f"UPDATE main.{table} SET {column} = ? WHERE {column} = ?", [(b, a) for a, b in values.items()])
    con.create_function("translate_answer", 1, _translate_answer, deterministic=True)
    con.execute("UPDATE main.support_requests SET answer_json = translate_answer(answer_json)")
    # The numbering goes on from the last ticket, even if it was already deleted.
    con.execute("UPDATE main.sqlite_sequence SET seq = max(seq, (SELECT seq FROM old.sqlite_sequence WHERE name = 'chamados'))"
                " WHERE name = 'tickets' AND EXISTS (SELECT 1 FROM old.sqlite_sequence WHERE name = 'chamados')")
    con.execute("INSERT INTO main.sqlite_sequence (name, seq) SELECT 'tickets', seq FROM old.sqlite_sequence"
                " WHERE name = 'chamados' AND NOT EXISTS (SELECT 1 FROM main.sqlite_sequence WHERE name = 'tickets')")
    if "pedidos" in existing:
        con.execute("CREATE UNIQUE INDEX main.idx_order ON orders (order_id)")


def migrate(old: Path, new: Path) -> None:
    """The new file only gets its name when complete: a failure halfway leaves nothing behind."""
    partial = new.with_name(new.name + ".partial")
    partial.unlink(missing_ok=True)
    con = sqlite3.connect(partial, uri=True)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        con.execute("ATTACH DATABASE ? AS old", (f"{old.resolve().as_uri()}?mode=ro",))
        with con:
            _copy(con)
        con.execute("DETACH DATABASE old")
    finally:
        con.close()
    os.replace(partial, new)
    with connect(new) as con:
        tickets = con.execute("SELECT count(*) FROM tickets").fetchone()[0]
    print(f"{old.name} copied to {new.name} ({tickets} tickets). The old file was not changed.", flush=True)
