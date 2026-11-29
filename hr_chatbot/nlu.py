
from __future__ import annotations

import difflib
import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .nlp import Analysis, Entity, extract_entities, tokenize

FALLBACK = "fallback"

_STOPWORDS = {"a", "an", "the", "to", "please", "can", "could", "would", "of", "for", "on",
              "in", "at", "just", "some", "and", "or", "is", "are", "be", "it", "this",
              "that", "so", "with", "about", "'s", "i", "'d", "'m", "me", "like", "let", "up"}
# Synonyms are mapped onto one canonical word before vectorising.
_SYNONYMS = {"someone": "human", "somebody": "human", "person": "human", "agent": "human",
             "speak": "talk", "chat": "talk", "boss": "manager", "supervisor": "manager",
             "remaining": "left", "leftover": "left", "upcoming": "next", "coming": "next",
             "perk": "benefit", "offer": "benefit", "stub": "slip", "wage": "salary",
             "hire": "joiner", "starter": "joiner", "see": "show", "view": "show", "display": "show",
             "withdraw": "cancel", "retract": "cancel",
             "coworker": "team", "colleague": "team", "teammate": "team", "peer": "team",
             "certificate": "letter", "verification": "letter", "matching": "match",
             "approved": "approve", "rules": "policy", "rule": "policy"}


def _stem(word: str) -> str:
    """A deliberately light stemmer: plurals and -ing only."""
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) > 5:
        return word[:-3]
    if word.endswith("s") and len(word) > 3 and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


class IntentClassifier:
    def __init__(self, training: dict[str, list[str]], ner=None, threshold: float = 0.42):
        self.ner = ner or extract_entities
        self.threshold = threshold
        docs = [(intent, Counter(self.features(p))) for intent, phrases in training.items() for p in phrases]
        df = Counter(f for _, feats in docs for f in feats)
        n = len(docs)
        self.idf = {f: math.log((n + 1) / (c + 1)) + 1 for f, c in df.items()}
        self.unknown_idf = math.log(n + 1) + 1          # unseen words count as rare
        self.vocab = [f for f in self.idf if "_" not in f and not f.startswith("ent") and len(f) >= 4]
        self.examples = [(intent, self._vector(feats)) for intent, feats in docs]

    def features(self, text: str, entities: list[Entity] | None = None) -> list[str]:
        if entities is None:
            entities = self.ner(text)
        for ent in sorted(entities, key=lambda e: e.start, reverse=True):
            text = f"{text[:ent.start]} ENT{ent.label.replace('_', '')} {text[ent.end:]}"
        words = [_stem(t.lower()) for t in tokenize(text)
                 if re.match(r"[A-Za-z']", t) and t.lower() not in _STOPWORDS]
        cleaned = []
        for w in words:
            w = _SYNONYMS.get(w, w)
            if hasattr(self, "vocab") and w not in self.idf and len(w) >= 4:
                matches = difflib.get_close_matches(w, self.vocab, n=1, cutoff=0.8)
                if matches:
                    w = _SYNONYMS.get(matches[0], matches[0])
            cleaned.append(w)
        return cleaned + [f"{a}_{b}" for a, b in zip(cleaned, cleaned[1:])]

    def _vector(self, feats: Counter) -> dict[str, float]:
        vec = {f: tf * self.idf.get(f, self.unknown_idf) * (0.5 if "_" in f else 1.0)   # bigrams count half
               for f, tf in feats.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {f: v / norm for f, v in vec.items()}

    def rank(self, text: str, entities: list[Entity] | None = None) -> list[tuple[str, float]]:
        query = self._vector(Counter(self.features(text, entities)))
        best: dict[str, float] = {}
        for intent, vec in self.examples:
            score = sum(w * vec.get(f, 0.0) for f, w in query.items())
            best[intent] = max(best.get(intent, 0.0), score)
        return sorted(((i, round(s, 3)) for i, s in best.items()), key=lambda x: -x[1])

    def predict(self, text: str, entities: list[Entity] | None = None) -> tuple[str, float]:
        intent, score = self.rank(text, entities)[0]
        return (intent if score >= self.threshold else FALLBACK), score


@dataclass
class Turn:
    """Everything the dialogue manager knows about one user message."""
    text: str
    analysis: Analysis
    intent: str
    confidence: float
    ranking: list[tuple[str, float]] = field(default_factory=list)
    followup: bool = False          # intent was inferred from conversational context

    @property
    def entities(self) -> list[Entity]:
        return self.analysis.entities

    @property
    def words(self) -> set[str]:
        return {t.lower() for t in self.analysis.tokens}

    def ents(self, label: str) -> list[Entity]:
        return [e for e in self.entities if e.label == label]

    def ent(self, label: str) -> Entity | None:
        found = self.ents(label)
        return found[0] if found else None

    def value(self, label: str, default=None):
        ent = self.ent(label)
        return ent.value if ent else default
