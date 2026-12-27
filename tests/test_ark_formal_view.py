"""离线复盘页面仅使用临时目录、试验夹具和内存内的 DOM 替身。"""

import base64
import hashlib
import json
import re
import shutil
import subprocess
import unittest
from unittest.mock import patch

from ark import formal_stats, study
from ark import formal_view as view
from tests import test_ark_adb_study as fixture
from tests.test_ark_formal_stats import primary_rows


class ViewTests(unittest.TestCase):
    def setUp(self):
        lab = fixture.AdbStudyTest()
        lab.setUp()
        self.lab = lab
        self.addCleanup(lab.doCleanups)
        self.root = lab.root
        self.out = lab.root.parent / "stats"
        self.folder = self.root / "runs" / "base-A"
        lab.record("base-A", repeat=True)
        lab.record("base-B", terminal="timeout")
        formal_stats.run(self.root, self.out)

    def test_offline_and_sanitized(self):
        report = study._read(self.out / "report.json")
        report["episodes"][0]["notes"] = "private-string"
        report["episodes"][0]["e_id"] = "</script><script>alert(42)</script>"
        fixture.dump(self.out / "report.json", report)
        file = view.run(self.root, self.out)
        # run() resolves the parent, including macOS /var and Windows 8.3 aliases.
        self.assertEqual(file, self.out.resolve() / "index.html")
        html = file.read_text(encoding="utf8")
        for parent in {self.root.parent, self.root.parent.resolve()}:
            self.assertNotIn(str(parent), html)
            self.assertNotIn(parent.as_posix(), html)
        self.assertNotIn("alert(42)", html)
        self.assertNotIn("private-string", html)
        self.assertNotIn("usage", html.replace("unknown_usage", ""))
        for forbidden in (
            "innerHTML",
            "file:///",
            "https://",
            "raw.mp4",
            "005-before",
            "formation.png",
        ):
            self.assertNotIn(forbidden, html)
        script = re.search(r"<script>(.*?)</script>", html, re.S)[1]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", html)
        doc = json.loads(re.search(r'id="data">(.*?)</script>', html, re.S)[1])
        self.assertEqual(len(doc["items"]), 28)
        self.assertEqual(len(doc["groups"]), 12)
        self.assertFalse(doc["primary"]["ready"])
        a, b, c = doc["items"][:3]
        self.assertEqual((a["status"], b["status"], c["status"]), ("win", "interrupted", "missing"))
        self.assertEqual(a["unavailable"], 0)
        self.assertEqual([s.get("calls") for s in a["steps"]], [None, 1, 0, None])
        first = a["steps"][1]
        self.assertEqual(first["result"], "已确认")
        self.assertEqual(first["parts"][0]["image"], "../lab/runs/base-A/005-view.png")
        self.assertEqual(
            [p["title"] for p in first["parts"]], ["决策帧", "部署前复核", "选向框", "回执 1"]
        )
        self.assertEqual(first["parts"][-1]["hud"]["slots"], 7)
        self.assertEqual(b["steps"][-1]["label"], "观察超时")
        self.assertTrue(a["steps"][-1]["parts"][0]["image"].endswith("-settlement.png"))
        with patch.object(view, "payload", return_value={"note": "</script>&"}):
            html = view.run(self.root, self.out).read_text(encoding="utf8")
            self.assertIn(r"\u003c/script\u003e\u0026", html)

    def test_screen_and_event_tampering(self):
        (self.folder / "005-view.png").write_bytes(fixture.png("settlement"))
        a = view.payload(self.root, self.out)["items"][0]
        self.assertIsNone(a["steps"][1]["parts"][0]["image"])
        self.assertEqual(a["unavailable"], 1)
        (self.folder / "events.jsonl").write_text("other", encoding="utf8")
        a = view.payload(self.root, self.out)["items"][0]
        self.assertTrue(a["sourceError"])
        self.assertEqual(a["steps"], [])
        with self.assertRaises(ValueError):
            view.run(self.root, self.root / "stats")
        fixture.dump(self.out / "report.json", {"plan_sha256": "f" * 64})
        with self.assertRaises(ValueError):
            view.run(self.root, self.out)

    def test_video_requires_valid_manifest_and_digest(self):
        trial = self.folder / "trial.mp4"
        trial.write_bytes(b"payload")
        row = study._read(self.folder / "result.json")
        meta = {k: row[k] for k in ("slot", "stage", "mode", "group", "events_sha256")}
        clip = dict(
            filename="trial.mp4",
            source_sha256=row["source_sha256"],
            terminal="settlement",
            cutoff_s=1,
            last_pts_s=2,
            mask_checked=True,
            masked_frames=4,
            frames=8,
            peak_bgr_outside_crop=0,
            bytes=7,
            sha256=hashlib.sha256(trial.read_bytes()).hexdigest(),
            frames_and_pts_checked_against_source=True,
        )
        meta.update(
            group_trial=True,
            covers_formation_to_result=True,
            terminal="settlement",
            video=dict(
                size=[1280, 720],
                source_metadata_removed=True,
                audio_streams=0,
                retained_xywh=[0, 46, 400, 346],
            ),
            clips=[clip],
        )

        def urls():
            fixture.dump(self.folder / "video.json", meta)
            return view.payload(self.root, self.out)["items"][0]["videos"]

        self.assertEqual(urls(), ["../lab/runs/base-A/trial.mp4"])
        for obj, key, value in [
            (clip, "mask_checked", False),
            (clip, "filename", "../../main.mp4"),
            (meta, "events_sha256", "0" * 64),
            (meta["video"], "audio_streams", 1),
        ]:
            with patch.dict(obj, {key: value}):
                self.assertEqual(urls(), [])
        trial.write_bytes(b"changed")
        self.assertEqual(urls(), [])

    def test_repeated_receipts_and_stale(self):
        events = study._timeline(self.folder / "events.jsonl")
        idx = next(i for i, e in enumerate(events) if e["event"] == "receipt")
        events.insert(idx, dict(events[idx], ok=False, located=False))
        steps, _ = view._timeline(self.folder, self.out, events)
        self.assertEqual(
            [p["receipt"]["result"] for p in steps[1]["parts"][-2:]], ["未确认", "已确认"]
        )
        events = events[:idx] + [dict(event="no_placement"), dict(event="stale")]
        steps, _ = view._timeline(self.folder, self.out, events)
        self.assertEqual(steps[-1]["result"], "未放置")

    def test_frozen_intervals_and_hashes(self):
        p = formal_stats._primary(primary_rows())
        result = view._primary(p)
        self.assertTrue(result["same"])
        self.assertEqual(result["groups"]["F"]["wins"], 3)
        self.assertEqual(result["groups"]["F"]["ci"], formal_stats.wilson(3, 3))
        self.assertAlmostEqual(result["fisher"], 0.1)
        p["groups"]["E"]["p_hash"] = "f" * 64
        self.assertFalse(view._primary(p)["same"])
        del p["groups"]["E"]["p_hash"]
        self.assertFalse(view._primary(p)["ready"])

    def test_model_fields_are_limited_to_structured_choices(self):
        valid = dict(operator="山", tile=[2, 3], direction="up")
        roles = {
            "spatial": dict(
                answer=dict(
                    candidates=[valid, dict(valid, operator="private"), dict(valid, tile=[1, 99])],
                    reason="private",
                )
            ),
            "resource": dict(answer=dict(priority=["山", "private"], reserve=3, wait=False)),
        }
        proposals = view._proposals(roles)
        self.assertEqual(
            proposals, [["空间候选", "山 (2, 3) 朝上"], ["资源优先级", "山　保留 3 费"]]
        )

    def make_review(self):
        row = self.lab.record("E1-E1", terminal="timeout")
        self.out = self.root.parent / "with-note"
        formal_stats.run(self.root, self.out)
        path = self.out / "review9"
        path.mkdir()
        frames = []
        for idx, pts in [(2455, 112.0203), (2518, 114.211278), (2581, 116.000211)]:
            name = f"settlement-{idx:05d}.png"
            content = fixture.png("settlement")
            (path / name).write_bytes(content)
            frames.append(
                dict(
                    frame_index=idx,
                    pts_seconds=pts,
                    image=name,
                    sha256=hashlib.sha256(content).hexdigest(),
                )
            )
        doc = dict(
            slot="E1-E1",
            primary="interrupted",
            post_hoc="video_only",
            source_sha256=row["source_sha256"],
            events_sha256=row["events_sha256"],
            crop_xywh=[0, 46, 400, 346],
            regular_log_unchanged=True,
            three_star_consecutive_frames=127,
            interval_seconds=[112.0203, 116.000211],
            frames=frames,
        )
        return path / "post-hoc.json", doc

    def test_supplement_does_not_change_any_scores(self):
        path, doc = self.make_review()
        before = view.payload(self.root, self.out)
        fixture.dump(path, doc)
        after = view.payload(self.root, self.out)
        item = after["items"][8]
        self.assertEqual((item["slot"], item["status"]), ("E1-E1", "interrupted"))
        note = item.pop("supplement")
        self.assertEqual(note["count"], 127)
        self.assertEqual(
            note["frames"][1], dict(image="review9/settlement-02518.png", at=114.211278)
        )
        self.assertEqual(after, before)

    def test_bad_post_hoc_evidence_is_not_published(self):
        path, doc = self.make_review()

        def check():
            fixture.dump(path, doc)
            item = view.payload(self.root, self.out)["items"][8]
            self.assertNotIn("supplement", item)
            self.assertEqual(item["status"], "interrupted")

        frame = doc["frames"][0]
        for target, key, bad in [
            (doc, "events_sha256", "0" * 64),
            (doc, "source_sha256", "e" * 64),
            (doc, "regular_log_unchanged", False),
            (doc, "three_star_consecutive_frames", 128),
            (doc, "interval_seconds", [1, 2]),
            (doc, "crop_xywh", [0, 0, 1280, 720]),
            (frame, "image", "../leak.png"),
            (frame, "sha256", "0" * 64),
        ]:
            with patch.dict(target, {key: bad}):
                check()
        image = path.parent / frame["image"]
        with patch.object(view.adb_study, "star_pixels", return_value={"visible": 2}):
            check()
        image.write_bytes(b"changed")
        check()
        image.write_bytes(fixture.png("settlement"))
        folder = self.root / "runs" / "E1-E1"
        fixture.dump(folder / "recording.json", dict(source_sha256="7" * 64))
        check()
        fixture.dump(folder / "recording.json", dict(source_sha256=doc["source_sha256"]))
        (folder / "events.jsonl").write_bytes(b"changed")
        check()

    @unittest.skipUnless(shutil.which("node"), "Node.js 可选")
    def test_script_without_browser(self):
        path, doc = self.make_review()
        fixture.dump(path, doc)
        data = view.payload(self.root, self.out)
        data["primary"] = view._primary(formal_stats._primary(primary_rows()))
        mock = (
            """
        const assert=require('node:assert/strict');
        class Node {
          constructor(){this.children=[];this.value='';this.style={};this.textContent='';}
          setAttribute(key,value){this[key]=value;}
          append(child){this.children.push(child);}
          replaceChildren(){this.children=[];}
          scrollIntoView(){}
          getBoundingClientRect(){return {left:0,right:0,top:0,bottom:0};}
          get text(){return this.textContent+this.children.map(c=>c.text).join('');}
        }
        const nodes={};
        const document={getElementById:id=>nodes[id]??=new Node(),createElement:()=>new Node()};
        document.getElementById('data').textContent="""
            + json.dumps(json.dumps(data))
            + ";\n"
        )
        checks = """
        assert.equal($('list').children.length,28);
        assert.ok($('detail').text.includes('已确认'));
        assert.ok($('primary').text.includes('不可归因'));
        assert.ok($('annotations').text.includes('连续 127 帧'));
        $('annotations').children[0].children.at(-1).onclick();
        assert.equal($('list').children.length,1);
        assert.ok($('detail').text.includes('统计仍计为中断'));
        assert.ok($('detail').text.includes('114.211 s'));
        $('reset').onclick();
        $('result').value='interrupted';
        $('result').onchange();
        assert.equal($('list').children.length,2);
        assert.ok($('detail').text.includes('观察超时'));
        $('query').value='test';
        $('query').oninput();
        assert.equal($('list').children.length,0);
        $('reset').onclick();
        assert.equal($('list').children.length,28);
        filter(data.groups.find(x=>x.phase==='train'&&x.group==='F'&&x.generation===1));
        assert.equal($('list').children.length,4);
        """
        subprocess.run(
            ["node", "-"],
            input=mock + view.SCRIPT + checks,
            encoding="utf8",
            check=True,
            timeout=10,
        )
