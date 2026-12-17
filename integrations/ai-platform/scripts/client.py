"""Small, dependency-free client for the platform's Open API."""
import base64
import getpass
import hashlib
import hmac
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import time
from urllib.parse import urlsplit
import uuid
import warnings

ROOT = Path(__file__).resolve().parents[1]
CONFIG = Path.home() / ".config" / "ai-platform"
RESULTS = Path.home() / "AI-Platform-Results"
LIMIT = 24 * 1024 * 1024


class Error(Exception):
    pass


def profile():
    path = ROOT / "assets" / "connection.json"
    if not path.is_file():
        path = CONFIG / "connection.json"
    if not path.is_file():
        raise Error("缺少连接配置。请使用已配置的技能包，或在 ~/.config/ai-platform/connection.json 配置 endpoints 和 sha256。")
    data = json.loads(path.read_text(encoding="utf-8"))
    endpoints = data.get("endpoints")
    pin = data.get("sha256", "").lower().replace(":", "")
    if not isinstance(endpoints, list) or not 1 <= len(endpoints) <= 2:
        raise Error("连接配置需要一个或两个 HTTPS 地址")
    for url in endpoints:
        p = urlsplit(url)
        if (p.scheme != "https" or not p.hostname or p.username is not None or
                p.query or p.fragment or p.path not in ("", "/") or p.port == 0):
            raise Error("请使用 HTTPS 站点根地址，无路径、参数或凭据")
    if pin and not re.fullmatch("[0-9a-f]{64}", pin):
        raise Error("证书指纹格式错误")
    expiry = data.get("pinExpiresAt")
    return endpoints, pin, expiry


def keyfile(endpoints, pin):
    binding = hashlib.sha256(("\n".join(endpoints) + "\n" + pin).encode()).hexdigest()[:24]
    return CONFIG / (binding + ".json")


def credentials(path):
    app, key = os.environ.get("AI_PLATFORM_APP_ID"), os.environ.get("AI_PLATFORM_API_KEY")
    if not (app or key) and path.is_file():
        if path.is_symlink() or (os.name == "posix" and path.stat().st_mode & 0o077):
            raise Error("请将本机凭据文件限制为仅本人可读写")
        saved = json.loads(path.read_text(encoding="utf-8"))
        app, key = saved.get("appId"), saved.get("apiKey")
    if not all(isinstance(v, str) and re.fullmatch(r"[!-~]{1,512}", v) for v in (app, key)):
        raise Error("未配置有效凭据。请在本机终端运行 setup，在隐藏提示中输入自己的 Open API 密钥。")
    return {"X-App-Id": app, "X-Api-Key": key}


def setup():
    endpoints, pin, _ = profile()
    target = keyfile(endpoints, pin)
    if target.exists():
        raise Error("本机已配置此站点。若要换密钥，请先备份并移走 " + str(target))
    print("将连接 " + " 或 ".join(endpoints))
    app = input("App ID > ").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("API Key（不回显）> ").strip()
        except getpass.GetPassWarning:
            raise Error("终端无法隐藏输入，请使用本机终端配置") from None
    headers = {"X-App-Id": app, "X-Api-Key": key}
    if not all(re.fullmatch(r"[!-~]{1,512}", v) for v in headers.values()):
        raise Error("凭据格式不正确")
    granted, _ = Client().call("/capabilities", headers=headers)
    if not isinstance(granted.get("scopes"), list):
        raise Error("平台没有返回授权信息，未保存凭据")
    CONFIG.mkdir(mode=0o700, exist_ok=True, parents=True)
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"appId": app, "apiKey": key}, f)
    return {"configured": True, "scopes": granted["scopes"]}


def connect(url, pin, expiry):
    parsed = urlsplit(url)
    # Authenticate the TLS peer before creating an HTTP request with credentials.
    # Support both the current pinned leaf and a replacement issued by a public CA.
    conn = http.client.HTTPSConnection(parsed.hostname, parsed.port, timeout=4,
                                       context=ssl.create_default_context())
    try:
        conn.connect()
    except ssl.SSLCertVerificationError:
        conn.close()
        if not pin:
            raise Error("HTTPS 证书不受信任，请核对站点")
        if expiry and datetime.now(timezone.utc) >= datetime.fromisoformat(expiry):
            raise Error("临时证书已到期，请核实平台证书后更新连接配置")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(parsed.hostname, parsed.port, timeout=4, context=context)
        conn.connect()
        actual = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(actual, pin):
            conn.close()
            raise Error("证书指纹不匹配，已停止发送请求。请核对平台新证书")
    return conn


def image_type(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"BM"):
        return "bmp"
    raise Error("只支持 JPEG、PNG、WEBP、BMP 图片")


def read_image(filename):
    path = Path(filename).expanduser()
    if not path.is_file() or path.is_symlink():
        raise Error("请选择本机普通图片文件，不支持链接或网址")
    with path.open("rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise Error("图片超过 24 MiB，请先缩小")
    image_type(data)
    return data


def multipart(fields, data, file_info=None):
    if file_info is None:
        kind = image_type(data)
        file_info = ("file", "image." + kind, "image/" + kind)
    key, name, mime = file_info
    boundary = "----platform" + secrets.token_hex(18)
    parts = []
    for k, val in fields.items():
        for v in (val if isinstance(val, list) else [val]):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n')
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{name}"\r\n'
                 f'Content-Type: {mime}\r\n\r\n')
    return (f"multipart/form-data; boundary={boundary}",
            "".join(parts).encode() + data + f"\r\n--{boundary}--\r\n".encode())


class Client:
    def __init__(self):
        self.urls, self.pin, self.expiry = profile()
        self.keys = keyfile(self.urls, self.pin)
        self.endpoint = None

    def call(self, path, fields=None, image=None, headers=None, *, method=None,
             payload=None, file_info=None, binary=False, timeout=120):
        auth = {} if path == "/health" else (headers or credentials(self.keys))
        headers = dict(auth, Accept="application/json")
        body = None
        if image is not None:
            headers["Content-Type"], body = multipart(fields, image, file_info)
        elif payload is not None:
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
        elif fields is not None:
            from urllib.parse import urlencode
            body = urlencode(fields, doseq=True).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        problem = None
        for url in ([self.endpoint] if self.endpoint else self.urls):
            try:
                conn = connect(url, self.pin, self.expiry)
                self.endpoint = url
                break
            except Error as exc:
                problem = exc
            except OSError:
                continue
        else:
            raise problem or Error("无法建立 HTTPS 连接，请检查网络和证书")
        try:
            conn.sock.settimeout(timeout)
            conn.request(method or ("POST" if body else "GET"), "/openapi/v1" + path, body, headers)
            resp = conn.getresponse()
            raw = resp.read(48 * 1024 * 1024 + 1)
            if len(raw) > 48 * 1024 * 1024:
                raise Error("响应过大，请关闭画框或缩小图片")
            if binary and resp.status == 200 and resp.getheader("Content-Type", "").startswith("image/"):
                image_type(raw)
                return raw, resp.getheader("X-Request-Id")
            try:
                envelope = json.loads(raw)
            except (ValueError, UnicodeError):
                raise Error(f"平台返回非 JSON 响应，HTTP {resp.status}") from None
            if resp.status != 200 or envelope.get("code") != 0:
                msg = {401:"凭据无效或已过期", 403:"未授权此操作，请检查接口权限和资源归属", 404:"模型、任务或接口不存在",
                       413:"图片过大", 429:"调用频率或配额超限"}.get(resp.status)
                if not msg:
                    msg = str(envelope.get("message", "平台调用失败"))[:180]
                    for secret in auth.values():
                        msg = msg.replace(secret, "***")
                raise Error(f"HTTP {resp.status} · {msg} · 请求号 {envelope.get('requestId', '-')}")
            return envelope.get("data", {"message": envelope.get("message", "成功")}), (
                envelope.get("requestId") or resp.getheader("X-Request-Id"))
        except (OSError, http.client.HTTPException):
            raise Error("请求中断或超时，可能已提交。请先核对记录，避免重复执行") from None
        finally:
            conn.close()

    def models(self, keyword=""):
        rows, _ = self.call("/x/ai/model/options")
        aliases = {
            "船舶v1": "ship-v1-job1", "轮船v1": "ship-v1-job1",
            "船舶v2": "ship-v2-job2", "轮船v2": "ship-v2-job2",
            "安全帽v4": "helmet-4", "安全帽kyeeai": "bm-minor-helmet",
        }
        query = "".join(keyword.casefold().split())
        alias = aliases.get(query)
        result = []
        for row in rows:
            public = {k: row.get(k) for k in ("id", "modelKey", "modelName", "category", "task", "library", "ownedByMe")}
            text = " ".join(str(v) for v in public.values() if v is not None and not isinstance(v, bool))
            if (alias and alias == public["modelKey"]) or query in "".join(text.casefold().split()):
                result.append(public)
        return result

    def job(self, job_id, wait):
        stop = time.monotonic() + wait
        while True:
            data, rid = self.call("/jobs/" + job_id)
            state = data.get("status")
            if state in ("succeeded", "failed", "cancelled", "error") or time.monotonic() >= stop:
                return data, rid
            time.sleep(min(2, max(0, stop - time.monotonic())))


def save_result(result):
    def write(name, payload):
        with (folder / name).open("xb") as f:
            f.write(payload)
        return str(folder / name)

    folder = RESULTS / uuid.uuid4().hex
    folder.mkdir(mode=0o700, parents=True)
    payload = result.get("result") or result
    encoded = payload.pop("imageBase64", None)
    if encoded:
        try:
            raw = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
        except (ValueError, TypeError):
            raise Error("平台返回的带框图片格式错误") from None
        result["imagePath"] = write("annotated." + image_type(raw), raw)
    if "detections" in payload:
        labels = {}
        for det in payload["detections"]:
            label = str(det.get("className", "未知"))
            labels[label] = labels.get(label, 0) + 1
        result["countsByClass"] = labels
    result["jsonPath"] = write("result.json", json.dumps(result, ensure_ascii=False, indent=2).encode())
    for key in ("detections", "lines", "marks"):
        if isinstance(payload.get(key), list) and len(payload[key]) > 50:
            payload[key] = payload[key][:50]
            result["preview"] = "仅预览前 50 项，完整内容见 jsonPath"
    return result
