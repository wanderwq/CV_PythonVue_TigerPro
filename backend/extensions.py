from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
from flask import jsonify
from flask_jwt_extended import JWTManager

db = SQLAlchemy()
cors = CORS()
jwt = JWTManager()


def configure_jwt_revocations(entries):
    """Load incident revocations once per worker after the app's environment is loaded."""
    revoked = frozenset(entries.split())

    @jwt.token_in_blocklist_loader
    def is_revoked(_header, claims):
        return (claims.get("jti") in revoked
                or f"{claims.get('sub')}:{claims.get('iat')}" in revoked)

    @jwt.revoked_token_loader
    def revoked_response(_header, _claims):
        return jsonify(code=401, message="令牌已撤销，请重新登录"), 401
