"""The assistant answers in the language of the message. Portuguese and English must say the same thing."""

import inspect
import json
import re

import pytest

from store_ai import assistant
from store_ai.config import ROOT
from store_ai.database import connect, prepare
from store_ai.evaluate import read
from store_ai.languages import PACKS, choose, detect
from store_ai.masking import mask
from store_ai.ontology import get_ontology
from store_ai.search import Passage, load_passages

EVENT = "chat-" + "e" * 32


@pytest.mark.parametrize(("text", "language"), [
    ("Quantos dias tenho para devolver?", "pt"), ("How many days do I have to return it?", "en"),
    ("cade meu pedido 126978", "pt"), ("wheres my order 126978", "en"), ("onde ta minha encomenda", "pt"),
    ("Obrigado!", "pt"), ("Thanks!", "en"), ("Oi", "pt"), ("Hi", "en"), ("refund?", "en"), ("reembolso?", "pt"),
    # Borrowed words do not change the language of the sentence.
    ("O tracking do meu pedido não funciona", "pt"), ("Fiz o checkout na Black Friday e o status não muda", "pt"),
    ("Can I pay with boleto or Pix?", "en"), ("My order to São Paulo is late", "en"),
    # Mixed: the language with more words wins.
    ("Hello, onde está o meu pedido?", "pt"), ("Olá, where is my order?", "en"),
    # Without a hint, whoever calls decides.
    ("126978", None), ("126978?", None), ("Pix?", None), ("ok", None), ("maria@example.com", None), ("[NOME_1]", None), ("", None)])
def test_language_of_the_message(text, language):
    assert detect(text) == language


def test_short_message_follows_the_conversation():
    assert choose("126978?", "en") == "en" and choose("126978?", "pt") == "pt" and choose("126978?") == "en"
    assert choose("Onde está o pedido 126978?", "en") == "pt"


@pytest.mark.parametrize("language", PACKS)
def test_every_evaluation_question_is_recognized(language):
    questions = [c["message"] for name in ("questions.jsonl", "search_questions.jsonl", "ontology_questions.jsonl")
                 for c in read(name, language)] + [c[language] for c in read("language_questions.jsonl")]
    assert not [q for q in questions if choose(q, language) != language]


def test_both_languages_have_the_same_parts():
    names = [{n for n, v in vars(pack).items() if not n.startswith("_") and (n.isupper() or inspect.isfunction(v))}
             for pack in PACKS.values()]
    assert names[0] == names[1]


def _quantities(text: str) -> list[int]:
    return sorted(int(n) for n in re.findall(r"\d+", text))


def test_documents_have_the_same_deadlines_and_amounts():
    portuguese, english = ({t.key: t for t in load_passages(language)} for language in ("pt", "en"))
    assert portuguese.keys() == english.keys() and len(portuguese) > 20
    for key, passage in portuguese.items():
        assert _quantities(passage.text) == _quantities(english[key].text), key


def test_ontology_says_the_same_in_both_languages():
    portuguese, english = get_ontology("pt"), get_ontology("en")
    assert portuguese.rules.keys() == english.rules.keys()
    for key, rules in portuguese.rules.items():
        for a, b in zip(rules, english.rules[key], strict=True):
            assert _quantities(a.name) == _quantities(b.name) and a.status == b.status and len(a.countries) == len(b.countries)
    assert english.question_countries("When does it arrive in Lisbon?", "BR") == {"Portugal"}
    cancel = Passage("products-and-loyalty#cancel-order", "t", "x", same_as="produtos-e-fidelidade#cancelar-pedido")
    assert "it is not possible to cancel the order" in english.fill_in(cancel, set(), "in_transit").text


def _add_orders(con) -> None:
    con.executemany("INSERT INTO orders (order_id, customer_id, date, category, amount, status, expected_delivery)"
                    " VALUES (?, 1, '2026-11-20', 'Footwear', 10, ?, '2026-12-02')", [(999998, "delivered"), (999999, "in_transit")])


def test_answers_in_english(customer):
    body = customer.post("/support", json={"event_id": "1", "message": "Do you accept Pix?"}).json()
    assert body["language"] == "en" and body["sources"] == ["payments#payment-methods"] and "In Brazil we accept" in body["answer"]
    body = customer.post("/support", json={"event_id": "2", "message": "Pix?", "language": "en"}).json()
    assert body["language"] == "en"
    assert customer.post("/support", json={"event_id": "3", "message": "Oi", "language": "fr"}).status_code == 422


def test_order_in_english(customer, monkeypatch):
    from store_ai.config import get_settings

    received = []
    with connect(get_settings().database_path) as con:
        _add_orders(con)
    monkeypatch.setattr(assistant, "ask", lambda m, e: (received.append(m), (None, None))[1])
    assistant.answer("Where is order 999999?", 1)
    system, message = (m.content for m in received[0])
    assert system.startswith("You are the support assistant") and "<message>Where is" in message
    assert "20 Nov 2026" in message and "2 Dec 2026" in message and "in transit" in message and "Footwear" in message
    assert not re.search(r"[ãçé]|2026-|/12/", message)
    assert assistant.answer("Where is order 999999?", None)[0].answer == PACKS["en"].ASK_LOGIN
    received.clear()
    r, _ = assistant.answer("It shows as delivered but order 999998 never arrived.", 1)
    assert r.answer == PACKS["en"].ORDER_PROBLEM and not received
    r, _ = assistant.answer("I didn't receive the invoice for order 999998.", 1)
    assert r.answer != PACKS["en"].ORDER_PROBLEM and received


@pytest.mark.parametrize(("answer", "suspicious"), [
    ("Returns are free for you.", True), ("You won a discount coupon!", True), ("Feel free to contact our team.", False),
    ("You have 30 days, until 2 Dec 2026.", False), ("Pay at https://scam.example", True)])
def test_promises_in_english(answer, suspicious):
    passages = [Passage("a#b", "t", "Returns within 30 days, until 2 Dec 2026.")]
    assert assistant.suspicious_content(answer, passages, "v2", "en") is suspicious
    assert assistant.invented_numbers("It takes 1,299 days", passages, "", "en") == {1299}


@pytest.mark.parametrize("language", PACKS)
def test_rules_do_not_leak_in_either_language(language):
    rule = next(x for x in assistant.load_prompt("v2", language).splitlines() if x.startswith("- "))
    assert all(assistant.suspicious_content(rule, [], "v2", other) for other in PACKS)


@pytest.mark.parametrize(("text", "hidden"), [
    ("Hi, I'm Anna Baker and my order is late", ["Anna", "Baker"]), ("my name is john parker", ["john", "parker"]),
    ("I live at 221B Baker Street, flat 3", ["221B Baker"]), ("born on 5 August 1990", ["5 August 1990"]),
    ("My CPF is 123.456.789-00, phone (11) 90000-1234", ["123.456", "90000"])])
def test_masks_personal_data_in_english(text, hidden):
    masked, _ = mask(text)
    assert not [x for x in hidden if x in masked]


@pytest.mark.parametrize("text", [
    "I'm waiting for my order", "I bought 2 shirts and 1 is on the way", "Can I pay with MB Way or Multibanco?"])
def test_keeps_common_sentences_in_english(text):
    assert mask(text)[0] == text


def test_ticket_and_notice_keep_the_customers_language(customer, team):
    from store_ai import orders
    from store_ai.config import get_settings

    db = get_settings().database_path
    chat = {"X-Chat": "1"}
    r = customer.post("/chat/message", headers=chat, json={"event_id": EVENT, "message": "Do you sell refrigerators?"}).json()
    assert r["answer"] == PACKS["en"].FORWARDED and r["language"] == "en"
    assert customer.get("/tickets", headers=team).json()["tickets"][0]["language"] == "en"
    with connect(db) as con:
        _add_orders(con)
    orders.track(db, 1, {"order_id": 999998, "status": "in_transit"}, "en")
    orders.track(db, 1, {"order_id": 999999, "status": "awaiting_shipment"}, "pt")
    notices = {o["order_id"]: o["notice"] for o in orders.changes(db, 1)}
    assert notices[999998].startswith("Order 999998 has been delivered.") and notices[999999].startswith("O pedido 999999 agora")


def test_database_from_before_english_gets_the_language(tmp_path):
    db = tmp_path / "store.db"
    with connect(db) as con:
        con.execute("CREATE TABLE tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, customer_id INTEGER, reason TEXT,"
                    " created_at TEXT, status TEXT, masked_message TEXT, team_answer TEXT, resolved_at TEXT, answer_edited_at TEXT)")
        con.execute("INSERT INTO tickets (event_id, status) VALUES ('a', 'open')")
    prepare(db)
    prepare(db)
    with connect(db) as con:
        assert con.execute("SELECT language FROM tickets").fetchone()[0] == "pt"


def test_chat_page_has_every_text_in_both_languages():
    page = (ROOT / "store_ai" / "chat.html").read_text(encoding="utf-8")
    portuguese, english = re.search(r"\n  pt: \{(.*?)\n  \},\n  en: \{(.*?)\n  \},\n", page, re.S).groups()
    keys = [set(re.findall(r"(?:^|[,{]) *(\w+): (?=\"|n =>|\{)", part, re.M)) for part in (portuguese, english)]
    assert keys[0] == keys[1] and len(keys[0]) > 40
    used = set(re.findall(r"\b(?:t|texts)\.(\w+)", page)) | set(re.findall(r'data-text="(\w+)"', page))
    assert used - {"orderChanged"} <= keys[0]
    # Every message the chat can receive from the API has a Portuguese version.
    translated = set(json.loads("[" + ",".join(re.findall(r'("[^"]+"): "', portuguese)) + "]"))
    source = "".join((ROOT / "store_ai" / f"{name}.py").read_text(encoding="utf-8") for name in ("chat", "support", "access_log"))
    details = set(re.findall(r'HTTPException\(4\d\d, "([^"]+)"', source))
    only_team = {"This ticket is already resolved.", "This ticket is open. Answer it instead of editing."}
    assert details - only_team <= translated
