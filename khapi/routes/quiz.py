"""근거 기반 문제 생성 (원본의 'AI 문제' 탭 + 키워드 예상문제 기능을 재구현)."""
import logging
import os
from datetime import datetime, timedelta, timezone

from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from .. import generation
from ..documents import get_index
from ..extensions import db
from ..models import GenerationLog, Question, StudyMaterial
from .auth import current_user_id

log = logging.getLogger(__name__)
blp = Blueprint("quiz", __name__, url_prefix="/api/quiz", description="검색 문단을 근거로 Claude가 문제 생성")
AUTH = [{"bearerAuth": []}]


class GenerateSchema(Schema):
    topic = fields.String(required=True, validate=validate.Length(min=1, max=100),
                          metadata={"description": "주제나 키워드. 예: 근초고왕, 대동법"})
    category = fields.String(metadata={"description": "검색할 시대. 예: 백제, 조선"})
    save = fields.Boolean(load_default=True, metadata={"description": "만든 문제를 내 문제로 저장"})


class SourceSchema(Schema):
    id = fields.String()
    title = fields.String()
    category = fields.String()


class GeneratedSchema(Schema):
    question_id = fields.Integer(allow_none=True, metadata={"description": "저장했으면 문제 id. 이 id로 답을 제출한다"})
    question_text = fields.String()
    choices = fields.List(fields.String())
    answer = fields.Integer()
    explanation = fields.String()
    sources = fields.List(fields.Nested(SourceSchema), metadata={"description": "정답의 근거 문단"})
    retrieved = fields.List(fields.String(), metadata={"description": "Claude에게 준 검색 문단 id"})
    grounding = fields.Float(metadata={"description": "정답 보기가 근거 문단에 나오는 정도 (0~1)"})
    grounded = fields.Boolean()
    model = fields.String()


def _check_limits(user_id: int) -> None:
    """비용 관리: 사용자별·전체 하루 생성 횟수 제한."""
    since = datetime.now(timezone.utc) - timedelta(days=1)
    user_limit = int(os.getenv("GENERATION_USER_DAILY_LIMIT", "20"))
    total_limit = int(os.getenv("GENERATION_DAILY_LIMIT", "200"))
    base = db.select(db.func.count(GenerationLog.id)).where(GenerationLog.created_at >= since)
    if db.session.scalar(base.where(GenerationLog.user_id == user_id)) >= user_limit:
        abort(429, message=f"오늘 문제 생성 한도({user_limit}회)를 다 썼습니다. 내일 다시 시도하세요.")
    if db.session.scalar(base) >= total_limit:
        abort(429, message="오늘 서비스 전체 문제 생성 한도를 다 썼습니다. 내일 다시 시도하세요.")


@blp.route("/generate")
class Generate(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH, description=(
        "주제로 한국사 문단을 검색하고, 상위 문단만 근거로 Claude가 4지선다 문제를 만든다. "
        "근거 문단이 없으면 생성하지 않는다(404). save=true면 내 문제로 저장되어 /api/questions/{id}/answers로 풀 수 있다."))
    @blp.arguments(GenerateSchema)
    @blp.response(201, GeneratedSchema)
    def post(self, data):
        user_id = current_user_id()
        client = generation.make_client()
        if client is None:
            abort(503, message="문제 생성 기능이 설정되지 않았습니다 (ANTHROPIC_API_KEY 없음).")
        _check_limits(user_id)

        hits = get_index().search(data["topic"], k=generation.MAX_PASSAGES, category=data.get("category"))
        if not hits:
            abort(404, message="이 주제의 근거 문단을 찾지 못해 문제를 만들지 않았습니다.")
        passages = [doc for doc, _ in hits]
        retrieved = [p["id"] for p in passages]
        entry = GenerationLog(user_id=user_id, topic=data["topic"], source_ids=retrieved, status="error")

        try:
            result = generation.generate_question(client, data["topic"], passages)
        except generation.TopicNotCovered as err:
            entry.status, entry.input_tokens, entry.output_tokens = "off_topic", err.input_tokens, err.output_tokens
            db.session.add(entry)
            db.session.commit()
            abort(404, message="검색된 문단이 이 주제를 다루지 않아 문제를 만들지 않았습니다. 다른 표현으로 시도해 보세요.")
        except generation.GenerationError as err:
            entry.status, entry.input_tokens, entry.output_tokens = "invalid", err.input_tokens, err.output_tokens
            db.session.add(entry)
            db.session.commit()
            log.warning("문제 생성 검증 실패: %s", err)
            abort(502, message=f"생성된 문제가 검증을 통과하지 못했습니다 ({err}). 다시 시도해 주세요.")
        except Exception as err:  # API 오류, 시간 초과 등
            db.session.add(entry)
            db.session.commit()
            log.exception("Claude 호출 실패: %s", type(err).__name__)
            abort(502, message="문제 생성 서비스 호출에 실패했습니다. 잠시 후 다시 시도해 주세요.")

        question_id = None
        if data["save"]:
            top_category = next(p["category"] for p in passages if p["id"] == result.source_ids[0])
            material = StudyMaterial(
                user_id=user_id, file_name=f"AI 문제: {data['topic']}"[:255], analysis_type="quiz_generation",
                summary="근거 문단: " + ", ".join(result.source_ids),
            )
            db.session.add(material)
            db.session.flush()
            c1, c2, c3, c4 = result.choices
            question = Question(
                material_id=material.id, question_text=result.question_text,
                choice1=c1, choice2=c2, choice3=c3, choice4=c4, answer=result.answer,
                explanation=result.explanation, period=generation.CATEGORY_TO_PERIOD.get(top_category, "조선"),
            )
            db.session.add(question)
            db.session.flush()
            question_id = question.id

        entry.status, entry.model, entry.grounding = "ok", result.model, result.grounding
        entry.input_tokens, entry.output_tokens, entry.question_id = result.input_tokens, result.output_tokens, question_id
        db.session.add(entry)
        db.session.commit()

        by_id = {p["id"]: p for p in passages}
        return {
            "question_id": question_id, "question_text": result.question_text, "choices": result.choices,
            "answer": result.answer, "explanation": result.explanation,
            "sources": [{k: by_id[s][k] for k in ("id", "title", "category")} for s in result.source_ids],
            "retrieved": retrieved, "grounding": result.grounding, "grounded": result.grounded,
            "model": result.model,
        }
