"""同步同帧上的 P、E 响应，只输出一个校验过的部署动作或等待。"""

import json
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from time import monotonic

from pydantic import ValidationError

from .budget import BudgetExceeded
from .deepseek_client import APIError
from .roles import PROMPTS, Economy, Spatial


def choose(state, legal, spatial, resource):
    """保留 E 的干员优先级和 P 对同一干员的候选顺序。"""
    rejected = []
    if resource.wait:
        return {"type": "wait"}, ["resource_wait"]
    cards = {c["name"]: c for c in state["cards"]}
    for name in dict.fromkeys(resource.priority):
        card = cards.get(name)
        if not card or not card["available"]:
            rejected.append("unavailable")
            continue
        if (
            card["cost"] is None
            or state["cost"] is None
            or state["cost"] - card["cost"] < resource.reserve
        ):
            rejected.append("cost_or_reserve")
            continue
        for c in spatial.candidates:
            if c.operator != name:
                continue
            if c.tile in state["occupied"]:
                rejected.append("occupied")
            elif c.tile not in legal.get(name, []):
                rejected.append("illegal_tile")
            else:
                return {"type": "deploy", **c.model_dump()}, rejected
    return {"type": "wait"}, rejected + ["no_overlap"]


class Coordinator:
    def __init__(self, folder: Path, client, board, timeout=15):
        self.folder = folder
        self.client = client
        self.board = board
        self.timeout = timeout
        self.plan = None
        self.last_frame = -1
        self.run_id = None
        self.history = []
        self.blocked = False

    def decide(self, frame, state, policy, skills):
        fid = frame["frame_id"]
        trace = {
            "run_id": frame["run_id"],
            "frame_id": fid,
            "group": policy["group"],
            "roles": {},
            "rejected": [],
        }
        started = monotonic()

        def finish(action, why):
            trace.update(
                action=action, reason=why, elapsed_ms=round(1000 * (monotonic() - started))
            )
            with (self.folder / "decisions.jsonl").open("a", encoding="utf8") as out:
                out.write(json.dumps(trace, ensure_ascii=False) + "\n")
            return action

        pause = {"type": "wait"}
        if self.blocked:
            return finish({"type": "stop"}, "client_disabled")
        if (
            fid != state["frame_id"]
            or fid <= self.last_frame
            or frame["run_id"] != state["run_id"]
            or policy["run_id"] != frame["run_id"]
            or self.run_id not in (None, frame["run_id"])
        ):
            return finish(pause, "stale_input")
        self.last_frame = fid
        self.run_id = frame["run_id"]
        if (
            state["phase"] != "battle"
            or frame["view"] not in ("battle", "unknown")
            or not state["calib_id"]
            or state["calib_id"] != self.board["calib_id"]
        ):
            return finish(pause, "view_or_calibration")
        if state["cost"] is None:
            return finish(pause, "unknown_cost")
        path = (self.folder / frame["image"]).resolve()
        if (
            not path.is_relative_to(self.folder.resolve())
            or path.suffix.lower() not in (".png", ".jpg", ".jpeg")
            or not path.is_file()
        ):
            return finish(pause, "invalid_frame")
        group = policy["group"]
        if len(skills) != (2 if group in ("G2", "G3") else 0):
            raise ValueError("Skill 数量和实验组不匹配")
        legal = self.board["legal"]
        context = {
            "frame_id": fid,
            "state": state,
            "legal": legal,
            "map": self.board["description"],
            "recent_actions": self.history[-3:],
        }
        self.deadline = started + self.timeout
        try:
            if group == "G0":
                if self.plan is None:
                    self.plan = self._query({"opening": ""}, path, context, trace)[
                        "opening"
                    ].candidates.copy()
                if not self.plan:
                    return finish({"type": "stop"}, "plan_end")
                item = self.plan.pop(0)
                p = Spatial(frame_id=fid, reason="开局计划", candidates=[item])
                e = Economy(
                    frame_id=fid, reason="开局顺序", priority=[item.operator], reserve=0, wait=False
                )
            else:
                pskill, eskill = skills or ("", "")
                ans = self._query({"spatial": pskill, "resource": eskill}, path, context, trace)
                p, e = ans["spatial"], ans["resource"]
                # 两个角色建议不同干员时只让 P 补选一次，保留费用角色的硬约束。
                allowed = [
                    c["name"]
                    for c in state["cards"]
                    if c["available"]
                    and c["cost"] is not None
                    and c["name"] in e.priority
                    and c["cost"] + e.reserve <= state["cost"]
                    and any(t not in state["occupied"] for t in legal.get(c["name"], []))
                ]
                if allowed and not e.wait and not any(c.operator in allowed for c in p.candidates):
                    trace["initial_spatial"] = trace["roles"]["spatial"]
                    trace["reselect"] = allowed
                    context["constraint"] = {"only_operators": allowed}
                    revised = self._query(
                        {"spatial": pskill + "\n只为 constraint.only_operators 中的干员补充候选。"},
                        path,
                        context,
                        trace,
                    )
                    p = revised["spatial"]
        except (APIError, BudgetExceeded) as exc:
            self.blocked = True
            return finish({"type": "stop"}, type(exc).__name__)
        except (TimeoutError, ValidationError, ValueError, KeyError, TypeError, IndexError) as exc:
            # 不对过期帧、格式错误或超时结果继续付费重试。
            self.blocked = True
            return finish(pause, type(exc).__name__)
        action, rejected = choose(state, legal, p, e)
        trace["rejected"] = rejected
        self.history.append({"frame_id": fid, "proposed": action})
        return finish(action, "opening" if group == "G0" else "joint")

    def _query(self, roles, path, context, trace):
        if monotonic() >= self.deadline:
            raise TimeoutError
        pool = ThreadPoolExecutor(max_workers=len(roles))
        try:
            pending = {
                name: pool.submit(self.client.ask, name, PROMPTS[name], skill, path, context)
                for name, skill in roles.items()
            }
            _, late = wait(pending.values(), timeout=max(0, self.deadline - monotonic()))
            if late or monotonic() > self.deadline:
                raise TimeoutError("模型响应超时")
            answers = {}
            for name, future in pending.items():
                text, usage = future.result()
                trace["roles"][name] = {"usage": usage}
                schema = Economy if name == "resource" else Spatial
                parsed = schema.model_validate_json(text)
                if parsed.frame_id != context["frame_id"]:
                    raise ValueError("响应帧号不匹配")
                answers[name] = parsed
                trace["roles"][name]["answer"] = parsed.model_dump()
            return answers
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
