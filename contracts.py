"""A 维护。模块传普通字典，边界用 check 校验并转成可写 JSON 的字典。"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator

Point = Annotated[list[NonNegativeInt], Field(min_length=2, max_length=2)]
Text = Annotated[str, Field(min_length=1)]
Group = Literal["G0", "G1", "G2", "G3"]
Direction = Literal["up", "down", "left", "right"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Event(Record):
    run_id: Text
    t_ms: NonNegativeInt


class Frame(Event):
    event: Literal["frame"]
    frame_id: NonNegativeInt
    image: Text
    size: Annotated[list[PositiveInt], Field(min_length=2, max_length=2)]
    view: Literal["battle", "drag", "direction", "settlement", "unknown"]


class Card(Record):
    name: Text
    available: bool
    center: Point
    cost: NonNegativeInt | None


class State(Event):
    event: Literal["state"]
    frame_id: NonNegativeInt
    cost: NonNegativeInt | None
    cards: list[Card]
    occupied: list[Point]
    calib_id: Text | None
    phase: Literal["battle", "win", "loss", "unknown"]
    life: NonNegativeInt | None
    kills: NonNegativeInt | None


class Policy(Event):
    event: Literal["policy"]
    group: Group
    generation: NonNegativeInt
    p_id: Text | None
    e_id: Text | None
    paths: list[Text]

    @model_validator(mode="after")
    def paired(self):
        if self.group in ("G0", "G1"):
            if self.paths or self.p_id or self.e_id:
                raise ValueError("无 Skill 组不能加载文件")
        elif not self.p_id or not self.e_id or len(self.paths) != 2:
            raise ValueError("需要 P、E 两个版本及文件")
        return self


class Action(Event):
    event: Literal["action"]
    action_id: Text
    frame_id: NonNegativeInt
    type: Literal["deploy", "wait", "skill", "retreat", "stop"]
    operator: Text | None = None
    tile: Point | None = None
    direction: Direction | None = None

    @model_validator(mode="after")
    def payload(self):
        required = {
            "deploy": {"operator", "tile", "direction"},
            "wait": set(),
            "stop": set(),
            "retreat": {"tile"},
            "skill": {"tile"},
        }[self.type]
        present = {k for k in ("operator", "tile", "direction") if getattr(self, k) is not None}
        if required != present:
            raise ValueError(f"{self.type} 参数应为 {sorted(required)}")
        return self


class Receipt(Event):
    event: Literal["receipt"]
    action_id: Text
    after_frame: NonNegativeInt
    status: Literal["ok", "rejected", "unknown"]
    reason: Text


class Result(Event):
    event: Literal["result"]
    group: Group
    stage: Text
    p_id: Text | None
    e_id: Text | None
    outcome: Literal["win", "loss", "interrupted"]
    life: NonNegativeInt | None
    kills: NonNegativeInt | None
    manual: bool
    log: Text
    mode: Literal["demo", "live"]


EVENTS = {
    "frame": Frame,
    "state": State,
    "policy": Policy,
    "action": Action,
    "receipt": Receipt,
    "result": Result,
}


def check(data: dict) -> dict:
    kind = data.get("event")
    if kind not in EVENTS:
        raise ValueError(f"未知事件 {kind}")
    item = EVENTS[kind].model_validate(data)
    return item.model_dump(mode="json", exclude_unset=True)
