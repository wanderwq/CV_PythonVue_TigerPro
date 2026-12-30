"""Project build queue, with one active run per customer on a shared host."""
import json
from types import SimpleNamespace
from services import edge_grid
from services.training_meter import TrainingMeter
import os
import shutil
import subprocess
import tempfile
import time
import traceback
from pathlib import Path

import yaml
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import BuildRun, Project, Release
from services import builds, releases as rel, tenant_scope
from services.build_eval import evaluate

SEED = "0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1"
ACTIVE = ("training", "evaluating", "compiling")


def verified(path, digest):
    if not digest or not path.is_file() or path.is_symlink() or rel.sha(path) != digest:
        raise ValueError("模型文件或断点摘要不一致")
    return path


def update(row, **evidence):
    row.evidence = dict(row.evidence, **evidence)
    db.session.commit()


def validate(row, extra=0):
    p = db.session.get(Project, row.project)
    if not p or p.org != row.org:
        raise Forbidden()
    if row.plan.get("onnx"):
        asset=builds.onnx_source(row.project,row.plan["onnx"])
        if row.plan["data"]["digest"]!=asset.digest:
            raise ValueError("模型摘要发生变化")
        builds.admit(row.org,row.author,extra)
        return asset
    data = builds.available(row.project, row.plan["data"]["id"])
    if builds.version(data) != row.plan["data"]:
        raise ValueError("数据版本已变化")
    builds.admit(row.org, row.author, extra)
    return data


def stage(row, dest):
    asset = validate(row)
    src = rel.verify(asset).parent
    manifest = json.loads((src/"manifest.json").read_text())
    if manifest["classes"] != asset.info["classes"]:
        raise ValueError("标签顺序与快照不一致")
    shutil.rmtree(dest, ignore_errors=True)
    needed = sum((src/key).stat().st_size for key in manifest["files"] if "/test/" not in key)
    builds.admit(row.org, row.author, needed + 50_000_000)
    for key, digest in manifest["files"].items():
        if key.split("/")[1] not in ("train","val"):
            continue
        path = dest/key
        if not path.resolve().is_relative_to(dest.resolve()):
            raise ValueError("无效样本路径")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src/key,path)
        verified(path,digest)
    (dest/"data.yaml").write_text(yaml.safe_dump(rel.spec(dest,manifest["classes"]),allow_unicode=True))


def choose_gpu(devices, free):
    if len(devices)!=len(free) or not devices or max(free)<4*1024**3:
        raise ValueError("训练卡空闲显存不足")
    return devices[free.index(max(free))]


def schedule():
    # Select only from the explicit sandbox allowlist before importing torch.
    devices=os.environ.get("CUDA_VISIBLE_DEVICES","").split(",")
    if not all(d.startswith("GPU-") for d in devices):
        raise ValueError("独立训练卡不可用")
    script="import torch,json;print(json.dumps([torch.cuda.mem_get_info(i)[0] for i in range(torch.cuda.device_count())]))"
    free=json.loads(subprocess.check_output(["/venv/bin/python","-c",script],timeout=45))
    os.environ["CUDA_VISIBLE_DEVICES"]=choose_gpu(devices,free)


def fit(row, root):
    if row.plan.get("device")=="gpu":
        schedule()
    from ultralytics import YOLO
    plan = row.plan
    seed = Path("/seed/yolo11n.pt")
    expected = SEED
    if plan["parent"]:
        prior = BuildRun.query.filter_by(project=row.project, org=row.org, id=plan["parent"]).one()
        builds.available(row.project, prior.plan["data"]["id"])
        seed, expected = builds.folder(prior.id)/"best.pt", prior.evidence["best"]
    resume = bool(row.evidence.get("checkpoint"))
    if resume:
        seed, expected = root/"last.pt", row.evidence["checkpoint"]
    model = YOLO(str(verified(seed,expected)))
    if plan.get("pt") and not resume:
        import torch
        asset=builds.pt_source(row.project,plan["pt"])
        weights=torch.load(rel.verify(asset),map_location="cpu",weights_only=True)
        if not isinstance(weights,dict):
            raise ValueError("需要 YOLO11n 纯张量字典")
        weights=weights.get("state_dict",weights)
        if not isinstance(weights,dict) or not all(type(v)==torch.Tensor for v in weights.values()):
            raise ValueError("仅支持纯张量")
        model.model.load_state_dict(weights,strict=True)
        expected=asset.digest
    update(row, seed=expected, **({} if resume else {"initial":expected}))

    def saved(trainer):
        db.session.refresh(row)
        row.epoch = trainer.epoch+1
        if row.epoch < plan["epochs"]:
            shutil.copyfile(trainer.last,root/"next.pt")
            (root/"next.pt").replace(root/"last.pt")
            update(row, checkpoint=rel.sha(root/"last.pt"))
        else:
            db.session.commit()
        if row.command == "cancel" or (row.command == "pause" and row.epoch < plan["epochs"]):
            raise InterruptedError()
        validate(row)

    model.add_callback("on_model_save", saved)
    device="cpu"
    if plan.get("device")=="gpu":
        import torch
        if not torch.cuda.is_available() or torch.cuda.device_count()!=1:
            raise ValueError("独立训练卡不可用")
        free,total=torch.cuda.mem_get_info()
        if free<4*1024**3:
            raise ValueError("训练卡空闲显存不足")
        torch.cuda.set_per_process_memory_fraction(min(.25,4*1024**3/total))
        device="cuda:0"
        update(row,gpu=torch.cuda.get_device_name(0))
    meter=TrainingMeter(SimpleNamespace(work_org=row.org,id=-row.id,owner_ref=f"user:{row.author}"))
    model.add_callback("on_train_batch_end",lambda trainer:meter.tick())
    args = dict(device=device, workers=0, plots=False, amp=False)
    meter.start(device)
    try:
        if resume:
            model.train(resume=True, **args)
        else:
            augmentation={"off":dict(mosaic=0.,fliplr=0.,translate=0.,scale=0.,hsv_h=0.,hsv_s=0.,hsv_v=0.),
                          "standard":{}, "strong":dict(mosaic=1.,mixup=.1,degrees=8.,scale=.6)}
            args.update(augmentation[plan.get("augmentation","standard")])
            model.train(data=str(root/"data/data.yaml"), imgsz=plan["size"], epochs=plan["epochs"], batch=plan["batch"],
                        project=str(root), name="fit", exist_ok=True, cache=False, save=True, nbs=plan["batch"],
                        optimizer=plan["optimizer"], lr0=plan["lr"], close_mosaic=0, seed=42, **args)
    finally:
        meter.tick(final=True)
    db.session.refresh(row)
    if row.command == "cancel":
        raise InterruptedError()
    shutil.copyfile(model.trainer.best,root/"best.pt")
    update(row, best=rel.sha(root/"best.pt"), checkpoint=None)
    (root/"last.pt").unlink(missing_ok=True)
    shutil.rmtree(root/"fit",ignore_errors=True)


def publish(row, root):
    from ultralytics import YOLO
    row.state, row.command = "evaluating",""
    update(row)
    model = YOLO(str(verified(root/"best.pt",row.evidence["best"])))
    onnx = Path(model.export(format="onnx", imgsz=640, dynamic=False, opset=13,
                             simplify=False, device="cpu", batch=1))
    metrics = evaluate(model, onnx, root/"data", row.plan)
    validate(row, onnx.stat().st_size)
    family_id = row.id
    if row.plan["parent"]:
        family_id = db.session.get(BuildRun,row.plan["parent"]).evidence["family"]
    family = f"YOLO11n · 训练 #{family_id}"
    if Release.query.filter_by(project=row.project,kind="model",family=family).first() and not row.plan["parent"]:
        raise ValueError("模型系列名已被占用")
    info = dict(classes=row.plan["data"]["classes"], build=row.id, task="detect",
                snapshot=row.plan["data"]["id"], map50=metrics["map50"])
    release = rel.publish_weight(row.project,row.author,onnx,family,None,info,row.plan["baseline"],commit=False)
    update(row, **metrics, release=release.id, version=release.version, family=family_id)
    onnx.unlink(missing_ok=True)


def check_chip(report, evidence):
    lines = report.splitlines()
    if "chip: BM1684X" not in lines or not lines[0].startswith("bmodel version: "):
        raise ValueError("芯片型号不符")
    for kind in ("input", "output"):
        tensors = [s for s in lines if s.startswith(kind + ": ")]
        if len(tensors) != 1 or f", {evidence[kind]}, float32," not in tensors[0]:
            raise ValueError("芯片模型张量与 ONNX 不一致")
    return lines[0].split(": ",1)[1]


def compile_chip(row, root):
    row.state = "compiling"
    update(row, chipStage="verify")
    asset = db.session.get(Release, row.evidence["release"])
    onnx = verified(rel.verify(asset),row.evidence["onnx"])
    if row.evidence.get("grid"):
        if not asset.info.get("publicId") or row.evidence["sourceHash"] != asset.digest:
            raise ValueError("公共模型来源不一致")
        onnx = verified(root/"square.onnx", row.evidence["compileHash"])
    env = dict(os.environ, PYTHONPATH="/compiler:/compiler/tpu_mlir/python", OMP_NUM_THREADS="1")
    with tempfile.TemporaryDirectory(dir=root) as work:
        shutil.copyfile(onnx,Path(work)/"det.onnx")
        for tool,args in (
            ("model_transform",["--model_name","det","--model_def","det.onnx",
                                "--input_shapes","[[1,3,640,640]]","--mlir","det.mlir"]),
            ("model_deploy",["--mlir","det.mlir","--quantize","F16","--chip","bm1684x","--model","det.bmodel"]),
        ):
            update(row, chipStage=tool)
            # The wheel bundles an older libc. Use the sandbox's matching loader and libc.
            script = ('import os,tpu_mlir,runpy;'
                      'os.environ["LD_LIBRARY_PATH"]="/usr/lib/x86_64-linux-gnu:"+os.environ["LD_LIBRARY_PATH"];'
                      f'runpy.run_module("tools.{tool}",run_name="__main__")')
            subprocess.run(["/py310/bin/python3","-c",script,*args],cwd=work,env=env,timeout=600,check=True)
        update(row, chipStage="inspect")
        artifact = Path(work)/"det.bmodel"
        if artifact.stat().st_size < 1024:
            raise ValueError("编译文件无效")
        lib = "/compiler/tpu_mlir/lib"
        report = subprocess.run(
            ["/compiler/tpu_mlir/bin/model_tool", "--info", "det.bmodel"],
            env=dict(env, LD_LIBRARY_PATH=f"/usr/lib/x86_64-linux-gnu:{lib}:{lib}/capi:{lib}/third_party"),
            cwd=work, timeout=30, check=True, text=True, stdout=subprocess.PIPE)
        version = check_chip(report.stdout, row.evidence)
        artifact.replace(root/"det.bmodel")
    validate(row)
    update(row, chipStage="done", format=version, chip="BM1684X", precision="FP16", compiler="TPU-MLIR 1.31",
           bmodel=rel.sha(root/"det.bmodel"), bytes=(root/"det.bmodel").stat().st_size)


def inspect_import(row):
    asset=validate(row)
    row.state="evaluating"
    update(row)
    env=dict(PATH=os.defpath,PYTHONPATH="/cpu",OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",CUDA_VISIBLE_DEVICES="")
    with tempfile.TemporaryDirectory() as work:
        export = Path(work)/"square.onnx"
        adapt = asset.info.get("publicId") and edge_grid.supported(asset.digest)
        info=json.loads(subprocess.check_output(["/venv/bin/python","-B",str(Path(__file__).with_name("onnx_probe.py")),
                        str(rel.verify(asset)), *([str(export)] if adapt else [])],cwd=work,env=env,timeout=40))
        if adapt:
            if info["sourceHash"] != asset.digest:
                raise ValueError("公共模型已变化")
            target = builds.folder(row.id)/"square.onnx"
            with tempfile.TemporaryDirectory(dir=target.parent) as stage_dir:
                staged = Path(stage_dir)/target.name
                shutil.copyfile(export, staged)
                verified(staged, info["compileHash"]).replace(target)
    labels=info.pop("classes")
    if asset.info.get("classes") and labels!=asset.info["classes"]:
        raise ValueError("模型标签元数据不一致")
    row.plan=dict(row.plan,data=dict(row.plan["data"],classes=labels))
    update(row,**info,release=asset.id,version=asset.version,family=asset.id,onnx=asset.digest,images=0)


def process(row):
    root = builds.folder(row.id)
    root.mkdir(parents=True, exist_ok=True)
    try:
        validate(row)
        if row.plan.get("onnx"):
            inspect_import(row)
        elif not row.evidence.get("release"):
            stage(row,root/"data")
            if not row.evidence.get("best"):
                fit(row,root)
            publish(row,root)
        shutil.rmtree(root/"data", ignore_errors=True)
        if row.plan["target"] == "BM1684X":
            compile_chip(row,root)
        row.state = "ready"
    except InterruptedError:
        row.state = "paused" if row.command=="pause" else "cancelled"
        if row.state == "cancelled":
            shutil.rmtree(root, ignore_errors=True)
            row.evidence = {}
    except Exception as exc:
        traceback.print_exc()
        db.session.rollback()
        row.error = {"training":"训练失败，请核对数据版本和训练配置",
                     "evaluating":"导出、评测或边缘解码校验失败",
                     "compiling":"芯片构建失败，已保留 ONNX，可重试构建"}.get(row.state,"任务失败")
        if row.plan.get("onnx") and row.state=="evaluating":
            row.error="ONNX 试运行失败，请检查标准算子、类别元数据和 640 检测头"
        if isinstance(exc, Forbidden):
            row.error = "项目或训练授权已失效"
        elif type(exc) == builds.customer_limits.LimitError:
            row.error = str(exc)
        row.state = "compile_failed" if row.evidence.get("release") else "failed"
    finally:
        shutil.rmtree(root/"data", ignore_errors=True)
    row.command = ""
    db.session.commit()


def consume():
    from services.v5_queue import claim
    while True:
        db.session.remove()
        with claim() as row:
            if row is not None:
                gpu=row.plan.get("device")=="gpu"
                allowed=os.environ.get("CUDA_VISIBLE_DEVICES","")
                token=rel.worker_actor.set(row.author)
                try:
                    with tenant_scope.worker_scope(row.org):
                        process(row)
                finally:
                    rel.worker_actor.reset(token)
        if row is None:
            time.sleep(2)
        elif gpu:
            # Release the CUDA context between customers.
            db.session.remove()
            os.environ["CUDA_VISIBLE_DEVICES"]=allowed
            os.execv("/venv/bin/python",["python","-B","-u","-m","services.p4_worker"])


if __name__ == "__main__":
    from p01_wsgi import app
    import cv2
    cv2.setNumThreads(1)
    if not app.config.get("EDGE_P4_PREVIEW") or app.config["SQLALCHEMY_DATABASE_URI"] != "sqlite:////state/db/console.sqlite3":
        raise SystemExit("isolated preview required")
    with app.app_context():
        consume()
