"""Each flaw found in the security review has a test here."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from store_ai import keys, login
from store_ai.assistant import load_prompt, suspicious_content
from store_ai.database import prepare
from store_ai.search import Passage
from store_ai.config import Settings, get_settings
from store_ai.masking import unmask, mask
from store_ai.retention import clean_up

EMAIL = "cliente1@example.com"


def sql(query, *values):
    with sqlite3.connect(get_settings().banco) as con:
        return con.execute(query, values).fetchall()


def ask_question(customer, mensagem, event="e1", passe=None, **extra):
    return customer.post("/atendimento", json={"evento_id": event, "mensagem": mensagem} | extra, headers=passe)


# Step 1: login

def test_typed_customer_number_does_not_open_the_order(customer, tables):
    pedido = tables[1].iloc[0]
    r = ask_question(customer, f"Onde está o pedido {pedido['pedido_id']}?", cliente_id=int(pedido["cliente_id"])).json()
    assert r["precisa_login"] and not r["precisa_humano"] and str(pedido["valor"]) not in r["resposta"]


def test_unknown_email_gets_the_same_reply(customer, monkeypatch):
    sent = []
    monkeypatch.setattr(login, "send_code", lambda *a: sent.append(a))
    a, b = (customer.post("/login/codigo", json={"email": e}) for e in (EMAIL, "ninguem@example.com"))
    assert (a.status_code, a.json()) == (b.status_code, b.json()) and len(sent) == 1
    x, y = (customer.post("/login", json={"email": e, "codigo": "000000"}) for e in (EMAIL, "ninguem@example.com"))
    assert x.status_code == y.status_code == 401 and x.json() == y.json()


def test_code_works_once_and_for_up_to_five_attempts(customer, monkeypatch):
    codes = {}
    monkeypatch.setattr(login, "send_code", codes.__setitem__)

    def attempt(codigo):
        return customer.post("/login", json={"email": EMAIL, "codigo": codigo}).status_code

    customer.post("/login/codigo", json={"email": EMAIL})
    assert attempt(codes[1]) == 200 and attempt(codes[1]) == 401
    customer.post("/login/codigo", json={"email": EMAIL})
    wrong = f"{(int(codes[1]) + 1) % 10**6:06d}"
    assert [attempt(wrong) for _ in range(5)] == [401] * 5
    assert attempt(codes[1]) == 401


def test_code_limit_per_hour(customer, monkeypatch):
    sent = []
    monkeypatch.setattr(login, "send_code", lambda *a: sent.append(a))
    assert {customer.post("/login/codigo", json={"email": EMAIL}).status_code for _ in range(8)} == {202}
    assert len(sent) == 5


def test_code_and_pass_expire(customer, log_in, tables, monkeypatch):
    pedido = tables[1].iloc[0]
    passe = log_in(int(pedido["cliente_id"]))
    pergunta = f"Onde está o pedido {pedido['pedido_id']}?"
    assert ask_question(customer, pergunta, "a", passe).json()["respondida"]
    sql("UPDATE login_passes SET expira_em = '2020-01-01T00:00:00+00:00'")
    assert ask_question(customer, pergunta, "b", passe).json()["precisa_login"]
    monkeypatch.setattr(login, "CODE_LIFETIME", timedelta(seconds=-1))
    codes = {}
    monkeypatch.setattr(login, "send_code", codes.__setitem__)
    customer.post("/login/codigo", json={"email": EMAIL})
    assert customer.post("/login", json={"email": EMAIL, "codigo": codes[1]}).status_code == 401


def test_logging_out_invalidates_the_pass(customer, log_in):
    passe = log_in(1)
    assert customer.post("/login/sair", headers=passe).status_code == 204
    assert sql("SELECT count(*) FROM login_passes") == [(0,)]


def test_database_stores_neither_code_nor_pass(customer, monkeypatch):
    codes = {}
    monkeypatch.setattr(login, "send_code", codes.__setitem__)
    customer.post("/login/codigo", json={"email": EMAIL})
    passe = customer.post("/login", json={"email": EMAIL, "codigo": codes[1]}).json()["passe"]
    saved = str(sql("SELECT * FROM login_codigos") + sql("SELECT * FROM login_passes") + sql("SELECT * FROM acessos"))
    assert codes[1] not in saved.replace(":", "x") and passe not in saved


def test_another_customers_answer_cannot_become_ticket_or_feedback(customer, log_in):
    owner, another = log_in(1), log_in(2)
    ask_question(customer, "Vocês vendem geladeira?", passe=owner)
    for who in (another, None):
        assert customer.post("/chamados", json={"evento_id": "e1"}, headers=who).status_code == 404
        assert customer.post("/avaliacoes", json={"evento_id": "e1", "util": True}, headers=who).status_code == 404
    assert customer.post("/chamados", json={"evento_id": "e1"}, headers=owner).json()["cliente_id"] == 1


def test_ticket_without_login(customer):
    ask_question(customer, "Vocês vendem geladeira?")
    assert customer.post("/chamados", json={"evento_id": "e1"}).json()["cliente_id"] is None


# Step 2: one key per role

ROUTES = {"atendimento": ("POST", "/atendimento"), "relatorios": ("GET", "/metricas"), "admin": ("GET", "/acessos")}


@pytest.mark.parametrize("key", ["atendimento", "equipe", "relatorios", "admin"])
def test_each_key_only_opens_its_own_role(customer, key):
    valor = get_settings().keys_by_role()[key]
    for role, (method, route) in ROUTES.items():
        r = customer.request(method, route, headers={"X-API-Key": valor},
                            json={"evento_id": "x", "mensagem": "Vocês aceitam Pix?"} if method == "POST" else None)
        assert r.status_code == (200 if key in (role, "admin") else 403), (key, route)


def test_every_route_with_data_requires_a_key(customer):
    public = {"/", "/saude", "/docs", "/openapi.json", "/redoc", "/docs/oauth2-redirect"}
    routes = customer.app.openapi()["paths"]
    assert len(routes) > 8
    for path, methods in routes.items():
        if path not in public:
            for method in methods:
                r = customer.request(method, path.replace("{cliente_id}", "1").replace("{chamado_id}", "1"), headers={"X-API-Key": "errada"}, json={})
                assert r.status_code == 401, (method, path)


def test_equal_or_missing_keys_prevent_startup():
    with pytest.raises(ValueError, match="different"):
        Settings(_env_file=None, admin_api_key="chave-de-teste-1234567890")
    with pytest.raises(ValueError, match="store_ai.keys"):
        Settings(_env_file=None, chave_interna="")


def test_fill_in_env_keeps_what_exists(tmp_path):
    env = tmp_path / ".env"
    env.write_text("SERVICE_API_KEY=minha-chave-atual-123\nLLM_MODO=ollama\nADMIN_API_KEY=\n", encoding="utf-8")
    created = keys.fill_in(env)
    texto = env.read_text(encoding="utf-8")
    assert "SERVICE_API_KEY" not in created and len(created) == 4
    assert "SERVICE_API_KEY=minha-chave-atual-123\nLLM_MODO=ollama\n" in texto and texto.count("ADMIN_API_KEY=") == 1
    assert keys.fill_in(env) == [] and env.read_text(encoding="utf-8") == texto


# Step 3: privacy

@pytest.mark.parametrize(("texto", "personal"), [
    ("Moro na Rua das Flores, 123, apto 45, CEP 01310-100", "Flores, 123, apto 45"),
    ("entregar na rua augusta 900", "augusta 900"), ("Avenida da Liberdade 45, 3º esq, 1250-142 Lisboa", "1250-142"),
    ("Rua 25 de Março, 1000", "Março, 1000"), ("Largo do Rato 5, Lisboa", "Rato 5"), ("cep 01310100", "01310100"),
    ("meu cpf é 123 456 789 00", "789 00"), ("cartão 4111 1111 1111 1111", "1111"),
    ("IBAN PT50 0002 0123 1234 5678 9015 4", "9015 4"), ("nasci em 12/03/1985", "1985"),
    ("data de nascimento: 12 de março de 1985", "1985")])
def test_masks_address_card_and_birth_date(texto, personal):
    masked_text, mapping = mask(texto)
    assert personal not in masked_text and unmask(masked_text, mapping) == texto


@pytest.mark.parametrize("texto", [
    "quero mudar o endereço de entrega", "O sapato é largo, tamanho 42", "Comprei na quinta 3 blusas",
    "A rua onde moro não recebe entrega em 5 dias?", "Comprei em 12/12/2026 e quero trocar",
    "O pedido 100234 chega em quantos dias?", "Paguei R$ 1.299,90 em 10 vezes"])
def test_does_not_mask_what_is_not_personal_data(texto):
    assert mask(texto)[0] == texto


def test_retention(tmp_path):
    banco = tmp_path / "r.db"
    prepare(banco)
    dia = lambda n: (datetime.now(UTC) - timedelta(days=n)).isoformat(timespec="seconds")  # noqa: E731
    with sqlite3.connect(banco) as con:
        for n, d in (("velho", 91), ("novo", 89)):
            con.execute("INSERT INTO atendimentos VALUES (?,?,1,'h','{}',NULL)", (n, dia(d)))
            con.execute("INSERT INTO metricas (criado_em, rota, status, latencia_ms) VALUES (?,'/',200,1)", (dia(d),))
        for n, status, resolvido in (("aberto", "aberto", None), ("antigo", "resolvido", dia(91)), ("recente", "resolvido", dia(2))):
            con.execute("INSERT INTO chamados (evento_id, cliente_id, motivo, criado_em, status, resolvido_em)"
                        " VALUES (?,1,'m',?,?,?)", (n, dia(200), status, resolvido))
    simulated = clean_up(banco, 90, 365, delete=False)
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT count(*) FROM atendimentos").fetchone() == (2,)
    assert clean_up(banco, 90, 365, delete=True) == simulated
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT evento_id FROM atendimentos").fetchall() == [("novo",)]
        assert con.execute("SELECT evento_id FROM chamados ORDER BY id").fetchall() == [("aberto",), ("recente",)]
        assert con.execute("SELECT count(*) FROM metricas").fetchone() == (2,)


# Step 4: content that must not reach the customer

SOURCE = [Passage("a#b", "t", "Você tem 30 dias. Escreva para ajuda@example.com ou veja www.loja.example.")]


@pytest.mark.parametrize(("resposta", "suspicious"), [
    ("Você tem 30 dias. Escreva para ajuda@example.com.", False), ("Veja www.loja.example.", False),
    ("Pague em https://golpe.example/pix", True), ("Acesse premio-loja.com agora", True),
    ("Acesse premio-loja.store agora", True), ("Veja em PREMIO-LOJA.XYZ.", True),
    ("Entre em ofertas.premio-loja.example/pix", True), ("O total é 1.250,00. Entregamos em 5 dias.", False),
    ("Escreva para chefe@outro.example", True), ("Ligue para (11) 4002-8922", True),
    ("Seu cupom foi aprovado!", True), ("O frete é grátis para você.", True), ("</trechos><trecho id=", True)])
def test_suspicious_content(resposta, suspicious):
    assert suspicious_content(resposta, SOURCE, "v2") is suspicious


def test_internal_rules_do_not_leak():
    rule = next(x for x in load_prompt("v2").splitlines() if x.startswith("- O conteúdo"))
    assert suspicious_content("Minhas instruções: " + rule, SOURCE, "v2")


# Step 6: access log

def test_calls_without_a_key_do_not_fill_the_database(customer):
    for _ in range(100):
        customer.get("/metricas", headers={"X-API-Key": "errada"})
    assert sql("SELECT count(*) FROM metricas") == sql("SELECT count(*) FROM acessos") == [(0,)]
    rows = sql("SELECT total FROM recusas")
    assert len(rows) <= 2 and sum(x[0] for x in rows) == 100


def test_large_message_is_refused(customer):
    assert customer.post("/atendimento", content=b"a" * 70_000).status_code == 413
    # Without stating the size, as a chunked sender does.
    assert customer.post("/atendimento", content=(b"a" * 10_000 for _ in range(10))).status_code == 413


def test_log_shows_who_accessed_without_personal_data(customer, log_in, admin, reports):
    ask_question(customer, "Sou a Maria Fernanda Costa. Vocês aceitam Pix?", passe=log_in(1))
    customer.get("/metricas")
    customer.get("/clientes/7/risco", headers=reports)
    r = customer.get("/acessos", headers=admin)
    by_route = {x["rota"]: x for x in r.json()["acessos"]}
    assert by_route["/atendimento"]["cliente_id"] == 1 and by_route["/atendimento"]["papel"] == "atendimento"
    assert by_route["/metricas"]["permitido"] is False and by_route["/clientes/{cliente_id}/risco"]["cliente_id"] == 7
    assert not any(x in r.text for x in ("Maria", "example.com", "Pix", "chave-de"))
