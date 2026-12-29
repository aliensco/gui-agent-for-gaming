"""单局短轮询实验。识别到决策点就暂停，决策端只读触发帧，输入只在主线程执行。"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from unittest.mock import patch

from ark import formal, round2
from ark.pilot import digest, must
from evolution.d_alerts import PASSABLE, Monitor
from evolution.d_frozen import PAUSE, Frozen, consecutive, playing
from evolution.d_pause_sensor import PauseSensor
from evolution.d_sampling import write_frame
from evolution.d_signals import Screen, speed


def stable(before, held):
    return (
        all(
            type(before.get(key)) is int and before[key] == held.get(key)
            for key in ("life", "kills", "total", "slots")
        )
        and type(held.get("cost")) is int
        and held["cost"] >= before["cost"]
    )


def _allies(trial, im):
    seen = getattr(trial.model, "seen", {})
    if "allies" in seen:
        return seen["allies"]
    out = []
    for action in trial.actions:
        x, y = action["tile"]
        if round2.maps.TERRAIN[trial.stage][y][x] in PASSABLE:
            out.append(
                dict(tile=[x, y], visible=round2.maps.locate(trial.stage, im, [x, y], False))
            )
    return out


class Loop:
    def __init__(self, trial, pool, controller, monitor, stop, slow):
        self.t, self.pool = trial, pool
        self.clock = controller
        self.monitor = monitor
        self.stopped, self.slow = stop, slow
        self.screen = Screen()
        self.risk_until = 0.0
        self.normal = trial.process_view

    def retry(self):
        self.screen.retry()
        if hasattr(self.t.model, "goal"):
            self.t.model.goal = None

    def check(self):
        must(not self.stopped() and not getattr(self.t, "disabled", False), "停止信号或输入已关闭")

    def full(self):
        t = self.t
        return len(t.actions) >= getattr(t, "placement_limit", 8) or t.model.calls >= getattr(
            t.model, "max_calls", 20
        )

    def process_view(self, im):
        t, clock = self.t, self.clock
        if not t.autoplay or self.full():
            t.autoplay = False
            return self.normal(im)
        self.check()
        t.observed = im
        tick = t.fresh
        t.number += 1
        fid = t.number
        source = t.latest = t.root / f"{fid:03d}-view.png"
        saved = self.pool.submit(write_frame, source, im, tick)
        logged = False

        def record():
            nonlocal logged
            if not logged:
                logged = True
                t.log("frame", **saved.result())
                t.log("view", hud=round2.read_hud(im))

        try:
            if not (t.battle_seen and clock.state == "running" and playing(t.stage, im)):
                return
            current = formal.speed_of(im)
            if current not in (1, 2):
                return
            if clock.expected:
                if current != clock.expected:
                    must(time.monotonic() - clock.last_switch < 3, "切速未确认")
                    return
                clock.expected = None
                t.log("rate_confirmed", speed=current, image=source.name)
            snap = getattr(t.model, "scene", formal.scene)(t.stage, im, t.actions, None)
            if snap is None:
                return
            hud, state, board = snap
            if any(type(hud.get(k)) is not int for k in ("cost", "life", "total", "slots")):
                return
            lit = {
                c["name"]
                for c in state["cards"]
                if c["available"] and c["cost"] <= hud["cost"] and board["legal"].get(c["name"])
            }
            observed = self.monitor.observe(t.stage, im, _allies(t, im))
            alerts, air = observed["ground"], observed["air"]
            goal = getattr(t.model, "goal", None)
            now = time.monotonic()
            mode, x = self.screen.step(
                hud, lit, alerts, len(t.actions), goal, now, flight=observed["new_air"]
            )
            if x["lost"] or x["casualty"] or alerts or air:
                self.risk_until = now + 3.5
            if hasattr(t.model, "alerts"):
                t.model.alerts = alerts + (
                    [dict(kind="疑似无人机，请检查上下航线", centers=air)] if air else []
                )
            elif alerts or air:
                board["description"] += (
                    " 到门路径和疑似无人机，线上有友方仍需核实阻挡。"
                    + json.dumps(observed, ensure_ascii=False)
                )
            prices = [
                c["cost"]
                for c in state["cards"]
                if board["legal"].get(c["name"]) and (goal is None or c["name"] == goal)
            ]
            target = speed(
                cost=hud["cost"],
                price=min(prices, default=None),
                danger=now < self.risk_until,
                first=not t.actions,
                slow=self.slow,
            )
            t.log(
                "screen",
                frame_id=fid,
                image=source.name,
                mode=mode,
                x=x,
                speed=current,
                target=target,
                alerts=alerts,
                air=air,
                goal=goal,
                hud=hud,
                age_ms=round((now - tick) * 1000),
            )
            if mode == "pause":
                if time.monotonic() - tick < 0.71 and type(hud.get("kills")) is int:
                    self.decide(im, snap, current, fid, tick, source, saved, record)
                    if self.full():
                        t.autoplay = False
                    return
                self.retry()
                if observed["new_air"]:
                    self.monitor.quiet = 15
                t.log("stale_trigger", image=source.name)
                return
            if mode == "notify" and hasattr(t.model, "notice"):
                record()
                t.model.notice(
                    source, fid, state, dict(board, frame_sha256=saved.result()["sha256"])
                )
            if (
                current != target
                and now - clock.last_switch > 0.65
                and time.monotonic() - tick < 0.75
            ):
                self.check()
                clock.change(im, hud, current, target)
        finally:
            record()

    def decide(self, im, snap, current, fid, tick, source, saved, record):
        t, clock = self.t, self.clock
        hud, state, board = snap
        clock.sensor, clock.speed = PauseSensor(im), current
        self.check()
        must(
            t.latest == source
            and t.observed is im
            and not getattr(t, "placing", None)
            and time.monotonic() - tick < 0.71,
            "触发原图过期",
        )
        start = time.monotonic()
        t.log("pause_intent", frame_id=fid, image=source.name, age_ms=round((start - tick) * 1000))
        t._send("tap", PAUSE, "think_pause")
        clock.state = "pausing"
        returned = time.monotonic()
        t.log("pause_return", image=source.name, age_ms=round((returned - tick) * 1000))

        def request():
            meta = saved.result()
            must(digest(source.read_bytes()) == meta["sha256"], "请求原图摘要变化")
            self.check()
            if getattr(t.model, "client", True) is None:
                t.model.sent = Event()
            return t.model.decide(source, fid, state, dict(board, frame_sha256=meta["sha256"]))

        future = self.pool.submit(request)
        try:
            held_im = consecutive(t, clock.sensor.paused, "frozen")
            clock.state = "paused"
            verified = time.monotonic()
            held = round2.read_hud(held_im)
            record()
            board["frame_sha256"] = saved.result()["sha256"]
            t.log("observation", frame_id=fid, image=source.name, hud=hud, state=state, board=board)
            t.save_frame(held_im, "frozen")
            clock.verified = (fid, held, t.latest)
            t.log(
                "pause_ready",
                frame_id=fid,
                before=hud,
                after=held,
                elapsed_ms=round(1000 * (verified - start)),
                age_ms=round((verified - tick) * 1000),
            )
            action, trace = future.result()
            self.check()
            must(
                action["frame_id"] == fid and digest(source.read_bytes()) == board["frame_sha256"],
                "回复与原图不符",
            )
            changed = not stable(hud, held)
            deploy = action["type"] == "deploy"
            t.log(
                "worker_answer",
                image=source.name,
                elapsed_ms=round((time.monotonic() - start) * 1000),
                try_frozen=deploy and not changed,
            )
            if changed:
                if deploy:
                    t.model.discard(action)
                self.retry()
                t.log("scene_changed", action=action, before=hud, after=held)
                action = dict(type="wait", frame_id=fid)
                trace = dict(trace, reason="changed_while_freezing")
            t.log("decision", trace=trace, action=action, image=source.name)
            if action["type"] == "deploy":
                t.latest = source
                if not clock.frozen_drop(action, im, snap, tick):
                    t.model.discard(action)
                    t.log("stale", action=action)
                    self.retry()
                else:
                    self.screen.slots = hud["slots"] - 1
                    self.screen.asked.clear()
                    self.screen.lit.clear()
        except BaseException:
            future.cancel()
            if hasattr(t.model, "abort"):
                t.model.abort = True
            raise
        finally:
            if (
                clock.state == "paused"
                and not self.stopped()
                and not getattr(t, "disabled", False)
                and clock.sensor.paused(t.observed)
            ):
                clock.release(hud, source)


@contextmanager
def realtime(trial, *, controller=None, monitor=None, stop=lambda: False, slow=True):
    """用于独立的 D 组演习，不用于 A 组一次性规划或原冻结评测。"""
    must(getattr(trial.model, "group", "D") != "A", "一次性规划不支持重调度")
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="d-vision") as pool:
        loop = Loop(trial, pool, controller or Frozen(trial), monitor or Monitor(), stop, slow)
        with (
            patch.object(trial, "process_view", loop.process_view),
            patch.object(trial, "acceleration_sent", True, create=True),
        ):
            yield loop
