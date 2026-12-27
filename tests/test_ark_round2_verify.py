"""Synthetic, offline checks for the dual-round public archive."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from ark import practice_fusion as pf
from ark import round2_fusion as rf
from ark import round2_verify as rv


class BundleTests(unittest.TestCase):
    def test_scored_rounds(self):
        self.assertEqual(list(rv.PLANS), ["formal28", "round2c"])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.manifest = self.root / "sha256.json"

    def test_no_success_for_missing_round_or_deleted_or_changed_evidence(self):
        f = self.root / "trial.mp4"
        f.write_bytes(b"content")
        self.manifest.write_text(json.dumps({f.name: rv.sha(f)}))
        with self.assertRaises(ValueError):
            rv.verify(self.root, self.manifest)
        bundle = rv.Bundle(self.root, rv.load_manifest(self.manifest))
        self.assertEqual(bundle.check(f), rv.sha(f))
        f.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            bundle.check(f)
        f.unlink()
        with self.assertRaises(ValueError):
            bundle.check(f)

    def test_unsafe_or_duplicate_manifest_entries(self):
        for name in ("../bad", "a//b", "a\\b", "C:/a", "/abs"):
            self.manifest.write_text(json.dumps({name: "f" * 64}))
            with self.assertRaises(ValueError):
                rv.load_manifest(self.manifest)
        self.manifest.write_text('{"a":"' + "a" * 64 + '","a":"' + "b" * 64 + '"}')
        with self.assertRaises(ValueError):
            rv.load_manifest(self.manifest)

    def test_unaccounted_evidence_and_cross_round_reuse(self):
        bundle = rv.Bundle(self.root, {"runs/formal28/extra": "a" * 64})
        with self.assertRaises(ValueError):
            bundle.require_complete("runs/formal28")
        for category in ("videos", "sources", "logs"):
            bundle.remember(category, "a" * 64)
            with self.assertRaises(ValueError):
                bundle.remember(category, "a" * 64)

    def test_clip_checked_against_both_manifests_and_mask_range(self):
        f = self.root / "trial.mp4"
        f.write_bytes(b"test container")
        digest = rv.sha(f)
        info = dict(
            filename=f.name,
            sha256=digest,
            source_sha256="0" * 64,
            frames=5,
            first_pts_s=0,
            last_pts_s=4,
            max_pts_gap_s=1,
            start_s=0,
            end_s=4,
            first_hud_s=1,
            last_hud_s=2,
            cutoff_s=2,
            masked_frames=3,
            first_mask_frame=2,
            first_mask_pts_s=2,
            first_settlement_pts_s=3,
            terminal="settlement",
        )

        def check(clip):
            rv.check_clip(rv.Bundle(self.root, {f.name: digest}), self.root, clip)

        check(info)
        for changes in (
            dict(sha256="a" * 64),
            dict(first_mask_frame=1),
            dict(first_mask_pts_s=1),
            dict(first_settlement_pts_s=1),
            dict(end_s=5),
            dict(cutoff_s=None),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check(info | changes)

    def test_schedule_and_freeze_recomputed(self):
        path = self.root / "schedule.csv"
        path.write_text("slot,status\na,win\nb,loss\n")
        rows = [dict(slot="a", status="win"), dict(slot="b", status="loss")]
        rv.table(path, rows)
        with self.assertRaises(ValueError):
            rv.table(path, rows[::-1])
        doc = {"skills": {"P1": "p1", "P2": "p2", "E1": "e1", "E2": "e2"}}
        change = dict(
            scores={"scores": 1},
            reviewer="reviewer",
            proposals={},
            candidates={"P": ["P2", "P1"], "E": ["E1", "E2"]},
            children={},
        )
        frozen = {"winners": ["P2", "E1"]}
        for key in ("E", "F"):
            rv.study._lock(self.root / f"{key}-next.json", change)
            rv.study._lock(self.root / f"{key}-frozen.json", frozen)
        with (
            patch.object(rv.study, "_scores", return_value=change["scores"]),
            patch.object(
                rv.study, "_top", side_effect=lambda scores, a: change["candidates"][a][0]
            ),
            patch.object(rv.study, "_freeze_data", return_value=frozen) as computed,
        ):
            self.assertEqual(rv.check_evolution(self.root, doc)["E"], frozen["winners"])
            computed.return_value = {"winners": ["P1", "E1"]}
            with self.assertRaises(ValueError):
                rv.check_evolution(self.root, doc)

    def test_omission_list_is_not_optional_and_hidden_files_are_rejected(self):
        folder = self.root / "runs" / "formal28" / "runs" / "E1-E1"
        folder.mkdir(parents=True)
        for f in rv.SLOT_FILES | {"trial.mp4", "001-view.png"}:
            (folder / f).write_text("{}")
        omitted = [dict(image=f"{i:03d}-transition.png", sha256="a" * 64) for i in range(34, 42)]
        events = [dict(event="frame", image="001-view.png", sha256="b" * 64, t_ms=1)]
        events.extend(dict(event="frame", t_ms=2, **e) for e in omitted)
        (folder / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        (folder / "video.json").write_text(json.dumps({"clips": [dict(filename="trial.mp4")]}))

        def invoke():
            manifest = {f.relative_to(self.root).as_posix(): rv.sha(f) for f in folder.iterdir()}
            return rv.slot_files(rv.Bundle(self.root, manifest), folder)

        with self.assertRaises(ValueError):
            invoke()
        (folder / "privacy-omissions.json").write_text(json.dumps(dict(omitted=omitted)))
        self.assertEqual(invoke()[-1], 8)
        (folder / "034-transition.png").write_bytes(b"forbidden example")
        with self.assertRaises(ValueError):
            invoke()


class AdaptationTests(unittest.TestCase):
    def test_second_round_mapping_preserves_algorithm_and_disjoint_logs(self):
        prior = dict(
            round=1, protocol=pf.protocol(), events_sha256={"s": "first"}, stages={"s": "1-7"}
        )
        rf.check_round(prior, {"s": "new"}, {"s": "2-2"})
        with self.assertRaises(ValueError):
            rf.check_round(prior, {"s": "first"}, {"s": "2-2"})
        with self.assertRaises(ValueError):
            rf.check_round(prior, {"s": "new"}, {"s": "2-4"})
        prior["protocol"]["title_ncc_ge"] = 0.1
        with self.assertRaises(ValueError):
            rf.check_round(prior, {"s": "new"}, {"s": "2-2"})

    def test_extra_inputs_are_unlabeled_and_retain_order(self):
        events = [dict(event="dispatch", reason="one_practice")]
        ref = np.random.default_rng(200).integers(0, 255, (720, 1280, 3), dtype=np.uint8)
        with TemporaryDirectory() as tmp, patch.object(pf.baseline, "_reference", return_value=ref):
            folder = Path(tmp).resolve()
            for i, kind in enumerate(("speed", "retry", "view"), 1):
                data = cv2.imencode(".png", np.full_like(ref, i))[1].tobytes()
                f = folder / f"{i:03d}-{kind}.png"
                f.write_bytes(data)
                events.append(dict(event="frame", image=f.name, sha256=pf.sha(data), t_ms=i * 1000))
            events.extend([dict(event="result_title"), dict(event="frame", image="../private.png")])
            rows = rf.read_slot(folder, "2-2", events, ref)
            self.assertEqual([r["kind"] for r in rows], ["speed", "retry", "view"])
            self.assertTrue(all(r["proxy"] == "unknown" and not r["fused"] for r in rows))
            summary = pf.summarize(rows)
            report = dict(
                summary=summary, round=2, excluded=1, gestures=pf.gesture_counts([]), extra_kinds={}
            )
            rf.save(folder / "export", rows, report)
            self.assertIn("speed", (folder / "export" / "report.md").read_text(encoding="utf-8"))
