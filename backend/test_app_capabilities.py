"""V5.3 contracts. SQLite fixtures only, no box, GPU or remote inference needed."""
from types import SimpleNamespace

import pytest
from extensions import db
from models import Menu, Role
from models.project import BuildRun, ControlRecord
from services import app_capabilities as caps, fleet, publications as pub, v5_market
from test_tenant_scope import tenants, resource_setup


def test_app_runtime_capabilities_and_version_floor():
    app = dict(ID="p5-1", Models=["test", "test"], Chip="BM1684X", Contract={"Runtime": caps.REVIEW})
    descriptor = caps.describe(app)
    assert descriptor["minimum"] == "7.10.0" and descriptor["external"] and descriptor["models"] == 1
    for version in ("", "7.9.99", "7.10", "invalid"):
        assert "7.10.0" in fleet.runtime_issue(app, SimpleNamespace(status={"version": version}), None)
    assert not fleet.runtime_issue(app, SimpleNamespace(status={"version": "7.10.0"}), None)
    with pytest.raises(ValueError, match="复核"):
        fleet.check_installed_apps(dict(Boxes=[dict(ID="x", Apps={"p5-1": app})]), "x", "7.9.1")
    app["Contract"]["Runtime"] = "unreleased"
    with pytest.raises(ValueError, match="未知"):
        caps.describe(app)
    assert "未知" in fleet.runtime_issue(app, None, None)


def test_review_profile_guards(monkeypatch):
    profile = dict(app="p5-native-vlm-a", version=1, vlm="Qwen-VL", digest="e" * 64)
    monkeypatch.setattr(caps, "choices", lambda *_: [profile])
    ok = dict(profile, question="是否有人？", editable=False)
    assert caps.verifier(1, 1, ok) == "native-vlm-Qwen-VL"
    for fields in ({"question": ""}, {"question": "RTSP://camera"}, {"question": "a\nb"}, {"question": "长" * 241},
                   {"editable": 1}, {"app": "p5-native-vlm"}, {"version": True}, {"url": "url"},
                   {"digest": "b" * 64}, {"vlm": "substitute"}):
        with pytest.raises(ValueError):
            caps.verifier(1, 1, dict(ok, **fields))
    with pytest.raises(ValueError):
        caps.validate_manifest({"runtime": caps.YOLO, "review": ok})
    with pytest.raises(ValueError):
        caps.bind_review({"runtime": caps.NATIVE}, ok)
    with pytest.raises(ValueError):
        caps.bind_review({"runtime": caps.YOLO, "graph": dict(nodes=[], edges=[])}, ok)


def test_review_template_guards(monkeypatch):
    profile = dict(app="p5-native-vlm-a", version=1, vlm="Qwen-VL", digest="e" * 64)
    monkeypatch.setattr(caps, "choices", lambda *_: [profile])
    variable = dict(name="区域1", options=["北门", "Gate B", "zone_2-a"])
    good = dict(profile, question="{区域1}内有人员吗？", editable=True, variables=[variable])
    assert caps.verifier(1, 1, good) == "native-vlm-Qwen-VL"
    # Existing free text with braces remains a v1 literal question.
    assert caps.verifier(1, 1, dict(profile, editable=True, question="{区域1}"))
    for text in ["区域1", "{区域1}{区域1}", "{{区域1}}", "{区域1}{其他}", "{区域1}{}", "rt{区域1}://x",
                 "{区域1}" + "x"*233]:
        with pytest.raises(ValueError):
            caps.verifier(1, 1, dict(good, question=text))
    caps.verifier(1, 1, dict(good, question="{区域1}" + "x"*232))
    for value in [dict(good, editable=False), dict(good, variables=None), dict(good, variables=[]),
                  dict(good, variables=[variable]*2), dict(good, variables=[variable]*4),
                  dict(good, variables=[dict(variable, extra=True)]), dict(good, variables=[None])]:
        with pytest.raises(ValueError):
            caps.verifier(1, 1, value)
    for name in ["", "A"*13, "a b", "å", "a-b", 123, []]:
        with pytest.raises(ValueError):
            caps.verifier(1, 1, dict(good, question="{"+str(name)+"}", variables=[dict(variable, name=name)]))
    for options in [[], ["x"], ["a", "a"], ["a", "b "], ["a", " b"], ["a", "b  c"], ["a", "x"*25],
                    ["a", "x\ny"], ["a", "{b}"], ["a", ["b"]], ["a", "x://z"], list("abcdefghijklm")]:
        with pytest.raises(ValueError):
            caps.verifier(1, 1, dict(good, variables=[dict(variable, options=options)]))
    manifest = dict(org=1, project=1, runtime=caps.REVIEW, review=good, dependencies=[{"model":"x"}],
                    models=["native-vlm-Qwen-VL", "x"])
    with pytest.raises(ValueError, match="模板"):
        caps.validate_manifest(manifest)
    manifest["runtime"] = caps.TEMPLATE_REVIEW
    caps.validate_manifest(manifest)
    with pytest.raises(ValueError, match="模板"):
        caps.validate_manifest(dict(manifest, review=dict(profile, editable=True, question="人员？")))
    with pytest.raises(ValueError, match="依赖"):
        caps.validate_manifest(dict(manifest, models=["x"]))


@pytest.mark.parametrize("runtime", [caps.REVIEW, caps.TEMPLATE_REVIEW])
def test_project_review_contract_lifecycle(tenants, tmp_path, runtime):
    client, a, b, admin = resource_setup(tenants)
    client.application.config.update(EDGE_P5_PREVIEW=True, EDGE_P4_PREVIEW=True, EDGE_P6_PREVIEW=True)
    with client.application.app_context():
        member = Role.query.filter_by(role_key="member").one()
        member.menus.append(Menu(menu_name="EVA", perms="ai:pipeline:*"))
        run = BuildRun(org=10, project=10, author=10, state="ready", plan={"data": {"classes": ["人员"]}})
        db.session.add(run)
        db.session.flush()
        root = pub.builds.folder(run.id)
        root.mkdir(parents=True)
        chip = root / "det.bmodel"
        chip.write_bytes(b"test chip")
        path = tmp_path / "a.onnx"
        path.write_bytes(b"test")
        asset = pub.rel.publish_weight(10, 10, path, "人员", None, {"classes": ["人员"], "build": run.id})
        rid = asset.id
        run.evidence = dict(release=rid, version=1, onnx=asset.digest, chip="BM1684X", bmodel=pub.rel.sha(chip),
                            precision="FP16", decoder="yolo11-xywh", input=[1,3,640,640], output=[1,5,8400], compiler="fixture")
        db.session.commit()
    url = "/api/ai/projects/10/publications"
    assert client.get(url + "/available", headers=b).status_code == 403
    vid = client.post(url + "/indicator", headers=a, json=dict(name="人员复核", model=rid)).json["data"]
    prefix = url + f"/{vid}"
    catalog = client.get(url, headers=a).json["data"]
    row = next(v for v in catalog["versions"] if v["id"] == vid)
    assert row["mine"]
    verification = dict(catalog["reviewers"][0], question="画面中是否有人？", editable=False)
    if runtime == caps.TEMPLATE_REVIEW:
        verification.update(question="{区域}内有{目标}吗？", editable=True,
                            variables=[dict(name="区域", options=["北门", "南门"]),
                                       dict(name="目标", options=["人员", "车辆"])])
    payload = dict(fields=row["fields"], generation=row["generation"], verification=verification)
    saved = client.put(prefix + "/draft", headers=a, json=payload)
    assert saved.status_code == 200, saved.json
    assert client.put(prefix + "/draft", headers=a, json=payload).status_code == 409
    check = client.post(prefix + "/check", headers=a, json=payload).json["data"]
    assert not check["issues"], check
    assert check["capabilities"]["external"] and check["capabilities"]["models"] == 2
    assert check["manifest"]["runtime"] == runtime and check["manifest"]["review"] == verification
    assert "native-Qwen3-VL-4B-Instruct" in check["manifest"]["models"]
    payload.update(digest=check["digest"], generation=saved.json["data"]["generation"])
    stale = dict(payload, generation=payload["generation"]-1, action="submit")
    assert client.post(prefix + "/review", headers=a, json=stale).status_code == 409
    assert client.post(prefix + "/review", headers=a, json=dict(payload, action="submit")).status_code == 200
    assert client.post(prefix + "/publish", headers=a, json=payload).status_code == 403
    if runtime == caps.TEMPLATE_REVIEW:
        changed = dict(verification, variables=list(reversed(verification["variables"])))
        assert client.post(prefix + "/publish", headers=admin, json=dict(payload, verification=changed)).status_code == 409
    assert client.post(prefix + "/publish", headers=admin, json=payload).status_code == 200
    published = client.get(url, headers=a).json["data"]["versions"]
    assert next(v for v in published if v["id"] == vid)["verification"] == verification
    grant = dict(source=f"app:{vid}", customer=20, target=20, rights=["deploy"], days=1)
    assert client.post("/api/ai/projects/resources/send", headers=admin, json=grant).status_code == 200
    for project, user in ((10, a), (20, b)):
        apps = client.get(f"/api/ai/projects/{project}/publications/available", headers=user).json["data"]
        item, = [r for r in apps if r["Contract"]["Digest"] == check["digest"]]
        assert item["Capabilities"]["models"] == 2
        if runtime == caps.TEMPLATE_REVIEW:
            assert item["Capabilities"]["minimum"] == "7.10.1"
            assert "7.10.1" in fleet.runtime_issue(item, SimpleNamespace(status={"version": "7.10.0"}), None)
            assert not fleet.runtime_issue(item, SimpleNamespace(status={"version": "7.10.1"}), None)
            state = dict(Boxes=[dict(ID="box", Apps={item["ID"]: item})])
            with pytest.raises(ValueError, match="复核"):
                fleet.check_installed_apps(state, "box", "7.10.0")
            fleet.check_installed_apps(state, "box", "7.10.1")
        with client.application.app_context():
            assert fleet.delivery_manifest(item) == check["manifest"]
            assert fleet.download_size(item) == len(b"test chip")
    with client.application.app_context():
        profile = next(m for m in pub.native_catalog() if m["ID"] == "p5-native-vlm")
        db.session.add(ControlRecord(org=10, project=10, kind=v5_market.OFFER, actor=1,
                                     subject=v5_market.key_of(profile), data={"state": "removed"}))
        db.session.commit()
    access = client.get(url + "/available", headers=a).json["data"]
    assert all(r["Contract"]["Digest"] != check["digest"] for r in access)


@pytest.mark.parametrize("engine,editable", [("sam3", True), ("sam3_seg", False)])
def test_sam3_standard_release_scope_and_relay(tenants, tmp_path, monkeypatch, engine, editable):
    from services import composition
    client, user, _, admin = resource_setup(tenants)
    client.application.config.update(EDGE_P5_PREVIEW=True, EDGE_P6_PREVIEW=True)
    monkeypatch.setattr(fleet, "folder", lambda: tmp_path)
    old = pub.native_manifest(engine)
    old_digest = pub.rel.fingerprint(old)
    policy = dict(default="person,bus", allowed=["person", "bus", "fire-truck", "blue car"], editable=editable)
    payload = dict(name="检测目标组", engine=engine, confidence=60, previous=1, targets=policy)
    path = "/api/ai/projects/10/fleet/products"
    assert client.post(path, json=payload, headers=user).status_code == 403
    assert client.post(path, json=dict(payload, targets=None), headers=admin).status_code == 400
    assert client.post(path, json=dict(payload, engine="vlm"), headers=admin).status_code == 400
    assert client.post(path, json=payload, headers=admin).json["data"] == 2
    assert client.post(path, json=payload, headers=admin).status_code == 400
    entries = client.get(path, headers=admin).json["data"]
    assert entries[-1]["targets"] == policy
    with client.application.app_context():
        legacy, item = [a for a in pub.native_catalog() if a["ID"] == old["app"]]
        assert legacy["Contract"]["Digest"] == old_digest
        assert pub.native_checked(legacy) == old and "Targets" not in legacy
        assert item["Models"] == legacy["Models"] and item["Targets"] == policy
        assert item["Contract"]["Runtime"] == caps.TARGETS
        assert caps.describe(item)["minimum"] == "7.10.1"
        assert "7.10.1" in fleet.runtime_issue(item, SimpleNamespace(status={"version": "7.10.0"}), None)
        assert not fleet.runtime_issue(item, SimpleNamespace(status={"version": "7.10.1"}), None)
        with pytest.raises(ValueError, match="目标词"):
            fleet.check_installed_apps({"Boxes": [{"ID":"b","Apps":{"x":item}}]}, "b", "7.10.0")
        # The ledger carries a digest, not a second editable policy copy.
        order = {k:v for k,v in item.items() if k not in ("Targets", "Sample")}
        manifest = fleet.delivery_manifest(order)
        assert manifest["targets"] == policy and manifest["components"] == old["components"]
        assert fleet.components(SimpleNamespace(detail=dict(order={"App": order}))) == old["components"]
        assert fleet.download_size(order) == sum(part["size"] for part in old["components"])
        with pytest.raises(ValueError):
            pub.native_checked(dict(item, Contract=dict(item["Contract"], Runtime=caps.NATIVE)))
        with pytest.raises(ValueError):
            pub.native_checked(dict(item, Targets=dict(policy, editable=not editable)))
        if engine == "sam3":
            pins = [composition.pin(pub.native_manifest(e)) for e in composition.ENGINES]
            pins[1] = composition.pin(manifest)
            assert not composition.granted({"mix":{"components":pins}}, caps.authorized_versions(10,10))
            with pytest.raises(ValueError, match="目标词"):
                composition.compose(dict(components=pins, name="测试", question="是否有人？"), "test")


def test_target_contract_is_canonical():
    policy = dict(default="a", allowed=["a"], editable=False)
    for bad in [[], ["a"]*2, ["a "], [" a"], ["a  b"], ["A"], ["---"], ["中文"], ["x"*41],
                ["a\nb"], [False], [{}], ["a,b"], ["a"]+[str(i) for i in range(80)]]:
        with pytest.raises(ValueError):
            caps.validate_targets("sam3", dict(policy, allowed=bad, default=bad[0] if bad else ""))
    for bad in ["", "a,", "z", "a,a", "a,b,c,d,e,f", 12, None]:
        with pytest.raises(ValueError):
            caps.validate_targets("sam3_seg", dict(policy, allowed=list("abcdef"), default=bad))
    for bad in [dict(policy, editable=1), dict(policy, extra=True), None]:
        with pytest.raises(ValueError):
            caps.validate_targets("sam3", bad)
    words = [str(i).zfill(40) for i in range(80)]
    caps.validate_targets("sam3", dict(policy, allowed=words, default=",".join(words[:5])))
