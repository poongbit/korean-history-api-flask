"""파일 업로드 (원본의 upload-note-image, upload-tts-audio)."""
from pathlib import Path

from flask import Blueprint as FlaskBlueprint
from flask import abort as flask_abort
from flask import current_app, request, send_from_directory
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import Blueprint, abort

from ..schemas import UploadResultSchema
from ..storage import save_upload
from .auth import current_user_id

blp = Blueprint("files", __name__, url_prefix="/api/files", description="필기 이미지·음성 파일 업로드")
AUTH = [{"bearerAuth": []}]
UPLOAD_DOC = {
    "requestBody": {
        "content": {
            "multipart/form-data": {
                "schema": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}
            }
        }
    }
}


def _handle(kind: str):
    file = request.files.get("file")
    if file is None or not file.filename:
        abort(400, message="file 필드로 파일을 보내 주세요.")
    return save_upload(kind, current_user_id(), file)


@blp.route("/images")
class ImageUpload(MethodView):
    @jwt_required()
    @blp.doc(security=AUTH, **UPLOAD_DOC)
    @blp.response(201, UploadResultSchema)
    def post(self):
        return _handle("images")


@blp.route("/audio")
class AudioUpload(MethodView):
    @jwt_required()
    @blp.doc(security=AUTH, **UPLOAD_DOC)
    @blp.response(201, UploadResultSchema)
    def post(self):
        return _handle("audio")


# 개발용 파일 제공 경로는 API 문서에 노출하지 않도록 일반 Flask 블루프린트에 둔다.
local_files = FlaskBlueprint("local_files", __name__, url_prefix="/api/files/local")


@local_files.get("/<path:key>")
def serve_local(key):
    """로컬 개발용 파일 제공. 운영(S3)에서는 저장소의 공개 URL을 쓴다."""
    if current_app.config["STORAGE_BACKEND"] != "local":
        flask_abort(404)
    return send_from_directory(Path(current_app.config["UPLOAD_DIR"]).resolve(), key)
