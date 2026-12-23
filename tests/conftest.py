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

from loja_ia import acessos, api, busca, dados, login  # noqa: E402
from loja_ia.banco import conectar  # noqa: E402
from loja_ia.config import obter_config  # noqa: E402

CABECALHO = {"X-API-Key": "chave-de-teste-1234567890"}


@pytest.fixture(scope="session")
def tabelas():
    return dados.gerar(n_clientes=600)


@pytest.fixture(autouse=True)
def nota_fixa(tmp_path, monkeypatch):
    """Os testes conferem as regras, e não a calibração, que muda com as perguntas de avaliação."""
    arquivo = tmp_path / "notas.json"
    arquivo.write_text('{"local": 0.42}', encoding="utf-8")
    monkeypatch.setattr(busca, "NOTAS_MINIMAS", arquivo)


@pytest.fixture
def cliente(tabelas, tmp_path, monkeypatch):
    monkeypatch.setattr(obter_config(), "banco", tmp_path / "loja.db")
    with conectar(tmp_path / "loja.db") as con:
        for nome, tabela in zip(("clientes", "pedidos"), tabelas):
            tabela.to_sql(nome, con, index=False)
    acessos.chamadas.clear()
    with TestClient(api.app, headers=CABECALHO) as c:
        yield c


@pytest.fixture
def relatorios(cliente):
    return {"X-API-Key": "chave-de-relatorios-1234567890"}


@pytest.fixture
def equipe(cliente):
    return {"X-API-Key": "chave-da-equipe-1234567890"}


@pytest.fixture
def admin(cliente):
    return {"X-API-Key": "chave-de-admin-1234567890"}


@pytest.fixture
def entrar(cliente, monkeypatch):
    """Faz o login completo de um cliente e devolve o cabeçalho com o passe."""
    codigos = {}
    monkeypatch.setattr(login, "enviar_codigo", codigos.__setitem__)

    def _entrar(cliente_id: int) -> dict[str, str]:
        email = f"cliente{cliente_id}@example.com"
        assert cliente.post("/login/codigo", json={"email": email}).status_code == 202
        r = cliente.post("/login", json={"email": email, "codigo": codigos[cliente_id]})
        return {"X-Cliente-Passe": r.json()["passe"]}
    return _entrar
