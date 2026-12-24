import os

os.environ.update(SERVICE_API_KEY="chave-de-teste-1234567890", EQUIPE_API_KEY="chave-da-equipe-1234567890",
                  RELATORIOS_API_KEY="chave-de-relatorios-1234567890", ADMIN_API_KEY="chave-de-admin-1234567890",
                  CHAVE_INTERNA="chave-interna-1234567890", LLM_MODO="simulado", EMBEDDINGS_MODO="local",
                  LLM_MODEL="", PROMPT_VERSAO="v2", ONTOLOGIA="desligada", LIMITE_POR_MINUTO="60", LLM_BASE_URL="", LLM_API_KEY="",
                  EMBEDDINGS_MODEL="", EMBEDDINGS_BASE_URL="", EMBEDDINGS_API_KEY="", OPENAI_API_KEY="",
                  N8N_WEBHOOK_URL="", N8N_AVISOS_URL="", WEBHOOK_KEY="",
                  PEDIDOS_ORIGEM="banco", ODOO_API_KEY="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from store_ai import access_log, api, search, sample_data, login  # noqa: E402
from store_ai.database import connect  # noqa: E402
from store_ai.config import get_settings  # noqa: E402

HEADERS = {"X-API-Key": "chave-de-teste-1234567890"}


@pytest.fixture(scope="session")
def tables():
    return sample_data.generate(n_customers=600)


@pytest.fixture(autouse=True)
def fixed_score(tmp_path, monkeypatch):
    """The tests check the rules, not the calibration, which changes with the evaluation questions."""
    file = tmp_path / "notas.json"
    file.write_text('{"local": 0.42}', encoding="utf-8")
    monkeypatch.setattr(search, "MIN_SCORES", file)


@pytest.fixture
def customer(tables, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "banco", tmp_path / "loja.db")
    with connect(tmp_path / "loja.db") as con:
        for name, table in zip(("clientes", "pedidos"), tables):
            table.to_sql(name, con, index=False)
    access_log.calls.clear()
    with TestClient(api.app, headers=HEADERS) as c:
        yield c


@pytest.fixture
def reports(customer):
    return {"X-API-Key": "chave-de-relatorios-1234567890"}


@pytest.fixture
def team(customer):
    return {"X-API-Key": "chave-da-equipe-1234567890"}


@pytest.fixture
def admin(customer):
    return {"X-API-Key": "chave-de-admin-1234567890"}


@pytest.fixture
def log_in(customer, monkeypatch):
    """Goes through a customer's full login and returns the header with the pass."""
    codes = {}
    monkeypatch.setattr(login, "send_code", codes.__setitem__)

    def _login(cliente_id: int) -> dict[str, str]:
        email = f"cliente{cliente_id}@example.com"
        assert customer.post("/login/codigo", json={"email": email}).status_code == 202
        r = customer.post("/login", json={"email": email, "codigo": codes[cliente_id]})
        return {"X-Cliente-Passe": r.json()["passe"]}
    return _login
