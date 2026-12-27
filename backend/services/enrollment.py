"""Possession of a device-generated pairing code and a signed device proof is required."""
import base64
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import ssl
import tempfile
import time

from flask import current_app, request, jsonify
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import DeviceClaim, FleetNode
from services.hardware_envelope import identity, unpack


def registry():
    root = Path(current_app.instance_path)/"peers"
    root.mkdir(mode=0o700, exist_ok=True)
    return root


def lookup(trust, device):
    claim = db.session.get(DeviceClaim, device)
    if claim and claim.org:
        cert = registry()/(device+".pem")
        if not cert.exists():
            cert = trust/(device+".pem")
        if cert.is_file() and identity(cert)==device:
            return cert, claim
        raise Forbidden("登记证书异常")
    return None, None


@contextmanager
def verified_packet(trust, packet, offline):
    if not isinstance(packet,dict) or set(packet)!={"certificate","packet"}:
        raise ValueError("申请文件无效")
    try:
        pem=packet["certificate"]
        if not isinstance(pem,str) or pem.count("BEGIN")!=1 or len(pem)>6000:
            raise ValueError()
        pem=ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(pem))
        blob=base64.b64decode(packet["packet"],validate=True)
    except Exception as error:
        raise ValueError("证书格式错误") from error
    if len(blob)>12000:
        raise ValueError("设备申请过大")
    with tempfile.TemporaryDirectory(dir=registry()) as tmp:
        cert=Path(tmp)/"peer.pem"
        cert.write_text(pem)
        device=identity(cert)
        if device==identity(trust/"cert.pem"):
            raise Forbidden()
        token=unpack(trust,cert,blob)
        stamp=int(time.time())
        if (token.get("device")!=device or token.get("purpose")!="enroll" or
                not re.fullmatch("[a-f0-9]{64}",str(token.get("proof",""))) or
                type(token.get("issued"))!=int or not stamp-(86400 if offline else 900)<token["issued"]<=stamp+90 or
                type(token.get("seq"))!=int or token["seq"]<0):
            raise ValueError("申请与设备不匹配或已过期")
        yield device, token, cert, stamp


def inspect_application(trust, code, packet):
    """Check the signed application without enrolling the device or reserving quota."""
    if not isinstance(code, str) or not re.fullmatch(r"PAIR-[0-9A-Fa-f]{32}", code):
        raise ValueError("请重新导出完整的离线激活申请")
    with verified_packet(trust, packet, True) as (device, token, _, stamp):
        if hashlib.sha256(code.encode()).hexdigest() != token["proof"]:
            raise ValueError("申请与注册码不匹配，请从同一台盒子重新导出")
        return dict(tail=device[-6:], issued=token["issued"], expiry=token["issued"] + 86400, now=stamp)


def register(trust, packet, offline=False):
    with verified_packet(trust, packet, offline) as (device, token, cert, stamp):
        claim=db.session.get(DeviceClaim,device)
        node=db.session.get(FleetNode,device)
        if node and (node.pending or node.seq!=token["seq"]):
            raise ValueError("设备有未完成订单或申请已过期")
        if not claim:
            if DeviceClaim.query.filter_by(org=None).count()>=1024:
                DeviceClaim.query.filter(DeviceClaim.org.is_(None),DeviceClaim.expiry<stamp).delete()
                if DeviceClaim.query.filter_by(org=None).count()>=1024:
                    raise ValueError("待处理设备已达上限")
            claim=DeviceClaim(id=device)
            db.session.add(claim)
        if claim.frozen:
            raise Forbidden("设备已冻结")
        claim.seq,claim.proof=token["seq"],token["proof"]
        claim.expiry=token["issued"]+(86400 if offline else 900)
        released = (claim.info or {}).get("released")
        claim.info=dict(version=str(token.get("version",""))[:20],chip="BM1684X")
        if released and released == token["seq"]:
            claim.info["clean"] = token.get("cleanProfile") is True
            claim.info["released"] = released
        os.replace(cert,registry()/(device+".pem"))
    db.session.flush()
    return claim


def resolve(trust, code, scope, packet):
    if not re.fullmatch(r"PAIR-[0-9A-Fa-f]{32}",code):
        raise ValueError("请填写现场管理页显示的配对码")
    proof=hashlib.sha256(code.encode()).hexdigest()
    claim=register(trust,packet,True) if packet else DeviceClaim.query.filter_by(proof=proof).first()
    if not claim or claim.proof!=proof or claim.expiry<int(time.time()) or claim.frozen:
        raise ValueError("注册码无效、已冻结或过期，请重新获取")
    pid,org=scope["Project"],scope["Org"]
    fixed=trust/(claim.id+".scope")
    if fixed.exists() and not claim.org and tuple(map(int,fixed.read_text().split()))!=(org,pid):
        raise Forbidden("该设备已指定归属")
    if claim.org and (claim.org,claim.project)!=(org,pid):
        node=db.session.get(FleetNode,claim.id)
        if (fixed.exists() or not (claim.info or {}).get("clean") or not node or node.pending or not claim.seq or node.seq != claim.seq or
                (claim.info or {}).get("released") != node.seq or
                not re.fullmatch(r"7\.(?:[2-9]|[1-9]\d+)\.\d+",claim.info.get("version",""))):
            raise Forbidden("该设备已关联其他项目")
        node.org,node.project,node.seen=org,pid,0
        node.status={"_local":node.status.get("_local",0),"version":claim.info["version"]}
    claim.info={k:v for k,v in (claim.info or {}).items() if k!="released"}
    if not claim.org and claim.seq!=0 and not db.session.get(FleetNode,claim.id):
        raise ValueError("已有历史序号的设备须人工核实")
    claim.org,claim.project=org,pid
    return claim.id


def attach_enrollment(bp, trust, serial):
    @bp.post("/enrollment")
    def enrollment():
        if not all(current_app.config.get(k) for k in ("EDGE_P6_PREVIEW","EDGE_V4_PREVIEW","EDGE_PREVIEW_WRITES")):
            raise Forbidden()
        if not request.content_length or request.content_length>20000:
            raise ValueError("申请大小无效")
        with serial():
            register(trust,request.get_json())
            db.session.commit()
        return jsonify(code=0)
