"""O Odoo é imitado por um servidor falso. O módulo de verdade é testado à parte, como explica odoo/README.md."""

import httpx
import pytest
from pydantic import SecretStr

from loja_ia import assistente, chat, chaves, odoo
from loja_ia.banco import conectar
from loja_ia.config import Config, obter_config

PEDIDO = {"id": 9, "numero": "126978", "cliente": "4", "data": "2026-11-25", "categoria": "Roupas", "valor": 116.91,
          "status": "em transporte", "entrega_prevista": "2026-12-02"}


@pytest.fixture
def erp(monkeypatch):
    """Devolve o que o Odoo falso recebeu; "saida" pode ser trocada em cada teste."""
    estado = {"saida": httpx.Response(200, json=[PEDIDO]), "recebidos": []}

    def post(url, **dados):
        estado["recebidos"].append((url, dados))
        if isinstance(estado["saida"], Exception):
            raise estado["saida"]
        estado["saida"].request = httpx.Request("POST", url)
        return estado["saida"]

    cfg = obter_config()
    monkeypatch.setattr(cfg, "pedidos_origem", "odoo")
    monkeypatch.setattr(cfg, "odoo_api_key", SecretStr("ro_teste"))
    monkeypatch.setattr(odoo.httpx, "post", post)
    return estado


def test_status_vem_do_odoo_com_uma_consulta(cliente, erp, monkeypatch):
    monkeypatch.setattr(obter_config(), "ontologia", "ligada")
    r, _ = assistente.responder("Onde está o pedido 126978?", 4)
    assert r.respondida and "em transporte" in r.resposta and r.fontes == ["pedido#126978"]
    [(url, dados)] = erp["recebidos"]  # a ontologia aproveita a mesma consulta
    assert url.endswith("/json/2/loja.pedido/search_read")
    assert dados["json"]["domain"] == [["numero", "=", "126978"], ["cliente", "=", "4"]]
    assert dados["headers"]["Authorization"] == "bearer ro_teste"


def test_sem_login_nao_consulta_o_odoo(erp):
    assert assistente.responder("Onde está o pedido 126978?", None)[0].precisa_login
    assert not erp["recebidos"]


def test_pedido_de_outro_cliente(erp):
    erp["saida"] = httpx.Response(200, json=[])
    r, _ = assistente.responder("Onde está o pedido 126978?", 5)
    assert r.precisa_humano and r.resposta == assistente.ENCAMINHAR


@pytest.mark.parametrize("saida", [
    httpx.ConnectError("fora do ar"), httpx.ReadTimeout("demorou"), httpx.Response(401, json={"message": "Invalid apikey"}),
    httpx.Response(200, text="<html>"), httpx.Response(200, json=[PEDIDO | {"cliente": "5"}]), httpx.Response(200, json={"a": 1})])
def test_odoo_com_falha_encaminha_sem_mostrar_dados(erp, saida):
    erp["saida"] = saida
    r, _ = assistente.responder("Onde está o pedido 126978?", 4)
    assert r.precisa_humano and not r.respondida and r.resposta == assistente.PEDIDOS_FORA_DO_AR


def test_perguntas_gerais_nao_dependem_do_odoo(erp):
    erp["saida"] = httpx.ConnectError("fora do ar")
    assert assistente.responder("Quais são as formas de pagamento?", 4)[0].respondida
    assert not erp["recebidos"]


def test_chat_avisa_que_os_pedidos_estao_fora_do_ar(cliente, erp):
    erp["saida"] = httpx.ConnectError("fora do ar")
    cliente.app.dependency_overrides[chat.visitante] = lambda: 4
    try:
        r = cliente.post("/chat/mensagem", headers={"X-Chat": "1"},
                         json={"evento_id": "chat-" + "a" * 32, "mensagem": "Onde está o pedido 126978?"}).json()
    finally:
        cliente.app.dependency_overrides.clear()
    assert r["resposta"] == assistente.PEDIDOS_FORA_DO_AR and r["chamado"]


def test_configuracao_exige_a_chave():
    with pytest.raises(ValueError, match="ODOO_API_KEY"):
        Config(pedidos_origem="odoo", odoo_api_key=None, _env_file=None)


def test_gravar_chave_preserva_o_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\nODOO_API_KEY=\nB=2\n", encoding="utf-8")
    chaves.gravar("ODOO_API_KEY", r"ro_a\1b", env)
    assert env.read_text(encoding="utf-8") == "A=1\nODOO_API_KEY=ro_a\\1b\nB=2\n"
    with pytest.raises(ValueError):
        chaves.gravar("ODOO_API_KEY", "x\nPEDIDOS_ORIGEM=banco", env)


def test_exportar_para_o_odoo(cliente, tmp_path):
    odoo.exportar(tmp_path)
    clientes = (tmp_path / "clientes.csv").read_text(encoding="utf-8").splitlines()
    assert clientes[0] == "cliente_id,nome,pais,email"  # documento e telefone ficam de fora
    assert len((tmp_path / "pedidos.csv").read_text(encoding="utf-8").splitlines()) > 100


@pytest.fixture
def chat_do_cliente(cliente):
    cliente.app.dependency_overrides[chat.visitante] = lambda: 4
    cliente.headers = {"X-Chat": "1"}
    yield cliente
    cliente.app.dependency_overrides.clear()


def perguntar_pelo_pedido(chat_aberto, n=1):
    r = chat_aberto.post("/chat/mensagem", json={"evento_id": f"chat-{n:032x}", "mensagem": "Onde está o pedido 126978?"})
    assert r.json()["fontes"] == ["Pedido 126978"]


def avisos_no_chat(chat_aberto):
    r = chat_aberto.get("/chat/estado")
    assert r.status_code == 200
    return r.json()["pedidos"]


def test_mudanca_no_odoo_vira_aviso_no_chat(chat_do_cliente, erp):
    assert avisos_no_chat(chat_do_cliente) == [] and not erp["recebidos"]  # nada a acompanhar, nada a consultar
    perguntar_pelo_pedido(chat_do_cliente)
    assert avisos_no_chat(chat_do_cliente) == []

    erp["saida"] = httpx.Response(200, json=[PEDIDO | {"status": "entregue"}])
    [entregue] = avisos_no_chat(chat_do_cliente)
    assert entregue["pedido_id"] == 126978 and "foi entregue" in entregue["aviso"]
    assert avisos_no_chat(chat_do_cliente) == [entregue]  # o mesmo momento: a página não repete o aviso
    assert all(d["json"]["domain"] == [["numero", "=", "126978"], ["cliente", "=", "4"]] for _, d in erp["recebidos"])

    erp["saida"] = httpx.Response(200, json=[PEDIDO])
    [voltou] = avisos_no_chat(chat_do_cliente)
    assert voltou["mudou_em"] != entregue["mudou_em"]
    assert '"em transporte"' in voltou["aviso"] and "02/12/2026" in voltou["aviso"]
    perguntar_pelo_pedido(chat_do_cliente, 2)  # a resposta já traz o status atual
    assert avisos_no_chat(chat_do_cliente) == []


@pytest.mark.parametrize("saida", [
    httpx.ReadTimeout("demorou"), httpx.Response(200, json=[]), httpx.Response(200, json=[PEDIDO | {"cliente": "5", "status": "entregue"}]),
    httpx.Response(200, json=[PEDIDO | {"status": False}])])
def test_sem_status_confiavel_nao_ha_aviso(chat_do_cliente, erp, saida):
    perguntar_pelo_pedido(chat_do_cliente)
    erp["saida"] = saida
    assert avisos_no_chat(chat_do_cliente) == []
    assert erp["recebidos"][-1][1]["timeout"] == 3  # as respostas da equipe não esperam pelo Odoo
    erp["saida"] = httpx.Response(200, json=[PEDIDO | {"status": "entregue"}])
    assert len(avisos_no_chat(chat_do_cliente)) == 1  # o aviso sai quando o Odoo volta


def test_aviso_so_para_quem_perguntou(chat_do_cliente, erp):
    perguntar_pelo_pedido(chat_do_cliente)
    erp["saida"] = httpx.Response(200, json=[PEDIDO | {"status": "entregue"}])
    consultas = len(erp["recebidos"])
    chat_do_cliente.app.dependency_overrides[chat.visitante] = lambda: 5
    assert avisos_no_chat(chat_do_cliente) == []
    chat_do_cliente.app.dependency_overrides[chat.visitante] = lambda: None
    assert avisos_no_chat(chat_do_cliente) == []
    assert len(erp["recebidos"]) == consultas


def test_aviso_antigo_deixa_de_aparecer(chat_do_cliente, erp):
    perguntar_pelo_pedido(chat_do_cliente)
    erp["saida"] = httpx.Response(200, json=[PEDIDO | {"status": "entregue"}])
    assert avisos_no_chat(chat_do_cliente)
    with conectar(obter_config().banco) as con:
        con.execute("UPDATE pedidos_acompanhados SET mudou_em = '2026-01-01'")
    assert avisos_no_chat(chat_do_cliente) == []


def test_pedido_consultado_nao_sai_na_api(chat_do_cliente, erp):
    r, _ = assistente.responder("Onde está o pedido 126978?", 4)
    assert r.pedido["status"] == "em transporte" and "pedido" not in r.model_dump()
    assert "pedido" not in chat_do_cliente.get("/openapi.json").json()["components"]["schemas"]["RespostaAtendimento"]["properties"]
