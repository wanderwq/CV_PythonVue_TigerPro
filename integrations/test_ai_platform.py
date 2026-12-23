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

    @patch.object(client, "connect")
    def test_cloud_requires_consent_and_does_not_retry(self, connect):
        args = {"file": self.file, "task": {"extra": "检查画面"}, "submission": JOB}
        with self.assertRaisesRegex(client.Error, "确认"):
            api.run("vl_analyze", args)
        with self.assertRaisesRegex(client.Error, "确认"):
            api.run("vl_review", {"submission": JOB, "revision": 2, "index": 0, "decision": "判断有误"})
        connect.assert_not_called()
        conn = connect.return_value
        conn.request.side_effect = TimeoutError()
        with self.assertRaisesRegex(client.Error, JOB):
            api.run("vl_analyze", dict(args, confirm=True))
        conn.request.assert_called_once()
        self.assertEqual(parts(conn)["submissionId"], JOB.encode())
        self.assertEqual(parts(conn)["file"], IMAGE)

    @patch.object(client, "connect")
    def test_qwen_mcp(self, connect):
        conn = connection({"scenes": []})
        connect.return_value = conn
        msg = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "platform_vl_preview", "arguments": {"task": {"extra": "图中有什么？"}}}}
        self.assertFalse(api.dispatch(msg)["result"]["isError"])
        self.assertEqual(conn.request.call_args.args[:2], ("POST", "/openapi/v1/vl/preview"))
        msg["params"] = {"name": "platform_vl_record", "arguments": {"submission": "../"}}
        self.assertTrue(api.dispatch(msg)["result"]["isError"])
        conn.request.assert_called_once()

    @patch.object(client, "connect")
    def test_vl_frame_only(self, connect):
        conn = connection({"state": "completed", "result": {"targets": []}})
        connect.return_value = conn
        with patch.object(api.visual, "_frame", return_value=IMAGE):
            api.run("vl_analyze", {"task": {"extra": "检查画面"}, "at": 0,
                                   "file": "/sample/video.mp4", "confirm": True})
        fields = parts(conn)
        self.assertEqual(fields["file"], IMAGE)
        self.assertEqual(json.loads(fields["task"])["source"], "video")
        self.assertNotIn(b"/sample/", conn.request.call_args.args[2])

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
    def test_deletion_requires_confirmation_and_fresh_ownership(self, connect):
        for kind, field in (("dataset", "name"), ("model", "modelName")):
            args = dict(action=kind + "_delete", params={kind + "Id": 5, "confirmName": "样本"})
            with self.assertRaises(client.Error):
                api.run("workflow", args)
            connect.assert_not_called()
            args["confirm"] = True
            item = {"id": 5, field: "样本", "ownedByMe": True}
            for change in ({"ownedByMe": False}, {"id": 6}, {field: "已重命名"}):
                check = connection(dict(item, **change))
                connect.side_effect = [check]
                with self.assertRaises(client.Error):
                    api.run("workflow", args)
                self.assertEqual(check.request.call_args.args[0], "GET")
            check, delete = connection(item), connection({})
            connect.side_effect = [check, delete]
            api.run("workflow", args)
            method, path, body, _ = delete.request.call_args.args
            self.assertEqual(method, "DELETE")
            self.assertEqual(path, check.request.call_args.args[1])
            self.assertEqual(json.loads(body), {"confirm": True, "confirmName": "样本", "confirmId": 5})
            connect.reset_mock()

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
        self.assertEqual(len(api.dispatch(msg)["result"]["tools"]), 16)
        msg.update(method="tools/call", params={"name": "platform_job", "arguments": {"id": "../"}})
        self.assertTrue(api.dispatch(msg)["result"]["isError"])
        connect.assert_not_called()
        connect.return_value = connection({"status": "failed"})
        msg["params"]["arguments"]["id"] = JOB
        self.assertTrue(api.dispatch(msg)["result"]["isError"])


    @patch.object(client, "connect")
    def test_cli_workflow_subcommand(self, connect):
        import io
        connect.return_value = connection({"rows": []})
        args = ["cli", "workflow", "--action", "datasets", "--params", '{"pageSize":5}']
        with patch.object(sys, "argv", args), patch.object(sys, "stdout", io.StringIO()) as output:
            api.main()
        self.assertEqual(json.loads(output.getvalue())["action"], "datasets")
        self.assertEqual(connect.return_value.request.call_args.args[1], "/openapi/v1/x/ai/training/datasets?pageSize=5")

    @patch.object(client, "connect")
    def test_workflow_guards(self, connect):
        for action, params in [("start", {"jobId": 1}), ("app_create", {"name": "a", "chip": "NVIDIA GPU",
                                                                           "templateId": "image-detect"})]:
            with self.assertRaisesRegex(client.Error, "confirm"):
                api.run("workflow", dict(action=action, params=params))
        for action, params in [("labels", {"datasetId": 1, "stem": "../a"}),
                               ("start", {"jobId": True}), ("start", {"jobId": "1/cancel"}),
                               ("start", {"jobId": 1, "url": "https://example.invalid"}),
                               ("evaluate", {"projectId": 1, "models": [1], "dataset": 2,
                                             "split": "train", "device": "0"})]:
            with self.assertRaises(client.Error):
                api.run("workflow", dict(action=action, params=params, confirm=True))
        connect.assert_not_called()

    @patch.object(client, "connect")
    def test_suggest_and_protect_labels(self, connect):
        sample = connection({})
        sample.getresponse.return_value.getheader.return_value = "image/jpeg"
        sample.getresponse.return_value.read.return_value = IMAGE
        old = connection({"boxes": [{"className": "货船"}], "classNames": ["货船"]})
        prediction = connection({"width": 100, "height": 50, "detections": [
            {"className": "ship", "bbox": [10, 10, 90, 40]}, {"className": "person", "bbox": [1, 1, 5, 5]}]})
        connect.side_effect = [sample, old, prediction, old]
        params = dict(datasetId=2, stem="a")
        result = api.run("workflow", dict(action="suggest", params=dict(params, modelId=5, mapping={"ship": "货船"})))
        self.assertEqual(result["boxes"], [dict(className="货船", cx=.5, cy=.5, w=.8, h=.6)])
        self.assertEqual(result["unmapped"], ["person"])
        self.assertFalse(result["saved"])
        with self.assertRaisesRegex(client.Error, "覆盖"):
            api.run("workflow", dict(action="labels_save", params=dict(params, boxes=result["boxes"]), confirm=True))

    @patch.object(client, "connect")
    def test_bind_version_and_mcp(self, connect):
        connect.return_value = connection({"currentVersion": 2})
        result = api.dispatch(dict(jsonrpc="2.0", id=1, method="tools/call",
                                   params=dict(name="platform_workflow", arguments=dict(
                                       action="bind", confirm=True, params=dict(appId=3, expectedVersion=1, modelId=10)))))
        self.assertTrue(result["result"]["isError"])
        self.assertIn("版本已经变化", result["result"]["content"][0]["text"])
        connect.assert_called_once()

    @patch.object(client, "connect")
    def test_app_preview(self, connect):
        app = connection({"dag": {"nodes": [{"id": "last", "type": "output.image"}]}})
        output = connection({"image": DETECTION["imageBase64"], "boxes": []})
        connect.side_effect = [app, output]
        row = api.run("workflow", dict(action="app_test", params={"appId": 3, "file": self.file}))
        self.assertEqual(Path(row["imagePath"]).read_bytes(), IMAGE)
        self.assertEqual(parts(output)["node"], b"last")
        self.assertEqual(output.request.call_args.args[1], "/openapi/v1/x/ai/pipeline/preview")


if __name__ == "__main__":
    unittest.main()
