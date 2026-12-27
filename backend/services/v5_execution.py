"""SE7 checks shared by the template, advanced editor and commercial gate."""


def diagnose(nodes, edges, dependencies, fields):
    """Walk in the runtime's topological order and propagate possible labels per node."""
    errors = []
    models = {d["id"]: d for d in dependencies}
    parents = {n["id"]: [] for n in nodes}
    for a, b in edges:
        if a not in parents or b not in parents:
            return ["执行清单引用了不存在的节点"]
        parents[b].append(a)
    active = {}
    guarded = {}
    options = fields.get("Advanced", {})
    default = lambda key, fallback: options.get(key, {}).get("Default", fallback)
    persistent = default("MinFrames", 1) > 1 or default("Duration", 0) > 0
    mode = default("Mode", 1)
    for node in nodes:
        kind, key, cfg = node["type"], node["id"], node["config"]
        upstream = parents[key]
        if any(k not in active for k in upstream):
            return [f"{key} · 运行清单顺序错误或存在循环"]
        labels = set().union(*(active[k] for k in upstream))
        guarded[key] = bool(upstream) and all(guarded[k] for k in upstream)
        if kind == "detect.yolo":
            dep = models.get(cfg.get("releaseId"))
            if not dep:
                errors.append(f"{key} · 缺少发布绑定的检测模型")
                labels = set()
            else:
                labels = set(enumerate(dep["labels"]))
            if mode == 2 and persistent:
                errors.append(f"{key} · 越线为瞬时事件，不能同时要求连续多帧或持续秒数")
            if mode == 2 and default("LineY", 50) in (0, 100):
                errors.append(f"{key} · 越线位置必须位于画面内部")
            guarded[key] = False
        if kind in ("logic.alert", "logic.classes"):
            selected = cfg.get("classes") or cfg.get("labels") or []
            if isinstance(selected, str):
                selected = [v.strip() for v in selected.split(",") if v.strip()]
            if not isinstance(selected, (tuple, list)):
                errors.append(f"{key} · 类别筛选格式无效")
            elif selected:
                wanted = set(map(str, selected))
                available = {str(v) for pair in labels for v in pair}
                if wanted - available:
                    errors.append(f"{key} · 上游模型没有类别 " + "、".join(sorted(wanted-available))[:160])
                labels = {(index, name) for index, name in labels if str(index) in wanted or name in wanted}
            if kind == "logic.alert":
                guarded[key] = True
        if kind.startswith("sink."):
            if not labels:
                errors.append(f"{key} · 输出分支没有可执行的检测结果")
            if kind == "sink.db" and persistent and not guarded[key]:
                errors.append(f"{key} · 持续时间和连续帧须经告警节点后入库")
        active[key] = labels
    return errors
