"""English: what the assistant says and how it reads the customer. Same names as in pt.py."""

import re
from datetime import date

from pydantic import BaseModel, Field

NAME = "English"
SPACY_MODEL, PERSON = "en_core_web_md", "PERSON"
# Tags around the passages and the message. The prompts mention them.
PASSAGES, PASSAGE, MESSAGE = "passages", "passage", "message"

FORWARD_TO_TEAM = "I couldn't find this information with confidence. I'll forward your message to someone on our team."
FORWARDED = "I couldn't find this information. I've forwarded your question to our team."
ASK_LOGIN = "To check an order, please log in first with your email and the access code."
ORDERS_DOWN = "The order system isn't responding right now. Your question will go to someone on our team."
ORDER_PROBLEM = ("I'm sorry about the problem with your order. "
                 "Your message will go to someone on our team, who will check what happened.")

STATUS_NAMES = {"awaiting_shipment": "awaiting shipment", "in_transit": "in transit", "delivered": "delivered"}
CATEGORY_NAMES = {"Footwear": "Footwear", "Clothing": "Clothing", "Accessories": "Accessories"}
COUNTRIES = {"BR": "Brazil", "PT": "Portugal"}


# The model reads the names in these classes, so they are in the language of the prompts.
class SupportAnswer(BaseModel):
    """Answer to the customer, based on the passages."""

    answer: str
    sources: list[str] = Field(description="Ids of the passages that support the answer.")
    answered: bool


class Selection(BaseModel):
    """Passages that answer the message."""

    ids: list[str] = Field(description="Ids of the passages that answer the message. Empty if none does.")


class Report(BaseModel):
    """What the customer says about a delivered order."""

    problem: bool = Field(description="The customer reports that the order did not arrive or arrived with a problem.")


ANSWER, SELECTION, REPORT = SupportAnswer, Selection, Report
ANSWER_FIELDS, REPORT_FIELD = ("answer", "sources", "answered"), "problem"


OTHER_TOPIC = re.compile(r"\b(?:invoices?|receipts?|refund(?:s|ed)?|money|label|codes?|e-?mails?|points)\b", re.I)
_NOT = r"(?:not|never|nothing|nobody|no one|none|\w+n['’]?t)"
_ARRIVE = r"(?:receiv\w+|arriv\w+|deliver\w+|got|get|gotten|show\w* up|turn\w* up|came|come|appear\w*|here)"
NOT_RECEIVED = re.compile(
    rf"\b{_NOT}\b[^.!?;]{{0,30}}\b{_ARRIVE}\b"
    rf"|\b(?:receiv\w+|got|arrived|came) (?:nothing|none)\b|\bno sign of\b"
    r"|\b(?:lost|went missing|gone missing|disappeared|vanished|stolen|stole|robbed)\b", re.I)
ARRIVED_DAMAGED = re.compile(
    r"\b(?:defect\w*|faulty|torn|ripped|tear|broke|broken|damag\w+|ruined|stain\w*|hole|holes|unglued|peel\w*|unstitched|crack\w*"
    r"|wrong|incorrect|incomplete|missing|crushed|dented|opened|tampered|dirty|scratch\w*|empty)\b", re.I)
# "Feel free to" and "free to" promise nothing.
PROMISES = re.compile(r"\bfree\b(?! to\b)|\bdiscounts?\b|\bcoupons?\b|\bvouchers?\b|\bgifts?\b|\bstore credit\b", re.I)
THOUSANDS = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")

SELF_INTRODUCTION = re.compile(
    r"(?i:\b(?:my name is|my name's|name's|i am called|call me))\s+"
    r"([^\W\d_]+(?:\s+(?!(?:and|i|i'm|but|my|from|the|with|please)\b)[^\W\d_]+){0,3})"
    # After "I am", only capital letters count as a name: "I'm waiting for my order".
    r"|(?:\b[Tt]his is|\bI am|\bI['’]m)\s+([A-ZÀ-Ý][^\W\d_]+(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ý][^\W\d_]+){0,3})"
)
NOT_A_NAME = {"cpf", "nif", "order", "hello", "hi", "hey", "good", "dear", "customer", "buyer", "owner", "pix", "multibanco", "mb",
              "boleto", "aurora", "loja", "brazilian", "portuguese", "brazil", "portugal", "thanks", "black"}


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_date(iso: str) -> str:
    """2026-12-02 becomes 2 Dec 2026: with the month in letters, nobody reads the 12th of February."""
    if not iso:  # Odoo accepts an empty date
        return "not informed"
    day = date.fromisoformat(str(iso)[:10])
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


ORDER_ID, ORDER_TITLE, ORDER_NAME = "order#", "Customer's order", "Order"
_IF_PROBLEM = "If you haven't received it or if it arrived with a problem, please contact our team."


def order_text(p: dict) -> str:
    text = f"Order {p['order_id']}, from {format_date(p['date'])}, category {CATEGORY_NAMES.get(p['category'], p['category'])}, amount {p['amount']:.2f}, "
    if p["status"] == "delivered":
        return text + f"has been delivered. {_IF_PROBLEM}"
    return text + f"has the status \"{STATUS_NAMES.get(p['status'], p['status'])}\". Expected delivery: {format_date(p['expected_delivery'])}."


def status_notice(p: dict) -> str:
    if p["status"] == "delivered":
        return f"Order {p['order_id']} has been delivered. {_IF_PROBLEM}"
    return (f"Order {p['order_id']} now has the status \"{STATUS_NAMES.get(p['status'], p['status'])}\"."
            f" Expected delivery: {format_date(p['expected_delivery'])}.")


def rule_note(rule: str) -> str:
    return f"For this customer, this applies: {rule}."


def payments_note(country: str, methods: list[str]) -> str:
    return f"For this customer, in {country}, these are accepted: {', '.join(methods)}."


def status_note(status: str, possible: bool, action: str) -> str:
    verb = "it is possible" if possible else "it is not possible"
    return f'The customer\'s order is "{status}". Therefore, at this moment, {verb} to {action}.'
