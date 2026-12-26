"""A 的演示决策。静态候选只用来验证数据流，不可用作实验结果。"""


def spatial(state):
    return [
        {"type": "deploy", "operator": name, "tile": tile, "direction": direction}
        for name, tile, direction in [("芬", [2, 2], "left"), ("克洛丝", [4, 3], "left")]
        if tile not in state["occupied"]
    ]


def resource(state):
    return {
        c["name"]
        for c in state["cards"]
        if c["available"]
        and c["cost"] is not None
        and state["cost"] is not None
        and c["cost"] <= state["cost"]
    }


class DemoPlanner:
    def __init__(self):
        self.plan = None

    def decide(self, frame, state, policy, skills):
        if policy["group"] == "G0":
            if self.plan is None:
                self.plan = spatial(state)
            return self.plan.pop(0) if self.plan else {"type": "stop"}
        if policy["group"] in ("G2", "G3") and len(skills) != 2:
            raise ValueError("缺少双角色 Skill")
        affordable = resource(state)
        return next((a for a in spatial(state) if a["operator"] in affordable), {"type": "wait"})
