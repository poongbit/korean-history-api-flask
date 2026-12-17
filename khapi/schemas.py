"""요청·응답 스키마. 검증 실패는 422로 돌려준다."""
from marshmallow import Schema, fields, validate

PERIODS = ["선사", "고조선", "삼국", "남북국", "고려", "조선", "근대", "현대"]
ANALYSIS_TYPES = ["summary", "note_analysis", "ocr_only"]


class CredentialsSchema(Schema):
    username = fields.String(required=True, validate=validate.Length(min=3, max=50))
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=8, max=128))


class TokenSchema(Schema):
    access_token = fields.String()


class UserSchema(Schema):
    id = fields.Integer()
    username = fields.String()
    created_at = fields.DateTime()


class MaterialCreateSchema(Schema):
    file_name = fields.String(required=True, validate=validate.Length(min=1, max=255))
    image_url = fields.String(validate=validate.Length(max=1024))
    analysis_type = fields.String(load_default="summary", validate=validate.OneOf(ANALYSIS_TYPES))
    ocr_text = fields.String()
    summary = fields.String()
    tts_audio_url = fields.String(validate=validate.Length(max=1024))
    voice_style = fields.String(validate=validate.Length(max=50))
    speed = fields.String(validate=validate.Length(max=20))
    duration = fields.Integer(validate=validate.OneOf([1, 3, 5]))
    length_option = fields.String(validate=validate.Length(max=20))


class MaterialUpdateSchema(MaterialCreateSchema):
    """OCR만 먼저 저장한 뒤 요약·음성을 채울 때 쓴다. 모든 필드가 선택이다."""

    file_name = fields.String(validate=validate.Length(min=1, max=255))
    analysis_type = fields.String(validate=validate.OneOf(ANALYSIS_TYPES))


class MaterialSchema(MaterialCreateSchema):
    id = fields.Integer()
    uploaded_at = fields.DateTime()


class MaterialQuerySchema(Schema):
    type = fields.String(validate=validate.OneOf(ANALYSIS_TYPES))
    limit = fields.Integer(load_default=20, validate=validate.Range(min=1, max=100))


class QuestionCreateSchema(Schema):
    material_id = fields.Integer(required=True)
    question_text = fields.String(required=True, validate=validate.Length(min=1))
    choices = fields.List(fields.String(validate=validate.Length(min=1)), required=True,
                          validate=validate.Length(equal=4))
    answer = fields.Integer(required=True, validate=validate.Range(min=1, max=4))
    explanation = fields.String()
    period = fields.String(required=True, validate=validate.OneOf(PERIODS))


class QuestionSchema(Schema):
    """풀기 전 화면용. 정답과 해설은 내려주지 않는다."""

    id = fields.Integer()
    material_id = fields.Integer(allow_none=True)
    question_text = fields.String()
    choices = fields.List(fields.String())
    period = fields.String()


class QuestionQuerySchema(Schema):
    period = fields.String(validate=validate.OneOf(PERIODS))
    limit = fields.Integer(load_default=5, validate=validate.Range(min=1, max=20))


class ExplanationSchema(Schema):
    explanation = fields.String(required=True, validate=validate.Length(min=1))


class AnswerSubmitSchema(Schema):
    choice = fields.Integer(required=True, validate=validate.Range(min=1, max=4))


class AnswerResultSchema(Schema):
    answer_id = fields.Integer()
    is_correct = fields.Boolean()
    correct_answer = fields.Integer()
    explanation = fields.String(allow_none=True)


class WrongNoteSchema(Schema):
    answer_id = fields.Integer()
    question_id = fields.Integer()
    question_text = fields.String()
    choices = fields.List(fields.String())
    correct_answer = fields.Integer()
    user_choice = fields.Integer()
    explanation = fields.String(allow_none=True)
    period = fields.String()
    created_at = fields.DateTime()


class UploadResultSchema(Schema):
    url = fields.String()
    key = fields.String()
    original_name = fields.String()
