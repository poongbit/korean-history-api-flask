"""검색 설정별 성능 비교.

사용법:
    python scripts/evaluate_search.py            # 표 출력
    python scripts/evaluate_search.py --write    # docs/search_eval.md 에도 저장

평가셋(data/eval_queries.jsonl)은 질문마다 정답 문단 id를 직접 지정했다.
2025년 평가는 "검색된 문단의 시대 라벨이 맞으면 정답"으로 셌기 때문에 점수가 후하게 나왔다.
여기서는 그 방식(시대 라벨 P@5)과 문단 단위 엄격 채점을 나란히 계산해 차이를 보여 준다.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from khapi.documents import load_corpus  # noqa: E402
from khapi.search import SearchConfig, SearchIndex  # noqa: E402

CONFIGS = [
    ("A. 단어 단위 / 본문만", SearchConfig("word", {"content": 1.0})),
    ("B. 단어 단위 / 제목·태그·본문", SearchConfig("word", {"title": 3.0, "tags": 2.0, "content": 1.0})),
    ("C. 2글자 조각 / 본문만", SearchConfig("bigram", {"content": 1.0})),
    ("D. 2글자 조각 / 제목·본문 (태그 미색인)", SearchConfig("bigram", {"title": 3.0, "content": 1.0})),
    ("E. 2글자 조각 / 제목·태그·본문 (배포 설정)", SearchConfig("bigram", {"title": 3.0, "tags": 2.0, "content": 1.0})),
]


def load_queries() -> list[dict]:
    path = ROOT / "data" / "eval_queries.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(index: SearchIndex, queries: list[dict], category_of: dict[str, str], k: int = 5):
    rows = []
    for item in queries:
        gold = set(item["relevant"])
        gold_cats = {category_of[g] for g in gold}
        ranked = [doc["id"] for doc, _ in index.search(item["q"], k=10)]
        top = ranked[:k]
        rank = next((i for i, d in enumerate(ranked, 1) if d in gold), None)
        rows.append({
            "q": item["q"], "type": item.get("type", ""), "top": top, "rank": rank,
            "hit1": rank == 1,
            "hit5": rank is not None and rank <= k,
            "rr": 1 / rank if rank else 0.0,
            "p5_strict": sum(d in gold for d in top) / k,
            "p5_label": sum(category_of[d] in gold_cats for d in top) / k if top else 0.0,
        })
    n = len(rows)
    summary = {m: sum(r[m] for r in rows) / n for m in ("hit1", "hit5", "rr", "p5_strict", "p5_label")}
    return summary, rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="docs/search_eval.md 저장")
    args = parser.parse_args()

    docs = load_corpus()
    category_of = {d["id"]: d["category"] for d in docs}
    queries = load_queries()
    unknown = [g for q in queries for g in q["relevant"] if g not in category_of]
    if unknown:
        raise SystemExit(f"평가셋에 없는 문서 id: {unknown}")

    lines = [
        "# 검색 평가 결과",
        "",
        f"- 말뭉치: 한국사 문단 {len(docs)}개 (`data/corpus.jsonl`)",
        f"- 평가 질문: {len(queries)}개 (`data/eval_queries.jsonl`), 질문마다 정답 문단을 지정",
        "- 재현: `python scripts/evaluate_search.py`",
        "",
        "| 설정 | Hit@1 | Hit@5 | MRR@10 | P@5 (문단 기준) | P@5 (시대 라벨 기준, 2025 방식) |",
        "|---|---|---|---|---|---|",
    ]
    results = {}
    for name, cfg in CONFIGS:
        summary, rows = evaluate(SearchIndex(docs, cfg), queries, category_of)
        results[name] = (summary, rows)
        lines.append(
            f"| {name} | {summary['hit1']:.3f} | {summary['hit5']:.3f} | {summary['rr']:.3f} "
            f"| {summary['p5_strict']:.3f} | {summary['p5_label']:.3f} |"
        )

    best_name = CONFIGS[-1][0]
    _, best_rows = results[best_name]
    by_type = defaultdict(list)
    for r in best_rows:
        by_type[r["type"]].append(r)
    lines += ["", f"## 질문 유형별 ({best_name})", "", "| 유형 | 질문 수 | Hit@1 | Hit@5 |", "|---|---|---|---|"]
    for t, rs in sorted(by_type.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"| {t} | {len(rs)} | {sum(r['hit1'] for r in rs)/len(rs):.2f} | {sum(r['hit5'] for r in rs)/len(rs):.2f} |")

    hard = [r for r in best_rows if r["type"] == "어휘 불일치"]
    if hard:
        lines += ["", "## 어휘 불일치 질문만 따로", "", "| 설정 | Hit@1 | Hit@5 | MRR@10 |", "|---|---|---|---|"]
        for name, (_, rows) in results.items():
            hs = [r for r in rows if r["type"] == "어휘 불일치"]
            lines.append(f"| {name} | {sum(r['hit1'] for r in hs)/len(hs):.3f} | "
                         f"{sum(r['hit5'] for r in hs)/len(hs):.3f} | {sum(r['rr'] for r in hs)/len(hs):.3f} |")

    misses = [r for r in best_rows if not r["hit1"]]
    lines += ["", f"## 1위로 못 찾은 질문 ({len(misses)}개, {best_name})", "", "| 질문 | 정답 순위 | 1위로 나온 문단 |", "|---|---|---|"]
    for r in misses:
        lines.append(f"| {r['q']} | {r['rank'] or '10위 밖'} | {r['top'][0] if r['top'] else '-'} |")

    lines += ["", "## 2025년 실패 사례: \"구석기 시대 문제\"", ""]
    for name, (_, rows) in results.items():
        r = next(x for x in rows if x["q"] == "구석기 시대 문제")
        lines.append(f"- {name}: 정답 순위 {r['rank'] or '10위 밖'}, 상위 3개 {r['top'][:3]}")
    lines.append("- 이 재구축 검색에서는 다섯 설정 모두 1위로 찾는다. 2025년 실패는 검색 방식보다 Azure 인덱스에 tags를")
    lines.append("  리스트 모양 문자열로 올린 데이터 적재 문제였을 가능성이 높다는 추정과 어긋나지 않는다 (원본 인덱스가 없어 확정은 못 한다).")

    lines += [
        "",
        "## 읽는 법과 한계",
        "",
        "- **Hit@k**: 정답 문단이 상위 k개 안에 있는 질문의 비율. **MRR**: 정답 순위의 역수 평균.",
        "- **P@5 (문단 기준)**: 상위 5개 중 정답 문단의 비율. 정답이 질문당 1~2개라 최댓값이 0.2~0.4로 낮다.",
        "- **P@5 (시대 라벨 기준)**: 상위 5개 중 정답과 같은 시대 문단의 비율. 2025년 평가처럼 시대 라벨로 채점한 값이다.",
        "  정답 문단을 찾았는지와 상관없이 같은 시대 문단이 많이 나오면 오르므로, 문단 단위 정확도와 다른 것을 잰다.",
        "  말뭉치와 질문이 다르기 때문에 2025년 수치(0.90→0.95)와 직접 비교할 수 없다.",
        "- 평가 질문과 정답은 말뭉치를 쓴 사람이 만들었다. 실제 사용자 질문보다 쉬울 수 있으므로 절대값보다",
        "  설정 사이의 차이를 보는 용도로 쓴다. 쉬운 질문에서는 점수가 거의 포화되므로, 질문에 쓴 단어가 본문에",
        "  거의 없는 '어휘 불일치' 질문을 따로 넣었다. 키워드 검색의 한계가 드러나는 지점이고, 벡터 검색을 비교할 기준이다.",
    ]
    report = "\n".join(lines) + "\n"
    print(report)
    if args.write:
        out = ROOT / "docs" / "search_eval.md"
        out.parent.mkdir(exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"저장: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
