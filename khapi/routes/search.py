"""한국사 문단 검색. 로그인 없이 쓸 수 있다 (시연용)."""
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from ..documents import get_index
from ..extensions import db
from ..models import Document

blp = Blueprint("search", __name__, url_prefix="/api", description="한국사 문단 검색 (BM25F)")


class SearchQuerySchema(Schema):
    q = fields.String(required=True, validate=validate.Length(min=1, max=200),
                      metadata={"description": "검색어. 예: 칠지도를 보낸 왕"})
    k = fields.Integer(load_default=5, validate=validate.Range(min=1, max=20))
    category = fields.String(metadata={"description": "시대로 좁히기. 예: 백제"})


class SearchHitSchema(Schema):
    rank = fields.Integer()
    id = fields.String()
    title = fields.String()
    category = fields.String()
    tags = fields.List(fields.String())
    score = fields.Float()
    content = fields.String()
    sourcepage = fields.String(allow_none=True)


class SearchResultSchema(Schema):
    query = fields.String()
    method = fields.String()
    total_documents = fields.Integer()
    hits = fields.List(fields.Nested(SearchHitSchema))


class DocumentSchema(Schema):
    id = fields.String()
    title = fields.String()
    category = fields.String()
    tags = fields.List(fields.String())
    content = fields.String()
    sourcepage = fields.String(allow_none=True)


@blp.route("/search")
class Search(MethodView):
    @blp.doc(description="질문과 가까운 한국사 문단을 점수순으로 돌려준다. category를 주면 그 시대 안에서만 찾는다.")
    @blp.arguments(SearchQuerySchema, location="query")
    @blp.response(200, SearchResultSchema)
    def get(self, query):
        index = get_index()
        hits = index.search(query["q"], k=query["k"], category=query.get("category"))
        return {
            "query": query["q"],
            "method": index.config.name,
            "total_documents": len(index.docs),
            "hits": [{"rank": i, "score": round(score, 4), **doc} for i, (doc, score) in enumerate(hits, 1)],
        }


@blp.route("/documents/<doc_id>")
class DocumentDetail(MethodView):
    @blp.response(200, DocumentSchema)
    def get(self, doc_id):
        doc = db.session.get(Document, doc_id)
        if doc is None:
            abort(404, message="문서를 찾을 수 없습니다.")
        return doc.to_dict()
