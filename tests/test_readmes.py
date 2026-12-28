"""Each README has the full text in English and then in Portuguese. A change in only one of them must not go unnoticed."""

import re

import pytest

from store_ai.config import ROOT


def outline(text: str) -> list[str]:
    """The headings, list items, table rows and code blocks, without their text."""
    return re.findall(r"^(#+ |\d+\. |- |\||```)", text, re.M)


def numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


def anchors(text: str) -> set[str]:
    """The names GitHub gives to the headings, to link to them."""
    return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in re.findall(r"^#+ (.+)$", text, re.M)}


@pytest.mark.parametrize("folder", ["", "delivery", "fine-tuning", "odoo", "ontology"])
def test_both_languages_match(folder):
    text = (ROOT / folder / "README.md").read_text(encoding="utf-8")
    english, portuguese = text.split("\n---\n")
    assert outline(english) == outline(portuguese)
    # A date has the name of the month in English and its number in Portuguese.
    assert numbers(english) == numbers(portuguese.replace("23/12/2026", "23 2026"))
    for path, anchor in re.findall(r"\]\((?!https?:)([^)#]*)#?([^)]*)\)", text):
        file = ROOT / folder / path if path else ROOT / folder / "README.md"
        assert file.exists(), path
        assert not anchor or anchor in anchors(file.read_text(encoding="utf-8")), anchor
