"""Odoo is imitated by a fake server. The real module is tested separately, as explained in odoo/README.md."""

import httpx
import pytest
from pydantic import SecretStr

from store_ai import assistant, chat, keys, odoo
from store_ai.database import connect
from store_ai.config import Settings, get_settings

ORDER_NUMBER = {"id": 9, "numero": "126978", "cliente": "4", "data": "2026-11-25", "categoria": "Roupas", "valor": 116.91,
          "status": "em transporte", "entrega_prevista": "2026-12-02"}


@pytest.fixture
def fake_odoo(monkeypatch):
    """Returns what the fake Odoo received; "saida" can be changed in each test."""
    state = {"saida": httpx.Response(200, json=[ORDER_NUMBER]), "recebidos": []}

    def post(url, **dados):
        state["recebidos"].append((url, dados))
        if isinstance(state["saida"], Exception):
            raise state["saida"]
        state["saida"].request = httpx.Request("POST", url)
        return state["saida"]

    cfg = get_settings()
    monkeypatch.setattr(cfg, "pedidos_origem", "odoo")
    monkeypatch.setattr(cfg, "odoo_api_key", SecretStr("ro_teste"))
    monkeypatch.setattr(odoo.httpx, "post", post)
    return state


def test_status_comes_from_odoo_in_one_query(customer, fake_odoo, monkeypatch):
    monkeypatch.setattr(get_settings(), "ontologia", "ligada")
    r, _ = assistant.answer("Onde está o pedido 126978?", 4)
    assert r.respondida and "em transporte" in r.resposta and r.fontes == ["pedido#126978"]
    [(url, dados)] = fake_odoo["recebidos"]  # the ontology reuses the same lookup
    assert url.endswith("/json/2/loja.pedido/search_read")
    assert dados["json"]["domain"] == [["numero", "=", "126978"], ["cliente", "=", "4"]]
    assert dados["headers"]["Authorization"] == "bearer ro_teste"


def test_without_login_odoo_is_not_queried(fake_odoo):
    assert assistant.answer("Onde está o pedido 126978?", None)[0].precisa_login
    assert not fake_odoo["recebidos"]


def test_another_customers_order(fake_odoo):
    fake_odoo["saida"] = httpx.Response(200, json=[])
    r, _ = assistant.answer("Onde está o pedido 126978?", 5)
    assert r.precisa_humano and r.resposta == assistant.FORWARD_TO_TEAM


@pytest.mark.parametrize("output", [
    httpx.ConnectError("fora do ar"), httpx.ReadTimeout("demorou"), httpx.Response(401, json={"message": "Invalid apikey"}),
    httpx.Response(200, text="<html>"), httpx.Response(200, json=[ORDER_NUMBER | {"cliente": "5"}]), httpx.Response(200, json={"a": 1})])
def test_failing_odoo_forwards_without_showing_data(fake_odoo, output):
    fake_odoo["saida"] = output
    r, _ = assistant.answer("Onde está o pedido 126978?", 4)
    assert r.precisa_humano and not r.respondida and r.resposta == assistant.ORDERS_DOWN


def test_general_questions_do_not_depend_on_odoo(fake_odoo):
    fake_odoo["saida"] = httpx.ConnectError("fora do ar")
    assert assistant.answer("Quais são as formas de pagamento?", 4)[0].respondida
    assert not fake_odoo["recebidos"]


def test_chat_says_orders_are_down(customer, fake_odoo):
    fake_odoo["saida"] = httpx.ConnectError("fora do ar")
    customer.app.dependency_overrides[chat.visitor] = lambda: 4
    try:
        r = customer.post("/chat/mensagem", headers={"X-Chat": "1"},
                         json={"evento_id": "chat-" + "a" * 32, "mensagem": "Onde está o pedido 126978?"}).json()
    finally:
        customer.app.dependency_overrides.clear()
    assert r["resposta"] == assistant.ORDERS_DOWN and r["chamado"]


def test_settings_require_the_key():
    with pytest.raises(ValueError, match="ODOO_API_KEY"):
        Settings(pedidos_origem="odoo", odoo_api_key=None, _env_file=None)


def test_storing_a_key_preserves_the_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\nODOO_API_KEY=\nB=2\n", encoding="utf-8")
    keys.store("ODOO_API_KEY", r"ro_a\1b", env)
    assert env.read_text(encoding="utf-8") == "A=1\nODOO_API_KEY=ro_a\\1b\nB=2\n"
    with pytest.raises(ValueError):
        keys.store("ODOO_API_KEY", "x\nPEDIDOS_ORIGEM=banco", env)


def test_export_to_odoo(customer, tmp_path):
    odoo.export(tmp_path)
    clientes = (tmp_path / "clientes.csv").read_text(encoding="utf-8").splitlines()
    assert clientes[0] == "cliente_id,nome,pais,email"  # document and phone stay out
    assert len((tmp_path / "pedidos.csv").read_text(encoding="utf-8").splitlines()) > 100


@pytest.fixture
def customer_chat(customer):
    customer.app.dependency_overrides[chat.visitor] = lambda: 4
    customer.headers = {"X-Chat": "1"}
    yield customer
    customer.app.dependency_overrides.clear()


def ask_about_order(open_chat, n=1):
    r = open_chat.post("/chat/mensagem", json={"evento_id": f"chat-{n:032x}", "mensagem": "Onde está o pedido 126978?"})
    assert r.json()["fontes"] == ["Pedido 126978"]


def chat_notices(open_chat):
    r = open_chat.get("/chat/estado")
    assert r.status_code == 200
    return r.json()["pedidos"]


def test_odoo_change_becomes_a_chat_notice(customer_chat, fake_odoo):
    assert chat_notices(customer_chat) == [] and not fake_odoo["recebidos"]  # nothing to track, nothing to query
    ask_about_order(customer_chat)
    assert chat_notices(customer_chat) == []

    fake_odoo["saida"] = httpx.Response(200, json=[ORDER_NUMBER | {"status": "entregue"}])
    [delivered] = chat_notices(customer_chat)
    assert delivered["pedido_id"] == 126978 and "foi entregue" in delivered["aviso"]
    assert chat_notices(customer_chat) == [delivered]  # the same moment: the page does not repeat the notice
    assert all(d["json"]["domain"] == [["numero", "=", "126978"], ["cliente", "=", "4"]] for _, d in fake_odoo["recebidos"])

    fake_odoo["saida"] = httpx.Response(200, json=[ORDER_NUMBER])
    [rolled_back] = chat_notices(customer_chat)
    assert rolled_back["mudou_em"] != delivered["mudou_em"]
    assert '"em transporte"' in rolled_back["aviso"] and "02/12/2026" in rolled_back["aviso"]
    ask_about_order(customer_chat, 2)  # the answer already carries the current status
    assert chat_notices(customer_chat) == []


@pytest.mark.parametrize("output", [
    httpx.ReadTimeout("demorou"), httpx.Response(200, json=[]), httpx.Response(200, json=[ORDER_NUMBER | {"cliente": "5", "status": "entregue"}]),
    httpx.Response(200, json=[ORDER_NUMBER | {"status": False}])])
def test_no_notice_without_a_reliable_status(customer_chat, fake_odoo, output):
    ask_about_order(customer_chat)
    fake_odoo["saida"] = output
    assert chat_notices(customer_chat) == []
    assert fake_odoo["recebidos"][-1][1]["timeout"] == 3  # the team's answers do not wait for Odoo
    fake_odoo["saida"] = httpx.Response(200, json=[ORDER_NUMBER | {"status": "entregue"}])
    assert len(chat_notices(customer_chat)) == 1  # the notice comes out when Odoo is back


def test_notice_only_for_who_asked(customer_chat, fake_odoo):
    ask_about_order(customer_chat)
    fake_odoo["saida"] = httpx.Response(200, json=[ORDER_NUMBER | {"status": "entregue"}])
    queries = len(fake_odoo["recebidos"])
    customer_chat.app.dependency_overrides[chat.visitor] = lambda: 5
    assert chat_notices(customer_chat) == []
    customer_chat.app.dependency_overrides[chat.visitor] = lambda: None
    assert chat_notices(customer_chat) == []
    assert len(fake_odoo["recebidos"]) == queries


def test_old_notice_stops_appearing(customer_chat, fake_odoo):
    ask_about_order(customer_chat)
    fake_odoo["saida"] = httpx.Response(200, json=[ORDER_NUMBER | {"status": "entregue"}])
    assert chat_notices(customer_chat)
    with connect(get_settings().banco) as con:
        con.execute("UPDATE pedidos_acompanhados SET mudou_em = '2026-01-01'")
    assert chat_notices(customer_chat) == []


def test_looked_up_order_is_not_in_the_api_response(customer_chat, fake_odoo):
    r, _ = assistant.answer("Onde está o pedido 126978?", 4)
    assert r.pedido["status"] == "em transporte" and "pedido" not in r.model_dump()
    assert "pedido" not in customer_chat.get("/openapi.json").json()["components"]["schemas"]["SupportResponse"]["properties"]
