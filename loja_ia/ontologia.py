"""Lê a ontologia e diz o que ela sabe sobre cada trecho: outras formas de dizer, países e status.

Só é usada com ONTOLOGIA=ligada no .env.
"""

import re
from dataclasses import dataclass, replace
from functools import lru_cache

from rdflib import RDFS, Graph, Namespace, URIRef
from rdflib.namespace import SKOS

from .busca import Trecho
from .config import RAIZ

ARQUIVO = RAIZ / "ontologia" / "loja-aurora.ttl"
LOJA = Namespace("https://example.org/loja-aurora#")
PAISES = {"BR": "Brasil", "PT": "Portugal"}


@dataclass(frozen=True)
class Regra:
    nome: str
    paises: frozenset[str]
    status: frozenset[str]


class Ontologia:
    def __init__(self, grafo: Graph) -> None:
        def nome(item: URIRef) -> str:
            return str(grafo.value(item, RDFS.label))

        self.regras: dict[str, list[Regra]] = {}
        self.sinonimos: dict[str, list[str]] = {}
        for regra, trecho in sorted(grafo.subject_objects(LOJA.temFonte)):
            id_trecho = str(grafo.value(trecho, LOJA.idDoTrecho))
            self.regras.setdefault(id_trecho, []).append(Regra(
                nome(regra), frozenset(map(nome, grafo.objects(regra, LOJA.valePara))),
                frozenset(map(nome, grafo.objects(regra, LOJA.exigeStatus)))))
            acao = grafo.value(regra, LOJA.regula)
            formas = [nome(acao), *sorted(map(str, grafo.objects(acao, SKOS.altLabel)))]
            self.sinonimos[id_trecho] = list(dict.fromkeys(self.sinonimos.get(id_trecho, []) + formas))
        self.lugares = {forma.lower(): nome(pais) for pais in set(grafo.objects(None, LOJA.valePara))
                        for forma in (nome(pais), *map(str, grafo.objects(pais, SKOS.altLabel)))}
        self.pagamentos = {pais: sorted(nome(f) for f, p in grafo.subject_objects(LOJA.aceitaEm) if nome(p) == pais)
                           for pais in PAISES.values()}

    def paises_da_pergunta(self, mensagem: str, pais_do_cliente: str | None) -> set[str]:
        """O lugar citado na mensagem vale mais que o país do cadastro."""
        citados, resto = set(), mensagem
        for lugar in sorted(self.lugares, key=len, reverse=True):  # "Porto Alegre" antes de "Porto"
            # Maiúscula obrigatória: "porto" e "faro" também são palavras comuns.
            padrao = rf"\b{re.escape(lugar)}\b"
            achados = [m for m in re.finditer(padrao, resto, re.I) if m.group()[0].isupper() or lugar in ("brasil", "portugal")]
            if achados:
                citados.add(self.lugares[lugar])
                resto = re.sub(padrao, " ", resto, flags=re.I)
        return citados or ({PAISES[pais_do_cliente]} if pais_do_cliente in PAISES else set())

    def vale(self, trecho: Trecho, paises: set[str]) -> bool:
        regras = self.regras.get(trecho.id)
        return not paises or not regras or any(r.paises & paises for r in regras)

    def completar(self, trecho: Trecho, paises: set[str], status: str | None) -> Trecho:
        """Acrescenta ao trecho o que a ontologia conclui para este cliente e este pedido."""
        regras, notas = self.regras.get(trecho.id, []), []
        if len(paises) == 1:
            pais = next(iter(paises))
            if any(pais not in r.paises for r in regras):
                notas += [f"Para este cliente vale: {r.nome}." for r in regras if pais in r.paises]
            if trecho.id == "pagamentos#formas-de-pagamento":
                notas.append(f"Para este cliente, em {pais}, valem: {', '.join(self.pagamentos[pais])}.")
        exigidos = frozenset().union(*(r.status for r in regras))
        if status and exigidos:
            lista = " ou ".join(f'"{s}"' for s in sorted(exigidos))
            conclusao = "é cumprida" if status in exigidos else "NÃO é cumprida"
            notas.append(f'Esta regra exige pedido com status {lista}. '
                         f'O pedido do cliente está "{status}": a exigência {conclusao}.')
        return replace(trecho, texto=" ".join([trecho.texto, *notas])) if notas else trecho


@lru_cache
def obter_ontologia() -> Ontologia:
    return Ontologia(Graph().parse(ARQUIVO))
