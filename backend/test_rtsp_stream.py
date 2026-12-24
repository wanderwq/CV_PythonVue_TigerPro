"""Live camera regression checks. No network or model weights required."""
import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from services import camera_stream as stream
from services.squat_counter import SquatConfig
from services.squat_sessions import SessionError, SquatSessionManager


class StreamTests(unittest.TestCase):
    def test_probe_never_echoes_camera_address(self):
        for error in ["401 Unauthorized", "404", "connection refused", "other"]:
            message = stream._rtsp_probe_error(f"rtsp://operator:secret@host/video?key=test {error}")
            self.assertNotIn("secret", message)
            self.assertNotIn("key=", message)

    @patch.object(stream, "_rtsp_io_timeout_args", return_value=["-timeout", "5000000"])
    def test_rtsp_options_do_not_change_files(self, _):
        cmd = stream.build_ffmpeg_cmd("ffmpeg", "rtsp", "rtsp://camera", 1040, 15)
        self.assertIn("tcp", cmd[:cmd.index("-i")])
        self.assertIn("+discardcorrupt", cmd[:cmd.index("-i")])
        self.assertIn("-flush_packets", cmd)
        vf = cmd[cmd.index("-vf")+1]
        self.assertTrue(vf.startswith("select="))
        self.assertIn("floor(t*15)", vf)
        self.assertNotIn("fps=", vf)
        self.assertEqual([cmd[i+1] for i,v in enumerate(cmd) if v == "-threads"], ["1", "1"])
        file_cmd = stream.build_ffmpeg_cmd("ffmpeg", "file", "a.mp4", 640, 10)
        self.assertNotIn("-rtsp_transport", file_cmd)
        self.assertIn("-stream_loop", file_cmd)
        self.assertIn("-re", file_cmd)
        self.assertNotIn("-re", cmd)
        self.assertIn("-r", file_cmd)

    def test_browser_receives_frame_delimiter_without_waiting_for_another_image(self):
        first = stream._pack_frame(b"first", flush=True)
        second = stream._pack_frame(b"second", first=False, flush=True)
        delimiter = b"--frame\r\n"
        self.assertTrue(first.endswith(delimiter))
        self.assertEqual(first + second, stream._pack_frame(b"first") +
                         stream._pack_frame(b"second") + delimiter)

    def test_slow_subscriber_skips_stale_frames_and_shares_source(self):
        with patch.object(stream.SharedMjpegHub, "_run"):
            hub = stream.SharedMjpegHub("unit", "rtsp", "test", 640, 15)
        with patch.object(hub, "_schedule_idle_stop"):
            slow = hub.subscribe_raw()
            preview = hub.subscribe()
            hub.latest, hub.frame_seq = b"one", 1
            self.assertEqual(next(slow), (b"one", 1))
            self.assertIn(b"Content-Length: 3", next(preview))
            self.assertEqual(hub.clients, 2)
            hub.latest, hub.frame_seq = b"seven", 7
            self.assertEqual(next(slow), (b"seven", 7))
            slow.close()
            self.assertEqual(hub.clients, 1)
            self.assertIn(b"seven", next(preview))
            preview.close()
            self.assertIsNone(hub.latest)
            self.assertEqual(hub.clients, 0)

    def test_missing_stream_fails_before_http_headers(self):
        manager = SquatSessionManager()
        with self.assertRaises(SessionError):
            manager.mjpeg("expired", "owner")
        local = manager.create_local("owner", None, SquatConfig())
        with self.assertRaises(SessionError):
            manager.mjpeg(local.id, "owner")

    def test_network_heartbeat_and_expiration(self):
        now = [0.]
        manager = SquatSessionManager(clock=lambda: now[0], idle_seconds=10)
        session = manager._create("owner", "network", None, SquatConfig())
        now[0] = 9.
        manager.snapshot(session.id, "owner")
        now[0] = 15.
        self.assertFalse(manager._cancelled(session))
        now[0] = 20.
        self.assertTrue(manager._cancelled(session))
        self.assertEqual(session.status, "expired")

    def test_session_uses_hub_jpeg_and_releases_subscription(self):
        manager = SquatSessionManager()
        released = threading.Event()
        frame = cv2.imencode(".jpg", np.zeros((240, 320, 3), np.uint8))[1].tobytes()

        def subscribe(cancelled):
            try:
                yield frame, 1
                while not cancelled():
                    threading.Event().wait(.01)
            finally:
                released.set()

        hub, estimator = Mock(), Mock()
        hub.subscribe_raw.side_effect = subscribe
        estimator.infer_jpeg.return_value = []
        session = manager.create_network("owner", "test", estimator, SquatConfig(),
                                         hub_factory=lambda: hub)
        try:
            with session.condition:
                self.assertTrue(session.condition.wait_for(lambda: session.latest_jpeg is not None, 3))
            estimator.infer_jpeg.assert_called_once_with(frame)
            self.assertIn(b"Content-Length:", next(manager.mjpeg(session.id, "owner")))
            self.assertEqual(manager.snapshot(session.id, "owner")["frameSequence"], 0)
        finally:
            manager.stop(session.id, "owner")
        self.assertTrue(released.wait(2))
        session.thread.join(2)
        self.assertFalse(session.thread.is_alive())
