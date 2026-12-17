"""벡터 검색·하이브리드 검색 평가 (로컬 실행용, 선택).

키워드 검색(BM25F)과 같은 말뭉치·평가셋으로 벡터 검색과 하이브리드(RRF)를 비교한다.
임베딩 모델을 내려받아야 해서 서버(Vercel)나 CI에서는 돌리지 않는다.

사용법 (맥북 등 로컬):
    pip install sentence-transformers
    python scripts/evaluate_vector.py                                  # 기본: intfloat/multilingual-e5-small
    python scripts/evaluate_vector.py --model BAAI/bge-m3              # 다른 모델
    python scripts/evaluate_vector.py --dummy                          # 모델 없이 코드 경로만 점검
"""
from __future__ import annotations

import argparse
import hashlib
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from evaluate_search import evaluate, load_queries  # noqa: E402
from khapi.documents import load_corpus  # noqa: E402
from khapi.search import DEFAULT_CONFIG, SearchIndex  # noqa: E402


def doc_text(doc: dict) -> str:
    return f"{doc['title']}. {' '.join(doc['tags'])}. {doc['content']}"


class DummyEmbedder:
    """모델 없이 코드가 도는지만 확인하는 해시 임베딩. 점수에는 의미가 없다."""

    def encode(self, texts, normalize_embeddings=True):
        vecs = []
        for t in texts:
            v = [0.0] * 64
            for i in range(len(t) - 1):
                v[int(hashlib.md5(t[i:i + 2].encode()).hexdigest(), 16) % 64] += 1
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            vecs.append([x / n for x in v])
        return vecs


class VectorIndex:
    """SearchIndex와 같은 search() 모양을 가진 코사인 유사도 색인."""

    def __init__(self, docs, embedder, query_prefix="", doc_prefix=""):
        self.docs, self.embedder, self.query_prefix = docs, embedder, query_prefix
        self.vecs = embedder.encode([doc_prefix + doc_text(d) for d in docs], normalize_embeddings=True)

    def search(self, query, k=5, category=None):
        q = self.embedder.encode([self.query_prefix + query], normalize_embeddings=True)[0]
        scored = [(d, float(sum(a * b for a, b in zip(q, v)))) for d, v in zip(self.docs, self.vecs)
                  if not category or d["category"] == category]
        scored.sort(key=lambda p: -p[1])
        return scored[:k]


class HybridIndex:
    """BM25F와 벡터 순위를 Reciprocal Rank Fusion으로 합친다."""

    def __init__(self, *indexes, rrf_k=60, depth=20):
        self.indexes, self.rrf_k, self.depth = indexes, rrf_k, depth

    def search(self, query, k=5, category=None):
        scores, by_id = {}, {}
        for index in self.indexes:
            for rank, (doc, _) in enumerate(index.search(query, k=self.depth, category=category), 1):
                scores[doc["id"]] = scores.get(doc["id"], 0.0) + 1 / (self.rrf_k + rank)
                by_id[doc["id"]] = doc
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:k]
        return [(by_id[i], s) for i, s in ranked]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="intfloat/multilingual-e5-small")
    parser.add_argument("--dummy", action="store_true", help="모델 없이 코드 경로만 점검")
    args = parser.parse_args()

    docs = load_corpus()
    category_of = {d["id"]: d["category"] for d in docs}
    queries = load_queries()

    if args.dummy:
        embedder, name, qp, dp = DummyEmbedder(), "dummy(해시)", "", ""
    else:
        from sentence_transformers import SentenceTransformer

        embedder, name = SentenceTransformer(args.model), args.model
        # e5 계열은 질의·문서 앞에 접두어를 붙이도록 학습되었다
        qp, dp = ("query: ", "passage: ") if "e5" in args.model else ("", "")

    bm25 = SearchIndex(docs, DEFAULT_CONFIG)
    vec = VectorIndex(docs, embedder, qp, dp)
    rows = [("BM25F (배포 설정)", bm25), (f"벡터: {name}", vec), ("하이브리드 (RRF)", HybridIndex(bm25, vec))]

    print(f"| 설정 | Hit@1 | Hit@5 | MRR@10 | 어휘 불일치 Hit@1 | 어휘 불일치 Hit@5 |\n|---|---|---|---|---|---|")
    for label, index in rows:
        summary, detail = evaluate(index, queries, category_of)
        hard = [r for r in detail if r["type"] == "어휘 불일치"]
        hard_hit1 = sum(r["hit1"] for r in hard) / len(hard) if hard else float("nan")
        hard_hit5 = sum(r["hit5"] for r in hard) / len(hard) if hard else float("nan")
        print(f"| {label} | {summary['hit1']:.3f} | {summary['hit5']:.3f} | {summary['rr']:.3f} "
              f"| {hard_hit1:.3f} | {hard_hit5:.3f} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
