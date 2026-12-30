"""Short-lived device requests. No shared cloud API key is ever issued to appliances."""
import json
import socket
from types import SimpleNamespace

from flask import Response, current_app
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import ControlRecord, DeviceClaim, FleetNode
from services import fleet, publications


def bridge(data):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(52)
        sock.connect("/ipc/v53.sock")
        sock.sendall(json.dumps(data, ensure_ascii=False).encode() + b"\n")
        with sock.makefile("rb") as f:
            out=f.readline(262145)
        if len(out)>262144 or not out.endswith(b"\n"):
            raise ValueError("invalid response")
        return json.loads(out)


def admit(device, org, pid, msg):
    now=fleet.now()
    nonce=msg.get("nonce")
    if (not isinstance(nonce,str) or not fleet.KEY.fullmatch(nonce) or
            type(msg.get("time")) is not int or abs(now-msg["time"])>60):
        raise Forbidden()
    node=db.session.get(FleetNode, device)
    claim=db.session.get(DeviceClaim,device)
    if (not node or (node.org,node.project)!=(org,pid) or node.pending or
            type(msg.get("seq")) is not int or node.seq!=msg.get("seq") or (claim and claim.frozen)):
        raise Forbidden()
    owner=fleet.assignment(node)
    record=fleet.binding_record(node)
    if (not record or not owner or not msg.get("binding") or
            record.data.get("order")!=owner.id or record.data.get("binding")!=msg["binding"]):
        raise Forbidden()
    if "component" in msg:
        # Immutable segments may be retried after a dropped response. No inference is possible here.
        return
    state=fleet.account.call(dict(Org=org, Project=pid, Actor=owner.author,Action="state"))
    box=next((b for b in state["Boxes"] if b["ID"]==device and b["Project"]==pid and b.get("Real")), None)
    if not box or msg.get("purpose") not in ("models","manual","application"):
        raise Forbidden()
    purpose=msg["purpose"]
    if purpose!="models":
        model=msg.get("model")
        if not isinstance(model,str) or not isinstance(msg.get("session"),str) or not fleet.KEY.fullmatch(msg["session"]):
            raise Forbidden()
        identities={"native-"+model,"native-vlm-"+model}
        if not any(m.get("engine")=="vlm" and identities.intersection(m["models"])
                   for m in publications.product_versions()):
            raise Forbidden()
        if purpose=="application":
            app=(box.get("Apps") or {}).get(msg.get("app"))
            if (not app or app.get("Streams",0)<1 or not identities.intersection(app["Models"])
                    or app["Contract"]["Digest"]!=msg.get("digest")):
                raise Forbidden()
    q=ControlRecord.query.filter_by(org=org,project=pid,kind="hosted-nonce",subject=device)
    row=q.first()
    if not row:
        row=ControlRecord(org=org,project=pid,actor=owner.author,kind="hosted-nonce",subject=device,data={})
        db.session.add(row)
    seen={n:t for n,t in row.data.items() if t>=now-60}
    if nonce in seen or len(seen)>=512:
        raise Forbidden()
    row.data={**seen,nonce:msg["time"]}
    db.session.commit()


def attach(bp):
    @bp.post("/experience/<device>")
    def hosted_request(device):
        if not all(current_app.config.get(k) for k in ("EDGE_P6_PREVIEW","EDGE_PREVIEW_WRITES","EDGE_V4_PREVIEW")):
            raise Forbidden()
        cert,org,pid=fleet.peer(device)
        msg=fleet.message(cert,device)
        with fleet.serial():
            admit(device,org,pid,msg)
        if "component" in msg:
            part=next((d for k in ("sam3","sam3_seg") for d in publications.native_manifest(k)["components"]
                       if d["sha256"]==msg["component"]),None)
            if not part or not (fleet.TRUST/"native"/part["sha256"]).is_file():
                raise Forbidden()
            job=SimpleNamespace(device=device,id=msg["binding"],seq=msg["seq"])
            raw=fleet.segment(job,part,msg.get("offset"),cert)
        else:
            try:
                result=bridge(dict(org=org,device=device,expires=msg["time"]+60,purpose=msg["purpose"],
                                   model=msg.get("model"),body=msg.get("body")))
            except (OSError,ValueError):
                result={"error":"offline"}
            raw=fleet.pack(fleet.TRUST,cert,dict(device=device,nonce=msg["nonce"],result=result))
        return Response(raw,mimetype="application/octet-stream",headers={"Cache-Control":"no-store"})
