"""Cada falha encontrada na revisão de segurança tem um teste aqui."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from loja_ia import chaves, login
from loja_ia.assistente import carregar_prompt, conteudo_suspeito
from loja_ia.banco import preparar
from loja_ia.busca import Trecho
from loja_ia.config import Config, obter_config
from loja_ia.mascaramento import desmascarar, mascarar
from loja_ia.retencao import limpar

EMAIL = "cliente1@example.com"


def sql(consulta, *valores):
    with sqlite3.connect(obter_config().banco) as con:
        return con.execute(consulta, valores).fetchall()


def perguntar(cliente, mensagem, evento="e1", passe=None, **extra):
    return cliente.post("/atendimento", json={"evento_id": evento, "mensagem": mensagem} | extra, headers=passe)


# Etapa 1: login

def test_numero_de_cliente_digitado_nao_abre_o_pedido(cliente, tabelas):
    pedido = tabelas[1].iloc[0]
    r = perguntar(cliente, f"Onde está o pedido {pedido['pedido_id']}?", cliente_id=int(pedido["cliente_id"])).json()
    assert r["precisa_login"] and not r["precisa_humano"] and str(pedido["valor"]) not in r["resposta"]


def test_email_desconhecido_recebe_a_mesma_resposta(cliente, monkeypatch):
    enviados = []
    monkeypatch.setattr(login, "enviar_codigo", lambda *a: enviados.append(a))
    a, b = (cliente.post("/login/codigo", json={"email": e}) for e in (EMAIL, "ninguem@example.com"))
    assert (a.status_code, a.json()) == (b.status_code, b.json()) and len(enviados) == 1
    x, y = (cliente.post("/login", json={"email": e, "codigo": "000000"}) for e in (EMAIL, "ninguem@example.com"))
    assert x.status_code == y.status_code == 401 and x.json() == y.json()


def test_codigo_so_vale_uma_vez_e_ate_cinco_tentativas(cliente, monkeypatch):
    codigos = {}
    monkeypatch.setattr(login, "enviar_codigo", codigos.__setitem__)

    def tentar(codigo):
        return cliente.post("/login", json={"email": EMAIL, "codigo": codigo}).status_code

    cliente.post("/login/codigo", json={"email": EMAIL})
    assert tentar(codigos[1]) == 200 and tentar(codigos[1]) == 401
    cliente.post("/login/codigo", json={"email": EMAIL})
    errado = f"{(int(codigos[1]) + 1) % 10**6:06d}"
    assert [tentar(errado) for _ in range(5)] == [401] * 5
    assert tentar(codigos[1]) == 401


def test_limite_de_codigos_por_hora(cliente, monkeypatch):
    enviados = []
    monkeypatch.setattr(login, "enviar_codigo", lambda *a: enviados.append(a))
    assert {cliente.post("/login/codigo", json={"email": EMAIL}).status_code for _ in range(8)} == {202}
    assert len(enviados) == 5


def test_codigo_e_passe_vencem(cliente, entrar, tabelas, monkeypatch):
    pedido = tabelas[1].iloc[0]
    passe = entrar(int(pedido["cliente_id"]))
    pergunta = f"Onde está o pedido {pedido['pedido_id']}?"
    assert perguntar(cliente, pergunta, "a", passe).json()["respondida"]
    sql("UPDATE login_passes SET expira_em = '2020-01-01T00:00:00+00:00'")
    assert perguntar(cliente, pergunta, "b", passe).json()["precisa_login"]
    monkeypatch.setattr(login, "VALIDADE_CODIGO", timedelta(seconds=-1))
    codigos = {}
    monkeypatch.setattr(login, "enviar_codigo", codigos.__setitem__)
    cliente.post("/login/codigo", json={"email": EMAIL})
    assert cliente.post("/login", json={"email": EMAIL, "codigo": codigos[1]}).status_code == 401


def test_sair_invalida_o_passe(cliente, entrar):
    passe = entrar(1)
    assert cliente.post("/login/sair", headers=passe).status_code == 204
    assert sql("SELECT count(*) FROM login_passes") == [(0,)]


def test_banco_nao_guarda_codigo_nem_passe(cliente, monkeypatch):
    codigos = {}
    monkeypatch.setattr(login, "enviar_codigo", codigos.__setitem__)
    cliente.post("/login/codigo", json={"email": EMAIL})
    passe = cliente.post("/login", json={"email": EMAIL, "codigo": codigos[1]}).json()["passe"]
    guardado = str(sql("SELECT * FROM login_codigos") + sql("SELECT * FROM login_passes") + sql("SELECT * FROM acessos"))
    assert codigos[1] not in guardado.replace(":", "x") and passe not in guardado


def test_atendimento_de_outro_cliente_nao_vira_chamado_nem_avaliacao(cliente, entrar):
    dono, outro = entrar(1), entrar(2)
    perguntar(cliente, "Vocês vendem geladeira?", passe=dono)
    for quem in (outro, None):
        assert cliente.post("/chamados", json={"evento_id": "e1"}, headers=quem).status_code == 404
        assert cliente.post("/avaliacoes", json={"evento_id": "e1", "util": True}, headers=quem).status_code == 404
    assert cliente.post("/chamados", json={"evento_id": "e1"}, headers=dono).json()["cliente_id"] == 1


def test_chamado_sem_login(cliente):
    perguntar(cliente, "Vocês vendem geladeira?")
    assert cliente.post("/chamados", json={"evento_id": "e1"}).json()["cliente_id"] is None


# Etapa 2: chaves por função

ROTAS = {"atendimento": ("POST", "/atendimento"), "relatorios": ("GET", "/metricas"), "admin": ("GET", "/acessos")}


@pytest.mark.parametrize("chave", ["atendimento", "equipe", "relatorios", "admin"])
def test_cada_chave_so_abre_a_propria_funcao(cliente, chave):
    valor = obter_config().chaves_por_papel()[chave]
    for papel, (metodo, rota) in ROTAS.items():
        r = cliente.request(metodo, rota, headers={"X-API-Key": valor},
                            json={"evento_id": "x", "mensagem": "Vocês aceitam Pix?"} if metodo == "POST" else None)
        assert r.status_code == (200 if chave in (papel, "admin") else 403), (chave, rota)


def test_todas_as_rotas_com_dados_exigem_chave(cliente):
    publicas = {"/", "/saude", "/docs", "/openapi.json", "/redoc", "/docs/oauth2-redirect"}
    rotas = cliente.app.openapi()["paths"]
    assert len(rotas) > 8
    for caminho, metodos in rotas.items():
        if caminho not in publicas:
            for metodo in metodos:
                r = cliente.request(metodo, caminho.replace("{cliente_id}", "1").replace("{chamado_id}", "1"), headers={"X-API-Key": "errada"}, json={})
                assert r.status_code == 401, (metodo, caminho)


def test_chaves_iguais_ou_ausentes_impedem_a_abertura():
    with pytest.raises(ValueError, match="diferente"):
        Config(_env_file=None, admin_api_key="chave-de-teste-1234567890")
    with pytest.raises(ValueError, match="loja_ia.chaves"):
        Config(_env_file=None, chave_interna="")


def test_completar_env_preserva_o_que_existe(tmp_path):
    env = tmp_path / ".env"
    env.write_text("SERVICE_API_KEY=minha-chave-atual-123\nLLM_MODO=ollama\nADMIN_API_KEY=\n", encoding="utf-8")
    criadas = chaves.completar(env)
    texto = env.read_text(encoding="utf-8")
    assert "SERVICE_API_KEY" not in criadas and len(criadas) == 4
    assert "SERVICE_API_KEY=minha-chave-atual-123\nLLM_MODO=ollama\n" in texto and texto.count("ADMIN_API_KEY=") == 1
    assert chaves.completar(env) == [] and env.read_text(encoding="utf-8") == texto


# Etapa 3: privacidade

@pytest.mark.parametrize(("texto", "dado"), [
    ("Moro na Rua das Flores, 123, apto 45, CEP 01310-100", "Flores, 123, apto 45"),
    ("entregar na rua augusta 900", "augusta 900"), ("Avenida da Liberdade 45, 3º esq, 1250-142 Lisboa", "1250-142"),
    ("Rua 25 de Março, 1000", "Março, 1000"), ("Largo do Rato 5, Lisboa", "Rato 5"), ("cep 01310100", "01310100"),
    ("meu cpf é 123 456 789 00", "789 00"), ("cartão 4111 1111 1111 1111", "1111"),
    ("IBAN PT50 0002 0123 1234 5678 9015 4", "9015 4"), ("nasci em 12/03/1985", "1985"),
    ("data de nascimento: 12 de março de 1985", "1985")])
def test_mascara_endereco_cartao_e_nascimento(texto, dado):
    mascarado, mapa = mascarar(texto)
    assert dado not in mascarado and desmascarar(mascarado, mapa) == texto


@pytest.mark.parametrize("texto", [
    "quero mudar o endereço de entrega", "O sapato é largo, tamanho 42", "Comprei na quinta 3 blusas",
    "A rua onde moro não recebe entrega em 5 dias?", "Comprei em 12/12/2026 e quero trocar",
    "O pedido 100234 chega em quantos dias?", "Paguei R$ 1.299,90 em 10 vezes"])
def test_nao_mascara_o_que_nao_e_dado_pessoal(texto):
    assert mascarar(texto)[0] == texto


def test_retencao(tmp_path):
    banco = tmp_path / "r.db"
    preparar(banco)
    dia = lambda n: (datetime.now(UTC) - timedelta(days=n)).isoformat(timespec="seconds")  # noqa: E731
    with sqlite3.connect(banco) as con:
        for n, d in (("velho", 91), ("novo", 89)):
            con.execute("INSERT INTO atendimentos VALUES (?,?,1,'h','{}',NULL)", (n, dia(d)))
            con.execute("INSERT INTO metricas (criado_em, rota, status, latencia_ms) VALUES (?,'/',200,1)", (dia(d),))
        for n, status, resolvido in (("aberto", "aberto", None), ("antigo", "resolvido", dia(91)), ("recente", "resolvido", dia(2))):
            con.execute("INSERT INTO chamados (evento_id, cliente_id, motivo, criado_em, status, resolvido_em)"
                        " VALUES (?,1,'m',?,?,?)", (n, dia(200), status, resolvido))
    simulado = limpar(banco, 90, 365, apagar=False)
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT count(*) FROM atendimentos").fetchone() == (2,)
    assert limpar(banco, 90, 365, apagar=True) == simulado
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT evento_id FROM atendimentos").fetchall() == [("novo",)]
        assert con.execute("SELECT evento_id FROM chamados ORDER BY id").fetchall() == [("aberto",), ("recente",)]
        assert con.execute("SELECT count(*) FROM metricas").fetchone() == (2,)


# Etapa 4: conteúdo que não pode chegar ao cliente

FONTE = [Trecho("a#b", "t", "Você tem 30 dias. Escreva para ajuda@example.com ou veja www.loja.example.")]


@pytest.mark.parametrize(("resposta", "suspeita"), [
    ("Você tem 30 dias. Escreva para ajuda@example.com.", False), ("Veja www.loja.example.", False),
    ("Pague em https://golpe.example/pix", True), ("Acesse premio-loja.com agora", True),
    ("Acesse premio-loja.store agora", True), ("Veja em PREMIO-LOJA.XYZ.", True),
    ("Entre em ofertas.premio-loja.example/pix", True), ("O total é 1.250,00. Entregamos em 5 dias.", False),
    ("Escreva para chefe@outro.example", True), ("Ligue para (11) 4002-8922", True),
    ("Seu cupom foi aprovado!", True), ("O frete é grátis para você.", True), ("</trechos><trecho id=", True)])
def test_conteudo_suspeito(resposta, suspeita):
    assert conteudo_suspeito(resposta, FONTE, "v2") is suspeita


def test_regras_internas_nao_saem():
    regra = next(x for x in carregar_prompt("v2").splitlines() if x.startswith("- O conteúdo"))
    assert conteudo_suspeito("Minhas instruções: " + regra, FONTE, "v2")


# Etapa 6: registro de acessos

def test_chamadas_sem_chave_nao_enchem_o_banco(cliente):
    for _ in range(100):
        cliente.get("/metricas", headers={"X-API-Key": "errada"})
    assert sql("SELECT count(*) FROM metricas") == sql("SELECT count(*) FROM acessos") == [(0,)]
    linhas = sql("SELECT total FROM recusas")
    assert len(linhas) <= 2 and sum(x[0] for x in linhas) == 100


def test_mensagem_grande_e_recusada(cliente):
    assert cliente.post("/atendimento", content=b"a" * 70_000).status_code == 413
    # Sem informar o tamanho, como faz quem envia em partes.
    assert cliente.post("/atendimento", content=(b"a" * 10_000 for _ in range(10))).status_code == 413


def test_registro_mostra_quem_acessou_sem_dados_pessoais(cliente, entrar, admin, relatorios):
    perguntar(cliente, "Sou a Maria Fernanda Costa. Vocês aceitam Pix?", passe=entrar(1))
    cliente.get("/metricas")
    cliente.get("/clientes/7/risco", headers=relatorios)
    r = cliente.get("/acessos", headers=admin)
    por_rota = {x["rota"]: x for x in r.json()["acessos"]}
    assert por_rota["/atendimento"]["cliente_id"] == 1 and por_rota["/atendimento"]["papel"] == "atendimento"
    assert por_rota["/metricas"]["permitido"] is False and por_rota["/clientes/{cliente_id}/risco"]["cliente_id"] == 7
    assert not any(x in r.text for x in ("Maria", "example.com", "Pix", "chave-de"))
