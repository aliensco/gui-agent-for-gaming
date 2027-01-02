"""把同队三星提示接到仓库现有的 B 组单指挥。启用时独立记组，不覆盖正式评测。"""

from pydantic import ValidationError

from agents.roles import Spatial
from ark import winning_line
from ark.brain import Brain
from evolution.d_rehearsal import latest


class MemoryBrain(Brain):
    def __init__(self, condition, verified, *, review=True, opening=None, **kwargs):
        super().__init__("B", **kwargs)
        self.condition = condition
        self.previous = latest(verified, condition)
        self.review = review
        self.opening = opening if opening and opening.key == condition else None

    def decide(self, png, frame_id, state, board, *, condition, slots):
        if condition != self.condition:
            raise ValueError("关卡或队伍变化，需要重新创建决策会话")
        self._slots = slots
        return super().decide(png, frame_id, state, board)

    def _query(self, roles, png, context, trace):
        prev = self.previous
        if prev is None:
            if self.opening and len(self._history) < 6:
                system, skill = roles["single"]
                roles = {"single": (system + "\n" + self.opening.prompt(), skill)}
                trace.update(early_source=self.opening.log, entry_motion=self.opening.motion)
            return super()._query(roles, png, context, trace)
        hint = prev.advise(self.condition, self._history, context, self._slots)
        trace.update(victory_source=prev.log, victory_hint=hint)
        if hint is None:
            return super()._query(roles, png, context, trace)
        system, skill = roles["single"]
        note = winning_line.prompt(hint)
        if hint["need"]:
            # 正式仓库 B 组只有 candidates，不使用本地扩展组的 wait_for。
            note = (
                f"同队三星下一手是{hint['operator']}，还差{hint['need']}费。"
                "当前没有紧急需求时可以返回空 candidates 等费。"
            )
        planned = {"single": (system + "\n" + note, skill)}
        first = super()._query(planned, png, context, trace)
        if not self.review or self.calls >= self.max_calls:
            return first
        try:
            reply = Spatial.model_validate(first["single"])
        except ValidationError:
            return first
        # 过期回复和格式错误交还原有校验，不能用复问掩盖错误。
        if reply.frame_id != context["frame_id"] or len(reply.candidates) > 1:
            return first
        move = reply.candidates[0].model_dump() if reply.candidates else None
        if hint["need"]:
            question = (
                "这手会占用之前预留的费用，请用同一画面再确认一次。可保留原案。" if move else ""
            )
        else:
            question = winning_line.reconsider(hint, move, None)
        if not question:
            return first
        trace["first_answer"] = first["single"]
        trace["first_usage"] = trace["roles"]["single"]["usage"]
        trace["victory_review"] = question
        totals = {k: trace[k] for k in ("calls", "cost_micro_cny", "elapsed_ms")}
        # 复用同一不可变快照及上下文。两次查询都走原计费、次数和超时控制。
        before = self.calls
        try:
            return super()._query(
                {"single": (planned["single"][0] + "\n" + question, skill)}, png, context, trace
            )
        finally:
            if self.calls > before:
                for k, v in totals.items():
                    trace[k] += v
