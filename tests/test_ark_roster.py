"""编队单次推理。仅用本地替身，无外部请求。"""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from ark.brain import BrainError
from ark.roster import REFERENCE_SHA, Formation, main, reference, review, run_case, score


class Fake:
    def __init__(self, obj):
        self.requests = []
        self.obj = obj

    def preflight(self):
        pass

    def ask(self, role, system, skill, png, context):
        self.requests.append((role, system, skill, png.read_bytes(), context))
        return json.dumps(self.obj, ensure_ascii=False), dict(
            model="deepseek-flash",
            prompt_tokens=202,
            completion_tokens=120,
            cost_micro_cny=1364,
            elapsed_ms=55,
        )


class RosterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.frame = root / "test.png"
        Image.new("RGB", (16, 9)).save(self.frame)
        self.digest = hashlib.sha256(self.frame.read_bytes()).hexdigest()
        self.out = root / "new"
        self.truth = reference().model_dump()

    def test_single_request_labels_separate_offline_rescore(self):
        client = Fake(self.truth)
        with (
            patch("ark.roster.REFERENCE_SHA", self.digest),
            patch("ark.roster.client_for", return_value=client) as factory,
        ):
            got = run_case(self.frame, self.out, Path("mock-key"))
            self.assertEqual(got, review(self.out))
            with self.assertRaises(FileExistsError):
                run_case(self.frame, self.out, client=client)
            factory.assert_called_once_with(Path("mock-key"), 25)
        self.assertEqual(len(client.requests), 1)
        role, system, skill, png, context = client.requests[0]
        self.assertEqual((role, skill, png), ("roster", "", self.frame.read_bytes()))
        self.assertEqual(context, {"task": "formation_read_only"})
        for row in self.truth["rows"]:
            for slot in row:
                self.assertNotIn(slot["name"], system)
        self.assertNotIn(self.truth["button"], system)
        self.assertEqual(got["score"]["fields_correct"], 27)
        self.assertEqual(got["score"]["slots_exact"], 12)
        self.assertEqual((got["calls"], got["cost_micro_cny"], got["actions"]), (1, 1364, 0))
        self.assertFalse(got["can_deploy"] or got["counts_toward_study"])
        self.assertEqual(
            set(p.name for p in self.out.iterdir()),
            {"input.png", "protocol.json", "trace.json", "report.json", "label.json"},
        )

    def test_unknown_or_swapped_slots_do_not_earn_points(self):
        row = self.truth["rows"][0]
        row[0], row[1] = row[1], row[0]
        row[2]["level"] = None
        self.truth["rows"][1][-1]["name"] = None
        self.truth.update(support="unknown", button=None, stage_visible=True)
        info = score(Formation.model_validate(self.truth), reference())
        self.assertEqual(
            (info["names_correct"], info["levels_correct"], info["slots_exact"]), (9, 11, 8)
        )
        self.assertEqual(info["fields_correct"], 20)
        self.assertEqual((info["errors"][3]["row"], info["errors"][3]["column"]), (2, 6))

    def test_reject_missing_extra_or_invalid_values(self):
        for bad in [
            dict(rows=self.truth["rows"][:1]),
            dict(rows=[r[:5] for r in self.truth["rows"]]),
            dict(action="click"),
            dict(support="ok"),
            dict(stage_visible="false"),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Formation.model_validate({**self.truth, **bad})
        for attr in [
            dict(name="A1"),
            dict(level="90"),
            dict(level=True),
            dict(level=91),
            dict(x=0),
        ]:
            obj = reference().model_dump()
            obj["rows"][0][0].update(attr)
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                Formation.model_validate(obj)

    def test_invalid_output_retains_accounting_and_only_known_fields(self):
        client = Fake(dict(self.truth, SECRET_KEY="SECRET_BODY"))
        with self.assertRaisesRegex(ValueError, "编队协议"):
            run_case(self.frame, self.out, client=client)
        self.assertEqual(len(client.requests), 1)
        data = (self.out / "invalid.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET_BODY", data)
        self.assertNotIn("SECRET_KEY", data)
        self.assertEqual(json.loads(data)["partial"], self.truth)
        self.assertEqual(json.loads(data)["issues"], [dict(path=["extra"], type="extra_forbidden")])
        self.assertEqual(json.loads(data)["cost_micro_cny"], 1364)
        self.assertFalse((self.out / "report.json").exists())

    def test_normalized_readings_preserve_cells_and_wire(self):
        raw = reference().model_dump()
        raw["rows"][0][0] = ["史尔特尔", "LV. 90"]
        raw["rows"][1][1]["level"] = "40"
        raw["button"] = "开始\n行动"
        raw["rows"][1][-1] = None
        with patch("ark.roster.REFERENCE_SHA", self.digest):
            got = run_case(self.frame, self.out, client=Fake(raw))
            self.assertEqual(got["score"]["fields_correct"], 25)
            self.assertEqual(got["response"]["rows"][1][-1], dict(name=None, level=None))
            tracefile = self.out / "trace.json"
            trace = json.loads(tracefile.read_text(encoding="utf-8"))
            self.assertEqual(trace["wire"], raw)
            trace["wire"]["rows"][1][1]["level"] = "41"
            tracefile.write_text(json.dumps(trace), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "规范化"):
                review(self.out)

    def test_missing_slot_is_never_reconstructed(self):
        raw = reference().model_dump()
        raw["rows"][0].pop()
        raw["rows"][1][0]["level"] = "SECRET"
        with self.assertRaisesRegex(ValueError, "编队协议"):
            run_case(self.frame, self.out, client=Fake(raw))
        text = (self.out / "invalid.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET", text)
        diagnostic = json.loads(text)
        self.assertEqual(len(diagnostic["partial"]["rows"][0]), 5)
        self.assertIsNone(diagnostic["partial"]["rows"][1][0]["level"])
        self.assertEqual(diagnostic["issues"][0]["path"], ["rows", 0])

    def test_transport_failure_no_retry(self):
        client = Fake(None)
        with self.assertRaises(BrainError):
            run_case(self.frame, self.out, client=client)
        self.assertEqual(len(client.requests), 1)
        trace = json.loads((self.out / "invalid.json").read_text(encoding="utf-8"))
        self.assertEqual((trace["calls"], trace["cost_micro_cny"]), (1, 1364))

    def test_unseen_frame_never_inherits_labels(self):
        result = run_case(self.frame, self.out, client=Fake(self.truth))
        self.assertIsNone(result["score"])
        self.assertFalse((self.out / "label.json").exists())
        Image.new("RGB", (22, 13)).save(self.out / "input.png")
        with self.assertRaisesRegex(ValueError, "变更"):
            review(self.out)

    def test_cli_requires_manual_review(self):
        with (
            patch("sys.argv", ["roster", "--image", str(self.frame), "--out", str(self.out)]),
            patch("sys.stderr", io.StringIO()),
            patch("ark.roster.client_for") as factory,
            self.assertRaises(SystemExit),
        ):
            main()
        factory.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_real_capture_if_available(self):
        capture = Path("data/ready-1848/capture-00001.png")
        if not capture.is_file():
            self.skipTest("原始编队图仅留存在采集机")
        self.assertEqual(hashlib.sha256(capture.read_bytes()).hexdigest(), REFERENCE_SHA)
        result = run_case(capture, self.out, client=Fake(self.truth))
        self.assertEqual(result["score"]["slots_exact"], 12)
        (self.out / "label.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "标签"):
            review(self.out)
