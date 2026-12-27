"""Dashboard tests use only temporary files and synthetic events."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ark import study_compare as sc


class MetricsTests(unittest.TestCase):
    def test_battle_origin_repeated_receipts_and_life_loss(self):
        one = {"operator": "山"}
        two = {"operator": "夜莺"}
        events = [
            dict(event="dispatch", reason="one_practice", t_ms=100),
            dict(event="battle", t_ms=11100, hud={"life": 5}),
            dict(event="dispatch", reason="place-山"),
            dict(event="receipt", ok=False, t_ms=15100, after={"life": None}),
            dict(event="direction_retry"),
            dict(
                event="receipt",
                ok=True,
                t_ms=16350,
                action=one,
                image="008-feedback.png",
                after={"life": 5},
            ),
            dict(event="view", t_ms=21100, hud={"life": 4}),
            dict(event="dispatch", reason="place-夜莺"),
            dict(
                event="receipt",
                ok=True,
                t_ms=25100,
                action=two,
                image="012-feedback.png",
                after={"life": 3},
            ),
            dict(event="end", dispatched=[one, two]),
        ]
        r = sc.metrics(events)
        self.assertEqual((r["melee_s"], r["medic_s"]), (5.25, 14))
        self.assertEqual((r["attempts"], r["confirmed"], r["negative"], r["retries"]), (2, 2, 1, 1))
        self.assertEqual((r["lost"], r["leak_s"]), (2, 10))
        self.assertEqual(r["order"], "山 → 夜莺")
        events[-1]["dispatched"] = []
        with self.assertRaises(ValueError):
            sc.metrics(events)

    def test_no_melee_and_no_reading_are_not_zero(self):
        events = [dict(event="battle", t_ms=10, hud={"life": 6}), dict(event="end", dispatched=[])]
        r = sc.metrics(events)
        self.assertIsNone(r["lost"])
        self.assertIsNone(r["melee_s"])
        self.assertIsNone(r["medic_s"])
        events.insert(1, dict(event="view", t_ms=80, hud={"life": 6}))
        self.assertEqual(sc.metrics(events)["lost"], 0)
        self.assertIsNone(sc.metrics(events)["leak_s"])


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.out = self.root / "site"

    def test_omitted_tail_has_no_public_link(self):
        source = self.root / "007-battle.png"
        source.write_bytes(b"sample")
        events = [
            dict(event="frame", image=source.name, sha256=sc.sha(source)),
            dict(event="battle"),
            dict(event="frame", image="034-transition.png", sha256="bad"),
        ]
        info = dict(front=None, healer=None)
        sc.screens(self.root, events, {"settlement": None}, info, True, self.out)
        self.assertEqual(info["battle"], "../007-battle.png")
        self.assertNotIn("034", str(info))
        with self.assertRaises(ValueError):
            sc.screens(
                self.root, events, {"settlement": "034-transition.png"}, info, True, self.out
            )
        self.assertIn("接管", sc.TAKEOVER)
        self.assertIn("不计自主通关", sc.TAKEOVER)

    def test_video_missing_may_only_preview_and_changed_hash_is_an_error(self):
        self.assertEqual(sc.video_links(self.root, {}, self.out, True, set()), (None, None))
        with self.assertRaises(ValueError):
            sc.video_links(self.root, {}, self.out, False, set())
        (self.root / "video.json").write_text("{}")
        clip = self.root / "trial.mp4"
        clip.write_bytes(b"video")
        meta = dict(clips=[dict(filename=clip.name, sha256=sc.sha(clip))])
        with patch.object(sc.adb, "_manifest", return_value=meta):
            self.assertEqual(
                sc.video_links(self.root, {}, self.out, False, set()), ("../trial.mp4", None)
            )
            clip.write_bytes(b"other")
            with self.assertRaises(ValueError):
                sc.video_links(self.root, {}, self.out, False, set())

    def test_partial_source_only_allows_explicit_preview(self):
        data = sc.collect(self.root, self.out, True)
        self.assertEqual(len(data["pending"]), len(sc.COHORTS))
        self.assertTrue(any("攻略增强" in text for text in data["pending"]))
        self.assertEqual(data["rows"], [])
        with self.assertRaises((ValueError, FileNotFoundError)):
            sc.collect(self.root, self.out, False)
        self.assertFalse(self.out.exists())
        with self.assertRaises(ValueError):
            sc.run(preview=True)

    def test_data_is_escaped_and_utf8_bom_csv_includes_every_column(self):
        row = dict.fromkeys(sc.CSV, None)
        row.update(slot="demo", note="</script><b>示例</b>", order="=test")
        data = dict(rows=[row], pending=[], preview=True, columns=sc.CSV)
        with patch.object(sc, "collect", return_value=data):
            sc.run(self.out, preview=True)
            with self.assertRaises(ValueError):
                sc.run(self.out, preview=True)
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("</script><b>", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        payload = page.split('id="records" type="application/json">', 1)[1].split("</script>")[0]
        self.assertEqual(json.loads(payload), data)
        csvfile = self.out / "episodes.csv"
        self.assertTrue(csvfile.read_bytes().startswith(b"\xef\xbb\xbf"))
        with csvfile.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
            self.assertEqual(list(rows[0]), list(sc.CSV.values()))
            self.assertEqual(rows[0]["确认顺序"], "'=test")
