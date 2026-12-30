"""Cloud authoring through delivery, with local project and chip fixtures only."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from extensions import db
from models.project import BuildRun
from services import account_preview, fleet, packing_sop, publications, v5_market
from test_authoring import lab
from test_tenant_scope import tenants


URL = "/api/ai/projects/10/publications"
CLASSES = ["open_box", "closed_box", "main", "kit", "manual", "label", "empty"]


@pytest.fixture
def packed(lab, tmp_path):
    client, a, b, admin = lab
    with client.application.app_context():
        run = BuildRun(org=10, project=10, author=10, state="ready", plan=dict(data=dict(classes=CLASSES)))
        db.session.add(run)
        db.session.flush()
        root = publications.builds.folder(run.id)
        root.mkdir(parents=True)
        chip = root/"det.bmodel"
        chip.write_bytes(b"test chip")
        model = tmp_path/"det.onnx"
        model.write_bytes(b"test model")
        asset = publications.rel.publish_weight(10, 10, model, "纸箱", None, dict(classes=CLASSES, build=run.id))
        rid = asset.id
        run.evidence = dict(release=rid, version=1, onnx=asset.digest, chip="BM1684X",
                            bmodel=publications.rel.sha(chip), precision="FP16", decoder="yolo11-xywh",
                            input=[1,3,640,640], output=[1,11,8400], compiler="fixture")
        db.session.commit()
    body = dict(name="包装齐套", model=rid, preset="packing")
    assert client.post(URL+"/indicator", headers=b, json=body).status_code == 403
    vid = client.post(URL+"/indicator", headers=a, json=body).json["data"]
    row = client.get(URL, headers=a).json["data"]["versions"][0]
    assert row["id"] == vid and row["model"] == rid and row["sop"] == packing_sop.initial(CLASSES)
    return client, a, b, admin, row, URL+f"/{vid}"


def test_packing_draft_review_frozen_offer(packed, monkeypatch):
    client, a, b, admin, row, prefix = packed
    payload = dict(fields=row["fields"], sop=row["sop"], generation=row["generation"])
    post = lambda path, body, actor=a: client.post(prefix+"/"+path, headers=actor, json=body)
    assert post("check", dict(fields=row["fields"])).json["data"]["issues"]
    checked = post("check", payload).json["data"]
    assert checked["manifest"]["sop"] == row["sop"]
    assert checked["manifest"]["runtime"] == packing_sop.RUNTIME
    assert len(checked["manifest"]["models"]) == 1
    assert post("publish", dict(payload, digest=checked["digest"]), b).status_code == 403
    changed = dict(payload, sop=dict(row["sop"], order="kit-first", optionalManual=True, stepSeconds=45))
    assert client.put(prefix+"/draft", headers=a, json=changed).json["data"]["generation"] == 2
    assert client.put(prefix+"/draft", headers=a, json=payload).status_code == 409
    assert post("review", dict(payload, digest=checked["digest"], action="submit")).status_code == 409
    checked2 = post("check", changed).json["data"]
    assert checked["digest"] != checked2["digest"]
    assert post("review", dict(changed, generation=2, digest=checked["digest"], action="submit")).status_code == 400
    changed.update(generation=2, digest=checked2["digest"])
    assert post("review", dict(changed, action="submit")).status_code == 200
    assert client.put(prefix+"/draft", headers=a, json=changed).status_code == 409
    assert post("publish", changed).status_code == 403
    assert post("publish", dict(changed, sop=row["sop"]), admin).status_code == 409
    assert post("publish", changed, admin).status_code == 200
    assert client.put(prefix+"/draft", headers=a, json=changed).status_code == 409
    assert post("check", payload).json["data"]["manifest"] == checked2["manifest"]
    # A copied version starts with the same process, never with the previous approval.
    dag = publications.indicator(10, row["model"])
    copy = dict(copyFrom=row["app"], sourceVersion=row["id"], name="另一工位", dag=dag)
    assert client.post("/api/ai/pipeline", headers=a, json=copy).status_code == 200
    fresh = client.get(URL, headers=a).json["data"]["versions"][0]
    assert fresh["sop"] == changed["sop"] and fresh["generation"] == 1 and not fresh["review"]
    grant = dict(source=f"app:{row['id']}", customer=20, target=20, rights=["deploy"], days=1)
    assert client.post("/api/ai/projects/resources/send", headers=admin, json=grant).status_code == 200
    monkeypatch.setattr(account_preview, "call", lambda _: {"History":[]})
    catalog = client.get("/api/ai/projects/accounts/20/20", headers=b).json["data"]["Apps"]
    app = next(i for i in catalog if i.get("Contract", {}).get("Runtime") == packing_sop.RUNTIME)
    assert app["Policy"]["Customer"] == 20 and app["Contract"]["Digest"] == changed["digest"]
    with client.application.app_context():
        assert v5_market.plan(app)["runtime"] == packing_sop.RUNTIME
        cmd = fleet.payload(SimpleNamespace(id="order", device="device", seq=1, op="deploy",
                                           detail=dict(order=dict(Action="deploy", App=app), extra={})))
        assert cmd["manifest"] == checked2["manifest"]
        assert len(cmd["files"]) == 1 and publications.rel.fingerprint(cmd["manifest"]) == changed["digest"]


def test_incomplete_mapping_cannot_be_published(packed):
    client, a, _, _, row, prefix = packed
    payload = dict(fields=row["fields"], sop=row["sop"], generation=1)
    payload["sop"]["labels"]["main"] = ""
    assert client.put(prefix+"/draft", headers=a, json=payload).status_code == 200
    for bad in ["", "missing", "kit"]:
        payload["sop"]["labels"]["main"] = bad
        check = client.post(prefix+"/check", headers=a, json=payload).json["data"]
        assert check["issues"] and not check["manifest"]
    payload["sop"]["labels"]["main"] = "main"
    payload["fields"]["Interval"]["Editable"] = True
    assert client.post(prefix+"/check", headers=a, json=payload).json["data"]["issues"]


@pytest.mark.parametrize("bad", [
    {"minFps": True}, {"kind": "unknown"}, {"schema": 1.0}, {"order": "manual"},
    {"stepSeconds": 0}, {"cycleSeconds": 86401}, {"optionalManual": 1},
    {"stableMs": 199}, {"stableMs": 3001}, {"script": "unknown"}, {"labels": []},
])
def test_strict_sop_schema(bad):
    with pytest.raises(ValueError):
        packing_sop.validate(dict(packing_sop.initial(CLASSES), **bad), publications.template_fields("packing"))


def test_packing_graph_and_version_checks():
    assert packing_sop.initial(["开箱","合盖","主件","配件包","说明书","标签","空槽"])["labels"]["empty"] == "空槽"
    assert not any(packing_sop.initial(list("abcdefg"))["labels"].values())
    with pytest.raises(ValueError):
        packing_sop.initial(CLASSES[:-1])
    nodes = publications.indicator(10, 42)["nodes"]
    args = packing_sop.initial(CLASSES), publications.template_fields("packing")
    deps = {42: dict(labels=CLASSES)}
    packing_sop.verify_graph(*args, nodes, deps)
    for sample in [nodes+[nodes[1]], [nodes[1]], nodes+[dict(type="logic.classes")]]:
        with pytest.raises(ValueError):
            packing_sop.verify_graph(*args, sample, deps)
    graph = deepcopy(nodes)
    graph[1]["config"]["sampleFps"] = 2
    with pytest.raises(ValueError):
        packing_sop.verify_graph(*args, graph, deps)
    app = dict(Contract=dict(Runtime=packing_sop.RUNTIME))
    claim = SimpleNamespace(info={"version":"7.7.0"})
    assert not fleet.runtime_issue(app, SimpleNamespace(status={}), claim)
    assert fleet.runtime_issue(app, SimpleNamespace(status=dict(version="7.6.2")), claim)
    assert fleet.runtime_issue(app, SimpleNamespace(status={}), None)


def test_rollback_requires_confirmed_uninstall_on_that_box():
    sop = dict(Contract=dict(Runtime=packing_sop.RUNTIME))
    other = dict(Contract=dict(Runtime="se7-yolo11-v1"))
    state = dict(Boxes=[dict(ID="A", Apps={"one": sop}), dict(ID="B", Apps={"two": other})])
    with pytest.raises(ValueError, match="卸载"):
        fleet.check_installed_apps(state, "A", "7.6.2")
    fleet.check_installed_apps(state, "A", "7.7.0")
    fleet.check_installed_apps(state, "B", "7.6.2")
    state["Boxes"][0]["Apps"].clear()
    fleet.check_installed_apps(state, "A", "7.6.2")


def custom(row):
    spec=deepcopy(row['sop'])
    spec.update(schema=2,labels={k:str(row['model'])+'/'+v for k,v in spec['labels'].items()},
                parts=[dict(key=k,name=k,optional=False,repeat=False,qty=1,
                            requires=[] if k=='main' else ['main'],stableMs=400,seconds=15)
                       for k in ('main','kit','manual')])
    return spec


def test_custom_rules_and_replay(packed):
    from services import sop_replay, sop_runtime
    client, a, b, admin, row, prefix=packed
    spec=custom(row)
    spec['parts'][1]['qty']=2
    body=dict(fields=row['fields'],sop=spec,generation=row['generation'])
    result=client.put(prefix+'/draft',headers=a,json=body).json
    body.update(generation=result['data']['generation'])
    checked=client.post(prefix+'/check',headers=a,json=body).json['data']
    assert not checked['issues']
    assert checked['manifest']['runtime']=='se7-sop-v2'
    for sample in sop_replay.replay(dict(spec=spec)).values():
        assert sop_replay.run(spec,sample)['match']
    app=dict(Contract=dict(Runtime='se7-sop-v2'))
    with pytest.raises(ValueError):
        fleet.check_installed_apps(dict(Boxes=[dict(ID='a',Apps={'x':app})]),'a','7.7.0')
    spec['labels']['kit']='999/kit'
    deps=[dict(id=row['model'],labels=CLASSES),dict(id=999,labels=['kit'])]
    sop_runtime.check_sources(spec,deps)
    with pytest.raises(ValueError):
        sop_runtime.check_sources(spec,deps[:1])
    spec['parts'][0]['requires']=['kit']
    with pytest.raises(ValueError):
        sop_runtime.validate(spec)
