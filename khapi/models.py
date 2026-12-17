"""DB 모델.

원본(2025, MySQL 직접 SQL)의 테이블 3개(study_materials, questions, user_answers)를
그대로 옮기고, 인증을 위해 users 테이블을 추가했다.
"""
from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class StudyMaterial(db.Model):
    """필기 이미지에서 만든 학습 자료 (OCR 원문, 요약, 음성)."""

    __tablename__ = "study_materials"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name = db.Column(db.String(255), nullable=False)
    image_url = db.Column(db.String(1024))
    # summary: 요약만 / note_analysis: OCR + 요약 / ocr_only: 요약 전 임시 저장
    analysis_type = db.Column(db.String(20), nullable=False, default="summary", index=True)
    ocr_text = db.Column(db.Text)
    summary = db.Column(db.Text)
    tts_audio_url = db.Column(db.String(1024))
    voice_style = db.Column(db.String(50))
    speed = db.Column(db.String(20))
    duration = db.Column(db.Integer)  # 요약 음성 길이(분)
    length_option = db.Column(db.String(20))
    uploaded_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    questions = db.relationship("Question", back_populates="material", passive_deletes=True)


class Question(db.Model):
    """4지선다 문제. material_id가 없으면 모든 사용자가 푸는 공용 문제다."""

    __tablename__ = "questions"

    id = db.Column(db.Integer, primary_key=True)
    material_id = db.Column(db.Integer, db.ForeignKey("study_materials.id", ondelete="CASCADE"), index=True)
    question_text = db.Column(db.Text, nullable=False)
    choice1 = db.Column(db.Text, nullable=False)
    choice2 = db.Column(db.Text, nullable=False)
    choice3 = db.Column(db.Text, nullable=False)
    choice4 = db.Column(db.Text, nullable=False)
    answer = db.Column(db.SmallInteger, nullable=False)  # 1~4
    explanation = db.Column(db.Text)
    period = db.Column(db.String(30), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    material = db.relationship("StudyMaterial", back_populates="questions")

    @property
    def choices(self) -> list[str]:
        return [self.choice1, self.choice2, self.choice3, self.choice4]

    def visible_to(self, user_id: int) -> bool:
        return self.material_id is None or self.material.user_id == user_id


class UserAnswer(db.Model):
    """풀이 기록. is_correct가 거짓인 행이 오답노트가 된다."""

    __tablename__ = "user_answers"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    user_choice = db.Column(db.SmallInteger, nullable=False)
    is_correct = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    question = db.relationship("Question")

    # 오답노트 조회(user_id + is_correct + 최신순)에 맞춘 복합 인덱스
    __table_args__ = (db.Index("ix_user_answers_wrong_notes", "user_id", "is_correct", "created_at"),)


class Document(db.Model):
    """검색 대상 한국사 문단. 2025년 Azure AI Search 인덱스의 필드 구성을 그대로 따른다."""

    __tablename__ = "documents"

    id = db.Column(db.String(64), primary_key=True)  # 예: baekje-002
    title = db.Column(db.String(200), nullable=False)
    category = db.Column(db.String(30), nullable=False, index=True)  # 시대
    tags = db.Column(db.JSON, nullable=False, default=list)  # 문자열이 아니라 진짜 배열
    content = db.Column(db.Text, nullable=False)
    sourcepage = db.Column(db.String(200))

    def to_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "category": self.category,
            "tags": list(self.tags or []), "content": self.content, "sourcepage": self.sourcepage,
        }


class GenerationLog(db.Model):
    """문제 생성 호출 기록. 사용량 제한(비용 관리)과 품질 점검에 쓴다."""

    __tablename__ = "generation_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    topic = db.Column(db.String(200), nullable=False)
    model = db.Column(db.String(100))
    source_ids = db.Column(db.JSON, nullable=False, default=list)  # 근거로 준 문단
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id", ondelete="SET NULL"))
    status = db.Column(db.String(20), nullable=False)  # ok / off_topic / invalid / error
    grounding = db.Column(db.Float)
    input_tokens = db.Column(db.Integer, nullable=False, default=0)
    output_tokens = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)
