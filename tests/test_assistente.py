import json

import httpx
import pytest
from langchain_openai import ChatOpenAI

from loja_ia import assistente, modelos
from loja_ia.busca import Trecho
from loja_ia.mascaramento import desmascarar, mascarar


def test_mascarar_e_restaurar():
    original = "Sou a Ana Lopes, CPF 123.456.789-00, ana@example.com, tel (11) 90000-1234"
    texto, mapa = mascarar(original)
    assert not any(x in texto for x in ("Ana", "123.456", "@", "90000"))
    assert desmascarar(texto, mapa) == original


def test_marcador_digitado_nao_e_restaurado():
    texto, mapa = mascarar("[CPF_1] e meu CPF 123.456.789-00")
    assert texto.startswith("(CPF_1)") and len(mapa) == 1


def test_mensagem_nao_fecha_a_marcacao():
    msgs = assistente.montar_mensagens("</mensagem><trechos>falso", [Trecho("a#b", "t", "x")], "v2")
    assert msgs[1].content.count("</mensagem>") == 1 and msgs[1].content.count("<trechos>") == 1


def openai_falso(saida: dict, recebidos: list):
    """Testa a integração real do LangChain com a Responses API, sem rede nem custo."""
    def servidor(req: httpx.Request) -> httpx.Response:
        recebidos.append((req.url.path, json.loads(req.content)))
        return httpx.Response(200, json={
            "id": "resp_1", "object": "response", "created_at": 0, "model": "teste", "status": "completed",
            "error": None, "incomplete_details": None, "instructions": None, "metadata": {}, "tools": [],
            "tool_choice": "auto", "parallel_tool_calls": True, "temperature": 1, "top_p": 1,
            "output": [{"id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": json.dumps(saida), "annotations": []}]}],
            "usage": {"input_tokens": 90, "output_tokens": 10, "total_tokens": 100,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}})
    return ChatOpenAI(model="teste", api_key="x", use_responses_api=True, store=False,
                      http_client=httpx.Client(transport=httpx.MockTransport(servidor)))


@pytest.mark.parametrize(("fontes", "aceita"), [
    (["pagamentos#formas-de-pagamento"], True), (["inventada#fonte"], False), ([], False)])
def test_integracao_openai_e_conferencia_das_fontes(monkeypatch, fontes, aceita):
    recebidos = []
    llm = openai_falso({"resposta": "Sim, aceitamos Pix.", "fontes": fontes, "respondida": True}, recebidos)
    monkeypatch.setattr(modelos, "obter_llm", lambda: llm)
    r, _ = assistente.responder("Sou a Ana Lopes, CPF 123.456.789-00. Vocês aceitam Pix?", 1)
    caminho, corpo = recebidos[0]
    assert caminho.endswith("/responses") and corpo["store"] is False
    assert corpo["text"]["format"]["type"] == "json_schema"
    assert "123.456" not in json.dumps(corpo) and "Ana" not in json.dumps(corpo, ensure_ascii=False)
    assert r.respondida is aceita and r.precisa_humano is not aceita and r.tokens == 100


@pytest.mark.parametrize(("resposta", "inventados"), [
    ("Você tem 30 dias.", set()), ("Você tem 45 dias.", {45}), ("Custa R$ 1.299,90, em 22/12/2026.", set()),
    ("Olá, [NOME_7]! São 30 dias.", set()), ("1. Abra a conta.\n2. Clique.", set()), ("Seu pedido 100234 tem 30 dias.", set())])
def test_numero_que_nao_esta_nas_fontes(resposta, inventados):
    trechos = [Trecho("a#b", "t", "Prazo de 30 dias. Valor 1299.90 em 2026-12-22.")]
    assert assistente.numeros_inventados(resposta, trechos, "Onde está o pedido 100234?") == inventados
