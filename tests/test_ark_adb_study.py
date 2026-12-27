"""临时夹具检查 ADB 登记。全程无设备、模型或真实对局写入。"""

import hashlib
import io
import json
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from ark import adb_study as adb
from ark import study


@lru_cache
def png(kind):
    settlement = kind == "settlement"
    im = Image.new("RGB", (400, 346) if settlement else (1280, 720))
    if settlement:
        for x in (100, 173, 246):
            im.paste((32, 225, 245), (x - 20, 250, x + 20, 300))
    raw = io.BytesIO()
    im.save(raw, "PNG")
    return raw.getvalue()


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class AdbStudyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "lab"
        self.slots = study.initialize(self.root, "1-7", "1-8", "2-1", backend="adb")["missing"]

    def prepare(self, slot):
        f = self.root / "runs" / slot
        f.mkdir()
        t = study.ticket(self.root, slot)
        profile = {"stage": t["stage"], "projection": [(2, 3, "right")]}
        config = dict(
            max_calls=20,
            max_seconds=172,
            max_age_ms=12000,
            model_timeout=15,
            max_recovery=0,
            calibration="v1-" + t["stage"],
            drag_px=165,
            profile=profile,
            reference_sha256="1" * 64,
            transport="Android input",
            profile_sha256=study._digest(json.dumps(profile, ensure_ascii=False)),
        )
        self.assertEqual(adb.register(self.root, slot, config), t)
        return f, t

    def fixture(self, slot, terminal="settlement", manual=False, repeat=False, source=None):
        f, t = self.prepare(slot)
        events = []
        n = 0

        def log(event, **data):
            events.append(dict(event=event, t_ms=len(events) * 10, **data))

        def frame(name):
            nonlocal n
            n += 1
            fn = f"{n:03}-{name}.png"
            buf = png(name)
            (f / fn).write_bytes(buf)
            log("frame", image=fn, sha256=hashlib.sha256(buf).hexdigest())
            return fn

        def dispatch(image, params, reason, kind="swipe"):
            log("dispatch", kind=kind, frame=image, params=params, reason=reason)
            log("returned", kind=kind, reason=reason)

        group = t["group"]
        log(
            "setup",
            mode="ark-adb",
            group_trial=True,
            reference="1" * 64,
            resolution=[1280, 720],
            slot=slot,
            stage=t["stage"],
            group=group,
        )
        frame("before")
        log("recording", video="temp.mp4")
        dispatch(frame("formation"), [1102, 513], "one_practice", "tap")
        first = dict(cost=20, life=10, kills=0, total=41, slots=8)
        frame("battle")
        log("battle", hud=first)
        dispatch(frame("view"), [1115, 49], "speed", "tap")
        choices = [dict(operator="甲", tile=[2, 3], direction="right")]
        if repeat:
            choices.append(dict(operator="乙", tile=[2, 4], direction="right"))
        confirmed = []
        calls = 0
        for idx, choice in enumerate(choices):
            view = frame("view")
            digest = events[-1]["sha256"]
            hud = dict(first, slots=8 - idx)
            obs = dict(
                legal={choice["operator"]: [choice["tile"]]},
                directions=[dict(tile=choice["tile"], direction="right")],
                frame_sha256=digest,
            )
            card = dict(name=choice["operator"], center=[110, 660], cost=10, available=True)
            log(
                "observation",
                image=view,
                frame_id=n,
                hud=hud,
                state=dict(cards=[card], cost=hud["cost"], occupied=[]),
                board=obs,
            )
            action = dict(type="deploy", **choice, frame_id=n)
            want = {"A": ["opening"], "B": ["single"]}.get(group, ["spatial", "resource"])
            if group == "A" and idx:
                want = []
            roles = {
                role: dict(
                    answer=(
                        dict(
                            frame_id=n,
                            reason="费用足够",
                            priority=[choice["operator"]],
                            reserve=0,
                            wait=False,
                        )
                        if role == "resource"
                        else dict(frame_id=n, reason="可部署", candidates=choices)
                    ),
                    usage=dict(
                        model=t["model"],
                        prompt_tokens=18,
                        completion_tokens=20,
                        cost_micro_cny=196,
                        elapsed_ms=20,
                    ),
                )
                for role in want
            }
            skills = {
                role: t[k] for role, k in (("spatial", "p_hash"), ("resource", "e_hash")) if t[k]
            }
            trace = dict(
                group=group,
                frame_id=n,
                action=action,
                model=t["model"],
                skills=skills,
                roles=roles,
                calls=len(roles),
                cost_micro_cny=196 * len(roles),
                ok=True,
            )
            if want:
                trace["image_sha256"] = digest
            calls += len(roles)
            log("decision", image=view, action=action, trace=trace)
            before = frame("pre-drop")
            log("authorized", action=action, image=before, hud=hud)
            dispatch(before, [110, 660, 420, 360, 1250], "place-" + choice["operator"])
            selector = frame("selector")
            log("geometry", aligned=True, offset_px=4, limit_px=32, requested=[420, 360])
            dispatch(selector, [420, 360, 585, 360, 410], "direction-right")
            log(
                "receipt",
                action=action,
                image=frame("feedback"),
                ok=True,
                absent=True,
                located=True,
                before=hud,
                after=dict(hud, slots=hud["slots"] - 1, cost=15, kills=4),
            )
            confirmed.append(action)
        if manual:
            log("manual")
        if terminal == "settlement":
            frame("settlement")
            frame("settlement")
            log("settlement", count=2)
        elif terminal == "failed":
            frame("failure")
            log("failed")
        elif terminal == "privacy-abort":
            frame("transition")
            log("transition")
            log("result_title")
            for _ in range(2):
                frame("transition")
                log("transition")
            log("abort")
        else:
            log("timeout")
        log("end", dispatched=confirmed, api_calls=calls, api_micro=196 * calls)
        dump(f / "recording.json", dict(source_sha256=study._digest(source or slot)))
        return f, events

    def finish(self, slot, events, folder):
        (folder / "events.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events), encoding="utf8"
        )
        return adb.finalize(self.root, slot)

    def record(self, slot, **opts):
        folder, events = self.fixture(slot, **opts)
        return self.finish(slot, events, folder)

    def test_28_slots_and_ranking(self):
        self.assertEqual(len(self.slots), 28)
        for group in ("E", "F"):
            for name in self.slots:
                if name.startswith(group + "1-"):
                    self.record(name, terminal="failed" if name.endswith("0") else "settlement")
            scores = study.rank(self.root, group, 1)
            self.assertEqual(len(scores["candidates"]), 4)
            options = adb.eligible(self.root, group)
            self.assertTrue(options)
            first = options[0]
            proposal = study.propose(
                self.root,
                first["axis"],
                first["slot"],
                first["frame"],
                "检查防线空缺",
                self.root / (group + ".json"),
            )
            self.assertEqual(proposal["context"]["frame_id"], 5)
            self.assertIsNone(proposal["answer"])
            study.advance(self.root, group, reviewer="fixture")
            for name in self.slots:
                if name.startswith(group + "2-"):
                    self.record(name)
            study.freeze(self.root, group)
        for name in self.slots:
            if not (self.root / "runs" / name).exists():
                self.record(name)
        report = study.report(self.root)
        self.assertEqual((report["backend"], report["started"], report["missing"]), ("adb", 28, []))
        self.assertEqual(len(report["pending_video"]), 28)
        self.assertIn("video_status", (self.root / "episodes.csv").read_text(encoding="utf-8-sig"))
        with self.assertRaises(ValueError):
            study.propose(
                self.root, "P", "test-E1", "005-view.png", "test", self.root / "forbidden"
            )

    def test_cached_opening(self):
        row = self.record("base-A", repeat=True)
        self.assertEqual((row["calls"], row["confirmed"], row["stars"]), (1, 2, 3))
        self.assertEqual((row["life"], row["max_life"], row["kills"]), (10, 10, 4))
        self.assertEqual(row["outcome"], "win")
        with self.assertRaises(FileExistsError):
            adb.finalize(self.root, "base-A")

    def test_pending_media_and_later_verification(self):
        row = self.record("base-B")
        with self.assertRaisesRegex(ValueError, "转码"):
            study.verify_media(self.root, "base-B")
        folder = self.root / "runs/base-B"
        (folder / "trial.mp4").write_bytes(b"unit-only")
        self.assertEqual(study.report(self.root)["pending_video"], ["base-B"])
        clip = dict(
            filename="trial.mp4",
            source_sha256=row["source_sha256"],
            sha256=hashlib.sha256(b"unit-only").hexdigest(),
            bytes=9,
            frames=3,
            first_pts_s=0.0,
            last_pts_s=0.123,
            max_pts_gap_s=0.083,
            start_s=0.0,
            end_s=0.123,
            terminal="settlement",
            frames_and_pts_checked_against_source=True,
            cutoff_s=0.04,
            mask_checked=True,
            peak_bgr_outside_crop=0,
            masked_frames=2,
            first_mask_frame=1,
            first_mask_pts_s=0.04,
        )
        meta = dict(
            slot="base-B",
            group="B",
            group_trial=True,
            stage="1-7",
            mode="ark-adb",
            events_sha256=row["events_sha256"],
            terminal="settlement",
            covers_formation_to_result=True,
            video=dict(
                size=[1280, 720],
                retained_xywh=[0, 46, 400, 346],
                audio_streams=0,
                source_metadata_removed=True,
            ),
            clips=[clip],
        )
        dump(folder / "video.json", meta)
        self.assertEqual(study.report(self.root)["pending_video"], [])
        with patch("ark.share_video.timeline", return_value=[0.0, 0.04, 0.123]) as decode:
            report = study.verify_media(self.root, "base-B")
            self.assertEqual(report["backend"], "adb")
            self.assertEqual((report["frames"], report["max_video_gap_ms"]), (3, 83))
            self.assertEqual(len(report["confirmed_trace"]), 1)
            decode.assert_called_once_with((folder / "trial.mp4").resolve(), 0.04)
            for change, why in (
                (dict(sha256="c" * 64), "录像摘要"),
                (dict(source_sha256="c" * 64), "转码来源"),
                (dict(masked_frames=1), "遮罩"),
                (dict(last_pts_s=0.09), "时间戳"),
            ):
                dump(folder / "video.json", dict(meta, clips=[dict(clip, **change)]))
                with self.assertRaisesRegex(ValueError, why):
                    study.verify_media(self.root, "base-B")
            (folder / "continuation.mp4").write_bytes(b"unit-more")
            extra = dict(
                clip,
                filename="continuation.mp4",
                source_sha256="f" * 64,
                sha256=hashlib.sha256(b"unit-more").hexdigest(),
                start_s=0.08,
                end_s=0.203,
            )
            meta.update(
                clips=[dict(clip, terminal="battle", cutoff_s=None, masked_frames=0), extra],
                source_backup_present=True,
                synchronization=dict(pairs=[{}, {}], measured_offset_s=0.08),
            )
            dump(folder / "video.json", meta)
            report = study.verify_media(self.root, "base-B")
            self.assertEqual((report["frames"], report["last_pts_ms"]), (6, 203))

    def test_privacy_manifest_bound_to_one_interrupted_log_and_tail(self):
        slot = "E1-E1"
        row = self.record(slot, terminal="privacy-abort")
        folder = self.root / "runs" / slot
        expected = study.ticket(self.root, slot)
        path = folder / "privacy-omissions.json"
        # 夹具与实战日志同名，摘要不同。例外不能按局号放行。
        with self.assertRaisesRegex(ValueError, "未登记"):
            adb.privacy_manifest(self.root, slot)
        with patch.object(adb, "_PRIVATE_TAIL", (slot, row["events_sha256"])):
            manifest = adb.privacy_manifest(self.root, slot)
            self.assertEqual(
                [x["image"] for x in manifest["omitted"]],
                ["010-transition.png", "011-transition.png"],
            )
            first = folder / "010-transition.png"
            original = first.read_bytes()
            first.unlink()
            with self.assertRaisesRegex(ValueError, "证据"):
                adb.checked_row(folder, expected)
            dump(path, manifest)
            self.assertEqual(adb.checked_row(folder, expected), row)
            with self.assertRaisesRegex(ValueError, "完整原局"):
                adb.privacy_manifest(self.root, slot)
            first.write_bytes(b"tamper")
            with self.assertRaisesRegex(ValueError, "SHA"):
                adb.checked_row(folder, expected)
            first.write_bytes(original)
            for bad in ("005-view.png", "009-transition.png"):
                file = folder / bad
                contents = file.read_bytes()
                file.unlink()
                with self.assertRaisesRegex(ValueError, "证据"):
                    adb.checked_row(folder, expected)
                file.write_bytes(contents)
            wrong = json.loads(json.dumps(manifest))
            wrong["omitted"][0]["sha256"] = "1" * 64
            dump(path, wrong)
            with self.assertRaisesRegex(ValueError, "清单"):
                adb.checked_row(folder, expected)
            events = study._timeline(folder / "events.jsonl")
            events[-3]["event"] = "decision"
            with self.assertRaisesRegex(ValueError, "非过场"):
                adb._tail_manifest(events, row["events_sha256"], row)

    def test_privacy_tail_requires_full_black_video(self):
        slot = "E1-E1"
        row = self.record(slot, terminal="privacy-abort")
        folder = self.root / "runs" / slot
        video = folder / "trial.mp4"
        video.write_bytes(b"unit-only")
        clip = dict(
            filename=video.name,
            source_sha256=row["source_sha256"],
            sha256=adb.sha(video),
            bytes=9,
            frames=3,
            first_pts_s=0.0,
            last_pts_s=2.0,
            max_pts_gap_s=1.0,
            start_s=0.0,
            end_s=2.0,
            terminal="battle",
            last_hud_s=2.0,
            frames_and_pts_checked_against_source=True,
            cutoff_s=1.0,
            mask_checked=True,
            peak_bgr_outside_crop=0,
            full_black=True,
            masked_frames=2,
            first_mask_frame=1,
            first_mask_pts_s=1.0,
        )
        meta = dict(
            slot=slot,
            group="E",
            group_trial=True,
            stage="1-7",
            mode="ark-adb",
            events_sha256=row["events_sha256"],
            terminal="battle",
            privacy_abort=True,
            covers_formation_to_result=False,
            stable_badges=None,
            log_outcomes=["abort", "result_title"],
            video=dict(
                size=[1280, 720],
                retained_xywh=[0, 0, 0, 0],
                audio_streams=0,
                source_metadata_removed=True,
            ),
            clips=[clip],
        )
        with patch.object(adb, "_PRIVATE_TAIL", (slot, row["events_sha256"])):
            manifest = adb.privacy_manifest(self.root, slot)
            dump(folder / "privacy-omissions.json", manifest)
            for f in manifest["omitted"]:
                (folder / f["image"]).unlink()
            dump(folder / "video.json", meta)
            with patch("ark.share_video.timeline", return_value=[0.0, 1.0, 2.0]) as decode:
                report = study.verify_media(self.root, slot)
                decode.assert_called_once_with(video.resolve(), 1.0, full_black=True)
            self.assertEqual(report["privacy_omitted"], manifest["omitted"])
            self.assertEqual((report["logged_frames"], report["observed_frames"]), (11, 9))
            self.assertIsNone(report["settlement"])
            for edit in (dict(full_black=False), dict(cutoff_s=1.1), dict(peak_bgr_outside_crop=1)):
                dump(folder / "video.json", dict(meta, clips=[dict(clip, **edit)]))
                with self.assertRaisesRegex(ValueError, "全黑"):
                    study.verify_media(self.root, slot)

    def test_invalid_links_and_unbound_media(self):
        folder, events = self.fixture("base-D")

        def event(ev, records):
            return next(a for a in records if a["event"] == ev)

        for kind in (
            "frame",
            "observation",
            "decision",
            "resource",
            "dispatch",
            "authorized",
            "receipt",
            "end",
            "setup",
        ):
            bad = json.loads(json.dumps(events))
            if kind == "frame":
                event(kind, bad)["sha256"] = "c" * 64
            elif kind == "observation":
                event(kind, bad)["board"]["frame_sha256"] = "b" * 64
            elif kind == "decision":
                event(kind, bad)["trace"]["skills"] = {}
            elif kind == "resource":
                event("decision", bad)["trace"]["roles"]["resource"]["answer"]["wait"] = True
            elif kind == "dispatch":
                event(kind, bad)["params"] = [1, 1]
            elif kind == "authorized":
                bad.remove(event(kind, bad))
            elif kind == "receipt":
                event(kind, bad)["located"] = False
            elif kind == "end":
                event(kind, bad)["api_micro"] = 0
            else:
                event(kind, bad)["mode"] = "ark-live"
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.finish("base-D", bad, folder)
        self.finish("base-D", events, folder)
        (folder / "004-view.png").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "SHA"):
            study.report(self.root)

    def test_unconfirmed_or_manual_does_not_become_a_win(self):
        self.record("base-A", manual=True)
        self.record("base-C", terminal="timeout")
        report = study.report(self.root)
        self.assertEqual(sum(r["wins"] for r in report["groups"]), 0)
        self.assertEqual(sum(r["interrupted"] for r in report["groups"]), 1)
        self.assertEqual(sum(r["manual"] for r in report["groups"]), 1)

    def test_duplicate_source_or_changed_result(self):
        self.record("base-A")
        self.record("base-C", source="base-A")
        with self.assertRaisesRegex(ValueError, "重复"):
            study.report(self.root)
        path = self.root / "runs/base-A/result.json"
        dump(path, study._read(path) | {"life": 5})
        with self.assertRaisesRegex(ValueError, "复算"):
            study.report(self.root)
