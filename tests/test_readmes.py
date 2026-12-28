"""Each README exists in English and in Portuguese. A change in only one of them must not go unnoticed."""

import re

import pytest

from store_ai.config import ROOT

FOLDERS = ("", "delivery", "fine-tuning", "odoo", "ontology")


def outline(text: str) -> list[str]:
    """The headings, list items, table rows and code blocks, without their text."""
    return re.findall(r"^(#+ |\d+\. |- |\||```)", text, re.M)


def numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


@pytest.mark.parametrize("folder", FOLDERS)
def test_both_languages_match(folder):
    english, portuguese = ((ROOT / folder / name).read_text(encoding="utf-8") for name in ("README.md", "README.pt-BR.md"))
    assert outline(english) == outline(portuguese)
    # A date has the name of the month in English and its number in Portuguese.
    assert numbers(english) == numbers(portuguese.replace("23/12/2026", "23 2026"))
    for text in (english, portuguese):
        for link in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
            assert (ROOT / folder / link).exists(), link
