"""한국史記꾼 학습 기록 API (Flask 재구축판)."""
import logging
import os
from pathlib import Path

import click
from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from .config import Config
from .extensions import api, cors, db, jwt, migrate

log = logging.getLogger(__name__)


def create_app(config_object=None) -> Flask:
    if not logging.getLogger().handlers:
        # Vercel·gunicorn 로그에 앱 경고가 보이도록 표준 출력으로 보낸다
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    app.config.from_object(config_object or Config)
    app.json.ensure_ascii = False  # 한글을 \uXXXX 대신 그대로 내려준다

    db.init_app(app)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        _enable_sqlite_foreign_keys(app)
    migrate.init_app(app, db, directory=MIGRATIONS_DIR)
    jwt.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})
    api.init_app(app)

    from .routes import BLUEPRINTS

    for blp in BLUEPRINTS:
        api.register_blueprint(blp)

    from .routes.files import local_files

    app.register_blueprint(local_files)

    _register_error_handlers(app)
    _register_jwt_handlers()
    _register_cli(app)

    if os.getenv("AUTO_MIGRATE", "").lower() in {"1", "true", "yes"}:
        _auto_migrate(app)

    @app.get("/api/health")
    def health():
        db.session.execute(db.text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/")
    def index():
        return {"name": app.config["API_TITLE"], "docs": "/docs"}

    return app


MIGRATIONS_DIR = str(Path(__file__).resolve().parent.parent / "migrations")


def _auto_migrate(app: Flask) -> None:
    """서버가 뜰 때 스키마를 최신으로 맞추고 공용 샘플 문제를 넣는다.

    Vercel에서는 배포 뒤 명령을 따로 실행할 곳이 없어서, AUTO_MIGRATE=1이면 콜드 스타트 때 처리한다.
    이미 최신이면 버전 확인만 하고 끝난다. 동시에 여러 인스턴스가 떠도 Postgres advisory lock으로
    한 번에 하나만 실행한다.
    """
    from flask_migrate import upgrade

    with app.app_context():
        # 잠금은 전용 연결에 건다. 세션 연결은 commit 뒤 풀로 돌아가 다른 연결로 바뀔 수 있어서
        # 같은 세션으로 잠그고 풀면 잠금이 엉뚱한 연결에 남을 수 있다.
        lock_conn = db.engine.connect() if db.engine.dialect.name == "postgresql" else None
        try:
            if lock_conn is not None:
                lock_conn.execute(db.text("SELECT pg_advisory_lock(727001)"))
            upgrade(directory=MIGRATIONS_DIR)
            added = seed_questions()
            from .documents import seed_documents

            doc_added, doc_updated = seed_documents()
            log.info("자동 마이그레이션 완료: 샘플 문제 %d개, 검색 문단 추가 %d·갱신 %d",
                     added, doc_added, doc_updated)
        finally:
            db.session.remove()
            if lock_conn is not None:
                lock_conn.execute(db.text("SELECT pg_advisory_unlock(727001)"))
                lock_conn.close()


def seed_questions() -> int:
    from .models import Question
    from .seed_data import QUESTIONS

    added = 0
    for item in QUESTIONS:
        exists = db.session.scalar(
            db.select(Question).filter_by(material_id=None, question_text=item["question_text"])
        )
        if exists:
            continue
        c1, c2, c3, c4 = item["choices"]
        db.session.add(Question(
            material_id=None, question_text=item["question_text"],
            choice1=c1, choice2=c2, choice3=c3, choice4=c4,
            answer=item["answer"], explanation=item["explanation"], period=item["period"],
        ))
        added += 1
    db.session.commit()
    return added


def _enable_sqlite_foreign_keys(app: Flask) -> None:
    """SQLite는 기본으로 외래 키(ON DELETE CASCADE)를 지키지 않으므로 연결마다 켠다."""
    from sqlalchemy import event

    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _fk_on(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()


def _error(status: int, message: str):
    return jsonify({"code": status, "message": message}), status


def _register_error_handlers(app: Flask) -> None:
    # flask-smorest가 abort()와 검증 오류(422)를 JSON으로 처리한다.
    # 그 밖의 예외는 내부 메시지를 숨기고 500으로 돌려준다 (원본은 str(e)를 200으로 노출했다).
    @app.errorhandler(Exception)
    def handle_unexpected(err):
        if isinstance(err, HTTPException):
            return _error(err.code, err.description)
        db.session.rollback()
        log.exception("처리하지 못한 오류")
        return _error(500, "서버 내부 오류가 발생했습니다.")


def _register_jwt_handlers() -> None:
    @jwt.unauthorized_loader
    def missing(reason):
        return _error(401, "로그인이 필요합니다.")

    @jwt.invalid_token_loader
    def invalid(reason):
        return _error(401, "토큰이 올바르지 않습니다.")

    @jwt.expired_token_loader
    def expired(header, payload):
        return _error(401, "토큰이 만료되었습니다. 다시 로그인하세요.")


def _register_cli(app: Flask) -> None:
    @app.cli.command("seed")
    def seed():
        """공용 샘플 문제를 넣는다. 이미 있는 문제는 건너뛴다."""
        from .seed_data import QUESTIONS

        from .documents import seed_documents

        added = seed_questions()
        click.echo(f"공용 문제 {added}개 추가 (전체 샘플 {len(QUESTIONS)}개)")
        doc_added, doc_updated = seed_documents()
        click.echo(f"검색 문단 {doc_added}개 추가, {doc_updated}개 갱신")
