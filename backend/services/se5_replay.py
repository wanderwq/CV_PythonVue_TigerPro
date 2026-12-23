"""Object-specific confirmation for SE5 events and non-persistent video reviews."""
from services.kyeeai_profiles import SCENES
from services.se5_cascade import (
    WORKFLOWS, PREVIEWS, ROAD, SCREEN, COVER, SLUDGE, LEVEL, KIT, ACCIDENT, overlap,
)


class Tracks:
    """One instance per source and rule. A missed frame ends a run."""
    def __init__(self):
        self.previous = []
        self.serial = 0
        self.last = None

    def advance(self, detections, now):
        if self.last is not None and not 0 < now-self.last <= 2:
            self.previous = []
        self.last = now
        current = []
        for d in sorted(detections, key=lambda r: -r["confidence"]):
            box = d.get("bbox")
            if not box or len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
                continue
            key = d["se5Model"]
            channel = (key, d["classId"], d.get("trackId"))
            parent = d.get("associationBox", d.get("parentBox"))
            best = None
            high = .25
            for i, old in enumerate(self.previous):
                if old["channel"] != channel:
                    continue
                score = overlap(old["box"], box)
                if key in (ROAD, SCREEN, COVER, SLUDGE, LEVEL, KIT, ACCIDENT) and overlap(old["origin"], box) < .5:
                    continue
                if key in PREVIEWS and bool(parent) != bool(old["parent"]):
                    continue
                if old["parent"] and parent:
                    score = min(score, overlap(old["parent"], parent))
                if score > high:
                    best, high = i, score
            if best is None:
                self.serial += 1
                state = dict(channel=channel, serial=self.serial, since=now, origin=box,
                             count=0, emitted=False)
            else:
                state = self.previous.pop(best)
            state.update(box=box, parent=parent, count=state["count"]+1)
            current.append(state)
            yield d, state
        self.previous = current


class Replay:
    """Preview scene defaults independently of user rules. Never writes alerts."""
    def __init__(self, key):
        self.key = key
        self.scene = SCENES[key]
        self.preview = PREVIEWS.get(key)
        self.duration = self.preview[1] if self.preview else self.scene.duration
        self.interval = self.preview[2] if self.preview else (
            self.scene.interval if self.scene.interval is not None else 30)
        self.tracks = Tracks()
        self.local = self.eligible = 0
        self.raw = self.filtered = self.frames = self.total = 0
        self.events = []
        self.last_event = {}
        self.seconds = 0.0

    def observe(self, rows, info, frame, seconds):
        self.frames += 1
        self.seconds = max(self.seconds, seconds)
        self.raw += info.get("rawCount", len(rows))
        self.filtered += len(rows)
        self.local += info.get("localCount", 0)
        if self.preview:
            eligible = [d for d in rows if d.get("se5Model") == self.key and d.get("reviewOnly")
                        and d.get("replayEligible") and d.get("viewCount", 0) >= 2
                        and d["confidence"] >= self.preview[0]]
        else:
            eligible = [d for d in rows if d.get("alarmEligible")]
        self.eligible += len(eligible)
        for d, track in self.tracks.advance(eligible, seconds):
            if self.preview and track["count"] < 3:
                continue
            if track["emitted"] or seconds-track["since"] + 1e-6 < self.duration:
                continue
            channel = d["classId"]
            if seconds-self.last_event.get(channel, float("-inf")) < self.interval:
                continue
            track["emitted"] = True
            self.last_event[channel] = seconds
            self.total += 1
            if len(self.events) < 300:
                self.events.append(dict(frame=frame, sec=round(seconds, 3), start=round(track["since"], 3),
                                        track=track["serial"], label=d["className"], bbox=d["bbox"],
                                        confidence=d["confidence"]))

    def stats(self):
        return dict(model=self.key, workflow=WORKFLOWS.get(self.key, "整图检测 → 目标关联"),
                    frames=self.frames, seconds=round(self.seconds, 3),
                    rawBoxes=self.raw, finalBoxes=self.filtered, eventCount=self.total,
                    events=self.events, duration=self.duration, interval=self.interval,
                    previewOnly=bool(self.preview), localBoxes=self.local, eligibleBoxes=self.eligible,
                    reviewThreshold=self.preview[0] if self.preview else None,
                    targets=[n for n, f in zip(self.scene.labels, self.scene.floors) if self.preview or f is not None],
                    truncated=self.total > len(self.events))
