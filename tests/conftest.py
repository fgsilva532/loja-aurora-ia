import os

os.environ.update(SERVICE_API_KEY="chave-de-teste-1234567890", LLM_MODO="simulado", EMBEDDINGS_MODO="local",
                  LLM_MODEL="", PROMPT_VERSAO="v2", LIMITE_POR_MINUTO="60", LLM_BASE_URL="", LLM_API_KEY="",
                  EMBEDDINGS_MODEL="", EMBEDDINGS_BASE_URL="", EMBEDDINGS_API_KEY="", OPENAI_API_KEY="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from loja_ia import api, busca, dados  # noqa: E402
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
    api._chamadas.clear()
    with TestClient(api.app, headers=CABECALHO) as c:
        yield c
