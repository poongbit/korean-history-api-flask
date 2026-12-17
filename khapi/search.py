"""한국사 문단 검색 (BM25 / BM25F).

2025 원본은 Azure AI Search가 검색을 맡았고, 내부 동작은 관리형 서비스에 가려져 있었다.
재구축판은 검색 순위 계산을 직접 구현해 각 설정이 결과에 어떤 영향을 주는지 비교할 수 있게 했다.

- 토크나이저: word(공백·문장부호 기준 단어) / bigram(단어 + 한글 2글자 조각)
  한국어는 조사가 붙어 "근초고왕은", "근초고왕의"처럼 형태가 바뀌므로, 단어 단위만으로는 놓치는 경우가 많다.
- 필드: content만 쓰거나, title·tags·content에 가중치를 다르게 주는 BM25F
"""
from __future__ import annotations

import ast
import math
import re
from collections import Counter
from dataclasses import dataclass, field

TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]+")
HANGUL_RE = re.compile(r"[가-힣]")


def tokenize_word(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text or "")]


def tokenize_bigram(text: str) -> list[str]:
    tokens = []
    for word in tokenize_word(text):
        tokens.append(word)
        if HANGUL_RE.search(word) and len(word) > 2:
            tokens.extend(word[i:i + 2] for i in range(len(word) - 1))
    return tokens


TOKENIZERS = {"word": tokenize_word, "bigram": tokenize_bigram}


def normalize_tags(value) -> list[str]:
    """tags를 문자열 리스트로 맞춘다.

    2025년에는 tags를 배열 필드로 설계해 놓고 실제로는 "['고이왕', '율령']" 같은 문자열로 올렸다.
    그 실수가 다시 생기지 않도록, 리스트 모양 문자열은 리스트로 풀고 그 밖의 형식은 거절한다.
    """
    if value is None:
        return []
    if isinstance(value, list):
        items = value
    elif isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                items = ast.literal_eval(text)
            except (ValueError, SyntaxError) as err:
                raise ValueError(f"tags를 해석할 수 없습니다: {value!r}") from err
            if not isinstance(items, list):
                raise ValueError(f"tags는 리스트여야 합니다: {value!r}")
        else:
            items = [t for t in (s.strip() for s in text.split(",")) if t]
    else:
        raise ValueError(f"tags 형식이 올바르지 않습니다: {type(value).__name__}")
    cleaned = [str(t).strip() for t in items if str(t).strip()]
    return list(dict.fromkeys(cleaned))  # 순서 유지 중복 제거


@dataclass
class SearchConfig:
    tokenizer: str = "bigram"
    field_weights: dict = field(default_factory=lambda: {"title": 3.0, "tags": 2.0, "content": 1.0})
    k1: float = 1.2
    b: float = 0.75

    @property
    def name(self) -> str:
        fields = "+".join(f"{k}x{v:g}" for k, v in self.field_weights.items() if v)
        return f"{self.tokenizer} / {fields}"


DEFAULT_CONFIG = SearchConfig()


class SearchIndex:
    """문서 묶음에 대한 BM25F 색인. 문서 수백 개 수준이라 메모리에서 계산한다."""

    def __init__(self, docs: list[dict], config: SearchConfig = DEFAULT_CONFIG):
        self.config = config
        self.docs = docs
        tok = TOKENIZERS[config.tokenizer]
        self.fields = [f for f, w in config.field_weights.items() if w]
        self.tf: list[dict[str, Counter]] = []
        self.lengths: dict[str, list[int]] = {f: [] for f in self.fields}
        df: Counter = Counter()
        for doc in docs:
            per_field = {}
            for f in self.fields:
                value = doc.get(f) or ""
                if isinstance(value, list):
                    value = " ".join(value)
                counts = Counter(tok(value))
                per_field[f] = counts
                self.lengths[f].append(sum(counts.values()))
            self.tf.append(per_field)
            df.update(set().union(*[set(c) for c in per_field.values()]))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self.avg_len = {f: (sum(v) / len(v) if v and sum(v) else 1.0) for f, v in self.lengths.items()}

    def search(self, query: str, k: int = 5, category: str | None = None) -> list[tuple[dict, float]]:
        terms = TOKENIZERS[self.config.tokenizer](query)
        if not terms:
            return []
        cfg = self.config
        scored = []
        for i, doc in enumerate(self.docs):
            if category and doc.get("category") != category:
                continue
            score = 0.0
            for term in set(terms):
                idf = self.idf.get(term)
                if idf is None:
                    continue
                # BM25F: 필드별 가중치를 곱해 정규화한 빈도를 합친 뒤 포화 함수를 한 번 적용
                weighted_tf = 0.0
                for f in self.fields:
                    freq = self.tf[i][f].get(term, 0)
                    if freq:
                        norm = 1 - cfg.b + cfg.b * self.lengths[f][i] / self.avg_len[f]
                        weighted_tf += cfg.field_weights[f] * freq / norm
                if weighted_tf:
                    score += idf * weighted_tf * (cfg.k1 + 1) / (weighted_tf + cfg.k1)
            if score > 0:
                scored.append((doc, score))
        scored.sort(key=lambda pair: (-pair[1], pair[0]["id"]))
        return scored[:k]
