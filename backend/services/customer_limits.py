"""Admission checks for the isolated V4 API. No remote training or device calls."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile

from flask import current_app
from security import current_user
from services import account_preview as account

GB = 10**9


class LimitError(ValueError):
    pass


def entitlement(org, actor=None):
    try:
        state = account.call(dict(Action="state", Actor=actor or current_user().id, Org=org, Project=0))
    except (account.Conflict, OSError) as e:
        raise LimitError("客户额度暂时无法核验，请稍后再试") from e
    if state["Until"] <= state["Now"]:
        raise LimitError("客户套餐未激活或已过期，请在账户授权页面激活或续费")
    return state["Limits"]


def check_training(job):
    if not current_app.config.get("EDGE_V4_PREVIEW"):
        return
    if not job.work_org:
        raise LimitError("请选择已归属客户的训练任务")
    limits = entitlement(job.work_org)
    used = account.usage(job.work_org)
    if 0 <= limits["GB"] <= used["GB"]:
        raise LimitError("存储空间不足，请清理文件或增加存储额度")
    if str(job.hyperparams_dict().get("device", "cpu")).lower() != "cpu":
        if limits["Hours"] == 0:
            raise LimitError("此套餐没有可用 GPU 卡时")
        if used["Hours"] is not None and 0 < limits["Hours"] <= used["Hours"]:
            raise LimitError("GPU 卡时不足，请增加额度")


@contextmanager
def storage_lock(org):
    """Use the same lock for admission, sample publication and deletion, even if the plan expired."""
    if not org or not current_app.config.get("EDGE_V4_PREVIEW"):
        yield
        return
    import fcntl
    root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    with (root / f".customer-{org}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextmanager
def staging(org, raw):
    """Serialize admission and publication across workers on the preview host."""
    if not org or not current_app.config.get("EDGE_V4_PREVIEW"):
        yield raw
        return
    root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    if raw.resolve() != raw.absolute() or not raw.resolve().is_relative_to(root / "datasets"):
        raise LimitError("数据集目录异常")
    with storage_lock(org):
        limits = entitlement(org)
        if limits["GB"] == 0:
            raise LimitError("当前套餐无可用存储空间")
        with TemporaryDirectory(dir=root, prefix=".upload-") as folder:
            temp = Path(folder)
            incoming = temp / "incoming"
            incoming.mkdir()
            yield incoming


def check_zip(path):
    # Cap expanded temporary data independently of the commercial quota.
    with zipfile.ZipFile(path) as archive:
        if len(archive.filelist) > 100000:
            raise LimitError("单个压缩包的文件数超过 10 万")
        for entry in archive.filelist:
            name = entry.filename.replace(chr(92), "/")
            if name.startswith("/") or ".." in name or "//" in name or entry.flag_bits & 1:
                raise LimitError("压缩包包含非法路径或加密文件")
        return sum(entry.file_size for entry in archive.filelist)


@contextmanager
def publish(org, raw, staged):
    if raw == staged:
        yield
        return
    limits = entitlement(org)
    files = []
    change = 0
    for src in staged.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(staged)
        target = raw / rel
        if target.resolve() != target.absolute() or target.is_symlink() or target.is_dir():
            raise LimitError("上传路径与已有文件冲突")
        change += src.stat().st_size
        if target.exists() and target.stat().st_nlink == 1:
            change -= target.stat().st_size
        files.append((src, target, staged.parent / "backup" / rel))
    if limits["GB"] >= 0:
        used = account.usage(org)["StorageBytes"]
        if used + change > limits["GB"] * GB:
            raise LimitError(f"存储空间不足，剩余 {max(0, limits['GB'] * GB - used):,} 字节，本次净增 {change:,} 字节")
    moved = []
    try:
        for src, target, backup in files:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                target.replace(backup)
            moved.append((target, backup))
            src.replace(target)
        yield
    except BaseException:
        for target, backup in reversed(moved):
            if backup.exists():
                backup.replace(target)
            else:
                target.unlink(missing_ok=True)
        raise
