from flask.views import MethodView
from flask_jwt_extended import create_access_token, get_jwt_identity, jwt_required
from flask_smorest import Blueprint, abort

from ..extensions import db
from ..models import User
from ..schemas import CredentialsSchema, TokenSchema, UserSchema

blp = Blueprint("auth", __name__, url_prefix="/api/auth", description="회원가입과 로그인")


def current_user_id() -> int:
    return int(get_jwt_identity())


@blp.route("/register")
class Register(MethodView):
    @blp.arguments(CredentialsSchema)
    @blp.response(201, UserSchema)
    def post(self, data):
        if db.session.scalar(db.select(User).filter_by(username=data["username"])):
            abort(409, message="이미 사용 중인 아이디입니다.")
        user = User(username=data["username"])
        user.set_password(data["password"])
        db.session.add(user)
        db.session.commit()
        return user


@blp.route("/login")
class Login(MethodView):
    @blp.arguments(CredentialsSchema)
    @blp.response(200, TokenSchema)
    def post(self, data):
        user = db.session.scalar(db.select(User).filter_by(username=data["username"]))
        # 아이디가 없는지 비밀번호가 틀렸는지 구분해서 알려주지 않는다.
        if user is None or not user.check_password(data["password"]):
            abort(401, message="아이디 또는 비밀번호가 올바르지 않습니다.")
        return {"access_token": create_access_token(identity=str(user.id))}


@blp.route("/me")
class Me(MethodView):
    @jwt_required()
    @blp.doc(security=[{"bearerAuth": []}])
    @blp.response(200, UserSchema)
    def get(self):
        return db.get_or_404(User, current_user_id())
