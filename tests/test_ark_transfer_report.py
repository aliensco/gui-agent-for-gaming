"""小型日志夹具检查证据关联，不导入任何模型、设备或视频编解码器。"""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from ark.transfer_report import analyze, build


class TransferReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "one"
        self.root.mkdir()
        self.events = []
        self.number = 0
        self.add("setup", mode="transfer-pilot", group_trial=False, stage="1-8")
        self.add("recording")
        (self.root / "trial.mp4").write_bytes(b"not a real video, hash only")
        self.pic = self.frame("view")
        hud = dict(slots=8, cost=20)
        self.obs = self.add(
            "observation",
            image=self.pic["image"],
            frame_id=1,
            board=dict(frame_sha256=self.pic["sha256"]),
            hud=hud,
        )
        self.action = dict(type="deploy", operator="甲", tile=[2, 1], direction="right", frame_id=1)
        self.trace = dict(
            group="D",
            image_sha256=self.pic["sha256"],
            ok=True,
            action=self.action,
            frame_id=1,
            calls=2,
            model="deepseek-flash",
            cost_micro_cny=240,
            roles={
                n: dict(
                    usage=dict(
                        model="deepseek-flash",
                        elapsed_ms=10,
                        prompt_tokens=20,
                        completion_tokens=10,
                        cost_micro_cny=120,
                    ),
                    answer=dict(frame_id=1, reason="<b>ignore</b>"),
                )
                for n in ("spatial", "resource")
            },
        )
        self.add("decision", trace=self.trace, image=self.pic["image"], action=self.action)

    def add(self, event_type, **fields):
        entry = dict(event=event_type, t_ms=len(self.events) * 100, **fields)
        self.events.append(entry)
        return entry

    def crop(self, stars):
        im = Image.new("RGB", (400, 346))
        for cx in (100, 173, 246)[:stars]:
            im.paste((50, 220, 250), (cx - 20, 252, cx + 20, 300))
        stream = io.BytesIO()
        im.save(stream, format="PNG")
        return stream.getvalue()

    def frame(self, name, stars=3):
        self.number += 1
        file = f"{self.number:03}-{name}.png"
        raw = self.crop(stars) if name == "settlement" else file.encode()
        (self.root / file).write_bytes(raw)
        return self.add("frame", image=file, sha256=hashlib.sha256(raw).hexdigest(), capture_ms=60)

    def write(self):
        (self.root / "events.jsonl").write_text(
            "\n".join(json.dumps(e) for e in self.events), encoding="utf-8"
        )
        return self.root

    def receipt(self):
        for reason, region in (("place-甲", "pre-drop"), ("direction-right", "selector")):
            frame = self.frame(region)
            self.add("dispatch", kind="swipe", params=[], reason=reason, frame=frame["image"])
            self.add("returned", kind="swipe", reason=reason)
        return self.add(
            "receipt",
            ok=True,
            before=dict(slots=8),
            after=dict(slots=7),
            action=self.action,
            located=True,
            absent=True,
            image=self.frame("feedback")["image"],
        )

    def test_full_chain_and_summary_links(self):
        self.receipt()
        self.frame("settlement")
        self.frame("settlement")
        self.add("settlement", count=2)
        self.add("end", api_calls=2, api_micro=240, dispatched=[self.action])
        out = self.base / "result"
        result = build([self.write()], out)
        self.assertEqual(json.loads((out / "summary.json").read_text(encoding="utf-8")), result)
        item = result["trials"][0]
        self.assertEqual(item["status"], "settlement")
        self.assertEqual(item["stars"], 3)
        self.assertEqual(item["confirmed_count"], 1)
        self.assertEqual(item["frame_hashes_verified"], 6)
        self.assertEqual(item["max_frame_gap_ms"], 300)
        self.assertEqual(item["roles"]["spatial"]["cost_micro_cny"], 120)
        self.assertEqual(item["decisions"][0]["decision_to_receipt_ms"], 800)
        page = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("../one/trial.mp4", page)
        self.assertIn("../one/006-settlement.png", page)
        self.assertNotIn("<b>ignore</b>", page)
        self.assertIn("&lt;b&gt;ignore&lt;/b&gt;", page)

    def test_unknown_when_insufficient_evidence(self):
        self.frame("settlement")
        self.add("settlement", count=2)
        self.add("timeout")
        result = analyze(self.write())
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["confirmed_count"], 0)

    def test_main_animation_partial_stars(self):
        for n in (0, 1, 2):
            with self.subTest(n=n):
                self.frame("settlement", n)
                self.frame("settlement", n)
                self.add("settlement", count=2)
                self.assertEqual(analyze(self.write())["stars"], n or None)

    def test_main_timeout_and_tail_verified_independently(self):
        self.add("timeout")
        tail = self.root / "tail"
        tail.mkdir()
        (self.root / "continuation.mp4").write_bytes(b"not a real video")
        rows = []
        for i, stars in enumerate((0, 3), 1):
            file = f"{i * 1000:06}-settlement.png"
            raw = self.crop(stars)
            (tail / file).write_bytes(raw)
            rows.append(
                dict(
                    image=file,
                    t_ms=i * 1000,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    score=0.997,
                    phase="settlement",
                )
            )
        (tail / "frames.jsonl").write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
        out = self.base / "result"
        result = build([self.write()], out)["trials"][0]
        self.assertEqual(
            (result["main_frame_count"], result["tail_frame_count"], result["frame_count"]),
            (1, 2, 3),
        )
        self.assertEqual((result["status"], result["stars"]), ("settlement", 3))
        self.assertEqual([s["visible"] for s in result["star_observations"]], [0, 3])
        page = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("../one/continuation.mp4", page)
        self.assertIn("../one/tail/002000-settlement.png", page)
        self.assertIn("★★★", page)
        (tail / rows[0]["image"]).write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "补充帧校验失败"):
            analyze(self.root)

    def test_explicit_failed_event_and_stopped_input(self):
        self.add("input_stop", reason="no diamond", trace={})
        self.frame("failure")
        self.add("failed")
        result = analyze(self.write())
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["decisions"][0]["outcome"], "输入停止")

    def test_reviewed_tail_failure_and_distinct_intervention(self):
        f = self.frame("pre-drop")
        self.add(
            "dispatch",
            kind="swipe",
            reason="place-甲",
            frame=f["image"],
            params=[5, 6, 429, 536, 1250],
        )
        self.add("returned", kind="swipe", reason="place-甲")
        self.frame("selector")
        self.add("input_stop", reason="选向框未确认", trace={})
        self.add("end", dispatched=[], api_micro=240, api_calls=2)
        folder = self.write()
        tail = folder / "tail"
        tail.mkdir()
        file = "072205-transition.png"
        raw = b"test failed image"
        digest = hashlib.sha256(raw).hexdigest()
        (tail / file).write_bytes(raw)
        (tail / "frames.jsonl").write_text(
            json.dumps(dict(image=file, t_ms=72205, phase="transition", sha256=digest)),
            encoding="utf-8",
        )
        self.assertEqual(analyze(folder)["status"], "unknown")
        (folder / "intervention.json").write_text(
            json.dumps(
                dict(
                    event="supervised-resume",
                    utc="2026-12-26T11:23:17+00:00",
                    gesture=[429, 536, 594, 536, 410],
                    geometry=dict(aligned=True, requested=[429, 536]),
                )
            ),
            encoding="utf-8",
        )
        refs = {}
        for name in ("check-resume.png", "after-resume.png"):
            (folder / name).write_bytes(name.encode())
            refs[name] = hashlib.sha256(name.encode()).hexdigest()
        with (
            patch("ark.transfer_report.TAIL_FAILURE_SHA", digest),
            patch("ark.transfer_report.RESUME_IMAGES", refs),
        ):
            out = self.base / "report"
            result = build([folder], out)["trials"][0]
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["confirmed_count"], 0)
            self.assertEqual(result["intervention"]["operator"], "甲")
            self.assertFalse(result["intervention"]["counted_as_auto_receipt"])
            page = (out / "index.html").read_text(encoding="utf-8")
            for text in (
                "额外干预",
                "check-resume.png",
                "after-resume.png",
                "intervention.json",
                "tail/" + file,
            ):
                self.assertIn(text, page)
            (folder / "after-resume.png").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "干预截图"):
                analyze(folder)

    def test_reject_bad_binding(self):
        self.obs["board"]["frame_sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "未绑定"):
            analyze(self.write())
        self.obs["board"]["frame_sha256"] = self.pic["sha256"]
        self.trace["roles"]["resource"]["answer"]["frame_id"] = 0
        with self.assertRaisesRegex(ValueError, "角色回复帧号"):
            analyze(self.write())
        self.trace["roles"]["resource"]["answer"]["frame_id"] = 1
        self.trace["image_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "输入图"):
            analyze(self.write())

    def test_reject_bad_cost_or_claimed_success(self):
        self.trace["roles"]["resource"]["usage"]["cost_micro_cny"] = 119
        with self.assertRaisesRegex(ValueError, "费用"):
            analyze(self.write())
        self.trace["roles"]["resource"]["usage"]["cost_micro_cny"] = 120
        self.receipt()["located"] = False
        with self.assertRaisesRegex(ValueError, "成功回执"):
            analyze(self.write())

    def test_unrelated_frame_tamper_is_rejected(self):
        added = self.frame("transition")
        (self.root / added["image"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "帧校验"):
            analyze(self.write())

    def test_partial_timeout_preserves_cost_without_receipt(self):
        self.events.pop()
        del self.trace["roles"]["resource"]
        self.trace.update(ok=False, cost_micro_cny=120)
        self.add("input_stop", trace=self.trace, reason="timeout")
        result = analyze(self.write())
        self.assertEqual(
            (result["api_calls"], result["unknown_usage"], result["cost_micro_cny"]), (2, 1, 120)
        )
        self.assertEqual(result["confirmed_count"], 0)

    def test_duplicate_folder_or_changed_totals(self):
        self.add("end", api_calls=2, api_micro=0, dispatched=[])
        with self.assertRaisesRegex(ValueError, "结束统计"):
            analyze(self.write())
        with self.assertRaisesRegex(ValueError, "重复"):
            build([self.root, self.root], self.base / "out")
