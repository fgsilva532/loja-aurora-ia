"""Changing models must depend only on settings, with the same question and the same code."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from store_ai import assistant, search, models
from store_ai.calibrate import choose_score
from store_ai.config import Settings, get_settings

SOURCE = "pagamentos#formas-de-pagamento"
OUTPUT = json.dumps({"resposta": "Sim, aceitamos Pix.", "fontes": [SOURCE], "respondida": True})


@pytest.fixture
def server(monkeypatch):
    """Imitates Ollama and an OpenAI-compatible server on this computer."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    received = []

    class Routes(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, body, self.headers.get("Authorization")))
            if body["model"] == "quebrado":
                return self.answer({"error": "falhou"}, 500)
            texto = "não é json" if body["model"] == "sem-formato" else OUTPUT
            texts = body.get("input", "")
            count = 1 if isinstance(texts, str) else len(texts)
            self.answer({
                "/api/chat": {"model": "m", "created_at": "2026-01-01T00:00:00Z", "done": True, "done_reason": "stop",
                              "message": {"role": "assistant", "content": texto},
                              "prompt_eval_count": 90, "eval_count": 10},
                "/api/embed": {"model": "m", "embeddings": [[3.0, 4.0]] * count},
                "/v1/chat/completions": {
                    "id": "c", "object": "chat.completion", "created": 0, "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": texto}}],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 10, "total_tokens": 100}},
                "/v1/embeddings": {"object": "list", "model": "m", "usage": {"prompt_tokens": 1, "total_tokens": 1},
                                   "data": [{"object": "embedding", "index": i, "embedding": [3.0, 4.0]}
                                            for i in range(count)]},
            }[self.path])

        def answer(self, dados, status=200):
            content = json.dumps(dados).encode() + b"\n"
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Routes)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}", received
    http.shutdown()
    http.server_close()


@pytest.fixture
def configure(monkeypatch):
    def clean_up():
        for saved in (get_settings, models.get_llm, search.get_searcher):
            saved.cache_clear()

    def apply(**variables):
        for name, valor in variables.items():
            monkeypatch.setenv(name, valor)
        clean_up()

    original = get_settings()
    yield apply
    monkeypatch.undo()
    clean_up()
    # The other tests use the same initial settings.
    assert get_settings().llm_id == original.llm_id


@pytest.mark.parametrize(("modo", "path"), [("ollama", ""), ("openai", "/v1")])
def test_changing_the_llm_takes_only_settings(server, configure, modo, path):
    url, received = server
    configure(LLM_MODO=modo, LLM_MODEL="modelo-x", LLM_BASE_URL=url + path)
    r, _ = assistant.answer("Sou a Ana Lopes, CPF 123.456.789-00. Vocês aceitam Pix?", 1)
    assert (r.resposta, r.fontes, r.tokens, r.modelo) == ("Sim, aceitamos Pix.", [SOURCE], 100, f"{modo}:modelo-x")
    sent = json.dumps(received[0][1], ensure_ascii=False)
    assert "Ana" not in sent and "123.456" not in sent


def test_ollama_answers_without_prior_reasoning(server, configure):
    url, received = server
    configure(LLM_MODO="ollama", LLM_MODEL="modelo-x", LLM_BASE_URL=url)
    assistant.answer("Vocês aceitam Pix?", 1)
    body = received[0][1]
    assert body["think"] is False and body["options"]["temperature"] == 0 and "properties" in body["format"]


def test_openai_key_is_not_sent_to_another_address(server, configure):
    url, received = server
    configure(LLM_MODO="openai", LLM_MODEL="modelo-x", LLM_BASE_URL=url + "/v1", OPENAI_API_KEY="chave-secreta")
    assistant.answer("Vocês aceitam Pix?", 1)
    assert "chave-secreta" not in received[0][2]


@pytest.mark.parametrize("modo", ["ollama", "openai"])
def test_model_that_ignores_the_format_goes_to_the_team(server, configure, modo):
    url, _ = server
    configure(LLM_MODO=modo, LLM_MODEL="sem-formato", LLM_BASE_URL=url + ("/v1" if modo == "openai" else ""))
    r, _ = assistant.answer("Vocês aceitam Pix?", 1)
    assert r.precisa_humano and not r.fontes


def test_any_provider_failure_becomes_the_same_error(server, configure):
    configure(LLM_MODO="ollama", LLM_MODEL="quebrado", LLM_BASE_URL=server[0])
    with pytest.raises(models.ModelUnavailable):
        assistant.answer("Vocês aceitam Pix?", 1)


@pytest.mark.parametrize("modo", ["ollama", "openai"])
def test_changing_embeddings_reindexes_and_requires_calibration(server, configure, modo):
    url, received = server
    configure(EMBEDDINGS_MODO=modo, EMBEDDINGS_MODEL="emb-x", EMBEDDINGS_BASE_URL=url + ("/v1" if modo == "openai" else ""))
    searcher = search.get_searcher()
    assert searcher.matriz.shape == (len(searcher.donos), 2)  # passages and example questions
    assert searcher.matriz[0] == pytest.approx([0.6, 0.8])
    assert searcher.search_for("Vocês aceitam Pix?")[0].id == SOURCE
    assert "devolver" in json.dumps(received[0][1], ensure_ascii=False)
    with pytest.raises(RuntimeError, match="calibrate"):
        search.load_min_score(get_settings().embeddings_id)


def test_min_score_separates_right_from_wrong():
    class FakeModule:
        def search_for(self, mensagem, k):
            return [search.Passage("a", "", "", float(mensagem))]

    cases = [{"mensagem": "0.9", "fonte": "a"}, {"mensagem": "0.7", "fonte": "a"},
             {"mensagem": "0.5", "fonte": "b"}, {"mensagem": "0.3"}]
    assert choose_score(FakeModule(), cases) == 0.6


@pytest.mark.parametrize("variables", [
    {"llm_modo": "ollama"}, {"llm_modo": "openai", "llm_model": "x"}, {"embeddings_modo": "ollama"}])
def test_incomplete_settings_are_rejected(variables):
    with pytest.raises(ValueError, match="Set"):
        Settings(**variables)


def test_provider_without_package_explains_what_is_missing(configure):
    configure(LLM_MODO="anthropic", LLM_MODEL="x", LLM_API_KEY="y")
    with pytest.raises(RuntimeError, match="Install the package"):
        models.get_llm()
