"""O Odoo é imitado por um servidor falso. O módulo de verdade é testado à parte, como explica odoo/README.md."""

import httpx
import pytest
from pydantic import SecretStr

from loja_ia import assistente, chat, chaves, odoo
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
