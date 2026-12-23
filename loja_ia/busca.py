"""Busca híbrida nos documentos: embeddings (sentido) combinados com TF-IDF (palavras)."""

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from langchain_core.embeddings import Embeddings
from sklearn.feature_extraction.text import TfidfVectorizer

from .config import RAIZ, obter_config
from .mascaramento import modelo_pt
from .modelos import criar_embeddings

PESO_EMBEDDINGS = 0.5
NOTAS_MINIMAS = RAIZ / "avaliacao" / "notas_minimas.json"
EXEMPLOS = RAIZ / "documentos" / "exemplos.json"


@dataclass(frozen=True)
class Trecho:
    id: str
    titulo: str
    texto: str
    nota: float = 0.0


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def carregar_trechos(pasta: Path = RAIZ / "documentos") -> list[Trecho]:
    """Divide cada documento por seção, preservando a origem no id."""
    trechos = []
    for arquivo in sorted(pasta.glob("*.md")):
        documento, *secoes = re.split(r"^## ", arquivo.read_text(encoding="utf-8"), flags=re.M)
        nome = documento.strip().removeprefix("# ").strip()
        for secao in secoes:
            titulo, _, corpo = secao.partition("\n")
            slug = re.sub(r"\W+", "-", sem_acento(titulo)).strip("-")
            trechos.append(Trecho(f"{arquivo.stem}#{slug}", f"{nome}: {titulo.strip()}", corpo.strip()))
    return trechos


class EmbeddingsLocais(Embeddings):
    """Média dos vetores de palavras em português do spaCy, dando mais peso às palavras raras.

    Roda no computador, sem custo. É mais simples que embeddings de frases como os da OpenAI.
    """

    def __init__(self, corpus: list[str]) -> None:
        docs = [set(self._palavras(t)) for t in corpus]
        self.n = len(docs)
        self.df: dict[str, int] = {}
        for doc in docs:
            for p in doc:
                self.df[p] = self.df.get(p, 0) + 1

    @staticmethod
    def _palavras(texto: str) -> list[str]:
        texto = re.sub(r"\[[A-Z_]+_\d+\]", " ", texto)
        return [t.lower_ for t in modelo_pt().make_doc(texto) if t.is_alpha and not t.is_stop]

    def _vetor(self, texto: str) -> list[float]:
        vetores = modelo_pt().vocab
        soma = np.zeros(vetores.vectors_length)
        for p in self._palavras(texto):
            v = vetores.get_vector(p)
            norma = np.linalg.norm(v)
            if norma:
                soma += v / norma * np.log((self.n + 1) / (self.df.get(p, 0) + 0.5))
        return (soma / (np.linalg.norm(soma) or 1)).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vetor(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vetor(text)


def _normalizar(vetores: list[list[float]]) -> np.ndarray:
    """Deixa os vetores com tamanho 1, porque nem todo modelo faz isso."""
    m = np.asarray(vetores, dtype=float)
    normas = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(normas == 0, 1, normas)


def carregar_nota_minima(embeddings_id: str) -> float:
    """Cada modelo de embeddings tem a sua escala de notas, por isso cada um tem a sua nota mínima."""
    notas = json.loads(NOTAS_MINIMAS.read_text(encoding="utf-8"))
    if embeddings_id not in notas:
        raise RuntimeError(f"Falta a nota mínima de '{embeddings_id}'. Rode: python -m loja_ia.calibrar")
    return notas[embeddings_id]


def carregar_exemplos(arquivo: Path = EXEMPLOS) -> dict[str, list[str]]:
    """Perguntas que cada trecho responde, escritas como um cliente falaria. Só ajudam a busca a achar o trecho."""
    return json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else {}


class Buscador:
    def __init__(self, trechos: list[Trecho], embeddings: Embeddings | None = None,
                 exemplos: dict[str, list[str]] | None = None) -> None:
        self.trechos = trechos
        # Cada linha da matriz é um trecho ou uma pergunta de exemplo; "donos" diz a que trecho ela pertence.
        linhas = [(i, f"{t.titulo}. {t.texto}") for i, t in enumerate(trechos)]
        linhas += [(i, e) for i, t in enumerate(trechos) for e in (exemplos or {}).get(t.id, [])]
        self.donos = np.array([i for i, _ in linhas])
        textos = [texto for _, texto in linhas]
        self.embeddings = embeddings or criar_embeddings(obter_config(), textos)
        self.matriz = _normalizar(self.embeddings.embed_documents(textos))
        # Pedaços de palavras aproximam variações como "devolver" e "devolução".
        self.tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                                     preprocessor=sem_acento)
        self.palavras = self.tfidf.fit_transform(textos)

    def buscar(self, pergunta: str, k: int = 3, peso: float = PESO_EMBEDDINGS) -> list[Trecho]:
        sentido = self.matriz @ _normalizar(self.embeddings.embed_query(pergunta))
        palavras = (self.palavras @ self.tfidf.transform([pergunta]).T).toarray().ravel()
        por_linha = peso * sentido + (1 - peso) * palavras
        # A nota do trecho é a da sua linha mais parecida com a pergunta.
        notas = np.full(len(self.trechos), -np.inf)
        np.maximum.at(notas, self.donos, por_linha)
        return [Trecho(self.trechos[i].id, self.trechos[i].titulo, self.trechos[i].texto, float(notas[i]))
                for i in np.argsort(-notas)[:k]]


@lru_cache
def obter_buscador() -> Buscador:
    return Buscador(carregar_trechos(), exemplos=carregar_exemplos())
