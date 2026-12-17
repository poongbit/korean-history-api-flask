"""학습 자료 (원본의 save-summary, save-note-ocr, save-note-analysis(-complete),
get-note-analysis(-detail), get-latest-material-id, delete-note-analysis 를 하나로 정리)."""
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import Blueprint, abort

from ..extensions import db
from ..models import StudyMaterial
from ..schemas import MaterialCreateSchema, MaterialQuerySchema, MaterialSchema, MaterialUpdateSchema
from .auth import current_user_id

blp = Blueprint("materials", __name__, url_prefix="/api/materials", description="필기 분석·요약 자료")
AUTH = [{"bearerAuth": []}]


def get_own_material(material_id: int) -> StudyMaterial:
    material = db.session.get(StudyMaterial, material_id)
    # 남의 자료는 존재 여부도 드러내지 않도록 403이 아니라 404로 돌려준다.
    if material is None or material.user_id != current_user_id():
        abort(404, message="학습 자료를 찾을 수 없습니다.")
    return material


@blp.route("")
class Materials(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH)
    @blp.arguments(MaterialQuerySchema, location="query")
    @blp.response(200, MaterialSchema(many=True))
    def get(self, query):
        stmt = db.select(StudyMaterial).filter_by(user_id=current_user_id())
        if query.get("type"):
            stmt = stmt.filter_by(analysis_type=query["type"])
        stmt = stmt.order_by(StudyMaterial.uploaded_at.desc(), StudyMaterial.id.desc()).limit(query["limit"])
        return db.session.scalars(stmt).all()

    @blp.doc(security=AUTH)
    @blp.arguments(MaterialCreateSchema)
    @blp.response(201, MaterialSchema)
    def post(self, data):
        material = StudyMaterial(user_id=current_user_id(), **data)
        db.session.add(material)
        db.session.commit()
        return material


@blp.route("/latest")
class LatestMaterial(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH)
    @blp.response(200, MaterialSchema)
    def get(self):
        stmt = (
            db.select(StudyMaterial)
            .filter_by(user_id=current_user_id())
            .order_by(StudyMaterial.uploaded_at.desc(), StudyMaterial.id.desc())
            .limit(1)
        )
        material = db.session.scalar(stmt)
        if material is None:
            abort(404, message="저장된 학습 자료가 없습니다.")
        return material


@blp.route("/<int:material_id>")
class MaterialDetail(MethodView):
    decorators = [jwt_required()]

    @blp.doc(security=AUTH)
    @blp.response(200, MaterialSchema)
    def get(self, material_id):
        return get_own_material(material_id)

    @blp.doc(security=AUTH)
    @blp.arguments(MaterialUpdateSchema)
    @blp.response(200, MaterialSchema)
    def patch(self, data, material_id):
        material = get_own_material(material_id)
        for key, value in data.items():
            setattr(material, key, value)
        db.session.commit()
        return material

    @blp.doc(security=AUTH)
    @blp.response(204)
    def delete(self, material_id):
        material = get_own_material(material_id)
        db.session.delete(material)
        db.session.commit()
