# Standalone cloud replay. Keep byte-for-byte body in sync with AI-Edge-Platform/se7/sop.py.
"""Single-workpiece packaging, driven by time-ordered detections before alert filtering.

A missing detector output is never evidence of an empty slot. The trained empty
class is positive visual evidence. A camera outage is distinct from an empty frame.
Each running (task, camera, application, version, session) owns one Packing instance.
"""
from copy import deepcopy
from math import isfinite
from uuid import uuid4


DEFAULT_REGIONS = {
    "box": [100, 100, 680, 900],
    "main": [150, 180, 420, 780],
    "kit": [460, 180, 640, 440],
    "manual": [460, 520, 640, 780],
    "label": [250, 320, 540, 640],
    "exit": [720, 100, 990, 900],
}
STEPS = {"box": "开箱入位", "main": "主件入槽", "kit": "放配件包",
         "manual": "放说明书", "closed": "合盖", "label": "贴标"}
SLOTS = ("main", "kit", "manual")
NAMES = {"main": "主件", "kit": "配件包", "manual": "说明书", "label": "标签"}
NUMBERS = {"stableMs": (200, 3000), "stepSeconds": (1, 3600), "cycleSeconds": (1, 86400)}


def recipe(spec):
    """Validate a bounded, ordered DAG. Slot IDs remain stable when reordering."""
    import re
    steps = spec.get('parts')
    if not isinstance(steps,list) or not 1<=len(steps)<=8:
        raise ValueError('请设置 1 至 8 个装箱工步')
    prior=set()
    required=set()
    for part in steps:
        if not isinstance(part,dict) or set(part)!={'key','name','requires','qty','optional','repeat','stableMs','seconds'}:
            raise ValueError('工序字段不完整')
        key=part['key']
        if (not isinstance(key,str) or not re.fullmatch(r'main|kit|manual|part[1-8]',key)
                or key in prior or not isinstance(part['name'],str)
                or not re.fullmatch(r'[\w \-（）()·]{1,20}',part['name']) or not part['name'].strip()
                or re.search('password|secret|token|口令|密码',part['name'],re.I)):
            raise ValueError('物料名称或编号无效')
        needs=part['requires']
        if (not isinstance(needs,list) or not all(isinstance(k,str) and k in required for k in needs)
                or len(set(needs))!=len(needs)):
            raise ValueError('前置工序须在当前步骤之前，且为必做项')
        for field,low,high in [('qty',1,12),('seconds',1,3600),('stableMs',200,3000)]:
            if type(part[field])!=int or not low<=part[field]<=high:
                raise ValueError('请检查各步骤的数量、时限和稳定时长')
        if type(part['optional'])!=bool or type(part['repeat'])!=bool:
            raise ValueError('请选择是否必做以及返工重验方式')
        prior.add(key)
        if not part['optional']:
            required.add(key)
    if 'main' not in required or len(set(p['name'].strip() for p in steps))!=len(steps):
        raise ValueError('主件必须保留且不可选放，工步名称不能重复')
    if not isinstance(spec.get('labels'),dict) or set(spec['labels'])!=prior|{'open','closed','label','empty'}:
        raise ValueError('请为各物料和箱体状态选择类别')
    return {p['key']:p for p in steps}


def regions_for(spec):
    if spec.get('schema')!=2:
        return deepcopy(DEFAULT_REGIONS)
    keys=list(recipe(spec))
    regions={k:DEFAULT_REGIONS[k][:] for k in ('box','label','exit')}
    if set(keys)==set(SLOTS):
        return deepcopy(DEFAULT_REGIONS)
    for i,k in enumerate(keys):
        x,y=130+i%2*273,120+i//2*188
        regions[k]=[x,y,x+232,y+154]
    return regions


def check_sources(spec,deps):
    labels=spec['labels']
    if spec['schema']==1:
        if len(deps)!=1 or not set(labels.values()).issubset(deps[0]['labels']):
            raise ValueError('工位模型与步骤标签不一致')
        return
    by_id={str(d['id']):d['labels'] for d in deps}
    used=set()
    for val in labels.values():
        rid,sep,label=val.partition('/')
        if not sep or rid not in by_id or by_id[rid].count(label)!=1:
            raise ValueError('步骤须绑定当前模型的唯一类别')
        used.add(rid)
    if set(by_id)!=used or len(by_id)>4:
        raise ValueError('每个检测模型都须绑定工序，最多四个模型')


def validate(spec):
    keys = {"schema", "kind", "labels", "order", "optionalManual", "minFps", *NUMBERS}
    custom=isinstance(spec,dict) and spec.get('schema')==2
    if custom:
        keys.add('parts')
        recipe(spec)
    if (not isinstance(spec, dict) or spec.keys() != keys or type(spec["schema"]) is not int
            or spec["schema"] not in (1,2) or spec["kind"] != "packing"
            or spec["order"] not in ("either", "kit-first", "manual-first")
            or type(spec["optionalManual"]) is not bool or type(spec["minFps"]) is not int
            or spec["minFps"] not in (1, 2, 5)):
        raise ValueError("包装齐套规则版本或顺序配置无效")
    for key, (low, high) in NUMBERS.items():
        if type(spec[key]) is not int or not low <= spec[key] <= high:
            raise ValueError("包装齐套计时范围无效")
    labels = spec["labels"]
    if (not isinstance(labels, dict) or (not custom and labels.keys() != {"open", "closed", "empty", "label", *SLOTS})
            or any(not isinstance(v, str) or not 1 <= len(v) <= (160 if custom else 128) or v != v.strip()
                   or not v.isprintable() for v in labels.values()) or len(set(labels.values())) != len(labels)):
        raise ValueError("请为工序分配不同的模型类别，包括明确可见的空槽类别")


def validate_regions(regions, spec=None):
    from itertools import combinations
    slots=tuple(recipe(spec)) if spec and spec.get("schema")==2 else SLOTS
    if not isinstance(regions, dict) or regions.keys() != {"box","label","exit",*slots}:
        raise ValueError("请标定所有工位区域")
    for r in regions.values():
        if (not isinstance(r, list) or len(r) != 4
                or any(type(v) is not int or not 0 <= v <= 1000 for v in r)
                or r[2] - r[0] < 20 or r[3] - r[1] < 20):
            raise ValueError("工位区域宽高须至少为画面的 2%")
    b = regions["box"]
    for key in (*slots, "label"):
        r = regions[key]
        if r[0] < b[0] or r[1] < b[1] or r[2] > b[2] or r[3] > b[3]:
            raise ValueError("各物料槽和标签位须在箱位内部")
    for x, y in (("box","exit"),*combinations(slots,2)):
        a, b = regions[x], regions[y]
        if max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3]):
            raise ValueError("物料槽之间、箱位与出件区之间不能重叠")


def _contains(r, x, y):
    return r[0] <= x < r[2] and r[1] <= y < r[3]


class Packing:
    def __init__(self, spec, regions):
        validate(spec)
        validate_regions(regions,spec)
        self.spec = deepcopy(spec)
        self.regions = deepcopy(regions)
        self.classes = {v: k for k, v in spec["labels"].items()}
        self.required = SLOTS[:2] if spec["optionalManual"] else SLOTS
        self.parents = {"main": (), "kit": ("main",), "manual": ("main",)}
        if spec["order"] == "kit-first":
            self.parents["manual"] = ("main", "kit")
        elif spec["order"] == "manual-first" and not spec["optionalManual"]:
            self.parents["kit"] = ("main", "manual")
        self.parts=recipe(spec) if spec["schema"]==2 else {}
        self.keys=tuple(self.parts) or SLOTS
        self.names=dict(NAMES)
        self.titles=dict(STEPS)
        if self.parts:
            self.required=tuple(k for k,v in self.parts.items() if not v["optional"])
            self.parents={k:tuple(p["requires"]) for k,p in self.parts.items()}
            self.names={k:p["name"]+(f" × {p['qty']}" if p["qty"]>1 else "") for k,p in self.parts.items()}
            self.names["label"]="标签"
            self.titles={"box":"开箱入位",**{k:"放"+self.names[k] for k in self.keys},"closed":"合盖","label":"贴标"}
        self.last = None
        self.offline = False
        self.windows = {}
        self.outbox = []
        self.armed = False
        self._reset()

    def _reset(self):
        self.cycle = ""
        self.status = "idle"
        self.message = "请先清空工位，等待空台确认"
        self.started = self.elapsed = self.gap = self.reworks = 0
        self.timeline, self.issues = [], []
        self.done, self.timers = {}, {}
        self.invalid, self.missing, self.unknown = set(), set(), set()
        self.empty_at = {}
        self.attempts=[]
        self.numbers={}
        self.paused_at=None
        self.pause_ms=0
        self.controls=[]
        self.slots = {}
        self.lid = self.departed = self.repairing = False
        self.label = None
        self.lost = None

    def _note(self, message):
        # Bound persistent history even on a continuously reopened carton.
        if len(self.timeline) == 64:
            self.timeline.pop(1)
        self.timeline.append(dict(atMs=self.elapsed, message=message))

    def _problem(self, kind, step, message):
        if kind == "unknown":
            self.unknown.add(step)
        if any(x["type"] == kind and x["step"] == step for x in self.issues):
            return
        self.issues.append(dict(type=kind, step=step, atMs=self.elapsed, message=message))
        self._note(message)
        self.changed = True

    def _mark(self, key):
        if key not in self.done:
            self.numbers[key]=self.numbers.get(key,0)+1
            self.attempts=self.attempts[-95:]
            self.attempts.append(dict(step=key,number=self.numbers[key],
                                      atMs=self.elapsed,waitMs=max(0,self.elapsed-self.gap-self.pause_ms-self.timers.get(key,self.elapsed)),
                                      revoked=None))
            self.done[key] = self.elapsed
            self.timers.pop(key, None)
            self._note(self.titles[key] + "已确认")

    def _stable(self, key, value, now):
        # Millisecond timestamps avoid floating point drift at exact thresholds.
        if key not in self.windows or self.windows[key][0] != value:
            self.windows[key] = value, now
            return False
        return now - self.windows[key][1] >= self.parts.get(key,{}).get("stableMs",self.spec["stableMs"])

    def _scene(self, detections):
        cartons, hits = [], {k: [] for k in self.names}
        positions={k:set() for k in self.keys}
        for obj in detections:
            name = self.classes.get(obj.get("label"))
            if not name:
                continue
            x1, y1, x2, y2 = obj["box"]
            if not (0 <= x1 < x2 <= 640 and 0 <= y1 < y2 <= 640):
                raise ValueError("工位检测坐标无效")
            x, y = (x1 + x2) * 1000 / 1280, (y1 + y2) * 1000 / 1280
            if name in ("open", "closed"):
                if _contains(self.regions["box"], x, y):
                    cartons.append(name)
                elif _contains(self.regions["exit"], x, y):
                    cartons.append("out" if name == "closed" else "out-open")
                else:
                    cartons.append("moving")
            else:
                for key in hits:
                    if _contains(self.regions[key], x, y):
                        if name == "empty":
                            hits[key].append("empty")
                        elif name == key:
                            if key in positions:
                                if (x,y) in positions[key]:
                                    hits[key].append("conflict")
                                positions[key].add((x,y))
                            hits[key].append("full")
                        elif key != "label" and name in self.keys:
                            hits[key].append("conflict")
        if len(cartons) > 1:
            phase = "multiple"
        elif cartons:
            phase = cartons[0]
        else:
            phase = "obscured" if any(hits.values()) else "blank"
        # A duplicate, a wrong material or conflicting evidence is never a pass.
        def evidence(k,v):
            if v==["empty"]:
                return "empty"
            if v and all(x=="full" for x in v):
                need=self.parts.get(k,{}).get('qty',1)
                return "full" if len(v)==need else ("short" if len(v)<need else "unknown")
            return "unknown"
        return phase, {k:evidence(k,v) for k,v in hits.items()}

    def _revoke(self,key):
        if self.done.pop(key,None) is not None:
            for record in reversed(self.attempts):
                if record['step']==key and record['revoked'] is None:
                    record['revoked']=self.elapsed
                    break

    def _rework(self, message, reset_closure=True):
        if not self.repairing:
            self.reworks += 1
            self.repairing = True
        self._note(message)
        for key in (("closed", "label") if reset_closure else ("label",)):
            self._revoke(key)
            self.timers.pop(key, None)

    def _remove(self, key):
        if key in self.done or key in self.invalid:
            self._rework(self.names[key] + "已取出，请重新核对", reset_closure=(key != "label"))
            self.invalid.discard(key)
            self._revoke(key)
            still_present = []
            affected={key}
            for child, parents in self.parents.items():
                if affected.intersection(parents) and child in self.done:
                    affected.add(child)
                    self._revoke(child)
                    self.invalid.add(child)
                    self._note(self.names[child] + "需要重新取放")
                    if self.slots.get(child) == "full":
                        still_present.append(child)
            if still_present:
                self._problem("order", key, self.names[key] + "取出后，" + "、".join(
                    self.names[k] for k in still_present) + "需按顺序重放")

    def _open(self):
        if self.lid:
            self._rework("重新开箱，复查物料")
            self.lid = False
            self.label = None
            self.missing.clear()
            # Keep previously confirmed materials, but never credit a repair
            # from a negative observation made before the carton was closed.
            self.empty_at.clear()
            for k,rule in self.parts.items():
                if rule['repeat'] and k in self.done:
                    self._remove(k)
                    self.invalid.add(k)
                    self._note(self.names[k]+"须重新取放")
        for key in self.keys:
            if self.slots.get(key) == "short" and key in self.done:
                self._remove(key)
                self.invalid.add(key)
            if self.slots.get(key) == "empty":
                self._remove(key)
                self.empty_at[key] = self.elapsed
        # Compare with the previous observation, not the iteration order of slots.
        prior = set(self.done)
        for key in self.keys:
            if self.slots.get(key) != "full" or key in prior or key in self.invalid:
                continue
            # Only a stable empty -> full transition in the current attempt
            # proves a placement. A preloaded part may just have become visible.
            empty = self.empty_at.pop(key, None)
            if empty is None or any(empty < self.done[p] for p in self.parents[key] if p in prior):
                self.invalid.add(key)
                self._problem("unknown", key, "放入" + self.names[key] + "前未确认空槽，请复核")
                continue
            first = next((p for p in self.parents[key] if p not in prior), None)
            if first:
                self.invalid.add(key)
                if first in self.invalid:
                    continue  # A single earlier ordering mistake blocks its dependents.
                if self.slots.get(first) == "empty":
                    self._problem("order", key, "顺序错误，请取出%s，先放%s" % (self.names[key], self.names[first]))
                else:
                    self._problem("unknown", key, "%s与%s的先后无法确认，请复核" % (self.names[first], self.names[key]))
            elif (not self.parts and key == "manual" and self.spec["optionalManual"]
                  and self.spec["order"] == "manual-first" and "kit" in self.done):
                self.invalid.add(key)
                if "kit" in prior:
                    self._problem("order", key, "选放说明书时须先于配件包，请重新核对")
                else:
                    self._problem("unknown", key, "说明书与配件包同时出现，无法确认先后")
            else:
                self._mark(key)

    def _closed(self, label):
        if not self.lid:
            self.lid = True
            self.repairing = False
            if label == "empty" and "label" in self.invalid:
                self._remove("label")
            if self.invalid and not any(i["type"] in ("order", "unknown") for i in self.issues):
                first = next(k for k in self.keys if k in self.invalid)
                self._problem("unknown", first, "返工后未确认重新取放" + self.names[first] + "，请复核")
            for key in self.required:
                if key in self.invalid:
                    continue
                if self.slots.get(key) in ("empty","short"):
                    self.missing.add(key)
                    self._problem("missing", key, "合盖前确认缺少" + self.names[key] + "，请重新开箱补放")
                elif self.slots.get(key) != "full" or key not in self.done:
                    self._problem("unknown", key, "合盖前无法确认" + self.names[key] + "，请复核")
            if not self.missing and not (self.invalid-{"label"}) and all(
                    self.slots.get(k) == "full" and k in self.done for k in self.required):
                self._mark("closed")
            if label == "full" and "label" not in self.invalid:
                self._problem("unknown", "label", "合盖和标签同时出现，无法确认贴标顺序")
        self.label = label
        if "closed" in self.done:
            if label == "full" and "label" not in self.invalid:
                self._mark("label")
            elif label == "empty":
                self._remove("label")

    def _out(self, opened):
        if self.departed:
            return
        self.departed = True
        self._note("检测到出件")
        if opened or not self.lid:
            self._problem("unknown", "closed", "未确认合盖即出件，请复核")
        elif "closed" in self.done:
            if self.label == "empty":
                self.missing.add("label")
                self._problem("missing", "label", "出件前确认缺少标签")
            elif "label" in self.invalid:
                return
            elif self.label != "full" or "label" not in self.done:
                self._problem("unknown", "label", "出件前无法确认标签，请复核")

    def _pending(self):
        if self.departed:
            return []
        if self.lid:
            return ["label"] if "closed" in self.done and "label" not in self.done else []
        return [k for k in self.required if k not in self.done
                and all(p in self.done for p in self.parents[k])] or (
                ["closed"] if all(k in self.done for k in self.required) else [])

    def _clock(self):
        active = self.elapsed - self.gap - self.pause_ms
        pending = self._pending()
        self.timers = {k: self.timers.get(k, active) for k in pending}
        for key, start in self.timers.items():
            if active - start >= self.parts.get(key,{}).get("seconds",self.spec["stepSeconds"]) * 1000:
                # A slot is absent from this map while a change is stabilising.
                # Only a sustained, explicit unknown justifies an occlusion alert.
                # Closure still requires positive, stable evidence for each slot.
                if key in self.keys and key not in self.slots:
                    continue
                if key in self.keys and self.slots[key] == "unknown":
                    self._problem("unknown", key, "长时间看不清" + self.names[key] + "槽，请复核")
                elif key not in self.invalid:
                    self._problem("timeout", key, self.titles[key] + "等待超时")
        if active >= self.spec["cycleSeconds"] * 1000:
            self._problem("timeout", "cycle", "本轮作业超时")

    def _guide(self):
        if self.departed:
            return "出件已确认，请清空工位"
        if self.missing:
            return "请重新开箱，补放" + "、".join(self.names[k] for k in self.keys if k in self.missing)
        if "label" in self.invalid:
            return "合盖前已贴标，请取下并重新贴标"
        if self.invalid:
            uncertain = self.invalid & self.unknown
            if uncertain:
                return "请班组长核对" + "、".join(self.names[k] for k in self.keys if k in uncertain) + "的放入过程"
            return ("请重新开箱，" if self.lid else "请") + "取出并按顺序重放" + "、".join(
                self.names[k] for k in self.keys if k in self.invalid)
        if self.lid:
            if "closed" not in self.done:
                return "物料未能确认，请申请复核"
            return "请贴标" if "label" not in self.done else "请将成品移至出件区"
        pending = self._pending()
        if pending == ["closed"] and any(self.slots.get(k) != "full" for k in self.required):
            return "请移开遮挡，重新核对物料后合盖"
        return "下一步，" + "、".join(self.titles[k] for k in pending)

    def _settle(self, interrupted=False):
        if interrupted:
            self.status, self.message = "interrupted", "任务中断，本轮未完成"
        elif self.unknown:
            self.status, self.message = "review", "关键画面或顺序无法确认，请班组长复核"
        elif (self.invalid or self.missing or "label" not in self.done
              or any(i["type"] == "timeout" for i in self.issues)):
            self.status, self.message = "failed", "本轮存在未纠正异常，请核查"
        elif self.reworks or self.issues:
            self.status, self.message = "corrected", "返工后完成，等待下一件"
        else:
            self.status, self.message = "completed", "本轮完成，等待下一件"
        self._note(self.message)
        self.changed = True

    def _process(self, phase, now):
        if phase == "blank":
            if self.status == "running":
                if not self.departed:
                    # A carton may briefly pass between the station and the exit.
                    if self.lost is None:
                        self.lost = now
                    if now - self.lost < max(1000, self.spec["stableMs"]):
                        self.message = "等待确认出件，请勿换件"
                        return
                    self._problem("unknown", "cycle", "未确认出件，工位已空，请复核")
                else:
                    self._clock()
                self._settle()
            self.armed = True
            if self.status == "idle":
                self.message = "请放入空箱"
            return
        if self.status != "running":
            if phase == "moving":
                return  # Movement into the box region need not invalidate a clear table.
            if phase != "open" or not self.armed:
                self.armed = False
                if self.status == "idle":
                    self.message = "请先清空工位，等待空台确认"
                return
            self._reset()
            self.cycle = uuid4().hex
            self.status, self.armed = "running", False
            self.started = self.windows["phase"][1]
            self.elapsed = now - self.started
            self.slots = self.current
            self._mark("box")
            if self.slots.get("main") == "full":
                self._problem("unknown", "main", "入位时已放主件，请核对是否为半成品")
        if self.departed:
            if phase not in ("out", "out-open", "moving"):
                self._problem("unknown", "cycle", "出件后未确认空台，无法区分新旧工件")
                self._settle()
            else:
                self._clock()
            return
        if phase in ("out", "out-open"):
            self._out(phase == "out-open")
        elif phase in ("multiple", "obscured", "moving"):
            if self.lost is None:
                self.lost = now
            if phase == "multiple" or now - self.lost >= max(1000, self.spec["stableMs"]):
                self._problem("unknown", "cycle", "工件重叠或位置不明，请核查本轮")
            self.message = "无法确定工件位置，请检查工位"
            return
        else:
            if self.lost is not None:
                self._problem("unknown", "cycle", "工件离位后返回，请核查本轮")
                self.lost = None
            if phase == "open":
                if self.current.get('label')=="full":
                    self.invalid.add('label')
                    self._problem("order","label","合盖前已看到标签，不能确认贴标顺序")
                self._open()
            elif phase == "closed":
                self._closed(self.current.get("label"))
        self._clock()
        self.message = self._guide()
        if self.unknown:
            self.message = "本轮需复核。" + self.message
        if any(i["type"] == "timeout" for i in self.issues):
            self.message = "作业超时。" + self.message

    def observe(self, detections, now):
        """Accept one 640 x 640 decoded frame, or None on a declared camera outage."""
        if not isfinite(now):
            raise ValueError("工位观测时间无效")
        t = round(now * 1000)
        if self.paused_at is not None:
            return
        if self.last is not None and t <= self.last:
            return
        self.changed = False
        delta = 0 if self.last is None else t - self.last
        self.last = t
        if self.status == "running":
            self.elapsed = t - self.started
        if detections is None or self.offline or delta > 2500 / self.spec["minFps"]:
            self.windows.clear()
            self.armed = False
            if self.status == "running":
                self.gap += delta
                self.slots, self.label = {}, None
                self._problem("unknown", "cycle", "视频中断或采样不足，请复核")
                self.message = "视频中断或采样不足，请复核"
        self.offline = detections is None
        if not self.offline:
            phase, evidence = self._scene(detections)
            ready = self._stable("phase", phase, t)
            self.current = {}
            for k, value in evidence.items():
                if phase not in (("open","closed") if k=="label" else ("open",)):
                    self.windows.pop(k, None)
                elif self._stable(k, (phase,value), t):
                    self.current[k] = value
            # A slot transition currently in progress has no confirmed value.
            if phase == "open":
                self.slots = self.current
            elif phase == "closed":
                self.label = self.current.get("label")
            if ready:
                self._process(phase, t)
        if self.changed:
            self.outbox.append(self.snapshot())

    def control(self,op,now):
        t=round(now*1000)
        if self.status!="running" or op not in ("pause","resume","abort"):
            raise ValueError("当前轮次不能执行该操作")
        if (op=="pause" and self.paused_at is not None) or (op=="resume" and self.paused_at is None):
            raise ValueError("工位状态已更新，请刷新")
        if self.last is not None and t<self.last:
            raise ValueError("工位时间异常")
        self.elapsed=t-self.started
        self.windows.clear()
        if self.paused_at is not None:
            self.pause_ms+=max(0,t-self.paused_at)
            self.paused_at=None
        self.last=t
        self.controls=self.controls[-31:]
        self.controls.append(dict(op=op,atMs=self.elapsed))
        if op=="abort":
            self.stop(now)
            return
        if op=="pause":
            self.paused_at=t
            self.message="已暂停计时，请保持物料原位"
        else:
            self.message="已恢复，请复核暂停期间的物料"
            self._problem("unknown","cycle","作业已恢复，暂停期间的物料变化须复核")
        self._note(self.message)
        self.outbox.append(self.snapshot())

    def stop(self, now):
        self.windows.clear()
        self.armed = False
        if self.status == "running":
            self.elapsed = max(self.elapsed, round(now * 1000) - self.started)
            if self.paused_at is not None:
                self.pause_ms+=max(0,round(now*1000)-self.paused_at)
                self.paused_at=None
            self._settle(interrupted=True)
            self.outbox.append(self.snapshot())

    def snapshot(self):
        def state(key):
            if key in self.unknown:
                return "unknown"
            if key in self.invalid or key in self.missing:
                return "error"
            if key in self.done:
                return "done"
            return "waiting"

        steps = [dict(key=k, name=v, state=state(k), atMs=self.done.get(k),
                      optional=k in self.keys and k not in self.required) for k, v in self.titles.items()]
        return dict(cycle=self.cycle, status=self.status, elapsedMs=self.elapsed, gapMs=self.gap,
                    steps=steps, message=self.message, issues=deepcopy(self.issues),
                    reworks=self.reworks, timeline=deepcopy(self.timeline),paused=self.paused_at is not None,
                    pauseMs=self.pause_ms,attempts=deepcopy(self.attempts[-96:]),controls=deepcopy(self.controls[-32:]))

    def drain(self):
        changes, self.outbox = self.outbox, []
        return changes
