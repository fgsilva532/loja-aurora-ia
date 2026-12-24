"""Hybrid document search: embeddings (meaning) combined with TF-IDF (words)."""

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from langchain_core.embeddings import Embeddings
from sklearn.feature_extraction.text import TfidfVectorizer

from .config import ROOT, get_settings
from .masking import portuguese_model
from .models import create_embeddings

EMBEDDINGS_WEIGHT = 0.5
MIN_SCORES = ROOT / "avaliacao" / "notas_minimas.json"
EXAMPLES = ROOT / "documentos" / "exemplos.json"


@dataclass(frozen=True)
class Passage:
    id: str
    title: str
    texto: str
    score: float = 0.0


def strip_accents(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def load_passages(folder: Path = ROOT / "documentos") -> list[Passage]:
    """Splits each document by section, keeping the origin in the id."""
    passages = []
    for file in sorted(folder.glob("*.md")):
        document, *sections = re.split(r"^## ", file.read_text(encoding="utf-8"), flags=re.M)
        name = document.strip().removeprefix("# ").strip()
        for section in sections:
            title, _, body = section.partition("\n")
            slug = re.sub(r"\W+", "-", strip_accents(title)).strip("-")
            passages.append(Passage(f"{file.stem}#{slug}", f"{name}: {title.strip()}", body.strip()))
    return passages


class LocalEmbeddings(Embeddings):
    """Average of spaCy's Portuguese word vectors, giving more weight to rare words.

    Runs on the computer at no cost. It is simpler than sentence embeddings such as OpenAI's.
    """

    def __init__(self, corpus: list[str]) -> None:
        docs = [set(self._words(t)) for t in corpus]
        self.n = len(docs)
        self.df: dict[str, int] = {}
        for doc in docs:
            for p in doc:
                self.df[p] = self.df.get(p, 0) + 1

    @staticmethod
    def _words(texto: str) -> list[str]:
        texto = re.sub(r"\[[A-Z_]+_\d+\]", " ", texto)
        return [t.lower_ for t in portuguese_model().make_doc(texto) if t.is_alpha and not t.is_stop]

    def _vector(self, texto: str) -> list[float]:
        vectors = portuguese_model().vocab
        total = np.zeros(vectors.vectors_length)
        for p in self._words(texto):
            v = vectors.get_vector(p)
            norm = np.linalg.norm(v)
            if norm:
                total += v / norm * np.log((self.n + 1) / (self.df.get(p, 0) + 0.5))
        return (total / (np.linalg.norm(total) or 1)).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def _normalize(vectors: list[list[float]]) -> np.ndarray:
    """Gives the vectors length 1, because not every model does."""
    m = np.asarray(vectors, dtype=float)
    norms = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(norms == 0, 1, norms)


def load_min_score(embeddings_id: str) -> float:
    """Each embeddings model has its own score scale, so each one has its own minimum score."""
    scores = json.loads(MIN_SCORES.read_text(encoding="utf-8"))
    if embeddings_id not in scores:
        raise RuntimeError(f"The minimum score for '{embeddings_id}' is missing. Run: python -m store_ai.calibrate")
    return scores[embeddings_id]


def load_examples(file: Path = EXAMPLES) -> dict[str, list[str]]:
    """Questions each passage answers, written as a customer would say them. They only help the search find the passage."""
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


class Searcher:
    def __init__(self, passages: list[Passage], embeddings: Embeddings | None = None,
                 exemplos: dict[str, list[str]] | None = None) -> None:
        self.passages = passages
        # Each matrix row is a passage or an example question; "owners" tells which passage it belongs to.
        rows = [(i, f"{t.title}. {t.texto}") for i, t in enumerate(passages)]
        rows += [(i, e) for i, t in enumerate(passages) for e in (exemplos or {}).get(t.id, [])]
        self.donos = np.array([i for i, _ in rows])
        texts = [texto for _, texto in rows]
        self.embeddings = embeddings or create_embeddings(get_settings(), texts)
        self.matriz = _normalize(self.embeddings.embed_documents(texts))
        # Word fragments bring variations such as "devolver" and "devolução" closer together.
        self.tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                                     preprocessor=strip_accents)
        self.words = self.tfidf.fit_transform(texts)

    def search_for(self, pergunta: str, k: int = 3, weight: float = EMBEDDINGS_WEIGHT) -> list[Passage]:
        meaning = self.matriz @ _normalize(self.embeddings.embed_query(pergunta))
        words = (self.words @ self.tfidf.transform([pergunta]).T).toarray().ravel()
        by_row = weight * meaning + (1 - weight) * words
        # A passage's score is that of its row most similar to the question.
        scores = np.full(len(self.passages), -np.inf)
        np.maximum.at(scores, self.donos, by_row)
        return [Passage(self.passages[i].id, self.passages[i].title, self.passages[i].texto, float(scores[i]))
                for i in np.argsort(-scores)[:k]]


@lru_cache
def get_searcher() -> Searcher:
    return Searcher(load_passages(), exemplos=load_examples())
