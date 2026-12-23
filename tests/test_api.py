import sqlite3

import pytest

from loja_ia import api
from loja_ia.config import obter_config
from loja_ia.modelos import ModeloIndisponivel


def perguntar(cliente, mensagem, evento="e1", cliente_id=1):
    return cliente.post("/atendimento", json={"evento_id": evento, "cliente_id": cliente_id, "mensagem": mensagem})


@pytest.mark.parametrize("chave", ["", "errada", "chave-acentuada-ç".encode()])
def test_recusa_sem_credencial_valida(cliente, chave):
    assert cliente.get("/metricas", headers={"X-API-Key": chave}).status_code == 401


def test_responde_com_fonte(cliente):
    r = perguntar(cliente, "Quantos dias tenho para devolver um produto?").json()
    assert r["respondida"] and "30 dias" in r["resposta"]
    assert r["fontes"] == ["trocas-e-devolucoes#prazo-para-devolver"]


def test_encaminha_o_que_nao_sabe(cliente):
    r = perguntar(cliente, "Vocês vendem geladeira?").json()
    assert r["precisa_humano"] and r["fontes"] == []


def test_pedido_so_para_o_dono(cliente, tabelas):
    pedido = tabelas[1].iloc[0]
    dono, numero = int(pedido["cliente_id"]), int(pedido["pedido_id"])
    assert perguntar(cliente, f"Onde está o pedido {numero}?", "a", dono).json()["fontes"] == [f"pedido#{numero}"]
    outro = perguntar(cliente, f"Onde está o pedido {numero}?", "b", dono + 1).json()
    assert outro["precisa_humano"] and str(pedido["valor"]) not in outro["resposta"]


def test_evento_repetido(cliente):
    primeira = perguntar(cliente, "Vocês aceitam Pix?").json()
    assert perguntar(cliente, "Vocês aceitam Pix?").json() == primeira
    assert perguntar(cliente, "Outra pergunta").status_code == 409


def test_chamado_e_idempotente(cliente):
    perguntar(cliente, "Vocês vendem geladeira?")
    primeiro, segundo = (cliente.post("/chamados", json={"evento_id": "e1"}).json() for _ in range(2))
    assert primeiro["id"] == segundo["id"]
    assert primeiro["novo"] and not segundo["novo"]
    perguntar(cliente, "Quem ganhou a Copa do Mundo?", "e2")
    assert cliente.post("/chamados", json={"evento_id": "e2"}).json()["id"] == primeiro["id"] + 1
    assert cliente.post("/chamados", json={"evento_id": "nada"}).status_code == 404


def test_limite_de_uso(cliente, monkeypatch):
    monkeypatch.setattr(obter_config(), "limite_por_minuto", 2)
    assert [cliente.get("/metricas").status_code for _ in range(3)] == [200, 200, 429]


def test_banco_nao_guarda_dado_pessoal_da_mensagem(cliente):
    perguntar(cliente, "Sou a Maria Fernanda Costa, CPF 123.456.789-00, aceitam Pix?")
    with sqlite3.connect(obter_config().banco) as con:
        gravado = str(con.execute("SELECT * FROM atendimentos").fetchall() + con.execute("SELECT * FROM metricas").fetchall())
    assert "Maria" not in gravado and "123.456" not in gravado


def test_metricas_e_avaliacao(cliente):
    perguntar(cliente, "Vocês aceitam Pix?")
    assert cliente.post("/avaliacoes", json={"evento_id": "e1", "util": True}).status_code == 204
    m = cliente.get("/metricas").json()
    assert m["chamadas"] == 2 and m["taxa_respondida"] == 1 and m["avaliacoes_positivas"] == 1


def test_modelo_nao_treinado(cliente):
    assert cliente.get("/previsoes/vendas").status_code == 503


def test_falha_do_llm_vira_503_sem_detalhes(cliente, monkeypatch):
    def falhar(*_):
        raise ModeloIndisponivel("detalhe interno")
    monkeypatch.setattr(api, "responder", falhar)
    r = perguntar(cliente, "Vocês aceitam Pix?")
    assert r.status_code == 503 and "interno" not in r.text


def test_mostra_os_modelos_ativos(cliente):
    assert cliente.get("/modelos").json() == {"llm": "simulado", "embeddings": "local", "prompt_versao": "v2"}


def test_endereco_inicial_abre_a_documentacao(cliente):
    r = cliente.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "docs"
