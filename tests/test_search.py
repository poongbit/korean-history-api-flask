import json

import pytest

from khapi.documents import load_corpus
from khapi.search import SearchConfig, SearchIndex, normalize_tags, tokenize_bigram


# --- tags 정규화: 2025년 문자열 적재 실수 방지 ---------------------------------

def test_normalize_tags_accepts_list():
    assert normalize_tags(["고이왕", "율령", "고이왕", " "]) == ["고이왕", "율령"]


def test_normalize_tags_unpacks_list_shaped_string():
    # 2025년 Azure에 실제로 올라간 형태
    assert normalize_tags("['고이왕', '율령', '6좌평']") == ["고이왕", "율령", "6좌평"]


def test_normalize_tags_rejects_broken_values():
    with pytest.raises(ValueError):
        normalize_tags("['고이왕', ")
    with pytest.raises(ValueError):
        normalize_tags(123)


def test_corpus_is_valid():
    docs = load_corpus()
    assert len(docs) >= 70
    assert all(isinstance(d["tags"], list) and d["tags"] for d in docs)


def test_load_corpus_rejects_bad_rows(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text("\n".join([
        json.dumps({"id": "a", "title": "t", "category": "c", "content": "x", "tags": []}, ensure_ascii=False),
        json.dumps({"id": "a", "title": "dup", "category": "c", "content": "x"}, ensure_ascii=False),
        json.dumps({"id": "b", "title": "", "category": "c", "content": "x"}, ensure_ascii=False),
    ]), encoding="utf-8")
    with pytest.raises(ValueError) as err:
        load_corpus(bad)
    assert "중복 id" in str(err.value) and "필수 값 없음" in str(err.value)


# --- 검색 알고리즘 ----------------------------------------------------------

def test_bigram_handles_korean_particles():
    # "근초고왕은"과 "근초고왕"이 2글자 조각을 공유해야 한다
    assert set(tokenize_bigram("근초고왕")) & set(tokenize_bigram("근초고왕은"))


def test_bigram_beats_word_tokenizer_on_particles():
    docs = [
        {"id": "x", "title": "", "tags": [], "content": "근초고왕은 칠지도를 보냈다", "category": "백제"},
        {"id": "y", "title": "", "tags": [], "content": "광개토 대왕의 정복 활동", "category": "고구려"},
    ]
    word = SearchIndex(docs, SearchConfig("word", {"content": 1.0}))
    bigram = SearchIndex(docs, SearchConfig("bigram", {"content": 1.0}))
    assert word.search("근초고왕") == []  # 조사 때문에 단어가 일치하지 않는다
    assert bigram.search("근초고왕")[0][0]["id"] == "x"


def test_title_weight_changes_ranking():
    docs = [
        {"id": "a", "title": "청해진", "tags": [], "content": "해상 무역", "category": "남북국"},
        {"id": "b", "title": "무역", "tags": [], "content": "청해진 청해진 이야기", "category": "남북국"},
    ]
    flat = SearchIndex(docs, SearchConfig("bigram", {"content": 1.0}))
    weighted = SearchIndex(docs, SearchConfig("bigram", {"title": 5.0, "content": 1.0}))
    assert flat.search("청해진")[0][0]["id"] == "b"
    assert weighted.search("청해진")[0][0]["id"] == "a"


# --- API ---------------------------------------------------------------------

def test_search_api(client):
    res = client.get("/api/search", query_string={"q": "칠지도를 일본에 보낸 왕은?"})
    assert res.status_code == 200
    body = res.json
    assert body["hits"][0]["id"] == "baekje-002"
    assert body["total_documents"] >= 70
    assert [h["rank"] for h in body["hits"]] == list(range(1, len(body["hits"]) + 1))
    assert isinstance(body["hits"][0]["tags"], list)


def test_search_api_category_filter(client):
    res = client.get("/api/search", query_string={"q": "수도를 옮긴 왕", "category": "백제", "k": 10})
    assert res.status_code == 200
    assert res.json["hits"] and all(h["category"] == "백제" for h in res.json["hits"])


def test_search_api_validates_input(client):
    assert client.get("/api/search").status_code == 422
    assert client.get("/api/search", query_string={"q": "왕", "k": 50}).status_code == 422


def test_search_api_no_hits(client):
    res = client.get("/api/search", query_string={"q": "zzzz"})
    assert res.status_code == 200 and res.json["hits"] == []


def test_document_detail(client):
    res = client.get("/api/documents/prehistory-001")
    assert res.status_code == 200 and res.json["tags"][0] == "구석기"
    assert client.get("/api/documents/nope").status_code == 404


def test_seed_is_idempotent(app):
    from khapi.documents import seed_documents
    assert seed_documents() == (0, 0)


def test_eval_regression_guard():
    """배포 설정의 검색 품질이 크게 떨어지면 CI에서 잡는다 (docs/search_eval.md 기준)."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from evaluate_search import evaluate, load_queries

    from khapi.search import DEFAULT_CONFIG

    docs = load_corpus()
    summary, _ = evaluate(SearchIndex(docs, DEFAULT_CONFIG), load_queries(), {d["id"]: d["category"] for d in docs})
    assert summary["hit1"] >= 0.85 and summary["rr"] >= 0.88
