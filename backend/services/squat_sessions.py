"""Thread-safe local and managed-camera squat sessions."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
import time
import uuid

import cv2
import numpy as np

from services.camera_stream import _pack_frame
from services.squat_counter import SquatConfig, SquatCounter
from services.squat_video import annotate_squat_frame


class SessionError(ValueError):
    pass


@dataclass
class SquatSession:
    id: str
    owner_id: str
    source_type: str
    estimator: object
    counter: SquatCounter
    created_at: float
    last_activity: float
    status: str = "running"
    last_sequence: int = -1
    latest_jpeg: bytes | None = None
    latest_state: dict | None = None
    error: str | None = None
    stop_event: threading.Event = field(default_factory=threading.Event)
    condition: threading.Condition = field(default_factory=threading.Condition)
    frame_time: float | None = None
    thread: threading.Thread | None = None

    def public_snapshot(self):
        state = dict(self.latest_state or self.counter.snapshot())
        return {
            "sessionId": self.id,
            "sourceType": self.source_type,
            "status": self.status,
            "error": self.error,
            **state,
        }


class SquatSessionManager:
    def __init__(
        self,
        *,
        max_sessions_per_owner=2,
        idle_seconds=60.0,
        max_frame_bytes=2 * 1024 * 1024,
        clock=time.monotonic,
    ):
        self.max_sessions_per_owner = int(max_sessions_per_owner)
        self.idle_seconds = float(idle_seconds)
        self.max_frame_bytes = int(max_frame_bytes)
        self.clock = clock
        self._sessions: dict[str, SquatSession] = {}
        self._lock = threading.RLock()

    def _active_count(self, owner_id):
        return sum(
            session.owner_id == owner_id and session.status == "running"
            for session in self._sessions.values()
        )

    def _create(self, owner_id, source_type, estimator, config):
        owner_id = str(owner_id)
        self.reap_idle()
        with self._lock:
            for key, old in list(self._sessions.items()):
                if old.status != "running" and self.clock() - old.last_activity > self.idle_seconds:
                    self._sessions.pop(key, None)
            if self._active_count(owner_id) >= self.max_sessions_per_owner:
                raise SessionError("active squat session limit reached")
            now = self.clock()
            session = SquatSession(
                id=uuid.uuid4().hex,
                owner_id=owner_id,
                source_type=source_type,
                estimator=estimator,
                counter=SquatCounter(config),
                created_at=now,
                last_activity=now,
            )
            self._sessions[session.id] = session
            return session

    def create_local(self, owner_id, estimator, config: SquatConfig):
        return self._create(owner_id, "local", estimator, config)

    def create_network(
        self,
        owner_id,
        source,
        estimator,
        config: SquatConfig,
        *,
        capture_factory=cv2.VideoCapture,
        max_reconnects=3,
        hub_factory=None,
    ):
        session = self._create(owner_id, "network", estimator, config)
        session.thread = threading.Thread(
            target=self._network_loop,
            args=(session, source, capture_factory, int(max_reconnects), hub_factory),
            daemon=True,
        )
        session.thread.start()
        return session

    def _lookup(self, session_id, owner_id):
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None or session.owner_id != str(owner_id):
                raise SessionError("squat session not found")
            return session

    def submit_frame(self, session_id, owner_id, sequence, captured_at, jpeg):
        session = self._lookup(session_id, owner_id)
        if session.source_type != "local" or session.status != "running":
            raise SessionError("local squat session is not running")
        if len(jpeg) > self.max_frame_bytes:
            raise SessionError("frame exceeds size limit")
        sequence = int(sequence)
        if sequence <= session.last_sequence:
            raise SessionError("frame sequence must be strictly increasing")
        data = np.frombuffer(jpeg, dtype=np.uint8)
        frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if frame is None:
            raise SessionError("invalid JPEG frame")
        state = session.counter.update(session.estimator.infer(frame), float(captured_at))
        annotated = annotate_squat_frame(frame, state)
        ok, encoded = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            raise SessionError("failed to encode annotated frame")
        session.last_sequence = sequence
        session.last_activity = self.clock()
        session.latest_state = state
        session.latest_jpeg = encoded.tobytes()
        return {
            "frameSequence": sequence,
            "state": dict(state),
            "annotatedJpeg": session.latest_jpeg,
        }

    def snapshot(self, session_id, owner_id):
        session = self._lookup(session_id, owner_id)
        with session.condition:
            now = self.clock()
            if session.status == "running":
                session.last_activity = now
            data = session.public_snapshot()
            if session.source_type == "network":
                data["frameSequence"] = session.last_sequence
                data["frameAgeMs"] = (round(1000 * (now - session.frame_time))
                                      if session.frame_time is not None else None)
            return data

    def stop(self, session_id, owner_id, *, status="stopped"):
        session = self._lookup(session_id, owner_id)
        with session.condition:
            if session.status == "running":
                session.status = status
                session.stop_event.set()
                session.condition.notify_all()
            return session.public_snapshot()

    def reap_idle(self):
        now = self.clock()
        expired = []
        with self._lock:
            candidates = list(self._sessions.values())
        for session in candidates:
            if session.status == "running" and now - session.last_activity > self.idle_seconds:
                self.stop(session.id, session.owner_id, status="expired")
                expired.append(session.id)
        return expired

    def _cancelled(self, session):
        # Only client heartbeats count as activity. An orphaned camera must not
        # keep itself and a previously reloaded worker alive by producing frames.
        with session.condition:
            if self.clock() - session.last_activity > self.idle_seconds:
                if session.status == "running":
                    session.status = "expired"
                    session.stop_event.set()
                    session.condition.notify_all()
            return session.stop_event.is_set()

    def _frames(self, session, source, capture_factory, hub_factory):
        if hub_factory is not None:
            frames = hub_factory().subscribe_raw(cancelled=lambda: self._cancelled(session))
            try:
                for jpeg, _ in frames:
                    frame = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None:
                        yield frame, jpeg
            finally:
                frames.close()
            return
        # Local files/devices retain their original capture semantics. Never
        # release OpenCV from a second thread while a read is in progress.
        capture = capture_factory(source)
        try:
            while capture.isOpened() and not self._cancelled(session):
                ok, frame = capture.read()
                if not ok:
                    break
                yield frame, None
        finally:
            capture.release()

    def _network_loop(self, session, source, capture_factory, max_reconnects, hub_factory):
        failures = 0
        started = self.clock()
        while not self._cancelled(session) and failures <= max_reconnects:
            frames = self._frames(session, source, capture_factory, hub_factory)
            try:
                for frame, jpeg in frames:
                    if self._cancelled(session):
                        return
                    received = self.clock()
                    people = (session.estimator.infer_jpeg(jpeg) if jpeg is not None
                              else session.estimator.infer(frame))
                    if self._cancelled(session):
                        return
                    state = session.counter.update(people, max(0.0, received - started))
                    annotated = annotate_squat_frame(frame, state)
                    ok, encoded = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 82])
                    if not ok:
                        continue
                    with session.condition:
                        if session.stop_event.is_set():
                            return
                        session.latest_state = state
                        session.latest_jpeg = encoded.tobytes()
                        session.last_sequence += 1
                        session.frame_time = received
                        session.error = None
                        session.condition.notify_all()
                    failures = 0
            except Exception:  # Never send capture URLs or inference internals to the client.
                session.error = "摄像头读取或姿态推理失败"
            finally:
                frames.close()
            failures += 1
            if failures <= max_reconnects:
                session.stop_event.wait(min(2, 0.4 * failures))
        with session.condition:
            if not session.stop_event.is_set():
                session.status = "error"
                session.error = session.error or "网络摄像头已断开，请检查视频源后重试"
                session.condition.notify_all()

    def mjpeg(self, session_id, owner_id):
        # Validate before Flask commits a 200 streaming response.
        session = self._lookup(session_id, owner_id)
        if session.source_type != "network":
            raise SessionError("MJPEG stream is only available for network sessions")
        return self._stream_frames(session)

    def _stream_frames(self, session):
        last_frame = None
        while True:
            with session.condition:
                if session.status != "running":
                    return
                frame = session.latest_jpeg
                if frame is None or frame is last_frame:
                    session.condition.wait(timeout=1.0)
                    continue
                first = last_frame is None
                last_frame = frame
            yield _pack_frame(frame, first=first, flush=True)
