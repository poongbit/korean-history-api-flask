"""오답노트 (원본의 get-wrong-answers, get-next-wrong-question, delete-wrong-answer)."""
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import Blueprint, abort

from ..extensions import db
from ..models import Question, UserAnswer
from ..schemas import WrongNoteSchema
from .auth import current_user_id

blp = Blueprint("wrong_notes", __name__, url_prefix="/api/wrong-notes", description="오답노트")
AUTH = [{"bearerAuth": []}]


def _wrong_notes_query():
    return (
        db.select(UserAnswer, Question)
        .join(Question, UserAnswer.question_id == Question.id)
        .where(UserAnswer.user_id == current_user_id(), UserAnswer.is_correct.is_(False))
        .order_by(UserAnswer.created_at.desc(), UserAnswer.id.desc())
    )


def _to_note(answer: UserAnswer, question: Question) -> dict:
    return {
        "answer_id": answer.id,
        "question_id": question.id,
        "question_text": question.question_text,
        "choices": question.choices,
        "correct_answer": question.answer,
        "user_choice": answer.user_choice,
        "explanation": question.explanation,
        "period": question.period,
        "created_at": answer.created_at,
    }


@blp.route("")
class WrongNotes(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH)
    @blp.response(200, WrongNoteSchema(many=True))
    def get(self):
        return [_to_note(a, q) for a, q in db.session.execute(_wrong_notes_query()).all()]


@blp.route("/next")
class NextWrongNote(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH, description="가장 최근 오답 하나를 돌려준다. 다시 풀기 화면용.")
    @blp.response(200, WrongNoteSchema)
    def get(self):
        row = db.session.execute(_wrong_notes_query().limit(1)).first()
        if row is None:
            abort(404, message="남은 오답이 없습니다.")
        return _to_note(*row)


@blp.route("/<int:answer_id>")
class WrongNoteDetail(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH)
    @blp.response(204)
    def delete(self, answer_id):
        answer = db.session.get(UserAnswer, answer_id)
        if answer is None or answer.user_id != current_user_id() or answer.is_correct:
            abort(404, message="삭제할 오답을 찾을 수 없습니다.")
        db.session.delete(answer)
        db.session.commit()
