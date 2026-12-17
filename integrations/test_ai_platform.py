"""Offline tests. No platform service or local configuration required."""
import base64
from email.parser import BytesParser
import json
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "ai-platform" / "scripts"))
import ai_platform as api
import client
sys.path.pop(0)

IMAGE = b"\xff\xd8\xfftest"
JOB = "a" * 32
DETECTION = {"detections": [{"className": "船"}], "imageBase64": base64.b64encode(IMAGE).decode()}


def connection(data, status=200):
    c = Mock()
    r = c.getresponse.return_value
    r.status = status
    r.read.return_value = json.dumps({"code": 0 if status == 200 else status,
                                      "data": data, "requestId": "test"}).encode()
    return c


def parts(conn):
    method, _, body, headers = conn.request.call_args.args
    assert method == "POST"
    msg = BytesParser().parsebytes(("Content-Type: " + headers["Content-Type"] + "\r\n\r\n").encode() + body)
    return {p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
            for p in msg.get_payload()}


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.file = str(root / "测试 图片.jpeg")
        Path(self.file).write_bytes(IMAGE)
        for change in (patch.object(client, "CONFIG", root / "config"),
                       patch.object(client, "RESULTS", root / "results"),
                       patch.object(client, "profile", return_value=(["https://example.invalid"], "", None)),
                       patch.dict(client.os.environ, {"AI_PLATFORM_API_KEY": "test", "AI_PLATFORM_APP_ID": "test"})):
            change.start()
            self.addCleanup(change.stop)

    def test_setup(self):
        with patch.dict(client.os.environ, {}, clear=True), patch.object(client, "connect") as connect, \
                patch("builtins.input", return_value="test"), patch.object(client.getpass, "getpass", return_value="dummy"):
            connect.return_value = connection({}, 401)
            with self.assertRaises(client.Error):
                client.setup()
            self.assertFalse(client.CONFIG.exists())
            connect.return_value = connection({"scopes": ["vision:detect"]})
            self.assertTrue(client.setup()["configured"])
            path = client.Client().keys
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(client.credentials(path)["X-Api-Key"], "dummy")

    @patch.object(client, "connect")
    def test_search_and_rights(self, connect):
        connect.return_value = connection([{"id": 123, "modelKey": "ship-v2-job2", "filePath": "/private"}])
        result = api.run("models", {"keyword": "船舶 V2"})
        self.assertEqual(result["models"][0]["id"], 123)
        self.assertNotIn("filePath", result["models"][0])
        connect.return_value = connection({}, 403)
        with self.assertRaisesRegex(client.Error, "未授权"):
            api.run("models", {})

    @patch.object(client, "connect")
    def test_compare(self, connect):
        a, b = connection(DETECTION), connection(DETECTION)
        connect.side_effect = [a, b]
        result = api.run("compare", {"file": self.file, "first": 1, "second": 2})
        self.assertFalse(result["partialOrFailed"])
        self.assertEqual([parts(c)["modelId"] for c in (a, b)], [b"1", b"2"])
        for c, row in zip((a, b), result["results"]):
            self.assertEqual(parts(c)["file"], IMAGE)
            self.assertEqual(parts(c)["conf"], b"0.25")
            self.assertEqual(Path(row["imagePath"]).read_bytes(), IMAGE)
            self.assertEqual(row["countsByClass"], {"船": 1})
            self.assertNotIn("imageBase64", Path(row["jsonPath"]).read_text())

    @patch.object(client, "connect")
    def test_job(self, connect):
        sub, poll = connection({"jobId": JOB}), connection({"status": "succeeded", "result": DETECTION})
        connect.side_effect = [sub, poll]
        row = api.run("detect", {"file": self.file, "model": 5, "async": True, "wait": 1})
        self.assertEqual(parts(sub)["async"], b"1")
        self.assertEqual(poll.request.call_args.args[1], "/openapi/v1/jobs/" + JOB)
        self.assertTrue(Path(row["imagePath"]).is_file())
        self.assertEqual(row["jobId"], JOB)

    @patch.object(client, "connect")
    def test_ocr_water(self, connect):
        a, b = connection({"lines": []}), connection({"marks": []})
        connect.side_effect = [a, b]
        args = {"file": self.file, "det": 16, "rec": 17}
        api.run("ocr", args)
        api.run("water", dict(args, ratio=0.5))
        self.assertEqual(parts(a)["detId"], b"16")
        self.assertEqual(parts(b)["waterYRatio"], b"0.5")
        self.assertEqual(b.request.call_args.args[1], "/openapi/v1/water/read")

    @patch.object(client.http.client, "HTTPSConnection")
    def test_reject_wrong_pin(self, https):
        fallback = Mock()
        fallback.sock.getpeercert.return_value = b"other"
        https.side_effect = [Mock(connect=Mock(side_effect=ssl.SSLCertVerificationError())), fallback]
        with self.assertRaisesRegex(client.Error, "指纹"):
            client.connect("https://example.invalid", "0" * 64, None)
        fallback.request.assert_not_called()

    @patch.object(client, "connect")
    def test_mcp(self, connect):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        self.assertEqual(len(api.dispatch(msg)["result"]["tools"]), 8)
        msg.update(method="tools/call", params={"name": "platform_job", "arguments": {"id": "../"}})
        self.assertTrue(api.dispatch(msg)["result"]["isError"])
        connect.assert_not_called()
        connect.return_value = connection({"status": "failed"})
        msg["params"]["arguments"]["id"] = JOB
        self.assertTrue(api.dispatch(msg)["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
