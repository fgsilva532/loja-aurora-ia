"""Hybrid document search: embeddings (meaning) combined with TF-IDF (words)."""

import json
import re
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from langchain_core.embeddings import Embeddings
from sklearn.feature_extraction.text import TfidfVectorizer

from .config import ROOT, get_settings
from .languages import PACKS
from .masking import language_model
from .models import create_embeddings

EMBEDDINGS_WEIGHT = 0.5
MIN_SCORES = ROOT / "avaliacao" / "notas_minimas.json"
DOCUMENTS = ROOT / "documents"  # one folder per language, with the same rules


@dataclass(frozen=True)
class Passage:
    id: str
    title: str
    text: str
    score: float = 0.0
    same_as: str | None = None  # id of the same rule in the Portuguese documents

    @property
    def key(self) -> str:
        """Identifies the rule in any language. The ontology and the code use it."""
        return self.same_as or self.id


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def load_passages(language: str) -> list[Passage]:
    """Splits each document by section, keeping the origin in the id."""
    passages, folder = [], DOCUMENTS / language
    ids = json.loads((folder / "ids.json").read_text(encoding="utf-8")) if language != "pt" else {}
    for file in sorted(folder.glob("*.md")):
        document, *sections = re.split(r"^## ", file.read_text(encoding="utf-8"), flags=re.M)
        name = document.strip().removeprefix("# ").strip()
        for section in sections:
            title, _, body = section.partition("\n")
            slug = re.sub(r"\W+", "-", strip_accents(title)).strip("-")
            passage_id = f"{file.stem}#{slug}"
            passages.append(Passage(passage_id, f"{name}: {title.strip()}", body.strip(), same_as=ids.get(passage_id)))
    return passages


class LocalEmbeddings(Embeddings):
    """Average of spaCy's word vectors for the language, giving more weight to rare words.

    Runs on the computer at no cost. It is simpler than sentence embeddings such as OpenAI's.
    """

    def __init__(self, corpus: list[str], language: str) -> None:
        self.model = language_model(language)
        docs = [set(self._words(t)) for t in corpus]
        self.n = len(docs)
        self.df: dict[str, int] = {}
        for doc in docs:
            for p in doc:
                self.df[p] = self.df.get(p, 0) + 1

    def _words(self, text: str) -> list[str]:
        text = re.sub(r"\[[A-Z_]+_\d+\]", " ", text)
        return [t.lower_ for t in self.model.make_doc(text) if t.is_alpha and not t.is_stop]

    def _vector(self, text: str) -> list[float]:
        vectors = self.model.vocab
        total = np.zeros(vectors.vectors_length)
        for p in self._words(text):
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


def load_min_score(embeddings_id: str, language: str) -> float:
    """Each embeddings model has its own score scale in each language, so each pair has its own minimum score."""
    scores = json.loads(MIN_SCORES.read_text(encoding="utf-8"))
    if language not in scores.get(embeddings_id, {}):
        raise RuntimeError(f"The minimum score for '{embeddings_id}' in {PACKS[language].NAME} is missing. Run: python -m store_ai.calibrate")
    return scores[embeddings_id][language]


def load_examples(language: str) -> dict[str, list[str]]:
    """Questions each passage answers, written as a customer would say them. They only help the search find the passage."""
    return json.loads((DOCUMENTS / language / "examples.json").read_text(encoding="utf-8"))


class Searcher:
    def __init__(self, passages: list[Passage], language: str, embeddings: Embeddings | None = None,
                 examples: dict[str, list[str]] | None = None) -> None:
        self.passages = passages
        # Each matrix row is a passage or an example question; "owners" tells which passage it belongs to.
        rows = [(i, f"{t.title}. {t.text}") for i, t in enumerate(passages)]
        rows += [(i, e) for i, t in enumerate(passages) for e in (examples or {}).get(t.id, [])]
        self.owners = np.array([i for i, _ in rows])
        texts = [text for _, text in rows]
        self.embeddings = embeddings or create_embeddings(get_settings(), texts, language)
        self.matrix = _normalize(self.embeddings.embed_documents(texts))
        # Word fragments bring variations such as "devolver" and "devolução" closer together.
        self.tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                                     preprocessor=strip_accents)
        self.words = self.tfidf.fit_transform(texts)

    def search_for(self, question: str, k: int = 3, weight: float = EMBEDDINGS_WEIGHT) -> list[Passage]:
        meaning = self.matrix @ _normalize(self.embeddings.embed_query(question))
        words = (self.words @ self.tfidf.transform([question]).T).toarray().ravel()
        by_row = weight * meaning + (1 - weight) * words
        # A passage's score is that of its row most similar to the question.
        scores = np.full(len(self.passages), -np.inf)
        np.maximum.at(scores, self.owners, by_row)
        return [replace(self.passages[i], score=float(scores[i])) for i in np.argsort(-scores)[:k]]


@lru_cache
def get_searcher(language: str) -> Searcher:
    """Searches only the documents of one language: mixing them would double each rule and confuse the scores."""
    return Searcher(load_passages(language), language, examples=load_examples(language))
