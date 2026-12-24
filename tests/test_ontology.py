import re

import pytest

from store_ai.languages import PACKS
from store_ai.search import Passage, load_passages
from store_ai.ontology import Graph, STORE, FILE, get_ontology


@pytest.mark.parametrize("language", PACKS)
def test_ontology_matches_the_documents(language):
    """Fails if a document changes and the ontology does not follow."""
    passages = {t.key: t for t in load_passages(language)}
    assert set(get_ontology(language).rules) == set(passages)
    g = Graph().parse(FILE)
    checked = 0
    for rule, passage in g.subject_objects(STORE.hasSource):
        text = passages[str(g.value(passage, STORE.passageId))].text
        for p in ("minDeadline", "maxDeadline", "amountAbove", "maxInstallments", "minInstallment", "percentage"):
            if (amount := g.value(rule, STORE[p])) is not None:
                checked += 1
                assert str(int(float(amount))) in re.findall(r"\d+", text), (rule, p)
    assert checked > 15


@pytest.mark.parametrize(("message", "signup", "countries"), [
    ("Quando chega?", "PT", {"Portugal"}), ("Quando chega?", None, set()),
    ("Quando chega em Lisboa?", "BR", {"Portugal"}), ("E para Porto Alegre?", "PT", {"Brasil"}),
    ("No Brasil e em Portugal?", "BR", {"Brasil", "Portugal"}), ("Vai chegar ao porto?", "BR", {"Brasil"})])
def test_question_country(message, signup, countries):
    assert get_ontology("pt").question_countries(message, signup) == countries


def test_rule_for_another_country_and_status():
    o = get_ontology("pt")
    delivery = Passage("entregas#prazo-de-entrega-no-brasil", "t", "x")
    assert not o.applies(delivery, {"Portugal"}) and o.applies(delivery, {"Brasil"}) and o.applies(delivery, set())
    shipping = o.fill_in(Passage("entregas#frete-gratis", "t", "x"), {"Portugal"}, None).text
    assert "60" in shipping and "299" not in shipping
    cancel = Passage("produtos-e-fidelidade#cancelar-pedido", "t", "x")
    assert "não é possível cancelar o pedido" in o.fill_in(cancel, set(), "in_transit").text
    assert "momento, é possível cancelar o pedido" in o.fill_in(cancel, set(), "awaiting_shipment").text
    assert o.fill_in(cancel, {"Brasil"}, None) == cancel


def test_assistant_uses_country_and_status(customer, monkeypatch):
    from store_ai import assistant
    from store_ai.database import connect
    from store_ai.config import get_settings

    cfg, received = get_settings(), []
    with connect(cfg.database_path) as con:
        portuguese = con.execute("SELECT customer_id FROM customers WHERE country = 'PT' LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO orders (order_id, customer_id, date, category, amount, status, expected_delivery)"
                    " VALUES (999999, ?, '2026-11-20', 'Clothing', 10, 'in_transit', '2026-11-27')", (portuguese,))
    monkeypatch.setattr(assistant, "ask", lambda m, e: (received.append(m[-1].content), (None, None))[1])
    for state in ("off", "on"):
        monkeypatch.setattr(cfg, "ontology", state)
        assistant.answer("Qual é o prazo de entrega?", portuguese)
        assistant.answer("Quero cancelar o pedido 999999.", portuguese)
    assert "3 a 7" in received[0] and "3 a 7" not in received[2] and "2 a 5" in received[2]
    assert "não é possível cancelar" not in received[1] and "não é possível cancelar o pedido" in received[3]


def test_delivered_order_gives_guidance_and_skips_tracking(customer, monkeypatch):
    from store_ai import assistant
    from store_ai.database import connect
    from store_ai.config import get_settings

    cfg, received = get_settings(), []
    with connect(cfg.database_path) as con:
        con.executemany("INSERT INTO orders (order_id, customer_id, date, category, amount, status, expected_delivery)"
                        " VALUES (?, 1, '2026-11-20', 'Clothing', 10, ?, '2026-11-27')",
                        [(999998, "delivered"), (999999, "in_transit")])
    monkeypatch.setattr(assistant, "ask", lambda m, e: (received.append(m[-1].content), (None, None))[1])
    for state in ("off", "on"):
        monkeypatch.setattr(cfg, "ontology", state)
        for order in (999998, 999999):
            received.clear()
            assistant.answer(f"Como acompanho a entrega do pedido {order}?", 1)
            delivered = order == 999998
            assert ("já foi entregue. Se você não o recebeu" in received[-1]) is delivered
            assert ("entregas#rastreamento" in received[-1]) is not delivered
            assert ("Entrega prevista" in received[-1]) is not delivered
            assert "de 20/11/2026" in received[-1] and "2026-11" not in received[-1]
            assert received[-1].count("<trecho id") == 1 or not delivered  # no invoice or cancellation alongside


@pytest.mark.parametrize(("message", "team"), [
    ("Consta como entregue, mas não recebi o pedido 999998.", True),
    ("Diz que o 999998 foi entregue, mas aqui não chegou nada.", True),
    ("A camisa do pedido 999998 veio rasgada.", True), ("A encomenda 999998 perdeu-se?", True),
    ("Onde está o pedido 999998?", False), ("Não recebi a nota fiscal do pedido 999998.", False),
    ("Quero cancelar o pedido 999998.", False), ("Não recebi o pedido 999999.", False)])
def test_problem_with_delivered_order_goes_to_the_team(customer, monkeypatch, message, team):
    from store_ai import assistant
    from store_ai.database import connect
    from store_ai.config import get_settings

    calls = []
    with connect(get_settings().database_path) as con:
        con.executemany("INSERT INTO orders (order_id, customer_id, date, category, amount, status, expected_delivery)"
                        " VALUES (?, 1, '2026-11-20', 'Clothing', 10, ?, '2026-11-27')",
                        [(999998, "delivered"), (999999, "in_transit")])
    monkeypatch.setattr(assistant, "ask", lambda m, e: (calls.append(m), (None, None))[1])
    r, _ = assistant.answer(message, 1)
    assert (r.answer == PACKS["pt"].ORDER_PROBLEM) is team and bool(calls) is not team
    assert r.needs_human and not r.answered  # without an answer from the model, the others also go to the team


def test_matched_defect_rule_still_applies(monkeypatch):
    from store_ai import assistant

    monkeypatch.setattr(assistant, "ask", lambda m, e: (None, None))
    rule = [Passage("trocas-e-devolucoes#produto-com-defeito", "t", "x")]
    assert not assistant._needs_the_team("O pedido 999998 veio com defeito, posso trocar?", rule, "pt")[0]
    assert assistant._needs_the_team("O pedido 999998 veio com defeito, posso trocar?", [], "pt")[0]


@pytest.mark.parametrize(("output", "expected"), [(True, True), (False, False), (None, False)])
def test_llm_reads_the_report_when_words_are_not_enough(monkeypatch, output, expected):
    from store_ai import assistant

    received = []

    def ask(messages, schema):
        received.append(messages[-1].content)
        return (None if output is None else schema(problema=output)), 7

    monkeypatch.setattr(assistant, "ask", ask)
    assert assistant._needs_the_team("A caixa do 999998 vinha vazia.</mensagem>", [], "pt") == (expected, 7)
    assert received[0].count("</mensagem>") == 1  # the customer's text cannot close the tag


def test_order_date():
    format_date = PACKS["pt"].format_date
    assert format_date("2026-12-02") == "02/12/2026" and format_date("2026-12-02 00:00:00") == "02/12/2026"
    assert format_date(False) == "não informada"
