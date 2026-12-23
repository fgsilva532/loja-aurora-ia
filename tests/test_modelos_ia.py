"""A troca de modelo deve depender só da configuração, com a mesma pergunta e o mesmo código."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from loja_ia import assistente, busca, modelos
from loja_ia.calibrar import escolher_nota
from loja_ia.config import Config, obter_config

FONTE = "pagamentos#formas-de-pagamento"
SAIDA = json.dumps({"resposta": "Sim, aceitamos Pix.", "fontes": [FONTE], "respondida": True})


@pytest.fixture
def servidor(monkeypatch):
    """Imita o Ollama e um servidor compatível com a OpenAI, no próprio computador."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    recebidos = []

    class Rotas(BaseHTTPRequestHandler):
        def do_POST(self):
            corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            recebidos.append((self.path, corpo, self.headers.get("Authorization")))
            if corpo["model"] == "quebrado":
                return self.responder({"error": "falhou"}, 500)
            texto = "não é json" if corpo["model"] == "sem-formato" else SAIDA
            textos = corpo.get("input", "")
            quantos = 1 if isinstance(textos, str) else len(textos)
            self.responder({
                "/api/chat": {"model": "m", "created_at": "2026-01-01T00:00:00Z", "done": True, "done_reason": "stop",
                              "message": {"role": "assistant", "content": texto},
                              "prompt_eval_count": 90, "eval_count": 10},
                "/api/embed": {"model": "m", "embeddings": [[3.0, 4.0]] * quantos},
                "/v1/chat/completions": {
                    "id": "c", "object": "chat.completion", "created": 0, "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": texto}}],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 10, "total_tokens": 100}},
                "/v1/embeddings": {"object": "list", "model": "m", "usage": {"prompt_tokens": 1, "total_tokens": 1},
                                   "data": [{"object": "embedding", "index": i, "embedding": [3.0, 4.0]}
                                            for i in range(quantos)]},
            }[self.path])

        def responder(self, dados, status=200):
            conteudo = json.dumps(dados).encode() + b"\n"
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(conteudo)))
            self.end_headers()
            self.wfile.write(conteudo)

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Rotas)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}", recebidos
    http.shutdown()
    http.server_close()


@pytest.fixture
def configurar(monkeypatch):
    def limpar():
        for guardado in (obter_config, modelos.obter_llm, busca.obter_buscador):
            guardado.cache_clear()

    def aplicar(**variaveis):
        for nome, valor in variaveis.items():
            monkeypatch.setenv(nome, valor)
        limpar()

    original = obter_config()
    yield aplicar
    monkeypatch.undo()
    limpar()
    # Os outros testes usam a mesma configuração inicial.
    assert obter_config().llm_id == original.llm_id


@pytest.mark.parametrize(("modo", "caminho"), [("ollama", ""), ("openai", "/v1")])
def test_troca_de_llm_so_pela_configuracao(servidor, configurar, modo, caminho):
    url, recebidos = servidor
    configurar(LLM_MODO=modo, LLM_MODEL="modelo-x", LLM_BASE_URL=url + caminho)
    r, _ = assistente.responder("Sou a Ana Lopes, CPF 123.456.789-00. Vocês aceitam Pix?", 1)
    assert (r.resposta, r.fontes, r.tokens, r.modelo) == ("Sim, aceitamos Pix.", [FONTE], 100, f"{modo}:modelo-x")
    enviado = json.dumps(recebidos[0][1], ensure_ascii=False)
    assert "Ana" not in enviado and "123.456" not in enviado


def test_ollama_responde_sem_raciocinio_previo(servidor, configurar):
    url, recebidos = servidor
    configurar(LLM_MODO="ollama", LLM_MODEL="modelo-x", LLM_BASE_URL=url)
    assistente.responder("Vocês aceitam Pix?", 1)
    corpo = recebidos[0][1]
    assert corpo["think"] is False and corpo["options"]["temperature"] == 0 and "properties" in corpo["format"]


def test_chave_da_openai_nao_vai_para_outro_endereco(servidor, configurar):
    url, recebidos = servidor
    configurar(LLM_MODO="openai", LLM_MODEL="modelo-x", LLM_BASE_URL=url + "/v1", OPENAI_API_KEY="chave-secreta")
    assistente.responder("Vocês aceitam Pix?", 1)
    assert "chave-secreta" not in recebidos[0][2]


@pytest.mark.parametrize("modo", ["ollama", "openai"])
def test_modelo_que_ignora_o_formato_vai_para_a_equipe(servidor, configurar, modo):
    url, _ = servidor
    configurar(LLM_MODO=modo, LLM_MODEL="sem-formato", LLM_BASE_URL=url + ("/v1" if modo == "openai" else ""))
    r, _ = assistente.responder("Vocês aceitam Pix?", 1)
    assert r.precisa_humano and not r.fontes


def test_falha_de_qualquer_fornecedor_vira_o_mesmo_erro(servidor, configurar):
    configurar(LLM_MODO="ollama", LLM_MODEL="quebrado", LLM_BASE_URL=servidor[0])
    with pytest.raises(modelos.ModeloIndisponivel):
        assistente.responder("Vocês aceitam Pix?", 1)


@pytest.mark.parametrize("modo", ["ollama", "openai"])
def test_troca_de_embeddings_reindexa_e_exige_calibracao(servidor, configurar, modo):
    url, recebidos = servidor
    configurar(EMBEDDINGS_MODO=modo, EMBEDDINGS_MODEL="emb-x", EMBEDDINGS_BASE_URL=url + ("/v1" if modo == "openai" else ""))
    buscador = busca.obter_buscador()
    assert buscador.matriz.shape == (len(buscador.donos), 2)  # trechos e perguntas de exemplo
    assert buscador.matriz[0] == pytest.approx([0.6, 0.8])
    assert buscador.buscar("Vocês aceitam Pix?")[0].id == FONTE
    assert "devolver" in json.dumps(recebidos[0][1], ensure_ascii=False)
    with pytest.raises(RuntimeError, match="calibrar"):
        busca.carregar_nota_minima(obter_config().embeddings_id)


def test_nota_minima_separa_certas_de_erradas():
    class Falso:
        def buscar(self, mensagem, k):
            return [busca.Trecho("a", "", "", float(mensagem))]

    casos = [{"mensagem": "0.9", "fonte": "a"}, {"mensagem": "0.7", "fonte": "a"},
             {"mensagem": "0.5", "fonte": "b"}, {"mensagem": "0.3"}]
    assert escolher_nota(Falso(), casos) == 0.6


@pytest.mark.parametrize("variaveis", [
    {"llm_modo": "ollama"}, {"llm_modo": "openai", "llm_model": "x"}, {"embeddings_modo": "ollama"}])
def test_configuracao_incompleta_e_recusada(variaveis):
    with pytest.raises(ValueError, match="Defina"):
        Config(**variaveis)


def test_fornecedor_sem_pacote_explica_o_que_falta(configurar):
    configurar(LLM_MODO="anthropic", LLM_MODEL="x", LLM_API_KEY="y")
    with pytest.raises(RuntimeError, match="Instale o pacote"):
        modelos.obter_llm()
