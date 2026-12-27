"""Deterministic clip-level scoring. Inputs contain annotations, never video or URLs."""
from collections import defaultdict
from math import ceil, isfinite
from re import fullmatch

from services.releases import fingerprint
from services.resource_hub import text

ALGORITHM = "events-1"
LIMITS = {
    "cameras": (1, 500), "hours": (0.001, 100000), "events": (1, 100000),
    "recall": (0, 1), "falsePerDay": (0, 10000), "p95": (0, 600),
}
COUNT_LIMITS = {"segments": (1, 500), "mae": (0, 10000), "wrongDirection": (0, 10000)}


def check(value, message):
    if not value:
        raise ValueError(message)


def numeric(n, low, high, integer=False):
    check(type(n) in ((int,) if integer else (int, float)) and low <= n <= high and isfinite(n),
          f"请填写 {low} 到 {high} 范围内的有效数值")
    return n


def array(items, limit, message):
    check(isinstance(items, list) and len(items) <= limit, message)
    return items


def fields(item, names):
    check(isinstance(item, dict) and item.keys() == set(names.split()), "评测字段不完整或含未知字段，请对照模板")


def source(value):
    check(isinstance(value, str) and fullmatch("[a-f0-9]{64}", value), "原始视频组请填写 SHA-256")
    return value


def metric(rows):
    duration = sum(r["duration"] for r in rows)
    offline = sum(r["offline"] for r in rows)
    hours = (duration - offline) / 3600
    hits = sum(r["hits"] for r in rows)
    truths = sum(r["events"] for r in rows)
    false = sum(r["false"] for r in rows)
    timing = sorted(value for r in rows for value in r["delays"])
    counts = [r["count"] for r in rows if r["count"]]
    return dict(cameras=len({r["camera"] for r in rows}), hours=hours, offlineSeconds=offline,
                events=truths, missed=truths-hits, false=false, recall=hits/truths if truths else None,
                falsePerDay=false*24/hours if hours else None,
                p95=timing[ceil(.95*len(timing))-1] if timing else None,
                segments=len(counts), emptySegments=sum(c["actual"] == 0 for c in counts),
                mae=sum(abs(c["actual"]-c["predicted"]) for c in counts)/len(counts) if counts else None,
                wrongDirection=sum(c["wrongDirection"] for c in counts) if counts else None)


def score_clip(clip, window, counting):
    fields(clip, "camera source start duration offline light occlusion station truth alerts count")
    camera = text(clip["camera"], 48)
    source(clip["source"])
    for name in ("station", "occlusion", "light"):
        text(clip[name], 32)
    numeric(clip["start"], 0, 2**40)
    duration = numeric(clip["duration"], .01, 86400)
    offline = array(clip["offline"], 128, "离线区间最多 128 段")
    last = lost = 0
    for interval in offline:
        check(isinstance(interval, list) and len(interval) == 2, "离线区间需按开始和结束秒数填写")
        a, b = interval
        numeric(a, last, duration)
        numeric(b, a, duration)
        last = b
        lost += b-a
    check(lost < duration, "片段没有有效监测时间")
    count = clip["count"]
    if counting:
        fields(count, "actual predicted wrongDirection")
        for n in count.values():
            numeric(n, 0, 10**6, True)
        check(count["wrongDirection"] <= count["predicted"], "方向错误超过预测计数")
    else:
        check(count is None, "非计数场景请将 count 留空")

    def grouped(name):
        result = defaultdict(list)
        for event in array(clip[name], 5000, "单段事件数超过 5000"):
            fields(event, "type area time" if name == "truth" else "type area time stored")
            t = numeric(event["time"], 0, duration)
            check(t < duration and not any(a <= t < b for a, b in offline),
                  "离线时段或片段终点的事件不能用于评估")
            if name == "alerts":
                numeric(event["stored"], t, t+86400)
            result[text(event["type"], 48), text(event["area"], 48)].append(event)
        return result

    truth, alerts = grouped("truth"), grouped("alerts")
    missed, extra, delays = [], [], []
    for key in sorted(set(truth) | set(alerts)):
        # Ordered, one-to-one matching maximises hits for the same forward window.
        # An alert generated before the condition becomes true cannot satisfy it.
        actual = sorted(truth[key], key=lambda e: e["time"])
        predicted = sorted(alerts[key], key=lambda e: (e["time"], e["stored"]))
        pos = 0
        for e in actual:
            while pos < len(predicted) and predicted[pos]["time"] < e["time"]:
                extra.append(predicted[pos])
                pos += 1
            if pos == len(predicted) or predicted[pos]["time"] > e["time"]+window or any(
                    e["time"] < a <= predicted[pos]["time"] for a, b in offline if a < b):
                missed.append(e)
                continue
            delays.append(predicted[pos]["stored"]-e["time"])
            pos += 1
        extra.extend(predicted[pos:])
    return dict(camera=camera, duration=duration, offline=lost, hits=len(delays), events=len(clip["truth"]),
                delays=delays, false=len(extra), count=count, missed=missed, extra=extra,
                light=clip["light"], occlusion=clip["occlusion"], station=clip["station"])


def score(data):
    fields(data, "kind origin window trainSources clips criteria environment")
    check(data["kind"] in ("event", "count"), "请选择事件或计数场景")
    check(data["origin"] in ("synthetic", "field"), "请声明样本来源")
    count = data["kind"] == "count"
    limits = dict(LIMITS, **COUNT_LIMITS) if count else LIMITS
    criteria = data["criteria"]
    check(isinstance(criteria, dict) and criteria.keys() == limits.keys(), "请明确该场景的覆盖和性能门槛")
    for key, (low, high) in limits.items():
        numeric(criteria[key], low, high, key in ("cameras", "events", "segments", "wrongDirection"))
    env = data["environment"]
    fields(env, "fps concurrency resolution dropped load software hardware")
    numeric(env["fps"], .01, 1000)
    numeric(env["concurrency"], 1, 1000, True)
    numeric(env["dropped"], 0, 10**9, True)
    numeric(env["load"], 0, 100)
    for key in ("resolution", "software", "hardware"):
        text(env[key], 80)
    window = numeric(data["window"], 0, 600)
    sources = {source(x) for x in array(data["trainSources"], 5000, "训练来源过多或格式错误")}
    clips = array(data["clips"], 500, "一次处理不超过 500 段")
    check(clips, "请至少提供一个片段")
    rows, immutable = [], []
    intervals = defaultdict(list)
    for c in clips:
        row = score_clip(c, window, count)
        check(c["source"] not in sources, "训练集与评测集存在同源片段，请重新拆分")
        start, finish = c["start"], c["start"]+c["duration"]
        for key in ("camera", "source"):
            ranges = intervals[key, c[key]]
            check(all(finish <= a or b <= start for a, b in ranges), "同机位或同源的监测区间存在重复")
            ranges.append((start, finish))
        rows.append(row)
        immutable.append(dict(c, alerts=None, count=c["count"]["actual"] if count else None))
    totals = metric(rows)
    reasons = []
    if data["origin"] != "field":
        reasons.append("合成样例不可用于上架")
    if not sources:
        reasons.append("缺少训练来源清单，无法排除同源泄漏")
    if count and len({c["duration"] for c in clips}) != 1:
        reasons.append("计数片段时长须相同")
    for name, limit in criteria.items():
        value = totals[name]
        if value is None or (value < limit if name in ("hours", "events", "recall", "cameras", "segments")
                             else value > limit):
            reasons.append(name)
    groups = []
    for key in ("camera", "light", "occlusion", "station"):
        grouped = defaultdict(list)
        for row in rows:
            grouped[row[key]].append(row)
        for name in sorted(grouped):
            groups.append(dict(by=key, name=name, **metric(grouped[name])))
    errors = [dict(index=i, missed=row["missed"], extra=row["extra"], count=row["count"])
              for i, row in enumerate(rows) if row["missed"] or row["extra"] or row["count"]]
    return dict(algorithm=ALGORITHM, digest=fingerprint(data),
                truthDigest=fingerprint([ALGORITHM, window, immutable, data["origin"]]),
                metrics=totals, groups=groups, errors=errors, blocked=reasons)
