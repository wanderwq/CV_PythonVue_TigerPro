"""Open API → 控制台 /api/* 桥接（AppKey + Scope 后以服务账号 JWT 内调）。"""
from __future__ import annotations

from flask import Response, current_app, g, request
from services.asset_access import ENV_OWNER, key_owner
from flask_jwt_extended import create_access_token

from models import User
from security_open import (
    current_open_app,
    current_request_id,
    open_error,
    require_open_scope,
)
from services.openapi_catalog import OWN_SCOPES, app_allows_endpoint, resolve_api_endpoint
from services import metrics_registry as metrics

BRIDGE_USER = "openapi_bridge"


def _service_token() -> str | None:
    user = User.query.filter_by(username=BRIDGE_USER, del_flag="0").first()
    if user is None or user.status != "0":
        return None
    return create_access_token(identity=str(user.id))


def _forward_headers(token: str) -> dict:
    skip = {
        "host", "content-length", "authorization", "x-api-key", "x-app-id",
        "connection", "transfer-encoding",
        "x-org-id",
    }
    headers = {}
    for k, v in request.headers:
        if k.lower() in skip:
            continue
        headers[k] = v
    headers["Authorization"] = f"Bearer {token}"
    headers["X-OpenAPI-Bridge"] = "1"
    headers["X-Request-Id"] = current_request_id()
    app = current_open_app()
    if app:
        headers["X-Open-App-Id"] = app.app_id
    return headers


def handle_bridge(subpath: str):
    """将 /openapi/v1/x/<subpath> 转到 /api/<subpath>。"""
    api_path = "/api/" + (subpath or "").lstrip("/")
    method = request.method.upper()
    endpoint = resolve_api_endpoint(method, api_path)

    if endpoint is None:
        # Unknown/encoded aliases must not skip the non-bridgeable registry.
        return open_error(403, 403, "该接口未登记为可桥接资源", "forbidden")

    if not endpoint.get("bridgeable", False):
        return open_error(403, 403, f"该接口不可通过 Open API 桥接：{api_path}", "forbidden")

    app = current_open_app()
    owned = app.scope_list() if app else []
    if not app_allows_endpoint(owned, endpoint):
        need = OWN_SCOPES.get((method, endpoint["path"])) or endpoint.get("scope") or f"domain:{endpoint.get('domain')}"
        return open_error(
            403, 403,
            f"缺少能力授权：需要 {need}",
            "forbidden",
        )

    key = g.get("open_api_key")
    if not key or key.app_pk != app.id:
        return open_error(403, 403, "缺少接入密钥身份", "forbidden")
    token = _service_token()
    if not token:
        return open_error(503, 503, "桥接服务账号 openapi_bridge 未就绪，请重启后端以写入种子", "unavailable")

    headers = _forward_headers(token)
    client = current_app.test_client()
    # Forward the original boundary and bytes together. Rebuilding FileStorage
    # tuples loses repeated fields and can interpret a client filename as a path.
    body = request.get_data(cache=False) if method not in ("GET", "HEAD") else None
    try:
        resp = client.open(
            api_path,
            method=method,
            data=body,
            headers=headers,
            environ_overrides={ENV_OWNER: key_owner(key)},
            query_string=request.query_string.decode("latin-1"),
        )
    except Exception as e:  # noqa: BLE001
        return open_error(502, 502, f"桥接调用失败：{e}", "bad_gateway")

    metrics.incr(
        "tigerpro_open_bridge",
        domain=endpoint.get("domain") or "other",
        status=str(resp.status_code),
    )

    out = Response(resp.get_data(), status=resp.status_code)
    # 透传内容类型
    ctype = resp.headers.get("Content-Type")
    if ctype:
        out.headers["Content-Type"] = ctype
    out.headers["X-Request-Id"] = current_request_id()
    out.headers["X-OpenAPI-Bridge-Path"] = api_path
    # 流式 / MJPEG 等
    for h in ("Content-Disposition", "Cache-Control", "Accept-Ranges"):
        if resp.headers.get(h):
            out.headers[h] = resp.headers.get(h)
    return out


def register_bridge_routes(bp):
    """挂到 openapi_v1_bp。先走 AppKey 鉴权（空 scope），再按接口鉴权。"""

    @bp.route("/x/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    @require_open_scope("")
    def openapi_bridge(subpath):
        return handle_bridge(subpath)

    @bp.get("/catalog")
    @require_open_scope("")
    def openapi_catalog_view():
        from security_open import open_ok
        from services.openapi_catalog import catalog_stats, list_domains
        from services.openapi_catalog import app_allows_endpoint

        app = current_open_app()
        owned = app.scope_list() if app else []
        domains = []
        for d in list_domains():
            eps = []
            for e in d["endpoints"]:
                if not e.get("bridgeable"):
                    continue
                eps.append({
                    **{k: e[k] for k in (
                        "method", "path", "openPath", "scope", "summary", "bridgeable"
                    )},
                    "granted": app_allows_endpoint(owned, e),
                    "ownScope": OWN_SCOPES.get((e["method"], e["path"])),
                })
            domains.append({
                "id": d["id"],
                "label": d["label"],
                "risk": d["risk"],
                "domainScope": d["domainScope"],
                "domainGranted": (
                    f"domain:{d['id']}" in owned or "*" in owned or "*:*:*" in owned
                ),
                "bridgeableCount": d["bridgeableCount"],
                "endpoints": eps,
            })
        return open_ok({"stats": catalog_stats(), "domains": domains, "scopes": owned})
