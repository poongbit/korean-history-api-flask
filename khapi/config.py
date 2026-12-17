"""환경 변수 기반 설정.

로컬에서는 .env 파일, Vercel에서는 프로젝트 환경 변수에서 값을 읽는다.
"""
import hashlib
import os
from datetime import timedelta

from dotenv import load_dotenv

# Config 클래스 속성은 import 시점에 계산되므로 .env를 그보다 먼저 읽어야 한다.
load_dotenv()


def _database_url() -> str:
    return _database_url_from(os.getenv("DATABASE_URL") or "sqlite:///local.db")


def _database_url_from(url: str) -> str:
    # 일부 호스팅 서비스는 postgres:// 형식을 주지만 SQLAlchemy는 postgresql:// 를 요구한다.
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def _engine_options(url: str) -> dict:
    options = {
        # 서버리스 환경에서는 오래 쉰 연결이 끊겨 있을 수 있어 사용 전에 확인한다.
        "pool_pre_ping": True,
        "pool_recycle": 300,
    }
    if url.startswith("postgresql"):
        # Neon 등의 연결 풀러(PgBouncer)는 서버 측 prepared statement와 충돌할 수 있어 끈다.
        options["connect_args"] = {"prepare_threshold": None}
    return options


def _jwt_secret(db_url: str) -> str:
    """JWT 서명 키. JWT_SECRET_KEY가 있으면 그 값을 쓴다.

    없으면서 운영 DB(Postgres)를 쓰면, 비밀값인 DB 접속 주소에서 키를 파생한다.
    누구도 키를 직접 다루지 않아도 되지만, DB 비밀번호를 바꾸면 기존 로그인 토큰이 모두 무효가 된다.
    """
    if os.getenv("JWT_SECRET_KEY"):
        return os.environ["JWT_SECRET_KEY"]
    if db_url.startswith("postgresql"):
        return hashlib.sha256(f"khapi-jwt-signing:{db_url}".encode()).hexdigest()
    return "dev-only-change-me"


class Config:
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_ENGINE_OPTIONS = _engine_options(SQLALCHEMY_DATABASE_URI)

    JWT_SECRET_KEY = _jwt_secret(SQLALCHEMY_DATABASE_URI)
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=int(os.getenv("JWT_EXPIRES_HOURS", "12")))

    # 쉼표로 구분한 허용 출처. 비워 두면 다른 출처의 브라우저 요청을 막는다.
    CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

    # 파일 저장: local(개발용) 또는 s3(AWS S3, Cloudflare R2 등 S3 호환 저장소)
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")
    UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
    S3_BUCKET = os.getenv("S3_BUCKET")
    S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL")  # R2 등 AWS가 아닌 경우에만
    S3_REGION = os.getenv("S3_REGION", "ap-northeast-2")
    S3_PUBLIC_BASE_URL = os.getenv("S3_PUBLIC_BASE_URL")  # 공개 URL 접두사
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 업로드 최대 10MB

    # OpenAPI 문서 (/docs 에서 Swagger UI)
    API_TITLE = "한국史記꾼 학습 기록 API"
    API_VERSION = "2.0.0"
    OPENAPI_VERSION = "3.0.3"
    OPENAPI_URL_PREFIX = "/"
    OPENAPI_JSON_PATH = "openapi.json"
    OPENAPI_SWAGGER_UI_PATH = "/docs"
    OPENAPI_SWAGGER_UI_URL = "https://cdn.jsdelivr.net/npm/swagger-ui-dist/"
    API_SPEC_OPTIONS = {
        "components": {
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
            }
        }
    }


class TestConfig(Config):
    TESTING = True
    # TEST_DATABASE_URL을 주면 실제 Postgres로 테스트한다 (비어 있으면 메모리 SQLite).
    SQLALCHEMY_DATABASE_URI = (
        _database_url_from(os.getenv("TEST_DATABASE_URL")) if os.getenv("TEST_DATABASE_URL")
        else "sqlite:///:memory:"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {}
    JWT_SECRET_KEY = "test-secret-key-with-enough-length-0123456789"
    STORAGE_BACKEND = "local"
