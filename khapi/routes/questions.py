"""문제와 풀이 (원본의 save-question, update-question-explanation, save-answer, save_wrong_answer).

원본은 정답 여부(is_correct)를 클라이언트가 보내 저장했다. 여기서는 서버가 채점한다.
"""
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import Blueprint, abort

from ..extensions import db
from ..models import Question, UserAnswer
from ..schemas import (AnswerResultSchema, AnswerSubmitSchema, ExplanationSchema, QuestionCreateSchema,
                       QuestionQuerySchema, QuestionSchema)
from .auth import current_user_id
from .materials import get_own_material

blp = Blueprint("questions", __name__, url_prefix="/api/questions", description="문제 조회·저장·채점")
AUTH = [{"bearerAuth": []}]


def get_visible_question(question_id: int) -> Question:
    question = db.session.get(Question, question_id)
    if question is None or not question.visible_to(current_user_id()):
        abort(404, message="문제를 찾을 수 없습니다.")
    return question


@blp.route("")
class Questions(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH, description="공용 문제와 내 자료로 만든 문제를 시대별로 무작위 조회한다. 정답은 포함하지 않는다.")
    @blp.arguments(QuestionQuerySchema, location="query")
    @blp.response(200, QuestionSchema(many=True))
    def get(self, query):
        from ..models import StudyMaterial

        stmt = (
            db.select(Question)
            .outerjoin(StudyMaterial, Question.material_id == StudyMaterial.id)
            .where(db.or_(Question.material_id.is_(None), StudyMaterial.user_id == current_user_id()))
        )
        if query.get("period"):
            stmt = stmt.where(Question.period == query["period"])
        stmt = stmt.order_by(db.func.random()).limit(query["limit"])
        return db.session.scalars(stmt).all()

    @blp.doc(security=AUTH, description="AI가 만든 문제를 내 학습 자료에 연결해 저장한다.")
    @blp.arguments(QuestionCreateSchema)
    @blp.response(201, QuestionSchema)
    def post(self, data):
        get_own_material(data["material_id"])
        c1, c2, c3, c4 = data.pop("choices")
        question = Question(choice1=c1, choice2=c2, choice3=c3, choice4=c4, **data)
        db.session.add(question)
        db.session.commit()
        return question


@blp.route("/<int:question_id>")
class QuestionDetail(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH)
    @blp.response(200, QuestionSchema)
    def get(self, question_id):
        return get_visible_question(question_id)


@blp.route("/<int:question_id>/explanation")
class QuestionExplanation(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH, description="내 자료로 만든 문제의 해설을 갱신한다. 공용 문제는 수정할 수 없다.")
    @blp.arguments(ExplanationSchema)
    @blp.response(204)
    def put(self, data, question_id):
        question = get_visible_question(question_id)
        if question.material_id is None:
            abort(403, message="공용 문제는 수정할 수 없습니다.")
        question.explanation = data["explanation"]
        db.session.commit()


@blp.route("/<int:question_id>/answers")
class QuestionAnswers(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH, description="답을 제출하면 서버가 채점하고 기록한다. 틀린 답은 오답노트에 쌓인다.")
    @blp.arguments(AnswerSubmitSchema)
    @blp.response(201, AnswerResultSchema)
    def post(self, data, question_id):
        question = get_visible_question(question_id)
        is_correct = data["choice"] == question.answer
        record = UserAnswer(
            user_id=current_user_id(),
            question_id=question.id,
            user_choice=data["choice"],
            is_correct=is_correct,
        )
        db.session.add(record)
        db.session.commit()
        return {
            "answer_id": record.id,
            "is_correct": is_correct,
            "correct_answer": question.answer,
            "explanation": question.explanation,
        }
