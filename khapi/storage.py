"""파일 저장소.

원본은 서버 디스크(./uploads, ./static/audio)에 파일을 썼고, 재배포하면 파일이 사라졌다.
서버리스(Vercel)에는 쓸 수 있는 영구 디스크가 없으므로 운영에서는 S3 호환 저장소를 쓴다.
"""
import os
import uuid
from pathlib import Path

from flask import current_app, url_for
from flask_smorest import abort

ALLOWED = {
    "images": {".jpg", ".jpeg", ".png", ".webp"},
    "audio": {".wav", ".mp3", ".m4a"},
}


def _make_key(kind: str, user_id: int, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED[kind]:
        abort(400, message=f"허용하지 않는 파일 형식입니다: {ext or '(없음)'}")
    # 원래 파일명은 경로에 쓰지 않는다 (경로 조작·중복 방지).
    return f"{kind}/{user_id}/{uuid.uuid4().hex}{ext}"


def save_upload(kind: str, user_id: int, file_storage) -> dict:
    cfg = current_app.config
    key = _make_key(kind, user_id, file_storage.filename or "")
    backend = cfg["STORAGE_BACKEND"]

    if backend == "s3":
        if not cfg.get("S3_BUCKET") or not cfg.get("S3_PUBLIC_BASE_URL"):
            abort(503, message="파일 저장소가 설정되지 않았습니다.")
        import boto3  # 로컬 개발에서는 필요 없으므로 늦게 불러온다

        client = boto3.client(
            "s3",
            endpoint_url=cfg.get("S3_ENDPOINT_URL") or None,
            region_name=cfg.get("S3_REGION"),
        )
        client.upload_fileobj(
            file_storage.stream,
            cfg["S3_BUCKET"],
            key,
            ExtraArgs={"ContentType": file_storage.mimetype or "application/octet-stream"},
        )
        url = f"{cfg['S3_PUBLIC_BASE_URL'].rstrip('/')}/{key}"

    elif backend == "local":
        if os.getenv("VERCEL"):
            # Vercel 함수의 디스크는 요청이 끝나면 사라진다. 조용히 잃어버리느니 거절한다.
            abort(503, message="파일 저장소가 설정되지 않았습니다. STORAGE_BACKEND=s3 로 설정하세요.")
        dest = Path(cfg["UPLOAD_DIR"]) / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        file_storage.save(dest)
        url = url_for("local_files.serve_local", key=key, _external=True)

    else:
        abort(503, message=f"알 수 없는 저장소 설정입니다: {backend}")

    return {"url": url, "key": key, "original_name": file_storage.filename}
