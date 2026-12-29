"""已登记演习内的暂停、选向和落地校验。沿用原执行器的录像、前台与停止检查。"""

import time

import cv2

from ark import formal, round2, transfer
from ark.pilot import FACING, must
from evolution.d_pause_sensor import play_icon
from evolution.d_placement import confirmed_exchange, extended_face, slot_proof

PAUSE = (1209, 52)


def playing(stage, im):
    if play_icon(im) or not round2.practice(im):
        return False
    anchors = round2.maps.anchors(stage, im)
    return anchors["map_ok"] and not anchors["side"]


def consecutive(trial, predicate, label, *, repeats=2):
    """首帧立即开始读。过渡动画打断连续计数，超时不补点。"""
    count = 0
    for i in range(16):
        if i:
            time.sleep(0.035 if count else 0.055)
        frame = trial.observe(label, False)
        trial.observed = frame
        count = count + 1 if predicate(frame) else 0
        if count >= repeats:
            return frame
    trial.save_frame(frame, "unconfirmed-" + label)
    raise ValueError(label + " 未确认，停止操作")


class Frozen:
    def __init__(self, trial):
        self.trial = trial
        self.state = "running"
        self.expected = None
        self.last_switch = 0.0
        self.verified = None

    def change(self, im, hud, current, target):
        t = self.trial
        must(
            t.battle_seen
            and self.state == "running"
            and playing(t.stage, im)
            and formal.speed_of(im) == current
            and current in (1, 2)
            and target == 3 - current
            and time.monotonic() - t.fresh < 1,
            "切速条件变化",
        )
        t.log("rate_request", before=current, requested=target, hud=hud, image=t.latest.name)
        t._send("tap", (1115, 49), "speed")
        self.expected, self.last_switch = target, time.monotonic()

    def observe(self, name):
        t = self.trial
        t.observed = t.observe(name)
        return t.observed

    def _verify(self, predicate, label):
        held = consecutive(self.trial, predicate, label)
        self.trial.save_frame(held, label)
        return held

    def _resume(self):
        t = self.trial
        held = self._verify(self.sensor.paused, "held")
        must(self.state == "paused" and time.monotonic() - t.fresh < 1, "暂停回执过期")
        t._send("tap", PAUSE, "think_resume")
        self.state = "resuming"
        live = self._verify(
            lambda im: playing(t.stage, im) and formal.speed_of(im) == self.speed, "resumed"
        )
        self.state = "running"
        return held, live

    def release(self, before, source):
        held, live = self._resume()
        self.trial.log(
            "release",
            image=source.name,
            before=before,
            held=round2.read_hud(held),
            resumed=round2.read_hud(live),
        )

        return held

    def frozen_drop(self, action, origin, old, observed_at):
        t = self.trial
        must(self.verified and action["frame_id"] == self.verified[0], "暂停帧号不符")
        source = t.latest
        name = action["operator"]
        tile = action["tile"]
        high = name in round2.HIGH
        was = next(c for c in old[1]["cards"] if c["name"] == name)
        dest = round2.maps.center(t.stage, *tile, side=True, high=high)

        def verify(im):
            hud = round2.read_hud(im)
            anchors = round2.maps.anchors(t.stage, im)
            must(
                self.sensor.paused(im)
                and anchors["map_ok"]
                and not anchors["side"]
                and hud["slots"] == old[0]["slots"]
                and hud["life"] == old[0]["life"]
                and hud["kills"] == old[0]["kills"]
                and hud["total"] == old[0]["total"]
                and type(hud["cost"]) is int
                and hud["cost"] >= old[0]["cost"]
                and was in transfer.cards(im, hud["cost"])
                and was["available"]
                and tile in old[2]["legal"].get(name, [])
                and was["cost"] <= hud["cost"]
                and not transfer.locate(t.stage, im, tile, high),
                "暂停部署状态变化",
            )
            x, _ = was["center"]
            must(
                cv2.absdiff(im[638:708, x - 30 : x + 30], origin[638:708, x - 30 : x + 30]).mean()
                < 30,
                "暂停卡片发生变化",
            )
            return hud

        last_held = None
        try:
            held = self._verify(self.sensor.paused, "frozen-pre-drop")
            try:
                before = verify(held)
            except ValueError as ex:
                t.log("pre_drop_changed", action=action, why=str(ex))
                return False
            x, y = was["center"]
            coords = (x, y, *dest, 1550)
            t.check()
            must(
                time.monotonic() - observed_at < 12
                and t.battle_seen
                and getattr(t, "began", True)
                and not getattr(t, "disabled", False)
                and not getattr(t, "placing", None)
                and self.state == "paused"
                and time.monotonic() - t.fresh < 1
                and 25 <= x <= 1255
                and 600 <= y < 720
                and 90 <= dest[0] <= 1180
                and 115 <= dest[1] <= 564
                and getattr(t.model, "pending", getattr(t.model, "_pending", None)) == action
                and dict(tile=tile, direction=action["direction"]) in old[2]["directions"]
                and t.latest.stem.endswith("-frozen-pre-drop"),
                "无有效暂停部署凭据",
            )
            t.log("authorized", action=action, image=t.latest.name, hud=before)
            t._send("swipe", coords, "place-" + name)
            time.sleep(0.31)
            frame = self.observe("frozen-selector")
            try:
                try:
                    g = round2.geometry(frame, dest)
                except ValueError:
                    g = extended_face(frame, dest)
            except ValueError:
                # 只有两次完全没选中才允许恢复、下一帧再规划。
                verify(frame)
                time.sleep(0.3)
                verify(self.observe("still-frozen"))
                t.log("pause_unselected", action=action)
                return False
            must(g["aligned"], "暂停选向框不合格")
            t.log("geometry", **g)
            dx, dy = FACING[action["direction"]]
            u, v = dest
            t.placing = action
            try:
                t._send("swipe", (u, v, u + dx, v + dy, 780), "direction-" + action["direction"])
            finally:
                t.placing = None
            time.sleep(0.5)
            held = self._verify(self.sensor.paused, "frozen-feedback")
            post = round2.read_hud(held)
            dropped_absent = all(c["name"] != name for c in transfer.cards(held, post["cost"]))
            t.log(
                "paused_drop",
                before=before,
                after=post,
                absent=dropped_absent,
            )
        finally:
            if self.state == "paused" and self.sensor.paused(t.observed):
                last_held = self.release(old[0], source)
        proof = False
        if last_held is not None:
            final_hud = round2.read_hud(last_held)
            absent_again = final_hud == post and all(
                c["name"] != name for c in transfer.cards(last_held, post["cost"])
            )
            proof = slot_proof(
                before, post, final_hud, was["cost"], absent=dropped_absent and absent_again
            )
        previous = False
        for _ in range(3):
            frame = self.observe("feedback")
            hud = round2.read_hud(frame)
            absent = all(c["name"] != name for c in transfer.cards(frame, hud["cost"]))
            located = transfer.locate(t.stage, frame, tile, high)
            ok = (
                playing(t.stage, frame)
                and absent
                and located
                and hud["slots"] == before["slots"] - 1
            )
            previous, exchange = confirmed_exchange(
                proof,
                before,
                post,
                hud,
                absent=absent,
                located=located,
                playing=playing(t.stage, frame),
                previous=previous,
            )
            ok = ok or exchange
            t.log(
                "receipt",
                verified_while_paused=proof,
                slot_returned=exchange,
                image=t.latest.name,
                action=action,
                ok=ok,
                before=before,
                after=hud,
                absent=absent,
                located=located,
            )
            if ok:
                t.actions.append(action)
                t.model.confirm(action)
                return True
            time.sleep(0.25)
        raise ValueError("暂停部署没有三项回执")
