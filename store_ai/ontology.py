"""Reads the ontology and tells whether each passage's rule applies to the country and order status.

Only used with ONTOLOGIA=ligada in the .env.
"""

import re
from dataclasses import dataclass, replace
from functools import lru_cache

from rdflib import RDFS, Graph, Namespace, URIRef
from rdflib.namespace import SKOS

from .search import Passage
from .config import ROOT

FILE = ROOT / "ontologia" / "loja-aurora.ttl"
STORE = Namespace("https://example.org/loja-aurora#")
COUNTRIES = {"BR": "Brasil", "PT": "Portugal"}


@dataclass(frozen=True)
class Rule:
    name: str
    action: str
    countries: frozenset[str]
    status: frozenset[str]


class Ontology:
    def __init__(self, graph: Graph) -> None:
        def name(item: URIRef) -> str:
            return str(graph.value(item, RDFS.label))

        self.rules: dict[str, list[Rule]] = {}
        for rule, passage in sorted(graph.subject_objects(STORE.temFonte)):
            passage_id = str(graph.value(passage, STORE.idDoTrecho))
            action = graph.value(rule, STORE.regula)
            self.rules.setdefault(passage_id, []).append(Rule(
                name(rule), name(action)[0].lower() + name(action)[1:],
                frozenset(map(name, graph.objects(rule, STORE.valePara))),
                frozenset(map(name, graph.objects(rule, STORE.exigeStatus)))))
        self.lugares = {form.lower(): name(country) for country in set(graph.objects(None, STORE.valePara))
                        for form in (name(country), *map(str, graph.objects(country, SKOS.altLabel)))}
        self.pagamentos = {country: sorted(name(f) for f, p in graph.subject_objects(STORE.aceitaEm) if name(p) == country)
                           for country in COUNTRIES.values()}

    def question_countries(self, mensagem: str, customer_country: str | None) -> set[str]:
        """The place mentioned in the message outweighs the country on file."""
        mentioned_places, rest = set(), mensagem
        for place in sorted(self.lugares, key=len, reverse=True):  # "Porto Alegre" before "Porto"
            # Upper case required: "porto" and "faro" are also common words.
            pattern = rf"\b{re.escape(place)}\b"
            matches = [m for m in re.finditer(pattern, rest, re.I) if m.group()[0].isupper() or place in ("brasil", "portugal")]
            if matches:
                mentioned_places.add(self.lugares[place])
                rest = re.sub(pattern, " ", rest, flags=re.I)
        return mentioned_places or ({COUNTRIES[customer_country]} if customer_country in COUNTRIES else set())

    def applies(self, passage: Passage, countries: set[str]) -> bool:
        rules = self.rules.get(passage.id)
        return not countries or not rules or any(r.countries & countries for r in rules)

    def fill_in(self, passage: Passage, countries: set[str], status: str | None) -> Passage:
        """Adds to the passage what the ontology concludes for this customer and this order."""
        rules, scores = self.rules.get(passage.id, []), []
        if len(countries) == 1:
            country = next(iter(countries))
            if any(country not in r.countries for r in rules):
                scores += [f"Para este cliente vale: {r.name}." for r in rules if country in r.countries]
            if passage.id == "pagamentos#formas-de-pagamento":
                scores.append(f"Para este cliente, em {country}, valem: {', '.join(self.pagamentos[country])}.")
        for r in rules:
            if status and r.status:
                possible = "é possível" if status in r.status else "não é possível"
                scores.append(f'O pedido do cliente está "{status}". Por isso, neste momento, {possible} {r.action}.')
        return replace(passage, texto=" ".join([passage.texto, *scores])) if scores else passage


@lru_cache
def get_ontology() -> Ontology:
    return Ontology(Graph().parse(FILE))
