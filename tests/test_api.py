import sqlite3

import pytest

from loja_ia import atendimentos
from loja_ia.banco import preparar
from loja_ia.config import obter_config
from loja_ia.modelos import ModeloIndisponivel


def perguntar(cliente, mensagem, evento="e1", passe=None):
    return cliente.post("/atendimento", json={"evento_id": evento, "mensagem": mensagem}, headers=passe)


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


def test_pedido_so_para_o_dono(cliente, tabelas, entrar):
    pedido = tabelas[1].iloc[0]
    dono, numero = int(pedido["cliente_id"]), int(pedido["pedido_id"])
    assert perguntar(cliente, f"Onde está o pedido {numero}?", "a", entrar(dono)).json()["fontes"] == [f"pedido#{numero}"]
    outro = perguntar(cliente, f"Onde está o pedido {numero}?", "b", entrar(dono + 1)).json()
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


def test_limite_de_uso(cliente, relatorios, monkeypatch):
    monkeypatch.setattr(obter_config(), "limite_por_minuto", 2)
    assert [cliente.get("/metricas", headers=relatorios).status_code for _ in range(3)] == [200, 200, 429]


def test_banco_nao_guarda_dado_pessoal_da_mensagem(cliente):
    perguntar(cliente, "Sou a Maria Fernanda Costa, CPF 123.456.789-00, aceitam Pix?")
    with sqlite3.connect(obter_config().banco) as con:
        gravado = str(con.execute("SELECT * FROM atendimentos").fetchall() + con.execute("SELECT * FROM metricas").fetchall())
    assert "Maria" not in gravado and "123.456" not in gravado


def test_metricas_e_avaliacao(cliente, relatorios):
    perguntar(cliente, "Vocês aceitam Pix?")
    assert cliente.post("/avaliacoes", json={"evento_id": "e1", "util": True}).status_code == 204
    m = cliente.get("/metricas", headers=relatorios).json()
    assert m["chamadas"] == 2 and m["taxa_respondida"] == 1 and m["avaliacoes_positivas"] == 1


def test_modelo_nao_treinado(cliente, relatorios):
    assert cliente.get("/previsoes/vendas", headers=relatorios).status_code == 503


def test_falha_do_llm_vira_503_sem_detalhes(cliente, monkeypatch):
    def falhar(*_):
        raise ModeloIndisponivel("detalhe interno")
    monkeypatch.setattr(atendimentos, "responder", falhar)
    r = perguntar(cliente, "Vocês aceitam Pix?")
    assert r.status_code == 503 and "interno" not in r.text


def test_mostra_os_modelos_ativos(cliente, relatorios):
    assert cliente.get("/modelos", headers=relatorios).json() == {"llm": "simulado", "embeddings": "local", "prompt_versao": "v2"}


def test_endereco_inicial_abre_a_documentacao(cliente):
    r = cliente.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "docs"


def test_chamado_guarda_a_pergunta_mascarada(cliente):
    perguntar(cliente, "Meu CPF é 529.982.247-25. Vocês vendem geladeira?")
    chamado = cliente.post("/chamados", json={"evento_id": "e1"}).json()
    assert "vendem geladeira?" in chamado["mensagem_mascarada"] and "[CPF_1]" in chamado["mensagem_mascarada"]
    perguntar(cliente, "Quantos dias tenho para devolver um produto?", "e2")
    with sqlite3.connect(obter_config().banco) as con:
        assert "529.982.247-25" not in "\n".join(con.iterdump())
        assert con.execute("SELECT mensagem_mascarada FROM atendimentos WHERE evento_id = 'e2'").fetchone() == (None,)


def test_banco_antigo_recebe_a_coluna_sem_perder_chamados(tmp_path):
    caminho = tmp_path / "antigo.db"
    with sqlite3.connect(caminho) as con:
        con.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY AUTOINCREMENT, evento_id TEXT NOT NULL UNIQUE,"
                    " cliente_id INTEGER NOT NULL, motivo TEXT NOT NULL, criado_em TEXT NOT NULL,"
                    " status TEXT NOT NULL DEFAULT 'aberto')")
        con.execute("INSERT INTO chamados (evento_id, cliente_id, motivo, criado_em) VALUES ('a', 1, 'sem_resposta', 'x')")
    preparar(caminho)
    preparar(caminho)
    with sqlite3.connect(caminho) as con:
        assert con.execute("SELECT evento_id, status, mensagem_mascarada FROM chamados").fetchall() == [("a", "aberto", None)]


def abrir(cliente, evento, mensagem="Vocês vendem geladeira?"):
    perguntar(cliente, mensagem, evento)
    return cliente.post("/chamados", json={"evento_id": evento}).json()


def test_equipe_lista_e_resolve(cliente, equipe):
    primeiro, segundo = abrir(cliente, "e1"), abrir(cliente, "e2")
    lista = cliente.get("/chamados", headers=equipe).json()
    assert (lista["abertos"], lista["resolvidos"]) == (2, 0)
    assert [c["id"] for c in lista["chamados"]] == [primeiro["id"], segundo["id"]]

    rota = f"/chamados/{primeiro['id']}/resolver"
    assert cliente.post(rota, json={"resposta": "   "}, headers=equipe).status_code == 422
    r = cliente.post(rota, json={"resposta": " Não vendemos. "}, headers=equipe).json()
    assert r["status"] == "resolvido" and r["resposta_equipe"] == "Não vendemos." and r["resolvido_em"]
    assert [c["id"] for c in cliente.get("/chamados", headers=equipe).json()["chamados"]] == [segundo["id"]]
    assert [c["id"] for c in cliente.get("/chamados?status=resolvido", headers=equipe).json()["chamados"]] == [primeiro["id"]]


def test_chamado_resolvido_nao_muda_nem_reabre(cliente, equipe):
    rota = f"/chamados/{abrir(cliente, 'e1')['id']}/resolver"
    cliente.post(rota, json={"resposta": "primeira"}, headers=equipe)
    assert cliente.post(rota, json={"resposta": "segunda"}, headers=equipe).status_code == 409
    repetido = cliente.post("/chamados", json={"evento_id": "e1"}).json()
    assert repetido["status"] == "resolvido" and repetido["resposta_equipe"] == "primeira" and not repetido["novo"]
    assert cliente.post("/chamados/999/resolver", json={"resposta": "x"}, headers=equipe).status_code == 404


def test_so_a_equipe_ve_e_resolve_chamados(cliente, equipe, relatorios, admin):
    rota = f"/chamados/{abrir(cliente, 'e1')['id']}/resolver"
    for chave in ({}, relatorios):
        assert cliente.get("/chamados", headers=chave).status_code == 403
        assert cliente.post(rota, json={"resposta": "x"}, headers=chave).status_code == 403
    assert perguntar(cliente, "Vocês aceitam Pix?", "e2").status_code == 200
    assert cliente.post("/atendimento", json={"evento_id": "e3", "mensagem": "oi"}, headers=equipe).status_code == 403
    assert cliente.get("/chamados", headers=admin).json()["chamados"][0]["cliente_id"] is None


def test_pagina_da_equipe_nao_traz_chave_nem_dados(cliente):
    abrir(cliente, "e1")
    r = cliente.get("/equipe", headers={"X-API-Key": ""})
    nonce = r.headers["content-security-policy"].split("nonce-")[1].split("'")[0]
    assert r.status_code == 200 and f'<script nonce="{nonce}">' in r.text and "__NONCE__" not in r.text
    assert "chave-de-teste" not in r.text and "geladeira?</" not in r.text
