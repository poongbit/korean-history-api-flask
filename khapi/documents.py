"""검색 문단 적재와 검색 색인 캐시."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .extensions import db
from .models import Document
from .search import DEFAULT_CONFIG, SearchIndex, normalize_tags

CORPUS_PATH = Path(__file__).resolve().parent.parent / "data" / "corpus.jsonl"
REQUIRED = ("id", "title", "category", "content")


def load_corpus(path: Path = CORPUS_PATH) -> list[dict]:
    """JSONL을 읽고 검증한다. 형식이 틀린 행이 하나라도 있으면 적재하지 않는다."""
    rows, errors, seen = [], [], set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            missing = [k for k in REQUIRED if not str(row.get(k, "")).strip()]
            if missing:
                raise ValueError(f"필수 값 없음: {missing}")
            if row["id"] in seen:
                raise ValueError(f"중복 id: {row['id']}")
            row["tags"] = normalize_tags(row.get("tags"))
        except ValueError as err:  # json.JSONDecodeError도 ValueError
            errors.append(f"{path.name}:{lineno}: {err}")
            continue
        seen.add(row["id"])
        rows.append(row)
    if errors:
        raise ValueError("말뭉치 검증 실패\n" + "\n".join(errors))
    return rows


def seed_documents(path: Path = CORPUS_PATH) -> tuple[int, int]:
    """말뭉치를 DB에 맞춘다 (없으면 추가, 바뀌었으면 갱신). (추가, 갱신) 개수를 돌려준다."""
    added = updated = 0
    for row in load_corpus(path):
        values = {k: row.get(k) for k in ("title", "category", "tags", "content", "sourcepage")}
        doc = db.session.get(Document, row["id"])
        if doc is None:
            db.session.add(Document(id=row["id"], **values))
            added += 1
        elif any(getattr(doc, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(doc, k, v)
            updated += 1
    db.session.commit()
    # 색인 직후 확인: 배열로 저장됐는지 (2025년의 문자열 적재 실수 방지)
    bad = [d.id for d in db.session.scalars(db.select(Document)) if not isinstance(d.tags, list)]
    if bad:
        raise RuntimeError(f"tags가 배열로 저장되지 않은 문서: {bad[:5]}")
    invalidate_index()
    return added, updated


_cache: dict = {"index": None, "built_at": 0.0}
CACHE_SECONDS = 300


def invalidate_index() -> None:
    _cache["index"] = None


def get_index() -> SearchIndex:
    """서버리스 인스턴스마다 한 번 DB에서 문서를 읽어 색인을 만들고 잠시 재사용한다."""
    now = time.monotonic()
    if _cache["index"] is None or now - _cache["built_at"] > CACHE_SECONDS:
        docs = [d.to_dict() for d in db.session.scalars(db.select(Document).order_by(Document.id))]
        _cache["index"] = SearchIndex(docs, DEFAULT_CONFIG)
        _cache["built_at"] = now
    return _cache["index"]
