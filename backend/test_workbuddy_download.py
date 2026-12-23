"""WorkBuddy downloads require a console session but no key management role."""

import importlib.util
import secrets
from pathlib import Path
from zipfile import ZipFile

import pytest
from flask import Flask, g
from flask_jwt_extended import create_access_token

from extensions import jwt

spec = importlib.util.spec_from_file_location(
    "auth_download", Path(__file__).parent / "routes/auth.py"
)
auth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth)
URL = "/api/auth/downloads/workbuddy/"


@pytest.fixture
def download(tmp_path):
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        BASE_DIR=str(tmp_path / "backend"),
        JWT_SECRET_KEY=secrets.token_hex(32),
    )
    jwt.init_app(app)
    app.register_blueprint(auth.auth_bp)

    @app.before_request
    def fixture_user():
        g.current_user = object()

    with app.app_context():
        token = create_access_token(identity="42")
    folder = tmp_path / "var" / "downloads"
    folder.mkdir(parents=True)
    return app.test_client(), {"Authorization": f"Bearer {token}"}, folder


def test_console_download(download):
    web, headers, folder = download
    release = folder / "ai-platform-workbuddy-2.3.zip"
    with ZipFile(release, "w") as archive:
        archive.writestr("ai-platform/SKILL.md", "fixture")
    assert web.get(URL + "2.3").status_code == 401
    with web.get(URL + "2.3", headers=headers) as response:
        assert response.status_code == 200
        assert response.mimetype == "application/zip"
        assert (
            response.headers["Content-Disposition"]
            == f"attachment; filename={release.name}"
        )
        assert response.cache_control.private and response.cache_control.no_store
        assert response.data == release.read_bytes()


def test_reject_missing_version_or_symlink(download, tmp_path):
    web, headers, folder = download
    unrelated = tmp_path / "other"
    unrelated.write_bytes(b"other")
    (folder / "ai-platform-workbuddy-2.3.zip").symlink_to(unrelated)
    for version in ("2.3", "9.9", "latest", "2.3.zip", "..%2Fother"):
        assert web.get(URL + version, headers=headers).status_code == 404
