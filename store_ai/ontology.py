"""Reads the ontology and tells whether each passage's rule applies to the country and order status.

Only used with ONTOLOGY=on in the .env.
"""

import re
from dataclasses import dataclass, replace
from functools import lru_cache

from rdflib import RDFS, Graph, Namespace, URIRef
from rdflib.namespace import SKOS

from .search import Passage
from .config import ROOT
from .languages import PACKS

FILE = ROOT / "ontologia" / "loja-aurora.ttl"
STORE = Namespace("https://example.org/loja-aurora#")


@dataclass(frozen=True)
class Rule:
    name: str
    action: str
    countries: frozenset[str]
    status: frozenset[str]


class Ontology:
    def __init__(self, graph: Graph, language: str) -> None:
        self.pack = PACKS[language]

        def name(item: URIRef) -> str:
            return next(str(label) for label in graph.objects(item, RDFS.label) if label.language == language)

        self.rules: dict[str, list[Rule]] = {}
        for rule, passage in sorted(graph.subject_objects(STORE.hasSource)):
            passage_id = str(graph.value(passage, STORE.passageId))
            action = graph.value(rule, STORE.governs)
            self.rules.setdefault(passage_id, []).append(Rule(
                name(rule), name(action)[0].lower() + name(action)[1:],
                frozenset(map(name, graph.objects(rule, STORE.appliesTo))),
                frozenset(str(graph.value(s, STORE.code)) for s in graph.objects(rule, STORE.requiresStatus))))
        self.status_names = {str(code): name(status) for status, code in graph.subject_objects(STORE.code)}
        self.places = {form.lower(): name(country) for country in set(graph.objects(None, STORE.appliesTo))
                        for form in (name(country), *map(str, graph.objects(country, SKOS.altLabel)))}
        self.payments = {country: sorted(name(f) for f, p in graph.subject_objects(STORE.acceptedIn) if name(p) == country)
                           for country in self.pack.COUNTRIES.values()}

    def question_countries(self, message: str, customer_country: str | None) -> set[str]:
        """The place mentioned in the message outweighs the country on file."""
        mentioned_places, rest = set(), message
        for place in sorted(self.places, key=len, reverse=True):  # "Porto Alegre" before "Porto"
            # Upper case required: "porto" and "faro" are also common words.
            pattern = rf"\b{re.escape(place)}\b"
            matches = [m for m in re.finditer(pattern, rest, re.I) if m.group()[0].isupper() or place in ("brasil", "brazil", "portugal")]
            if matches:
                mentioned_places.add(self.places[place])
                rest = re.sub(pattern, " ", rest, flags=re.I)
        return mentioned_places or ({self.pack.COUNTRIES[customer_country]} if customer_country in self.pack.COUNTRIES else set())

    def applies(self, passage: Passage, countries: set[str]) -> bool:
        rules = self.rules.get(passage.key)
        return not countries or not rules or any(r.countries & countries for r in rules)

    def fill_in(self, passage: Passage, countries: set[str], status: str | None) -> Passage:
        """Adds to the passage what the ontology concludes for this customer and this order."""
        rules, scores = self.rules.get(passage.key, []), []
        if len(countries) == 1:
            country = next(iter(countries))
            if any(country not in r.countries for r in rules):
                scores += [self.pack.rule_note(r.name) for r in rules if country in r.countries]
            if passage.key == "pagamentos#formas-de-pagamento":
                scores.append(self.pack.payments_note(country, self.payments[country]))
        for r in rules:
            if status and r.status:
                scores.append(self.pack.status_note(self.status_names[status], status in r.status, r.action))
        return replace(passage, text=" ".join([passage.text, *scores])) if scores else passage


@lru_cache
def get_ontology(language: str) -> Ontology:
    return Ontology(Graph().parse(FILE), language)
