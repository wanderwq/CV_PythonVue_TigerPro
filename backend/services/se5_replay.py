"""Object-specific confirmation for SE5 events and non-persistent video reviews."""
from services.kyeeai_profiles import SCENES
from services.se5_cascade import WORKFLOWS, ROAD, SCREEN, COVER, overlap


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
                if key in (ROAD, SCREEN, COVER) and overlap(old["origin"], box) < .5:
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
        self.tracks = Tracks()
        self.raw = self.filtered = self.frames = self.total = 0
        self.events = []
        self.last_event = {}
        self.seconds = 0.0

    def observe(self, rows, info, frame, seconds):
        self.frames += 1
        self.seconds = max(self.seconds, seconds)
        self.raw += info.get("rawCount", len(rows))
        self.filtered += len(rows)
        eligible = [d for d in rows if d.get("alarmEligible")]
        for d, track in self.tracks.advance(eligible, seconds):
            if track["emitted"] or seconds-track["since"] + 1e-6 < self.scene.duration:
                continue
            channel = d["classId"]
            interval = self.scene.interval if self.scene.interval is not None else 30
            if seconds-self.last_event.get(channel, float("-inf")) < interval:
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
                    events=self.events, duration=self.scene.duration,
                    interval=self.scene.interval if self.scene.interval is not None else 30,
                    targets=[n for n, f in zip(self.scene.labels, self.scene.floors) if f is not None],
                    truncated=self.total > len(self.events))
