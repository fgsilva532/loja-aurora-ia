"""Chat dos clientes: o que a página pode ver, quem vê a resposta da equipe e quem reabre um chamado."""

import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from loja_ia import avisos, login
from loja_ia.config import obter_config

SEM_RESPOSTA = "Vocês vendem geladeira?"


def evento(n):
    return f"chat-{n:032x}"


@pytest.fixture
def navegador(cliente):
    """Um navegador sem chave nenhuma, como o do cliente."""
    def _abrir():
        return TestClient(cliente.app, headers={"X-Chat": "1"})
    return _abrir


@pytest.fixture
def entrar_no_chat(monkeypatch):
    codigos = {}
    monkeypatch.setattr(login, "enviar_codigo", codigos.__setitem__)

    def _entrar(nav, cliente_id, eventos=()):
        email = f"cliente{cliente_id}@example.com"
        assert nav.post("/chat/codigo", json={"email": email}).status_code == 202
        r = nav.post("/chat/entrar", json={"email": email, "codigo": codigos[cliente_id], "eventos": list(eventos)})
        assert r.status_code == 204 and not r.content
        return r
    return _entrar


def perguntar(nav, mensagem, n=1):
    return nav.post("/chat/mensagem", json={"evento_id": evento(n), "mensagem": mensagem})


def resolver(cliente, equipe, chamado, resposta="Não vendemos."):
    r = cliente.post(f"/chamados/{chamado}/resolver", json={"resposta": resposta}, headers=equipe)
    assert r.status_code == 200


def test_pagina_nao_traz_chave(navegador):
    r = navegador().get("/chat")
    nonce = r.headers["content-security-policy"].split("nonce-")[1].split("'")[0]
    assert r.status_code == 200 and f'<script nonce="{nonce}">' in r.text and "__NONCE__" not in r.text
    assert not any(chave in r.text for chave in obter_config().chaves_por_papel().values())


def test_responde_com_o_nome_da_fonte_e_avalia(navegador):
    nav = navegador()
    r = perguntar(nav, "Quantos dias tenho para devolver um produto?").json()
    assert "30 dias" in r["resposta"] and r["chamado"] is None
    assert r["fontes"] == ["Trocas e devoluções: Prazo para devolver"]
    assert nav.post("/chat/avaliacao", json={"evento_id": evento(1), "util": True}).status_code == 204


def test_pedido_so_depois_de_entrar(navegador, entrar_no_chat, tabelas):
    pedido = tabelas[1].iloc[0]
    texto, nav, outro = f"Onde está o pedido {pedido['pedido_id']}?", navegador(), navegador()
    assert perguntar(nav, texto).json()["precisa_login"]
    entrar_no_chat(nav, int(pedido["cliente_id"]))
    assert perguntar(nav, texto, 2).json()["fontes"] == [f"Pedido {pedido['pedido_id']}"]
    entrar_no_chat(outro, int(pedido["cliente_id"]) + 1)
    r = perguntar(outro, texto, 3).json()
    assert r["chamado"] and str(pedido["valor"]) not in r["resposta"]


def test_aviso_quando_o_status_muda_no_banco(navegador, entrar_no_chat, tabelas):
    pedido = tabelas[1].iloc[0]  # entregue
    nav = navegador()
    entrar_no_chat(nav, int(pedido["cliente_id"]))
    perguntar(nav, f"Onde está o pedido {pedido['pedido_id']}?")
    assert nav.get("/chat/estado").json()["pedidos"] == []
    with sqlite3.connect(obter_config().banco) as con:
        con.execute("UPDATE pedidos SET status = 'em transporte' WHERE pedido_id = ?", (int(pedido["pedido_id"]),))
    [aviso] = nav.get("/chat/estado").json()["pedidos"]
    assert aviso["pedido_id"] == pedido["pedido_id"] and "em transporte" in aviso["aviso"]


def test_passe_fica_em_cookie_que_a_pagina_nao_le(navegador, entrar_no_chat):
    nav = navegador()
    cookie = entrar_no_chat(nav, 1).headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "Path=/chat" in cookie
    assert nav.get("/chat/estado").json()["entrou"]
    assert nav.post("/chat/sair").status_code == 204
    assert not nav.get("/chat/estado").json()["entrou"]


@pytest.mark.parametrize(("metodo", "rota"), [
    ("GET", "estado"), ("POST", "mensagem"), ("POST", "avaliacao"), ("POST", "codigo"), ("POST", "entrar"),
    ("POST", "sair"), ("POST", "chamados/1/reabrir")])
def test_outro_site_nao_usa_o_chat(cliente, metodo, rota):
    assert TestClient(cliente.app).request(metodo, f"/chat/{rota}", json={}).status_code == 403


def test_resposta_da_equipe_chega_ao_dono(cliente, navegador, entrar_no_chat, equipe):
    dono, outro, visitante = navegador(), navegador(), navegador()
    entrar_no_chat(dono, 1), entrar_no_chat(outro, 2)
    numero = perguntar(dono, SEM_RESPOSTA).json()["chamado"]
    assert dono.get("/chat/estado").json()["chamados"][0]["status"] == "aberto"
    resolver(cliente, equipe, numero)
    chamado = dono.get("/chat/estado").json()["chamados"][0]
    assert chamado == {"id": numero, "status": "resolvido", "pergunta": SEM_RESPOSTA, "historico": [],
                       "resposta_equipe": "Não vendemos.", "resposta_editada_em": None}
    assert outro.get("/chat/estado").json() == {"entrou": True, "chamados": [], "pedidos": []}
    assert visitante.get("/chat/estado").json() == {"entrou": False, "chamados": [], "pedidos": []}


def test_entrar_depois_liga_o_chamado_ao_cliente(cliente, navegador, entrar_no_chat, equipe):
    nav, outro = navegador(), navegador()
    numero = perguntar(nav, SEM_RESPOSTA).json()["chamado"]
    entrar_no_chat(nav, 1, [evento(1)])
    assert [c["id"] for c in nav.get("/chat/estado").json()["chamados"]] == [numero]
    # Um chamado que já tem dono não muda de mãos, nem com o código da conversa.
    entrar_no_chat(outro, 2, [evento(1)])
    assert outro.get("/chat/estado").json()["chamados"] == []


def test_reabrir_guarda_o_historico(cliente, navegador, entrar_no_chat, equipe):
    nav = navegador()
    entrar_no_chat(nav, 1)
    numero = perguntar(nav, SEM_RESPOSTA).json()["chamado"]
    rota = f"/chat/chamados/{numero}/reabrir"
    comentario = {"comentario": "E fogão? Meu CPF é 529.982.247-25."}
    assert nav.post(rota, json=comentario).status_code == 409  # ainda está aberto
    resolver(cliente, equipe, numero)
    assert nav.post(rota, json={"comentario": "  "}).status_code == 422
    assert nav.post(rota, json=comentario).json()["status"] == "aberto"
    assert nav.post(rota, json=comentario).status_code == 409

    na_equipe = cliente.get("/chamados", headers=equipe).json()["chamados"][0]
    assert na_equipe["resposta_equipe"] is None and na_equipe["resolvido_em"] is None
    assert [(f["autor"], f["texto"]) for f in na_equipe["historico"]] == [
        ("equipe", "Não vendemos."), ("cliente", "E fogão? Meu CPF é [CPF_1].")]
    resolver(cliente, equipe, numero, "Também não.")
    final = nav.get("/chat/estado").json()["chamados"][0]
    assert final["resposta_equipe"] == "Também não." and len(final["historico"]) == 2


def editar(cliente, chamado, resposta, headers):
    return cliente.put(f"/chamados/{chamado}/resposta", json={"resposta": resposta}, headers=headers)


def test_equipe_edita_a_resposta(cliente, navegador, entrar_no_chat, equipe, monkeypatch):
    nav = navegador()
    entrar_no_chat(nav, 1)
    numero = perguntar(nav, SEM_RESPOSTA).json()["chamado"]
    assert editar(cliente, numero, "x", equipe).status_code == 409  # ainda está aberto
    resolver(cliente, equipe, numero, "Não vendmos.")
    assert editar(cliente, numero, "  ", equipe).status_code == 422
    assert editar(cliente, 999, "x", equipe).status_code == 404
    assert editar(cliente, numero, "x", {}).status_code == 403  # a chave de atendimento não edita
    igual = editar(cliente, numero, "Não vendmos.", equipe).json()
    assert igual["edicoes"] == [] and igual["resposta_editada_em"] is None

    editado = editar(cliente, numero, " Não vendemos. ", equipe).json()
    assert editado["status"] == "resolvido" and editado["resposta_equipe"] == "Não vendemos."
    assert editado["resposta_editada_em"] and [f["texto"] for f in editado["edicoes"]] == ["Não vendmos."]
    estado = nav.get("/chat/estado")
    visto = estado.json()["chamados"][0]
    assert visto["resposta_equipe"] == "Não vendemos." and visto["resposta_editada_em"] and visto["historico"] == []
    assert "vendmos" not in estado.text  # o texto trocado é só da equipe

    enviados = []
    monkeypatch.setattr(avisos, "chamar_n8n", lambda url, corpo: enviados.append(corpo["texto"]))
    reaberto = nav.post(f"/chat/chamados/{numero}/reabrir", json={"comentario": "E fogão?"})
    assert [f["texto"] for f in reaberto.json()["historico"]] == ["Não vendemos.", "E fogão?"]
    assert "vendmos" not in reaberto.text + enviados[0]
    resolver(cliente, equipe, numero, "Também não.")
    final = cliente.get("/chamados?status=resolvido", headers=equipe).json()["chamados"][0]
    assert final["resposta_editada_em"] is None and len(final["edicoes"]) == 1


def test_so_o_dono_reabre(cliente, navegador, entrar_no_chat, equipe):
    dono, outro, visitante = navegador(), navegador(), navegador()
    entrar_no_chat(dono, 1), entrar_no_chat(outro, 2)
    numero = perguntar(dono, SEM_RESPOSTA).json()["chamado"]
    anonimo = perguntar(visitante, SEM_RESPOSTA, 2).json()["chamado"]
    resolver(cliente, equipe, numero), resolver(cliente, equipe, anonimo)
    corpo = {"comentario": "x"}
    assert outro.post(f"/chat/chamados/{numero}/reabrir", json=corpo).status_code == 404
    assert outro.post(f"/chat/chamados/{anonimo}/reabrir", json=corpo).status_code == 404
    assert visitante.post(f"/chat/chamados/{anonimo}/reabrir", json=corpo).status_code == 401


@pytest.mark.parametrize("no_ar", [True, False])
def test_aviso_pelo_n8n(navegador, monkeypatch, no_ar):
    enviados = []

    def post(url, headers, timeout, json):
        enviados.append((headers, json))
        if not no_ar:
            raise httpx.ConnectError("desligado")
        return httpx.Response(200, request=httpx.Request("POST", url))
    monkeypatch.setattr(avisos.httpx, "post", post)
    monkeypatch.setattr(obter_config(), "n8n_webhook_url", "http://n8n.example/webhook")
    monkeypatch.setattr(obter_config(), "webhook_key", SecretStr("segredo-do-webhook"))
    nav = navegador()
    perguntar(nav, "Vocês aceitam Pix?")
    assert not enviados  # só o que precisa de uma pessoa
    r = perguntar(nav, SEM_RESPOSTA, 2)
    assert r.json()["chamado"] and "segredo" not in r.text
    assert perguntar(nav, SEM_RESPOSTA, 2).json()["chamado"] == r.json()["chamado"]
    assert enviados == [({"X-Webhook-Key": "segredo-do-webhook"},
                         {"evento_id": evento(2), "mensagem": SEM_RESPOSTA, "passe": ""})]


def test_email_ao_encerrar_e_ao_reabrir(cliente, navegador, entrar_no_chat, equipe, monkeypatch):
    enviados = []
    monkeypatch.setattr(avisos, "chamar_n8n", lambda url, corpo: enviados.append((url, corpo)))
    monkeypatch.setattr(obter_config(), "n8n_avisos_url", "http://n8n.example/chamado")
    nav = navegador()
    entrar_no_chat(nav, 1)
    numero = perguntar(nav, SEM_RESPOSTA).json()["chamado"]
    enviados.clear()
    resolver(cliente, equipe, numero, "Não vendemos. CPF 529.982.247-25 conferido.")
    rota = f"/chat/chamados/{numero}/reabrir"
    assert nav.post(rota, json={"comentario": "E fogão?"}).status_code == 200
    assert nav.post(rota, json={"comentario": "E fogão?"}).status_code == 409  # recusado não gera e-mail
    assert [c["assunto"] for _, c in enviados] == [f"Chamado nº {numero} encerrado", f"Chamado nº {numero} reaberto"]
    assert {url for url, _ in enviados} == {"http://n8n.example/chamado"}
    encerrado, reaberto = (c["texto"] for _, c in enviados)
    assert SEM_RESPOSTA in encerrado and "Não vendemos." in encerrado and "/equipe" not in encerrado
    assert reaberto.index(SEM_RESPOSTA) < reaberto.index("Não vendemos.") < reaberto.index("E fogão?")
    assert "529.982" not in encerrado + reaberto


def test_email_ao_editar_a_resposta(cliente, navegador, equipe, monkeypatch):
    numero = perguntar(navegador(), SEM_RESPOSTA).json()["chamado"]
    resolver(cliente, equipe, numero, "Primeira.")
    enviados = []
    monkeypatch.setattr(avisos, "chamar_n8n", lambda url, corpo: enviados.append(corpo))
    editar(cliente, numero, "Primeira.", equipe)
    editar(cliente, numero, "  ", equipe)
    assert not enviados  # o mesmo texto ou um texto recusado não gera e-mail
    editar(cliente, numero, "Segunda. CPF 529.982.247-25.", equipe)
    editar(cliente, numero, "Terceira.", equipe)
    assert [e["assunto"] for e in enviados] == [f"Chamado nº {numero}: resposta editada"] * 2
    um, dois = (e["texto"] for e in enviados)
    assert um.index(SEM_RESPOSTA) < um.index("Resposta anterior:\nPrimeira.") < um.index("Resposta nova:\nSegunda.")
    assert "Resposta anterior:\nSegunda." in dois and "Resposta nova:\nTerceira." in dois and "Primeira." not in dois
    assert "529.982" not in um + dois


def test_limite_por_visitante(navegador, monkeypatch):
    monkeypatch.setattr(obter_config(), "limite_por_minuto", 2)
    assert [navegador().get("/chat/estado").status_code for _ in range(3)] == [200, 200, 429]


def test_historico_sai_junto_com_o_chamado(navegador, entrar_no_chat, cliente, equipe):
    from loja_ia.retencao import limpar
    nav, banco = navegador(), obter_config().banco
    entrar_no_chat(nav, 1)
    numero = perguntar(nav, SEM_RESPOSTA).json()["chamado"]
    resolver(cliente, equipe, numero)
    nav.post(f"/chat/chamados/{numero}/reabrir", json={"comentario": "x"})
    limpar(banco, 90, 365, apagar=True)
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT count(*) FROM chamado_mensagens").fetchone() == (2,)
        con.execute("UPDATE chamados SET status = 'resolvido', resolvido_em = '2020-01-01'")
    limpar(banco, 90, 365, apagar=True)
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT count(*) FROM chamado_mensagens").fetchone() == (0,)
